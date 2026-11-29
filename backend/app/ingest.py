"""Event ingest: parse, deduplicate, validate, map, route, persist.

Shared by the webhook receiver (signed HTTP) and the "Send test webhook"
button (signed internally). The function never raises for bad payloads —
it returns (event_or_None, status_code, detail) so the caller can answer
the sender appropriately.

Idempotency: a second delivery of the same event (same connector +
event_id, or same idempotency key) returns the ORIGINAL event with
deduplicated=True and creates NO new deliveries — one business action
per event, guaranteed by the DB unique constraints.
"""
import json
import logging
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .mapping import MappingError, apply_mapping
from .models import Connector, Delivery, Event

logger = logging.getLogger(__name__)


def ingest_event(db: Session, connector: Connector, raw_body: bytes, idempotency_key: str | None = None):
    """Ingest one webhook payload for a source connector.

    Returns (event, deduplicated, status_code, detail).
    - 202: accepted (new event, deliveries scheduled).
    - 200: duplicate — the original event, no new work done.
    - 400: body is not valid JSON.
    - 422: mapping failed (e.g. required field missing); the event IS
      recorded with status 'failed' so it shows up on the dashboard.
    """
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, False, 400, "Request body is not valid JSON"
    if not isinstance(payload, dict):
        return None, False, 400, "Payload must be a JSON object"

    event_id = payload.get("event_id") or payload.get("id")
    if not event_id:
        return None, False, 400, "Payload needs an 'event_id' field"
    event_type = payload.get("event_type") or "generic"

    # --- Idempotency check (before any work) ---
    existing = (
        db.query(Event)
        .filter(Event.connector_id == connector.id, Event.event_id == str(event_id))
        .first()
    )
    if existing is None and idempotency_key:
        existing = (
            db.query(Event)
            .filter(Event.connector_id == connector.id, Event.idempotency_key == idempotency_key)
            .first()
        )
    if existing is not None:
        logger.info("Duplicate event ignored: connector=%s event_id=%s", connector.id, event_id)
        return existing, True, 200, "Duplicate event — already processed"

    event = Event(
        connector_id=connector.id,
        event_id=str(event_id),
        idempotency_key=idempotency_key,
        event_type=event_type,
        raw_payload=payload,
        status="received",
    )
    db.add(event)
    try:
        db.commit()
    except IntegrityError:
        # Lost a race with a concurrent duplicate: fetch the winner.
        db.rollback()
        winner = (
            db.query(Event)
            .filter(Event.connector_id == connector.id, Event.event_id == str(event_id))
            .first()
        )
        return winner, True, 200, "Duplicate event — already processed"
    db.refresh(event)

    # --- Validation + mapping ---
    event.status = "validated"
    try:
        normalized = apply_mapping(payload, connector.mapping_json or [])
    except MappingError as exc:
        event.status = "failed"
        event.error_detail = str(exc)
        db.commit()
        return event, False, 422, str(exc)
    event.normalized_payload = normalized
    event.status = "mapped"

    # --- Routing: one Delivery per matching rule ---
    routes = connector.routes_json or []
    created = 0
    for route in routes:
        if route.get("event_type") not in (event_type, "*"):
            continue
        dest_id = route.get("destination_id")
        dest = db.query(Connector).filter(Connector.id == dest_id).first()
        if dest is None or not dest.enabled:
            continue
        db.add(Delivery(event_id=event.id, destination_id=dest.id, status="pending"))
        created += 1
    db.commit()
    db.refresh(event)
    logger.info(
        "Event accepted: connector=%s event_id=%s type=%s deliveries=%s",
        connector.id, event_id, event_type, created,
    )
    return event, False, 202, f"Accepted; {created} deliver{'y' if created == 1 else 'ies'} scheduled"
