"""Secret-handling tests: encryption round-trip, masking, no log leaks."""
import json
import logging

from conftest import make_destination, make_source, sample_ticket, sign
from app.models import Connector
from app.secrets import decrypt_secret, encrypt_secret, mask_secret


def test_encrypt_decrypt_round_trip():
    token = encrypt_secret("whsec_my_secret_123")
    assert token != "whsec_my_secret_123"
    assert decrypt_secret(token) == "whsec_my_secret_123"


def test_decrypt_bad_token_raises():
    import pytest
    with pytest.raises(ValueError):
        decrypt_secret("not-a-valid-token")


def test_mask_shows_only_last_four():
    assert mask_secret("whsec_abcdef1234") == "••••••••••••1234"
    assert "abcdef" not in mask_secret("whsec_abcdef1234")


def test_secret_never_in_logs_on_bad_signature(client, db, caplog):
    make_source(db, secret="whsec_top_secret_value")
    raw = json.dumps(sample_ticket()).encode()
    ts, sig = sign("wrong-secret", raw)
    with caplog.at_level(logging.WARNING, logger="app.routers.webhooks"):
        client.post("/api/webhooks/opsbridge", content=raw,
                    headers={"X-Hub-Signature": sig, "X-Hub-Timestamp": ts})
    combined = "\n".join(r.message for r in caplog.records)
    assert "whsec_top_secret_value" not in combined
    assert sig not in combined


def test_secret_never_in_logs_on_good_request(client, db, caplog):
    make_source(db, secret="whsec_top_secret_value")
    dest = make_destination(db)
    src = db.query(Connector).filter_by(webhook_key="opsbridge").first()
    src.routes_json = [{"event_type": "ticket.created", "destination_id": dest.id}]
    db.commit()
    raw = json.dumps(sample_ticket()).encode()
    ts, sig = sign("whsec_top_secret_value", raw)
    with caplog.at_level(logging.INFO):
        client.post("/api/webhooks/opsbridge", content=raw,
                    headers={"X-Hub-Signature": sig, "X-Hub-Timestamp": ts})
    combined = "\n".join(r.message for r in caplog.records)
    assert "whsec_top_secret_value" not in combined
