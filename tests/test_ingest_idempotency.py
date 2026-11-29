"""Idempotency + ingest tests: duplicates cause exactly one business action."""
import json

from conftest import make_destination, make_source, sample_ticket, sign
from app.models import Delivery, Event


def _signed_post(client, payload, secret="whsec_test_opsbridge", key="opsbridge", idem=None):
    raw = json.dumps(payload).encode()
    ts, sig = sign(secret, raw)
    headers = {"X-Hub-Signature": sig, "X-Hub-Timestamp": ts}
    if idem:
        headers["X-Idempotency-Key"] = idem
    return client.post(f"/api/webhooks/{key}", content=raw, headers=headers)


def test_duplicate_event_id_returns_original(client, db):
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    r1 = _signed_post(client, sample_ticket("evt-1"))
    assert r1.status_code == 202
    r2 = _signed_post(client, sample_ticket("evt-1"))
    assert r2.status_code == 200
    assert r2.json()["deduplicated"] is True
    assert r2.json()["event_id"] == r1.json()["event_id"]
    assert db.query(Event).count() == 1
    assert db.query(Delivery).count() == 1  # only ONE delivery, not two


def test_duplicate_idempotency_key_deduplicated(client, db):
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    r1 = _signed_post(client, sample_ticket("evt-1"), idem="key-abc")
    assert r1.status_code == 202
    # Different event_id, same idempotency key -> duplicate.
    r2 = _signed_post(client, sample_ticket("evt-2"), idem="key-abc")
    assert r2.status_code == 200
    assert r2.json()["deduplicated"] is True
    assert db.query(Event).count() == 1


def test_same_event_different_connector_is_not_duplicate(client, db):
    dest = make_destination(db)
    make_source(db, webhook_key="opsbridge", routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    make_source(db, name="Other", webhook_key="other", routes=[])
    assert _signed_post(client, sample_ticket("evt-1"), key="opsbridge").status_code == 202
    assert _signed_post(client, sample_ticket("evt-1"), key="other").status_code == 202
    assert db.query(Event).count() == 2


def test_mapping_failure_records_failed_event(client, db):
    make_source(db)
    bad = {"event_id": "evt-bad", "event_type": "ticket.created",
           "ticket": {"id": 9, "priority": "high"}}  # title missing (required)
    resp = _signed_post(client, bad)
    assert resp.status_code == 422
    assert "ticket.title" in resp.json()["detail"]
    event = db.query(Event).filter(Event.event_id == "evt-bad").first()
    assert event is not None and event.status == "failed"
    assert db.query(Delivery).count() == 0  # failed events are never routed


def test_routing_only_matching_event_types(client, db):
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    resp = _signed_post(client, sample_ticket("evt-9", event_type="ticket.updated"))
    assert resp.status_code == 202
    assert db.query(Delivery).count() == 0  # no route matched


def test_wildcard_route_matches_all(client, db):
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "*", "destination_id": dest.id}])
    assert _signed_post(client, sample_ticket("evt-9", event_type="ticket.updated")).status_code == 202
    assert db.query(Delivery).count() == 1


def test_normalized_payload_stored(client, db):
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    assert _signed_post(client, sample_ticket("evt-1")).status_code == 202
    event = db.query(Event).first()
    assert event.normalized_payload["title"] == "Invoice total is wrong"
    assert event.normalized_payload["source_system"] == "opsbridge"
    assert event.status == "delivered"  # mock destination delivered it
