"""Seed demo data for IntegrationHub.

Demo workspace:
  - 3 users (password for all: demo1234): admin, operator, viewer.
  - Source: "OpsBridge Tickets" (webhook_key `opsbridge`, HMAC secret
    `whsec_opsbridge_demo_2026`) — maps ticket webhooks to a normalized
    schema and routes them to the mock destinations.
  - Destinations (mock mode, no real third party needed):
    "CRM Sync" and "Slack Alerts". A third, "Billing API", shows an HTTP
    destination configuration (placeholder URL).
  - Sample events: delivered ones, one dead-lettered (CRM was "down"
    when it arrived — replay it from the UI to watch it deliver), and
    one failed validation (missing required field).

Usage:
    PYTHONPATH=backend .venv/bin/python backend/seed.py [--reset]
    --reset  delete all existing data first.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import auth  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.delivery import attempt_delivery  # noqa: E402
from app.ingest import ingest_event  # noqa: E402
from app.models import Connector, User  # noqa: E402
from app.secrets import encrypt_secret  # noqa: E402

PASSWORD = "demo1234"
OPSBRIDGE_SECRET = "whsec_opsbridge_demo_2026"

# Normalized ticket schema the OpsBridge mapping produces.
OPSBRIDGE_MAPPING = [
    {"source": "ticket.id", "target": "external_ref", "transform": "template", "template": "OPS-{value}"},
    {"source": "ticket.title", "target": "title", "required": True},
    {"source": "ticket.priority", "target": "priority", "default": "medium"},
    {"source": "ticket.category", "target": "category", "default": "general"},
    {"source": "ticket.status", "target": "status", "default": "open"},
    {"source": "ticket.customer", "target": "customer_name"},
    {"target": "source_system", "transform": "static", "value": "opsbridge"},
]


def _ticket_payload(event_id, event_type, ticket_id, title, priority="high",
                    category="billing", status="open", customer="Priya Sharma"):
    return {
        "event_id": event_id,
        "event_type": event_type,
        "ticket": {
            "id": ticket_id,
            "title": title,
            "priority": priority,
            "category": category,
            "status": status,
            "customer": customer,
        },
    }


def seed_demo(db):
    """Create demo data. No-op if users already exist. Returns True if seeded."""
    if db.query(User).count() > 0:
        print("Database already has users — use --reset to reseed.")
        return False

    for email, name, role in [
        ("admin@hub.demo", "Asha Admin", "admin"),
        ("operator@hub.demo", "Omar Operator", "operator"),
        ("viewer@hub.demo", "Vikram Viewer", "viewer"),
    ]:
        db.add(User(email=email, full_name=name, role=role,
                    hashed_password=auth.hash_password(PASSWORD)))
    db.commit()

    opsbridge = Connector(
        name="OpsBridge Tickets", kind="source", system_type="opsbridge",
        webhook_key="opsbridge", secret_encrypted=encrypt_secret(OPSBRIDGE_SECRET),
        mode="mock", mapping_json=OPSBRIDGE_MAPPING,
        routes_json=[
            {"event_type": "ticket.created", "destination_id": 2},
            {"event_type": "ticket.created", "destination_id": 3},
            {"event_type": "ticket.updated", "destination_id": 2},
        ],
    )
    # Fast retries on the demo destinations so the dead-letter story
    # plays out in ~30s (2+4+8+16) instead of minutes.
    crm = Connector(
        name="CRM Sync", kind="destination", system_type="crm", mode="mock",
        endpoint_url="mock://crm-sync", retry_max_attempts=5, retry_base_seconds=2.0,
    )
    slack = Connector(
        name="Slack Alerts", kind="destination", system_type="slack", mode="mock",
        endpoint_url="mock://slack-alerts", retry_max_attempts=5, retry_base_seconds=2.0,
    )
    billing = Connector(
        name="Billing API", kind="destination", system_type="billing", mode="http",
        endpoint_url="https://billing.acme.example/v1/events",
    )
    db.add_all([opsbridge, crm, slack, billing])
    db.commit()
    for c in (opsbridge, crm, slack, billing):
        db.refresh(c)

    import json

    def ingest(payload):
        event, dup, code, detail = ingest_event(
            db, opsbridge, json.dumps(payload).encode()
        )
        return event

    def deliver_all(event):
        for d in list(event.deliveries):
            while d.status in ("pending", "delivering"):
                attempt_delivery(db, d)
                db.refresh(d)

    # Delivered events.
    deliver_all(ingest(_ticket_payload("evt-1001", "ticket.created", 101,
                                       "Invoice total is wrong for March")))
    deliver_all(ingest(_ticket_payload("evt-1002", "ticket.updated", 101,
                                       "Invoice total is wrong for March",
                                       status="in_progress")))
    deliver_all(ingest(_ticket_payload("evt-1003", "ticket.created", 102,
                                       "Cannot log in after password reset",
                                       priority="urgent", category="technical",
                                       customer="Rahul Verma")))
    deliver_all(ingest(_ticket_payload("evt-1004", "ticket.created", 103,
                                       "Add a new user to our workspace",
                                       priority="low", category="general",
                                       customer="Sneha Iyer")))

    # Dead-letter story: CRM "down" when this event arrives. It retries
    # 5 times, lands in dead-letter, then the destination is restored —
    # replay it from the UI to watch it deliver.
    crm.simulate_down = True
    db.commit()
    dead = ingest(_ticket_payload("evt-1005", "ticket.created", 104,
                                  "Refund not received for order #4410",
                                  customer="Sneha Iyer"))
    deliver_all(dead)
    crm.simulate_down = False
    db.commit()

    # Failed validation: required field 'ticket.title' is missing.
    bad = _ticket_payload("evt-1006", "ticket.created", 105, None)
    del bad["ticket"]["title"]
    ingest(bad)

    print("Seeded 3 users, 4 connectors, 6 sample events.")
    print("Demo logins (password for all: demo1234):")
    print("  admin:    admin@hub.demo")
    print("  operator: operator@hub.demo")
    print("  viewer:   viewer@hub.demo")
    print("Webhook receiver: POST /api/webhooks/opsbridge")
    print("  HMAC secret: whsec_opsbridge_demo_2026")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="Delete all existing data first")
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if args.reset:
            for table in reversed(Base.metadata.sorted_tables):
                db.execute(table.delete())
            db.commit()
        seed_demo(db)
    finally:
        db.close()


if __name__ == "__main__":
    main()
