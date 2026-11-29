"""Connector registry router: CRUD + test webhook + secret rotation.

Secrets: accepted on create/update, encrypted at rest, and NEVER returned
— responses carry only a masked form (last 4 chars).
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from .. import secrets as secrets_mod
from ..database import get_db
from ..mapping import validate_mapping_config
from ..models import Connector, User
from ..schemas import ConnectorCreate, ConnectorOut, ConnectorUpdate
from ..security import get_current_user, require_roles
from ..serializers import connector_out

router = APIRouter(prefix="/api/connectors", tags=["connectors"])


def _validate(body, db: Session):
    errors = validate_mapping_config([r.model_dump() for r in (body.mapping or [])])
    if errors:
        raise HTTPException(status_code=422, detail="; ".join(errors))
    for route in body.routes or []:
        dest = db.query(Connector).filter(Connector.id == route.destination_id).first()
        if dest is None:
            raise HTTPException(status_code=422, detail=f"Route destination {route.destination_id} does not exist")
        if dest.kind != "destination":
            raise HTTPException(status_code=422, detail=f"Route destination {route.destination_id} is not a destination connector")
    if body.kind not in ("source", "destination"):
        raise HTTPException(status_code=422, detail="kind must be 'source' or 'destination'")
    if body.mode not in ("mock", "http"):
        raise HTTPException(status_code=422, detail="mode must be 'mock' or 'http'")
    if body.kind == "source" and not body.webhook_key:
        raise HTTPException(status_code=422, detail="Source connectors need a webhook_key")
    if body.kind == "destination" and body.mode == "http" and not body.endpoint_url:
        raise HTTPException(status_code=422, detail="HTTP destinations need an endpoint_url")


@router.get("", response_model=list[ConnectorOut])
def list_connectors(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Connector).order_by(Connector.id).all()
    return [connector_out(c) for c in rows]


@router.post("", response_model=ConnectorOut, status_code=status.HTTP_201_CREATED)
def create_connector(
    body: ConnectorCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
):
    _validate(body, db)
    if body.webhook_key:
        clash = db.query(Connector).filter(Connector.webhook_key == body.webhook_key).first()
        if clash:
            raise HTTPException(status_code=422, detail=f"webhook_key '{body.webhook_key}' is already in use")
    c = Connector(
        name=body.name,
        kind=body.kind,
        system_type=body.system_type,
        endpoint_url=body.endpoint_url,
        webhook_key=body.webhook_key,
        secret_encrypted=secrets_mod.encrypt_secret(body.secret) if body.secret else None,
        mode=body.mode,
        simulate_down=body.simulate_down,
        mock_fail_code=body.mock_fail_code,
        mapping_json=[r.model_dump() for r in body.mapping],
        routes_json=[r.model_dump() for r in body.routes],
        retry_max_attempts=body.retry_max_attempts,
        retry_base_seconds=body.retry_base_seconds,
        enabled=body.enabled,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return connector_out(c)


@router.get("/{connector_id}", response_model=ConnectorOut)
def get_connector(connector_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    c = db.query(Connector).filter(Connector.id == connector_id).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Connector not found")
    return connector_out(c)


@router.patch("/{connector_id}", response_model=ConnectorOut)
def update_connector(
    connector_id: int,
    body: ConnectorUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
):
    c = db.query(Connector).filter(Connector.id == connector_id).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Connector not found")
    if body.mapping is not None:
        errors = validate_mapping_config([r.model_dump() for r in body.mapping])
        if errors:
            raise HTTPException(status_code=422, detail="; ".join(errors))
        c.mapping_json = [r.model_dump() for r in body.mapping]
    if body.routes is not None:
        for route in body.routes:
            dest = db.query(Connector).filter(Connector.id == route.destination_id).first()
            if dest is None or dest.kind != "destination":
                raise HTTPException(status_code=422, detail=f"Route destination {route.destination_id} is not a destination connector")
        c.routes_json = [r.model_dump() for r in body.routes]
    for field in ("name", "endpoint_url", "mode", "simulate_down", "mock_fail_code",
                  "retry_max_attempts", "retry_base_seconds", "enabled"):
        value = getattr(body, field)
        if value is not None:
            setattr(c, field, value)
    if body.secret is not None:
        c.secret_encrypted = secrets_mod.encrypt_secret(body.secret)
    db.commit()
    db.refresh(c)
    return connector_out(c)


@router.delete("/{connector_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_connector(
    connector_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    c = db.query(Connector).filter(Connector.id == connector_id).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Connector not found")
    db.delete(c)
    db.commit()
    return None
