# IntegrationHub — Enterprise Integration Platform

Connect business systems through signed webhooks: validate, map, route,
track every delivery, retry with exponential backoff, and replay from the
dead-letter queue. No real third-party accounts needed to try it — the
destinations are built-in mocks you can break and fix at will.

## Live demo

- **Website:** _(fill in after deploy — Vercel production URL)_
- **API:** _(fill in after deploy — Render URL)_ — docs at `/docs`, health at `/health`
- **Repo:** https://github.com/alfrid420/integrationhub

Demo logins (password for all: `demo1234`): operator@hub.demo,
admin@hub.demo, viewer@hub.demo. The demo opens as Omar Operator with
one click — **Launch live demo**.

Free-tier caveats: the Render API sleeps when idle (first click can take
~60s to wake) and the SQLite file resets on redeploy (the app re-seeds
its demo data on startup when the DB is empty).

## What it does (all working, not screenshots)

- **Signed webhook ingress** — every event is verified with HMAC-SHA256
  (`X-Hub-Signature: sha256=<hex>` over `<timestamp>.<raw body>`) plus a
  5-minute timestamp window. Bad signature, stale timestamp, malformed
  JSON: rejected with a clear 4xx and nothing stored.
- **Replay-attack mitigation** — two layers. (1) The timestamp window
  means a captured signature stops working after 5 minutes. (2) Even
  inside the window, replaying the same event is deduplicated: the
  `(connector, event_id)` and `(connector, idempotency_key)` unique
  database constraints guarantee one business action per event — the
  replay returns the original event and triggers no second delivery.
- **Payload mapping** — per-connector field rules map source payloads to
  one normalized schema: renames, defaults, static values, templates
  (`OPS-{value}`), upper/lowercase. Missing a required field fails the
  event with a named error (422) and shows up on the dashboard.
- **Routing rules** — each event goes to one or more destinations by
  event type (`ticket.created` → CRM Sync + Slack Alerts).
- **Delivery tracking** — every event has a status
  (received → validated → mapped → delivered / failed / dead-letter) and
  every delivery attempt is logged with timestamp, response code, error
  and latency.
- **Retries + dead-letter** — transient failures (timeouts, HTTP 429,
  HTTP 5xx, simulated outage) retry with exponential backoff
  (`base × 2^(attempt-1)`, capped at 300s, default 5 attempts).
  Permanent failures (other 4xx) stop immediately. Exhausted deliveries
  land in the dead-letter queue; **Replay** re-runs them.
- **Idempotency** — sender-provided `X-Idempotency-Key` plus the
  `event_id` unique constraint; duplicate delivery is proven safe by
  test (`test_ingest_idempotency.py`).
- **Credential management** — connector secrets are Fernet-encrypted at
  rest (keyed from the app secret) and only ever shown masked
  (`••••••••1234`) in the UI, API responses and logs. Tests assert the
  secret never appears in logs or responses.
- **Operational dashboard** — event volume (12h bar chart), success /
  failure / dead-letter counts, delivery latency p50/p95, per-connector
  health and success rate.
- **Developer experience** — Swagger docs at `/docs`, example payloads
  in the README and the UI, a **Send test webhook** button on every
  source connector, and a troubleshooting guide below.

## Architecture

```
Source systems ──signed webhook──▶  Ingress (HMAC verify, 5-min window)
                                        │
                                        ▼
                              Validation + normalization
                              (required fields, mapping)
                                        │
                                        ▼
                              Durable event store (DB)
                              Event + Delivery rows
                                        │
                                        ▼
                        Delivery worker (BackgroundTasks)
                                        │
                    ┌───────────────────┼───────────────────┐
                    ▼                   ▼                   ▼
              Mock adapter        HTTP adapter        (Celery/RQ later)
              (simulated          (httpx, 5s timeout,
               outage /            429 + 5xx transient)
               fail codes)
                    │                   │
                    ▼                   ▼
              Delivery result + retry state (dead-letter, replay)
```

The queue is the **database**, never memory — a restart loses no events.
**Swap point:** replace `run_deliveries` in `backend/app/delivery.py`
with a Celery/RQ worker later; the attempt logic (`attempt_delivery`)
stays the same. Same for the store: SQLite by default, Postgres via
`DATABASE_URL`, no code change.

## Demo scenario — run the whole story in 2 minutes

1. **Launch the demo** — opens as Omar Operator.
2. **Connectors → OpsBridge Tickets** — see the HMAC secret (masked),
   the field mapping and the routing rules.
3. **Send test webhook** — a signed `ticket.created` event is validated,
   mapped and delivered to CRM Sync and Slack Alerts. Open it under
   Events to see raw vs normalized payload and the attempt log.
4. **Break the destination** — flip **Simulate destination down** on
   CRM Sync and send another test webhook. Watch it retry with backoff
   (base 2s: 2s, 4s, 8s, 16s) and land in **dead-letter** after 5 attempts.
5. **Replay it** — flip the destination back up, open the dead-lettered
   event and hit **Replay**. It delivers.
6. **Try the other roles** — sign in as `admin@hub.demo` (can delete
   connectors) or `viewer@hub.demo` (read-only). A seeded dead-lettered
   event (`evt-1005`, refund ticket) is waiting to be replayed.

## Try it with curl

```bash
# 1. Sign a webhook (secret for the demo OpsBridge source)
SECRET=whsec_opsbridge_demo_2026
TS=$(date +%s)
BODY='{"event_id":"evt-curl-1","event_type":"ticket.created","ticket":{"id":301,"title":"Curl test ticket","priority":"high","category":"billing"}}'
SIG=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')
curl -X POST "$API/api/webhooks/opsbridge" \
  -H "Content-Type: application/json" \
  -H "X-Hub-Signature: sha256=$SIG" -H "X-Hub-Timestamp: $TS" \
  -d "$BODY"

# 2. Send the exact same request again — 200, deduplicated, no 2nd delivery.
# 3. Log in at the website as operator@hub.demo / demo1234 and open Events.
```

## Measured numbers

- **Tests: 58 passed, 0 failed** (`pytest -q`, ~36s) — signatures,
  mapping, idempotency, retries/dead-letter, HTTP 429/5xx/timeout
  handling, secret handling, API + RBAC.
- **API latency (local uvicorn + SQLite, 20 sequential requests,
  `GET /api/events`): p50 9.2 ms, p95 9.7 ms, max 10.6 ms.**
- **Delivery latency is sub-millisecond on mock destinations** (no
  network hop — the mock adapter answers in-process). Real HTTP
  destinations are measured per attempt and shown on the dashboard.
- **Dead-letter story timing:** with the demo retry base of 2s and 5
  attempts, a down destination reaches dead-letter in ~30s
  (2+4+8+16s of backoff).

## Run it locally

```bash
# Backend
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
PYTHONPATH=backend .venv/bin/python backend/seed.py   # demo data (3 users, 4 connectors, 6 events)
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir backend
# API docs: http://127.0.0.1:8000/docs

# Frontend (new terminal)
cd frontend && npm install && npm run dev   # http://localhost:5173
```

Or with Docker Compose (backend + frontend, SQLite volume):

```bash
docker compose up --build
```

## Project layout

```
backend/
  app/            # FastAPI app
    config.py     # settings (DATABASE_URL, JWT, retry + signature windows)
    database.py   # SQLAlchemy engine + session
    models.py     # User, Connector, Event, Delivery, DeliveryAttempt
    auth.py       # password hashing + JWT
    security.py   # get_current_user, require_roles
    secrets.py    # Fernet encryption + masking for connector secrets
    signature.py  # HMAC-SHA256 verify + replay window
    mapping.py    # payload mapping engine
    delivery.py   # adapters, retry policy, background worker
    ingest.py     # parse -> dedupe -> validate -> map -> route -> persist
    serializers.py
    routers/      # auth, connectors, events, webhooks, dashboard
  seed.py         # demo data: 3 users, 4 connectors, 6 sample events
  requirements.txt
frontend/         # React + Vite (plain JSX)
  src/ App.jsx, api.js, main.jsx, styles.css
tests/            # pytest: 58 tests
Dockerfile  docker-compose.yml  render.yaml
.github/workflows/tests.yml
```

## Troubleshooting

- **401 "Signature mismatch"** — the secret, timestamp and raw body
  must match exactly. Recompute the signature over
  `<timestamp>.<raw body bytes>` with the connector's secret. Check the
  timestamp is within 5 minutes of the server clock (clock skew).
- **401 "Signature timestamp outside the allowed window"** — your
  `X-Hub-Timestamp` is more than 5 minutes old (or in the future).
  Send a fresh timestamp with each request.
- **422 "Required field missing"** — the payload failed mapping
  validation. The event IS recorded (status `failed`) — open it to see
  which field was missing, then fix the sender or the mapping.
- **Events stuck in `pending`** — the delivery worker runs in the
  background; check the API logs. If the destination is a mock with
  **Simulate destination down** on, that is the cause — flip it off.
- **"Failed to fetch" in the browser** — the API is probably asleep
  (Render free tier) or the frontend's `VITE_API_URL` points at the
  wrong API. Wait ~60s and retry; check the API `/health` endpoint.
- **Duplicate event returned 200, not 202** — that is correct: the
  event was already processed; the response is the original event and
  no second delivery was created.

## Deliberate simplifications (documented, not hidden)

- **BackgroundTasks instead of Celery/Redis** — zero extra services on
  free tiers; the swap point is isolated in `delivery.py`.
- **SQLite by default** — Postgres via `DATABASE_URL`, no code change.
- **Plain JSX, not TypeScript** — the author does not know TypeScript yet.
- **Email notifications: not built** — deliveries are tracked in-app;
  email is a future step, not a stub.
- **No Kafka, no OAuth connectors, no visual mapping editor** — guide
  stretch features, explicitly out of scope for this version.

## Security notes

- Demo passwords are public (`demo1234`) and the demo webhook secret
  is printed in this README — never deploy the seed data to a real
  environment. Change `INTEGRATIONHUB_SECRET_KEY` in production; the
  dev default is only for local use.
- JWTs are short-lived (60 min). There is no refresh-token flow yet.
- Webhook secrets are encrypted at rest and masked everywhere else.
