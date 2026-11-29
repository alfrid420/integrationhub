"""Operational dashboard: volume, success rate, latency, connector health."""
import statistics
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Connector, Delivery, DeliveryAttempt, Event, User
from ..security import get_current_user

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


def _percentile(values: list[float], pct: float):
    if not values:
        return None
    ordered = sorted(values)
    idx = int(len(ordered) * pct / 100)
    return round(ordered[min(idx, len(ordered) - 1)], 2)


@router.get("/public/stats")
def public_stats(db: Session = Depends(get_db)):
    """Public, unauthenticated stats for the landing page: counts and
    latency only — no payloads, no secrets, no event details."""
    deliveries = db.query(Delivery).all()
    delivered = sum(1 for d in deliveries if d.status == "delivered")
    finished = sum(1 for d in deliveries if d.status in ("delivered", "failed", "dead_letter"))
    latencies = [
        a.latency_ms
        for a in db.query(DeliveryAttempt).all()
        if a.latency_ms is not None
    ]
    return {
        "events_total": db.query(Event).count(),
        "delivered": delivered,
        "dead_letter": sum(1 for d in deliveries if d.status == "dead_letter"),
        "success_rate": round(100 * delivered / finished, 1) if finished else None,
        "latency_p50_ms": _percentile(latencies, 50),
        "latency_p95_ms": _percentile(latencies, 95),
    }


@router.get("")
def dashboard(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    day_ago = now - timedelta(hours=24)
    events = db.query(Event).all()
    events_24h = [e for e in events if e.created_at and e.created_at.replace(tzinfo=timezone.utc) >= day_ago]
    deliveries = db.query(Delivery).all()
    delivered = sum(1 for d in deliveries if d.status == "delivered")
    failed = sum(1 for d in deliveries if d.status == "failed")
    dead = sum(1 for d in deliveries if d.status == "dead_letter")
    pending = sum(1 for d in deliveries if d.status in ("pending", "delivering"))
    finished = delivered + failed + dead
    success_rate = round(100 * delivered / finished, 1) if finished else None

    latencies = [
        a.latency_ms
        for a in db.query(DeliveryAttempt).all()
        if a.latency_ms is not None
    ]
    # Per-hour event volume for the last 12 hours.
    per_hour = []
    for h in range(11, -1, -1):
        start = now - timedelta(hours=h + 1)
        end = now - timedelta(hours=h)
        count = sum(
            1 for e in events
            if e.created_at and start <= e.created_at.replace(tzinfo=timezone.utc) < end
        )
        per_hour.append({"hour": start.strftime("%H:00"), "events": count})

    connectors = []
    for c in db.query(Connector).order_by(Connector.id).all():
        c_events = [e for e in events if e.connector_id == c.id and e.created_at and e.created_at.replace(tzinfo=timezone.utc) >= day_ago]
        c_deliveries = [d for d in deliveries if d.destination_id == c.id]
        c_finished = [d for d in c_deliveries if d.status in ("delivered", "failed", "dead_letter")]
        c_ok = sum(1 for d in c_finished if d.status == "delivered")
        last_event = max((e.created_at for e in events if e.connector_id == c.id), default=None)
        connectors.append({
            "id": c.id,
            "name": c.name,
            "kind": c.kind,
            "mode": c.mode,
            "simulate_down": c.simulate_down,
            "events_24h": len(c_events),
            "deliveries_24h": len([d for d in c_deliveries if d.created_at and d.created_at.replace(tzinfo=timezone.utc) >= day_ago]),
            "success_rate": round(100 * c_ok / len(c_finished), 1) if c_finished else None,
            "last_event_at": last_event,
        })

    return {
        "events_total": len(events),
        "events_24h": len(events_24h),
        "delivered": delivered,
        "failed": failed,
        "dead_letter": dead,
        "pending": pending,
        "success_rate": success_rate,
        "latency_p50_ms": _percentile(latencies, 50),
        "latency_p95_ms": _percentile(latencies, 95),
        "events_per_hour": per_hour,
        "connectors": connectors,
    }
