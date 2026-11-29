"""Events router: list, detail, manual replay, test webhook.

- GET /api/events — filter by status / connector / event_type, paginated.
- GET /api/events/{id} — full detail incl. deliveries + attempts.
- POST /api/events/{id}/replay — reset a failed/dead-letter delivery and
  re-run it (admin/operator). Replays the whole event's deliveries.
- POST /api/connectors/{id}/test — "Send test webhook": builds a sample
  payload for the connector, signs it with its own secret, and ingests
  it through the same path as a real webhook.
"""
import json
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..delivery import replay_delivery, run_deliveries
from ..ingest import ingest_event
from ..models import Connector, Delivery, DeliveryAttempt, Event, User
from ..schemas import DeliveryAttemptOut, DeliveryOut, EventDetailOut, EventOut
from ..security import get_current_user, require_roles
from ..signature import compute_signature

router = APIRouter(prefix="/api", tags=["events"])

SAMPLE_PAYLOADS = {
    "opsbridge": {
        "event_id": "evt_sample_1",
        "event_type": "ticket.created",
        "ticket": {
            "id": 101,
            "title": "Invoice total is wrong for March",
            "priority": "high",
            "category": "billing",
            "status": "open",
            "customer": "Priya Sharma",
        },
    },
    "generic": {
        "event_id": "evt_sample_1",
        "event_type": "test.event",
        "message": "Hello from the IntegrationHub test button",
    },
}


def _event_out(e: Event) -> dict:
    return {
        "id": e.id,
        "connector_id": e.connector_id,
        "connector_name": e.connector.name if e.connector else None,
        "event_id": e.event_id,
        "event_type": e.event_type,
        "status": e.status,
        "error_detail": e.error_detail,
        "created_at": e.created_at,
        "deliveries_count": len(e.deliveries),
    }


def _delivery_out(d: Delivery) -> dict:
    return {
        "id": d.id,
        "destination_id": d.destination_id,
        "destination_name": d.destination.name if d.destination else None,
        "status": d.status,
        "attempts": d.attempts,
        "last_response_code": d.last_response_code,
        "last_error": d.last_error,
        "last_latency_ms": d.last_latency_ms,
        "next_retry_at": d.next_retry_at,
        "delivered_at": d.delivered_at,
        "attempts_log": [
            {
                "attempt_no": a.attempt_no,
                "response_code": a.response_code,
                "error": a.error,
                "latency_ms": a.latency_ms,
                "attempted_at": a.attempted_at,
            }
            for a in sorted(d.attempts_log, key=lambda x: x.attempt_no)
        ],
    }


@router.get("/events", response_model=list[EventOut])
def list_events(
    status_filter: str | None = Query(default=None, alias="status"),
    connector_id: int | None = None,
    event_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    q = db.query(Event).order_by(Event.id.desc())
    if status_filter:
        q = q.filter(Event.status == status_filter)
    if connector_id:
        q = q.filter(Event.connector_id == connector_id)
    if event_type:
        q = q.filter(Event.event_type == event_type)
    return [_event_out(e) for e in q.offset(offset).limit(min(limit, 200)).all()]


@router.get("/events/{event_id}", response_model=EventDetailOut)
def get_event(event_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    e = db.query(Event).filter(Event.id == event_id).first()
    if e is None:
        raise HTTPException(status_code=404, detail="Event not found")
    return {
        "id": e.id,
        "connector_id": e.connector_id,
        "connector_name": e.connector.name if e.connector else None,
        "event_id": e.event_id,
        "event_type": e.event_type,
        "status": e.status,
        "error_detail": e.error_detail,
        "raw_payload": e.raw_payload,
        "normalized_payload": e.normalized_payload,
        "created_at": e.created_at,
        "deliveries": [_delivery_out(d) for d in e.deliveries],
    }


@router.post("/events/{event_id}/replay", status_code=status.HTTP_202_ACCEPTED)
def replay_event(
    event_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
):
    e = db.query(Event).filter(Event.id == event_id).first()
    if e is None:
        raise HTTPException(status_code=404, detail="Event not found")
    replayable = [d for d in e.deliveries if d.status in ("failed", "dead_letter")]
    if not replayable:
        raise HTTPException(status_code=422, detail="Nothing to replay — no failed or dead-letter deliveries")
    for d in replayable:
        replay_delivery(db, d)
    background_tasks.add_task(run_deliveries, e.id)
    return {"detail": f"Replaying {len(replayable)} deliver{'y' if len(replayable) == 1 else 'ies'}"}


@router.post("/connectors/{connector_id}/test", status_code=status.HTTP_202_ACCEPTED)
def send_test_webhook(
    connector_id: int,
    background_tasks: BackgroundTasks,
    body: dict | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
):
    """Send a sample webhook through the connector's own receiver path.

    The sample is signed with the connector's secret exactly like a real
    sender would, so this exercises signature verification, mapping,
    routing and delivery end to end.
    """
    from ..secrets import decrypt_secret

    connector = db.query(Connector).filter(Connector.id == connector_id).first()
    if connector is None or connector.kind != "source":
        raise HTTPException(status_code=404, detail="Source connector not found")
    if not connector.secret_encrypted:
        raise HTTPException(status_code=422, detail="Connector has no secret configured")
    sample = dict(body or SAMPLE_PAYLOADS.get(connector.system_type, SAMPLE_PAYLOADS["generic"]))
    sample["event_id"] = f"test-{uuid.uuid4().hex[:8]}"
    raw = json.dumps(sample).encode()
    import time

    ts = str(int(time.time()))
    secret = decrypt_secret(connector.secret_encrypted)
    sig = compute_signature(secret, ts, raw)
    # Verify our own signature the same way the receiver would, then ingest.
    from ..signature import verify_signature

    ok, reason = verify_signature(secret, ts, sig, raw)
    if not ok:
        raise HTTPException(status_code=500, detail=f"Self-signature failed: {reason}")
    event, deduplicated, status_code, detail = ingest_event(db, connector, raw)
    if event is None:
        raise HTTPException(status_code=status_code, detail=detail)
    if status_code == 202:
        background_tasks.add_task(run_deliveries, event.id)
    return {"event_id": event.id, "status": event.status, "detail": detail}
