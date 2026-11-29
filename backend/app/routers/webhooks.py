"""Webhook receiver: signed ingress, no JWT — HMAC is the auth.

  POST /api/webhooks/{webhook_key}
  Headers: X-Hub-Signature: sha256=<hex>, X-Hub-Timestamp: <unix seconds>
           X-Idempotency-Key: <optional>
  Body: JSON with at least {"event_id": ..., "event_type": ...}

Responses:
  202 accepted (new event), 200 duplicate, 400 malformed JSON,
  401 bad/missing signature or unknown/disabled connector,
  422 mapping failed (required field missing — event recorded as failed).
"""
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request, Response
from sqlalchemy.orm import Session

from ..database import get_db
from ..delivery import run_deliveries
from ..ingest import ingest_event
from ..models import Connector
from ..secrets import decrypt_secret
from ..signature import verify_signature

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/{webhook_key}")
async def receive_webhook(
    webhook_key: str,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    x_hub_signature: str | None = Header(default=None, alias="X-Hub-Signature"),
    x_hub_timestamp: str | None = Header(default=None, alias="X-Hub-Timestamp"),
    x_idempotency_key: str | None = Header(default=None, alias="X-Idempotency-Key"),
):
    connector = db.query(Connector).filter(Connector.webhook_key == webhook_key).first()
    if connector is None or connector.kind != "source" or not connector.enabled:
        return Response(status_code=404, content=_json({"detail": "Unknown webhook endpoint"}),
                        media_type="application/json")
    if not connector.secret_encrypted:
        logger.warning("Webhook rejected: connector %s has no secret configured", connector.id)
        return Response(status_code=401, content=_json({"detail": "Connector is not configured to receive webhooks"}),
                        media_type="application/json")

    raw_body = await request.body()
    try:
        secret = decrypt_secret(connector.secret_encrypted)
    except ValueError:
        return Response(status_code=500, content=_json({"detail": "Connector secret is unreadable"}),
                        media_type="application/json")
    ok, reason = verify_signature(secret, x_hub_timestamp, x_hub_signature, raw_body)
    if not ok:
        # Log only the outcome — never the secret or the provided signature.
        logger.warning("Webhook rejected: connector %s: %s", connector.id, reason)
        return Response(status_code=401, content=_json({"detail": reason}),
                        media_type="application/json")

    event, deduplicated, status_code, detail = ingest_event(
        db, connector, raw_body, idempotency_key=x_idempotency_key
    )
    if event is None:
        return Response(status_code=status_code, content=_json({"detail": detail}),
                        media_type="application/json")
    if not deduplicated and status_code == 202:
        background_tasks.add_task(run_deliveries, event.id)
    body = {
        "event_id": event.id,
        "status": event.status,
        "deduplicated": deduplicated,
        "detail": detail,
    }
    return Response(status_code=status_code, content=_json(body), media_type="application/json")


def _json(obj: dict) -> str:
    import json

    return json.dumps(obj)
