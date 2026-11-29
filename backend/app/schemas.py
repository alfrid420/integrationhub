"""Pydantic schemas for the IntegrationHub API.

Secrets are NEVER returned: connector responses carry only a masked
secret (last 4 chars). The full secret is only ever accepted on create /
rotate, never read back.
"""
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


# --- Auth ---
class LoginIn(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str
    role: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# --- Connectors ---
class MappingRule(BaseModel):
    source: Optional[str] = None
    target: str
    required: bool = False
    default: Any = None
    transform: str = "rename"
    value: Any = None
    template: Optional[str] = None


class RouteRule(BaseModel):
    event_type: str
    destination_id: int


class ConnectorCreate(BaseModel):
    name: str
    kind: str  # source | destination
    system_type: str = "generic"
    endpoint_url: Optional[str] = None
    webhook_key: Optional[str] = None
    secret: Optional[str] = None  # plain secret, encrypted at rest
    mode: str = "mock"
    simulate_down: bool = False
    mock_fail_code: Optional[int] = None
    mapping: list[MappingRule] = Field(default_factory=list)
    routes: list[RouteRule] = Field(default_factory=list)
    retry_max_attempts: int = 5
    retry_base_seconds: float = 5.0
    enabled: bool = True


class ConnectorUpdate(BaseModel):
    name: Optional[str] = None
    endpoint_url: Optional[str] = None
    secret: Optional[str] = None  # rotate the secret
    mode: Optional[str] = None
    simulate_down: Optional[bool] = None
    mock_fail_code: Optional[int] = None
    mapping: Optional[list[MappingRule]] = None
    routes: Optional[list[RouteRule]] = None
    retry_max_attempts: Optional[int] = None
    retry_base_seconds: Optional[float] = None
    enabled: Optional[bool] = None


class ConnectorOut(BaseModel):
    id: int
    name: str
    kind: str
    system_type: str
    endpoint_url: Optional[str]
    webhook_key: Optional[str]
    secret_masked: str
    mode: str
    simulate_down: bool
    mock_fail_code: Optional[int]
    mapping: list
    routes: list
    retry_max_attempts: int
    retry_base_seconds: float
    enabled: bool
    created_at: datetime


# --- Events ---
class EventOut(BaseModel):
    id: int
    connector_id: int
    connector_name: Optional[str] = None
    event_id: str
    event_type: str
    status: str
    error_detail: Optional[str]
    created_at: datetime
    deliveries_count: int = 0


class DeliveryAttemptOut(BaseModel):
    attempt_no: int
    response_code: Optional[int]
    error: Optional[str]
    latency_ms: Optional[float]
    attempted_at: datetime


class DeliveryOut(BaseModel):
    id: int
    destination_id: int
    destination_name: Optional[str] = None
    status: str
    attempts: int
    last_response_code: Optional[int]
    last_error: Optional[str]
    last_latency_ms: Optional[float]
    next_retry_at: Optional[datetime]
    delivered_at: Optional[datetime]
    attempts_log: list[DeliveryAttemptOut] = Field(default_factory=list)


class EventDetailOut(BaseModel):
    id: int
    connector_id: int
    connector_name: Optional[str] = None
    event_id: str
    event_type: str
    status: str
    error_detail: Optional[str]
    raw_payload: dict
    normalized_payload: Optional[dict]
    created_at: datetime
    deliveries: list[DeliveryOut] = Field(default_factory=list)


# --- Dashboard ---
class ConnectorHealth(BaseModel):
    id: int
    name: str
    kind: str
    mode: str
    simulate_down: bool
    events_24h: int
    deliveries_24h: int
    success_rate: Optional[float]
    last_event_at: Optional[datetime]


class DashboardOut(BaseModel):
    events_total: int
    events_24h: int
    delivered: int
    failed: int
    dead_letter: int
    pending: int
    success_rate: Optional[float]
    latency_p50_ms: Optional[float]
    latency_p95_ms: Optional[float]
    events_per_hour: list[dict] = Field(default_factory=list)
    connectors: list[ConnectorHealth] = Field(default_factory=list)
