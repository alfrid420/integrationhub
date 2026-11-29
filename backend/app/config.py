"""IntegrationHub settings.

DATABASE_URL defaults to a local SQLite file. Set it to a Postgres URL
(e.g. postgresql://user:pass@host:5432/integrationhub) to switch databases
— no code change needed.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DATABASE_URL = os.environ.get(
    "DATABASE_URL", f"sqlite:///{BASE_DIR / 'integrationhub.db'}"
)

# JWT secret — set INTEGRATIONHUB_SECRET_KEY in production. The dev default
# is only for local use; never ship a real deployment with it.
SECRET_KEY = os.environ.get("INTEGRATIONHUB_SECRET_KEY", "dev-only-secret-change-me")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60  # short-lived access tokens

# Webhook signature replay window (seconds). A signed request whose
# X-Hub-Timestamp is older than this is rejected.
SIGNATURE_MAX_AGE_SECONDS = 300

# Delivery retry defaults (per connector, overridable in the UI).
RETRY_MAX_ATTEMPTS = 5
RETRY_BASE_SECONDS = 5.0
