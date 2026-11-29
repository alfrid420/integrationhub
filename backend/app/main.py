"""IntegrationHub API — webhook + integration platform."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .database import Base, SessionLocal, engine
from .models import Event
from .routers import auth, connectors, dashboard, events, webhooks

app = FastAPI(
    title="IntegrationHub",
    description="Webhook + integration platform: signed ingress, payload mapping, routing, delivery tracking, retries and dead-letter.",
    version="1.0.0",
)

# CORS: the React dev server and the deployed frontend call this API.
# The deployed origin is added after the frontend goes live; the
# *.vercel.app pattern covers Vercel preview deployments too.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "https://integrationhub.vercel.app",
    ],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(connectors.router)
app.include_router(events.router)
app.include_router(webhooks.router)
app.include_router(dashboard.router)


@app.on_event("startup")
def create_tables_and_seed():
    Base.metadata.create_all(bind=engine)
    # Demo seeding: on a fresh (empty) database, create the demo users,
    # connectors and sample events. Idempotent — seed_demo() no-ops when
    # users already exist. Disabled when INTEGRATIONHUB_AUTO_SEED=0
    # (the pytest suite sets this so tests get a clean database).
    # A seed failure must never block startup.
    import os

    if os.environ.get("INTEGRATIONHUB_AUTO_SEED", "1") == "0":
        return
    try:
        from seed import seed_demo

        db = SessionLocal()
        try:
            seed_demo(db)
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001 - demo seeding is best-effort
        print(f"Demo seeding skipped: {exc}")


@app.get("/health")
def health():
    return {"status": "ok", "service": "integrationhub"}


@app.get("/")
def root():
    return {
        "service": "IntegrationHub",
        "docs": "/docs",
        "health": "/health",
    }
