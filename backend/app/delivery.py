"""Delivery engine: destination adapters, retry policy, worker.

How it works:
  - An Event is ingested (webhook receiver) with one Delivery row per
    matching routing rule, status 'pending'.
  - A FastAPI BackgroundTask runs `run_deliveries(event_id)`: for each
    delivery it attempts delivery, and on transient failure sleeps for
    the exponential backoff delay and tries again, up to
    retry_max_attempts. Exhausted deliveries become 'dead_letter'.
  - The queue is the database (Delivery rows), never memory — a restart
    loses nothing. SWAP POINT: replace run_deliveries with a Celery/RQ
    worker later; the attempt logic (attempt_delivery) stays the same.

Error classification (decides retry vs give up):
  - Transient (retry): timeouts, connection errors, HTTP 429, HTTP 5xx,
    simulated destination-down (503).
  - Permanent (no retry): HTTP 4xx other than 429, bad destination URL.

Backoff: delay = base * 2**(attempt-1), capped at 300s.
"""
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from .models import Connector, Delivery, DeliveryAttempt, Event

logger = logging.getLogger(__name__)

MAX_BACKOFF_SECONDS = 300.0


class TransientError(Exception):
    """Delivery failed but is worth retrying."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class PermanentError(Exception):
    """Delivery failed and retrying will not help."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def next_delay(attempt: int, base_seconds: float) -> float:
    """Exponential backoff delay before the next attempt."""
    return min(MAX_BACKOFF_SECONDS, base_seconds * (2 ** max(0, attempt - 1)))


def classify_status(status_code: int):
    """Map an HTTP status to (outcome, error). outcome: delivered |
    transient | permanent."""
    if 200 <= status_code < 300:
        return "delivered", None
    if status_code == 429 or status_code >= 500:
        return "transient", f"Destination returned HTTP {status_code}"
    return "permanent", f"Destination rejected the event (HTTP {status_code})"


def send_to_destination(connector: Connector, payload: dict, transport=None):
    """Send one payload to a destination connector.

    Returns (status_code, latency_ms, error_or_None).
    Raises TransientError / PermanentError on failure.
    `transport` is an httpx transport override (used by tests to fake
    timeouts / 429 / 5xx without a real server).
    """
    started = time.monotonic()
    if connector.mode == "mock":
        if connector.simulate_down:
            raise TransientError("Destination unavailable (simulated outage)", status_code=503)
        if connector.mock_fail_code:
            outcome, error = classify_status(connector.mock_fail_code)
            if outcome == "delivered":
                return connector.mock_fail_code, _elapsed_ms(started), None
            if outcome == "transient":
                raise TransientError(error, status_code=connector.mock_fail_code)
            raise PermanentError(error, status_code=connector.mock_fail_code)
        # Mock success: pretend the destination accepted the payload.
        return 200, _elapsed_ms(started), None
    # Real HTTP destination.
    url = connector.endpoint_url
    if not url:
        raise PermanentError("Destination has no endpoint URL configured")
    try:
        with httpx.Client(transport=transport, timeout=5.0) as client:
            resp = client.post(url, json=payload)
    except httpx.TimeoutException:
        raise TransientError("Destination timed out after 5s")
    except httpx.RequestError as exc:
        raise TransientError(f"Could not reach destination: {exc.__class__.__name__}")
    outcome, error = classify_status(resp.status_code)
    latency = _elapsed_ms(started)
    if outcome == "delivered":
        return resp.status_code, latency, None
    if outcome == "transient":
        raise TransientError(error, status_code=resp.status_code)
    raise PermanentError(error, status_code=resp.status_code)


def _elapsed_ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def attempt_delivery(db: Session, delivery: Delivery, transport=None) -> str:
    """Perform ONE delivery attempt and record it.

    Returns the attempt outcome: 'delivered' | 'transient' | 'permanent'.
    Updates the Delivery row (status, attempts, last_*, next_retry_at).
    """
    event = db.query(Event).filter(Event.id == delivery.event_id).first()
    connector = db.query(Connector).filter(Connector.id == delivery.destination_id).first()
    payload = event.normalized_payload or event.raw_payload
    delivery.attempts += 1
    delivery.status = "delivering"
    attempt_no = delivery.attempts
    try:
        status_code, latency, _ = send_to_destination(connector, payload, transport=transport)
        outcome = "delivered"
        error = None
    except TransientError as exc:
        outcome = "transient"
        status_code, error, latency = exc.status_code, str(exc), None
    except PermanentError as exc:
        outcome = "permanent"
        status_code, error, latency = exc.status_code, str(exc), None

    db.add(DeliveryAttempt(
        delivery_id=delivery.id, attempt_no=attempt_no,
        response_code=status_code, error=error, latency_ms=latency,
    ))
    delivery.last_response_code = status_code
    delivery.last_error = error
    delivery.last_latency_ms = latency
    if outcome == "delivered":
        delivery.status = "delivered"
        delivery.delivered_at = datetime.now(timezone.utc)
        delivery.next_retry_at = None
    elif outcome == "permanent":
        delivery.status = "failed"
        delivery.next_retry_at = None
    else:  # transient
        if delivery.attempts >= connector.retry_max_attempts:
            delivery.status = "dead_letter"
            delivery.next_retry_at = None
        else:
            delivery.status = "pending"
            delay = next_delay(delivery.attempts, connector.retry_base_seconds)
            delivery.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
    db.commit()
    refresh_event_status(db, event)
    return outcome


def refresh_event_status(db: Session, event: Event):
    """Recompute an event's status from its deliveries."""
    statuses = [d.status for d in event.deliveries]
    if not statuses:
        return
    if all(s == "delivered" for s in statuses):
        event.status = "delivered"
    elif any(s == "dead_letter" for s in statuses) and not any(
        s in ("pending", "delivering") for s in statuses
    ):
        event.status = "dead_letter"
    elif any(s == "failed" for s in statuses) and not any(
        s in ("pending", "delivering") for s in statuses
    ):
        event.status = "failed"
    else:
        event.status = "mapped"
    db.commit()


def run_deliveries(event_id: int, transport=None):
    """Background worker: drive all of an event's deliveries to a final
    state (delivered / failed / dead_letter), honouring backoff sleeps.
    Runs in a thread (FastAPI BackgroundTasks), so time.sleep is fine.
    """
    from .database import SessionLocal

    db = SessionLocal()
    try:
        event = db.query(Event).filter(Event.id == event_id).first()
        if event is None:
            return
        for delivery in list(event.deliveries):
            while delivery.status in ("pending", "delivering"):
                outcome = attempt_delivery(db, delivery, transport=transport)
                db.refresh(delivery)
                if outcome == "transient" and delivery.status == "pending":
                    delay = next_delay(delivery.attempts, _connector(db, delivery).retry_base_seconds)
                    logger.info(
                        "Delivery %s failed transiently (attempt %s); retrying in %.0fs",
                        delivery.id, delivery.attempts, delay,
                    )
                    time.sleep(delay)
                else:
                    break
    finally:
        db.close()


def _connector(db: Session, delivery: Delivery) -> Connector:
    return db.query(Connector).filter(Connector.id == delivery.destination_id).first()


def replay_delivery(db: Session, delivery: Delivery):
    """Manual replay: reset a failed/dead-letter delivery to pending so
    the worker (or an immediate attempt) can try again."""
    delivery.status = "pending"
    delivery.attempts = 0
    delivery.last_error = None
    delivery.last_response_code = None
    delivery.next_retry_at = None
    db.commit()
    refresh_event_status(db, delivery.event)
