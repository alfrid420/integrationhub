"""Management API tests: auth, connector CRUD, dashboard, test webhook."""
import json

from conftest import (
    OPS_SECRET,
    auth_headers,
    make_destination,
    make_source,
    sample_ticket,
    sign,
)
from app.models import Connector, Event


def test_login_ok_and_me(client, db):
    headers = auth_headers(client, db, email="admin@hub.demo", role="admin")
    resp = client.get("/api/auth/me", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["email"] == "admin@hub.demo"


def test_login_wrong_password_401(client, db):
    from conftest import make_user
    make_user(db)
    resp = client.post("/api/auth/login", json={"email": "admin@hub.demo", "password": "nope"})
    assert resp.status_code == 401


def test_protected_route_needs_token(client, db):
    assert client.get("/api/connectors").status_code == 401
    assert client.get("/api/dashboard").status_code == 401


def test_viewer_cannot_create_connector(client, db):
    headers = auth_headers(client, db, email="viewer@hub.demo", role="viewer")
    resp = client.post("/api/connectors", json={
        "name": "X", "kind": "destination", "mode": "mock",
    }, headers=headers)
    assert resp.status_code == 403


def test_create_connector_secret_is_masked(client, db):
    headers = auth_headers(client, db)
    resp = client.post("/api/connectors", json={
        "name": "OpsBridge", "kind": "source", "system_type": "opsbridge",
        "webhook_key": "opsbridge", "secret": "whsec_super_secret_1234",
        "mapping": [{"source": "ticket.title", "target": "title", "required": True}],
        "routes": [],
    }, headers=headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert "whsec_super_secret_1234" not in json.dumps(body)
    assert body["secret_masked"].endswith("1234")
    assert "•" in body["secret_masked"]
    # And a fresh GET still never shows it.
    got = client.get(f"/api/connectors/{body['id']}", headers=headers).json()
    assert "whsec_super_secret_1234" not in json.dumps(got)


def test_create_connector_bad_mapping_422(client, db):
    headers = auth_headers(client, db)
    resp = client.post("/api/connectors", json={
        "name": "Bad", "kind": "source", "webhook_key": "bad",
        "secret": "x", "mapping": [{"target": "t", "transform": "teleport"}],
    }, headers=headers)
    assert resp.status_code == 422


def test_create_connector_duplicate_webhook_key_422(client, db):
    headers = auth_headers(client, db)
    make_source(db)
    resp = client.post("/api/connectors", json={
        "name": "Dup", "kind": "source", "webhook_key": "opsbridge", "secret": "x",
    }, headers=headers)
    assert resp.status_code == 422


def test_update_connector_toggle_simulate_down(client, db):
    headers = auth_headers(client, db)
    dest = make_destination(db)
    resp = client.patch(f"/api/connectors/{dest.id}", json={"simulate_down": True}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["simulate_down"] is True


def test_delete_connector_needs_admin(client, db):
    headers = auth_headers(client, db, email="op@hub.demo", role="operator")
    dest = make_destination(db)
    assert client.delete(f"/api/connectors/{dest.id}", headers=headers).status_code == 403
    admin = auth_headers(client, db, email="admin@hub.demo", role="admin")
    assert client.delete(f"/api/connectors/{dest.id}", headers=admin).status_code == 204


def test_dashboard_counts(client, db):
    headers = auth_headers(client, db)
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    raw = json.dumps(sample_ticket("evt-1")).encode()
    ts, sig = sign(OPS_SECRET, raw)
    client.post("/api/webhooks/opsbridge", content=raw,
                headers={"X-Hub-Signature": sig, "X-Hub-Timestamp": ts})
    resp = client.get("/api/dashboard", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["events_total"] == 1
    assert body["delivered"] == 1
    assert body["success_rate"] == 100.0
    assert body["latency_p50_ms"] is not None
    assert len(body["connectors"]) == 2


def test_events_list_filters(client, db):
    headers = auth_headers(client, db)
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    raw = json.dumps(sample_ticket("evt-1")).encode()
    ts, sig = sign(OPS_SECRET, raw)
    client.post("/api/webhooks/opsbridge", content=raw,
                headers={"X-Hub-Signature": sig, "X-Hub-Timestamp": ts})
    assert len(client.get("/api/events", headers=headers).json()) == 1
    assert len(client.get("/api/events?status=failed", headers=headers).json()) == 0
    assert len(client.get("/api/events?status=delivered", headers=headers).json()) == 1


def test_event_detail_shows_deliveries_and_attempts(client, db):
    headers = auth_headers(client, db)
    dest = make_destination(db)
    make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    raw = json.dumps(sample_ticket("evt-1")).encode()
    ts, sig = sign(OPS_SECRET, raw)
    r = client.post("/api/webhooks/opsbridge", content=raw,
                    headers={"X-Hub-Signature": sig, "X-Hub-Timestamp": ts})
    event_id = r.json()["event_id"]
    detail = client.get(f"/api/events/{event_id}", headers=headers).json()
    assert detail["normalized_payload"]["title"] == "Invoice total is wrong"
    assert len(detail["deliveries"]) == 1
    assert detail["deliveries"][0]["status"] == "delivered"
    assert len(detail["deliveries"][0]["attempts_log"]) == 1


def test_send_test_webhook_button(client, db):
    headers = auth_headers(client, db)
    dest = make_destination(db)
    src = make_source(db, routes=[{"event_type": "ticket.created", "destination_id": dest.id}])
    resp = client.post(f"/api/connectors/{src.id}/test", headers=headers)
    assert resp.status_code == 202, resp.text
    assert db.query(Event).count() == 1
    assert db.query(Event).first().status == "delivered"


def test_send_test_webhook_on_destination_404(client, db):
    headers = auth_headers(client, db)
    dest = make_destination(db)
    resp = client.post(f"/api/connectors/{dest.id}/test", headers=headers)
    assert resp.status_code == 404
