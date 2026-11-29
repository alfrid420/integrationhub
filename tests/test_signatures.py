"""Signature verification tests: valid/invalid signatures, replay window."""
import json
import time

from conftest import make_destination, make_source, sample_ticket, sign


def _post(client, db, payload, secret, ts=None, sig=None, key="opsbridge", extra_headers=None):
    raw = json.dumps(payload).encode()
    if sig is None:
        ts, sig = sign(secret, raw, timestamp=ts)
    headers = {"X-Hub-Signature": sig, "X-Hub-Timestamp": ts}
    if extra_headers:
        headers.update(extra_headers)
    return client.post(f"/api/webhooks/{key}", content=raw, headers=headers)


def test_valid_signature_accepted(client, db):
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    resp = _post(client, db, sample_ticket(), secret="whsec_test_opsbridge")
    assert resp.status_code == 202, resp.text
    assert resp.json()["deduplicated"] is False


def test_missing_signature_rejected(client, db):
    make_source(db)
    raw = json.dumps(sample_ticket()).encode()
    resp = client.post("/api/webhooks/opsbridge", content=raw,
                       headers={"X-Hub-Timestamp": str(int(time.time()))})
    assert resp.status_code == 401


def test_wrong_secret_rejected(client, db):
    make_source(db)
    resp = _post(client, db, sample_ticket(), secret="wrong-secret")
    assert resp.status_code == 401
    assert "mismatch" in resp.json()["detail"].lower()


def test_tampered_body_rejected(client, db):
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    payload = sample_ticket()
    raw = json.dumps(payload).encode()
    ts, sig = sign("whsec_test_opsbridge", raw)
    tampered = json.dumps(sample_ticket(title="TAMPERED")).encode()
    resp = client.post("/api/webhooks/opsbridge", content=tampered,
                       headers={"X-Hub-Signature": sig, "X-Hub-Timestamp": ts})
    assert resp.status_code == 401


def test_stale_timestamp_rejected(client, db):
    make_source(db)
    old_ts = str(int(time.time()) - 3600)  # 1 hour old, window is 5 min
    resp = _post(client, db, sample_ticket(), secret="whsec_test_opsbridge", ts=old_ts)
    assert resp.status_code == 401
    assert "window" in resp.json()["detail"].lower()


def test_future_timestamp_rejected(client, db):
    make_source(db)
    future_ts = str(int(time.time()) + 3600)
    resp = _post(client, db, sample_ticket(), secret="whsec_test_opsbridge", ts=future_ts)
    assert resp.status_code == 401


def test_unknown_webhook_key_404(client, db):
    make_source(db)
    resp = _post(client, db, sample_ticket(), secret="whsec_test_opsbridge", key="nope")
    assert resp.status_code == 404


def test_disabled_connector_rejected(client, db):
    src = make_source(db)
    src.enabled = False
    db.commit()
    resp = _post(client, db, sample_ticket(), secret="whsec_test_opsbridge")
    assert resp.status_code == 404


def test_malformed_json_400(client, db):
    make_source(db)
    raw = b"{not json"
    ts, sig = sign("whsec_test_opsbridge", raw)
    resp = client.post("/api/webhooks/opsbridge", content=raw,
                       headers={"X-Hub-Signature": sig, "X-Hub-Timestamp": ts,
                                "Content-Type": "application/json"})
    assert resp.status_code == 400


def test_missing_event_id_400(client, db):
    make_source(db)
    payload = {"event_type": "ticket.created", "ticket": {"title": "x"}}
    resp = _post(client, db, payload, secret="whsec_test_opsbridge")
    assert resp.status_code == 400
