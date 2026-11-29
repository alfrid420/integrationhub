"""Delivery engine tests: retries, dead-letter, replay, HTTP failures."""
import httpx

from conftest import make_destination, make_source, sample_ticket
from app.delivery import attempt_delivery, classify_status, next_delay
from app.models import Delivery, Event


def _seed_event(db, dest, down=False, max_attempts=5, fail_code=None):
    # Retry policy lives on the DESTINATION (it governs delivery attempts).
    dest.retry_max_attempts = max_attempts
    dest.retry_base_seconds = 0.01
    db.commit()
    src = make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    from app.ingest import ingest_event
    import json
    event, _, code, _ = ingest_event(db, src, json.dumps(sample_ticket("evt-1")).encode())
    assert code == 202
    delivery = db.query(Delivery).filter(Delivery.event_id == event.id).first()
    return event, delivery


def test_mock_delivery_succeeds(client, db):
    dest = make_destination(db)
    _, delivery = _seed_event(db, dest)
    assert attempt_delivery(db, delivery) == "delivered"
    assert delivery.status == "delivered"
    assert delivery.attempts == 1
    assert delivery.last_response_code == 200


def test_simulate_down_retries_then_dead_letter(client, db):
    dest = make_destination(db, simulate_down=True)
    event, delivery = _seed_event(db, dest, max_attempts=3)
    for _ in range(3):
        assert attempt_delivery(db, delivery) == "transient"
    assert delivery.status == "dead_letter"
    assert delivery.attempts == 3
    assert len(delivery.attempts_log) == 3
    db.refresh(event)
    assert event.status == "dead_letter"


def test_backoff_is_exponential():
    assert next_delay(1, 5.0) == 5.0
    assert next_delay(2, 5.0) == 10.0
    assert next_delay(3, 5.0) == 20.0
    assert next_delay(10, 5.0) == 300.0  # capped


def test_classify_status():
    assert classify_status(200)[0] == "delivered"
    assert classify_status(201)[0] == "delivered"
    assert classify_status(429)[0] == "transient"
    assert classify_status(500)[0] == "transient"
    assert classify_status(503)[0] == "transient"
    assert classify_status(400)[0] == "permanent"
    assert classify_status(404)[0] == "permanent"


def _http_dest(db, handler, **kwargs):
    transport = httpx.MockTransport(handler)
    dest = make_destination(db, mode="http", endpoint_url="https://example.invalid/hook", **kwargs)
    return dest, transport


def test_http_500_is_transient(client, db):
    def handler(request):
        return httpx.Response(500, json={"error": "boom"})
    dest, transport = _http_dest(db, handler)
    _, delivery = _seed_event(db, dest, max_attempts=2)
    assert attempt_delivery(db, delivery, transport=transport) == "transient"
    assert delivery.last_response_code == 500


def test_http_429_is_transient(client, db):
    def handler(request):
        return httpx.Response(429, json={"error": "slow down"})
    dest, transport = _http_dest(db, handler)
    _, delivery = _seed_event(db, dest, max_attempts=2)
    assert attempt_delivery(db, delivery, transport=transport) == "transient"


def test_http_400_is_permanent(client, db):
    def handler(request):
        return httpx.Response(400, json={"error": "bad payload"})
    dest, transport = _http_dest(db, handler)
    _, delivery = _seed_event(db, dest, max_attempts=5)
    assert attempt_delivery(db, delivery, transport=transport) == "permanent"
    assert delivery.status == "failed"
    assert delivery.attempts == 1  # no retries for permanent errors


def test_http_timeout_is_transient(client, db):
    def handler(request):
        raise httpx.ConnectTimeout("timed out")
    dest, transport = _http_dest(db, handler)
    _, delivery = _seed_event(db, dest, max_attempts=2)
    assert attempt_delivery(db, delivery, transport=transport) == "transient"
    assert "timed out" in (delivery.last_error or "").lower()


def test_http_connection_error_is_transient(client, db):
    def handler(request):
        raise httpx.ConnectError("refused")
    dest, transport = _http_dest(db, handler)
    _, delivery = _seed_event(db, dest, max_attempts=2)
    assert attempt_delivery(db, delivery, transport=transport) == "transient"


def test_mock_fail_code_429_then_recover(client, db):
    dest = make_destination(db, mock_fail_code=429)
    _, delivery = _seed_event(db, dest, max_attempts=2)
    assert attempt_delivery(db, delivery) == "transient"
    dest.mock_fail_code = None
    db.commit()
    assert attempt_delivery(db, delivery) == "delivered"
    assert delivery.status == "delivered"


def test_replay_dead_letter_via_api(client, db):
    from conftest import auth_headers
    dest = make_destination(db, simulate_down=True, retry_max_attempts=2, retry_base_seconds=0.01)
    src = make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    import json
    from app.ingest import ingest_event
    event, _, code, _ = ingest_event(db, src, json.dumps(sample_ticket("evt-1")).encode())
    delivery = db.query(Delivery).filter(Delivery.event_id == event.id).first()
    for _ in range(2):
        attempt_delivery(db, delivery)
    assert delivery.status == "dead_letter"
    # Restore the destination, then replay from the API.
    dest.simulate_down = False
    db.commit()
    headers = auth_headers(client, db)
    resp = client.post(f"/api/events/{event.id}/replay", headers=headers)
    assert resp.status_code == 202, resp.text
    db.refresh(delivery)
    assert delivery.status == "delivered"


def test_replay_with_nothing_to_replay_422(client, db):
    from conftest import auth_headers
    dest = make_destination(db)
    src = make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    import json
    from app.ingest import ingest_event
    event, _, code, _ = ingest_event(db, src, json.dumps(sample_ticket("evt-1")).encode())
    headers = auth_headers(client, db)
    resp = client.post(f"/api/events/{event.id}/replay", headers=headers)
    assert resp.status_code == 422
