"""Webhook signature verification (HMAC-SHA256).

Scheme (same shape as Stripe/GitHub webhooks):
  - Sender computes:  HMAC-SHA256(secret, "<timestamp>.<raw_body>")
  - Sends:            X-Hub-Signature: sha256=<hex digest>
                      X-Hub-Timestamp: <unix seconds>
  - We recompute with the connector's stored secret and compare with
    hmac.compare_digest (constant time).

Replay mitigation:
  1. Timestamp window — requests older than SIGNATURE_MAX_AGE_SECONDS
     (5 minutes) are rejected, so a captured signature stops working
     quickly.
  2. Idempotency — even inside the window, replaying the same event
     (same event_id / idempotency key) is deduplicated by the database
     unique constraints; the replay returns the original event and
     triggers NO second delivery.

The secret and the provided signature are NEVER written to logs.
"""
import hashlib
import hmac
import time

from .config import SIGNATURE_MAX_AGE_SECONDS


def compute_signature(secret: str, timestamp: str, raw_body: bytes) -> str:
    """Return the expected 'sha256=<hex>' value for a request."""
    message = f"{timestamp}.".encode() + raw_body
    digest = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_signature(secret: str, timestamp: str | None, signature: str | None, raw_body: bytes):
    """Validate timestamp + signature.

    Returns (ok: bool, reason: str). `reason` is a safe, generic message
    — it never contains the secret or the provided signature.
    """
    if not signature or not timestamp:
        return False, "Missing signature headers"
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False, "Invalid timestamp"
    now = int(time.time())
    if abs(now - ts) > SIGNATURE_MAX_AGE_SECONDS:
        return False, "Signature timestamp outside the allowed window"
    expected = compute_signature(secret, timestamp, raw_body)
    if not hmac.compare_digest(expected, signature):
        return False, "Signature mismatch"
    return True, "ok"
