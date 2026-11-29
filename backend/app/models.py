"""IntegrationHub data model.

Pipeline: source connector -> Event (durable store) -> Delivery (one row
per destination) -> DeliveryAttempt (one row per try).

An Event is created the moment a signed webhook is accepted, BEFORE any
delivery is attempted — the queue is the database, never memory.
"""
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .database import Base


def _now():
    return datetime.now(timezone.utc)


class User(Base):
    """Dashboard user. Roles: admin (manage everything), operator
    (manage connectors + replay), viewer (read-only)."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=False, index=True)
    full_name = Column(String, nullable=False)
    role = Column(String, nullable=False, default="viewer")
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=_now)


class Connector(Base):
    """A source or destination system.

    - kind: 'source' (sends webhooks in) or 'destination' (receives events).
    - webhook_key: public identifier used in the receiver URL
      /api/webhooks/{webhook_key} (sources only).
    - secret_encrypted: HMAC shared secret, Fernet-encrypted at rest.
      Never serialized — see schemas.
    - mode: 'mock' (built-in fake destination, no real HTTP) or 'http'.
    - simulate_down: mock destinations only — when on, every delivery
      attempt fails with a simulated 503 so retries/dead-letter can be
      demonstrated with no third party.
    - mock_fail_code: optional fixed HTTP code the mock returns instead
      of 200 (e.g. 429, 500) for testing.
    - mapping_json: payload mapping config (see mapping.py).
    - routes_json: routing rules, e.g.
      [{"event_type": "ticket.created", "destination_id": 2},
       {"event_type": "*", "destination_id": 3}]
    - retry_max_attempts / retry_base_seconds: per-connector retry policy.
    """

    __tablename__ = "connectors"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    kind = Column(String, nullable=False)  # source | destination
    system_type = Column(String, nullable=False, default="generic")
    endpoint_url = Column(String, nullable=True)
    webhook_key = Column(String, unique=True, nullable=True, index=True)
    secret_encrypted = Column(Text, nullable=True)
    mode = Column(String, nullable=False, default="mock")  # mock | http
    simulate_down = Column(Boolean, default=False)
    mock_fail_code = Column(Integer, nullable=True)
    mapping_json = Column(JSON, default=list)
    routes_json = Column(JSON, default=list)
    retry_max_attempts = Column(Integer, default=5)
    retry_base_seconds = Column(Float, default=5.0)
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=_now)

    events = relationship("Event", back_populates="connector", cascade="all, delete-orphan")
    deliveries = relationship("Delivery", back_populates="destination", cascade="all, delete-orphan")


class Event(Base):
    """One received webhook event, stored durably at ingest.

    status flow: received -> validated -> mapped -> delivered | failed |
    dead_letter. A duplicate (same connector + event_id, or same
    idempotency key) never creates a second row — the DB unique
    constraints below enforce that.
    """

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("connector_id", "event_id", name="uq_connector_event"),
        UniqueConstraint("connector_id", "idempotency_key", name="uq_connector_idem"),
    )

    id = Column(Integer, primary_key=True)
    connector_id = Column(Integer, ForeignKey("connectors.id"), nullable=False, index=True)
    event_id = Column(String, nullable=False)  # sender-provided event id
    idempotency_key = Column(String, nullable=True)
    event_type = Column(String, nullable=False, index=True)
    raw_payload = Column(JSON, nullable=False)
    normalized_payload = Column(JSON, nullable=True)
    status = Column(String, nullable=False, default="received", index=True)
    error_detail = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

    connector = relationship("Connector", back_populates="events")
    deliveries = relationship("Delivery", back_populates="event", cascade="all, delete-orphan")


class Delivery(Base):
    """One event routed to one destination, with its retry state."""

    __tablename__ = "deliveries"

    id = Column(Integer, primary_key=True)
    event_id = Column(Integer, ForeignKey("events.id"), nullable=False, index=True)
    destination_id = Column(Integer, ForeignKey("connectors.id"), nullable=False, index=True)
    status = Column(String, nullable=False, default="pending", index=True)
    # pending | delivering | delivered | failed | dead_letter
    attempts = Column(Integer, default=0)
    last_response_code = Column(Integer, nullable=True)
    last_error = Column(Text, nullable=True)
    last_latency_ms = Column(Float, nullable=True)
    next_retry_at = Column(DateTime, nullable=True)
    delivered_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

    event = relationship("Event", back_populates="deliveries")
    destination = relationship("Connector", back_populates="deliveries")
    attempts_log = relationship("DeliveryAttempt", back_populates="delivery", cascade="all, delete-orphan")


class DeliveryAttempt(Base):
    """One delivery try: what happened, when, how long it took."""

    __tablename__ = "delivery_attempts"

    id = Column(Integer, primary_key=True)
    delivery_id = Column(Integer, ForeignKey("deliveries.id"), nullable=False, index=True)
    attempt_no = Column(Integer, nullable=False)
    response_code = Column(Integer, nullable=True)
    error = Column(Text, nullable=True)
    latency_ms = Column(Float, nullable=True)
    attempted_at = Column(DateTime, default=_now)

    delivery = relationship("Delivery", back_populates="attempts_log")
