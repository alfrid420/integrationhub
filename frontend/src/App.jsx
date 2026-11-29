import { Component, useEffect, useState } from 'react'
import { api, login, logout, currentUser, publicStats, API_URL } from './api.js'

/* Error boundary: a crash in one view must never blank the whole app.
   Shows what went wrong (message + component stack) with a way back. */
class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null, info: null }
  }
  static getDerivedStateFromError(error) {
    return { error }
  }
  componentDidCatch(error, info) {
    this.setState({ info })
  }
  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="app">
        <main>
          <section className="card">
            <h3>Something went wrong in this view</h3>
            <p className="error">{String(this.state.error?.message || this.state.error)}</p>
            <details>
              <summary className="muted small">Technical details (for debugging)</summary>
              <pre className="code">{this.state.info?.componentStack || ''}</pre>
            </details>
            <div className="row">
              <button className="btn-primary" onClick={() => window.location.reload()}>Reload the app</button>
              <button className="btn-ghost" onClick={() => { this.setState({ error: null, info: null }); this.props.onReset?.() }}>Back to dashboard</button>
            </div>
          </section>
        </main>
      </div>
    )
  }
}

const STATUS_CLASS = {
  delivered: 'pill pill-green',
  failed: 'pill pill-red',
  dead_letter: 'pill pill-darkred',
  pending: 'pill pill-amber',
  delivering: 'pill pill-amber',
  mapped: 'pill pill-blue',
  validated: 'pill pill-blue',
  received: 'pill pill-grey',
}

function pretty(obj) {
  return JSON.stringify(obj, null, 2)
}

function StatusPill({ status }) {
  const s = status ?? 'unknown'
  return <span className={STATUS_CLASS[s] || 'pill pill-grey'}>{String(s).replace('_', ' ')}</span>
}

/* ---------------- Login ---------------- */

function LoginForm({ onLogin, onBack }) {
  const [email, setEmail] = useState('operator@hub.demo')
  const [password, setPassword] = useState('demo1234')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e) => {
    e.preventDefault()
    if (busy) return
    setError('')
    setBusy(true)
    try {
      const user = await login(email, password)
      onLogin(user)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="auth-wrap">
      <form className="card auth-card" onSubmit={submit}>
        <div className="logo">◆ IntegrationHub</div>
        <h1>Sign in to your workspace</h1>
        <p className="muted">Events, connectors and deliveries — one place.</p>
        <label>Email<input value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        {error && <p className="error">{error}</p>}
        <button className="btn-primary btn-block" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        <p className="muted small">Demo: operator@hub.demo / demo1234 (also admin@, viewer@hub.demo)</p>
        {onBack && <p className="muted small"><a href="#" onClick={(e) => { e.preventDefault(); onBack() }}>← Back to site</a></p>}
      </form>
    </div>
  )
}

/* ---------------- Landing page ---------------- */

const FEATURES = [
  {
    title: 'HMAC-signed webhooks',
    body: 'Every incoming event is verified with HMAC-SHA256 and a 5-minute timestamp window, so replayed or tampered requests are rejected before they touch your data.',
  },
  {
    title: 'Exactly-once delivery',
    body: 'An idempotency key plus a unique database constraint means a sender retry can never cause a second delivery. Duplicates return the original event.',
  },
  {
    title: 'Payload mapping',
    body: 'Map source fields to one normalized schema — renames, defaults, static values and simple templates — with required-field validation that rejects bad payloads.',
  },
  {
    title: 'Routing rules',
    body: 'Send each event to one or more destinations by event type. OpsBridge ticket events flow to CRM Sync and Slack Alerts; nothing else does.',
  },
  {
    title: 'Retries + dead-letter',
    body: 'Transient failures (timeouts, 429, 5xx) retry with exponential backoff. Permanent failures stop immediately. Exhausted events wait in the dead-letter queue for a manual replay.',
  },
  {
    title: 'Secrets stay secret',
    body: 'Connector secrets are encrypted at rest and only ever shown masked — last 4 characters — in the UI, API responses and logs.',
  },
]

const DEMO_STORY = [
  {
    title: 'Launch the demo',
    body: 'One click signs you in as Omar Operator. No passwords to type, no setup.',
  },
  {
    title: 'Open the OpsBridge connector',
    body: 'See the HMAC secret (masked), the field mapping and the routing rules that send ticket events to CRM Sync and Slack Alerts.',
  },
  {
    title: 'Send a test webhook',
    body: 'One click fires a signed ticket.created event. Watch it validate, map and deliver — with latency and response code on every attempt.',
  },
  {
    title: 'Break the destination',
    body: 'Flip “Simulate destination down” on CRM Sync and send another event. Watch it retry with backoff, then land in the dead-letter queue.',
  },
  {
    title: 'Replay it',
    body: 'Flip the destination back up and hit Replay on the dead-lettered event. It delivers. The full story, no third-party accounts needed.',
  },
]

const DEMO_LOGINS = [
  ['operator@hub.demo', 'operator', 'Send webhooks, replay events'],
  ['admin@hub.demo', 'admin', 'Everything, including delete'],
  ['viewer@hub.demo', 'viewer', 'Read-only'],
]

function Landing({ onLogin, onSignIn }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [stats, setStats] = useState(null)
  useEffect(() => { publicStats().then(setStats).catch(() => {}) }, [])
  const launch = async () => {
    if (busy) return
    setError('')
    setBusy(true)
    try {
      const user = await login('operator@hub.demo', 'demo1234')
      onLogin(user)
    } catch (err) {
      setError(
        String(err.message || '').includes('Failed to fetch')
          ? 'The demo server is waking up (free hosting sleeps when idle). Please wait a few seconds and try again.'
          : err.message,
      )
    } finally {
      setBusy(false)
    }
  }
  const latency = (v) => (v == null ? null : v < 1 ? '<1 ms' : `${v} ms`)
  const stat = (label, value) => (
    <div className="stat"><span>{value ?? '—'}</span>{label}</div>
  )
  return (
    <div className="landing">
      <header className="topnav">
        <a className="brand" href="#">◆ IntegrationHub</a>
        <nav>
          <a href="#how">How it works</a>
          <a href="#story">Demo story</a>
          <a href="https://github.com/alfrid420/integrationhub">GitHub</a>
          <a href={`${API_URL}/docs`}>API docs</a>
        </nav>
        <button className="btn-ghost" onClick={onSignIn}>Sign in</button>
      </header>

      <section className="hero">
        <p className="eyebrow">Webhooks · Routing · Retries · Dead-letter</p>
        <h1>Every webhook, delivered —<br />or accounted for.</h1>
        <p className="lede">
          IntegrationHub connects business systems through signed webhooks. It validates,
          maps and routes each event, tracks every delivery attempt, retries with
          exponential backoff, and parks exhausted events in a dead-letter queue you can replay.
        </p>
        <div className="hero-actions">
          <button className="btn-primary btn-large" onClick={launch} disabled={busy}>
            {busy ? 'Opening demo…' : 'Launch live demo →'}
          </button>
          <a className="btn-secondary btn-large" href="#story">Run the demo story</a>
        </div>
        {error && <p className="error hero-error">{error}</p>}
        <p className="muted small">The demo opens as Omar Operator. The free demo server can take up to a minute to wake on the first click.</p>
        <div className="stats-strip">
          {stat('Events processed', stats?.events_total)}
          {stat('Delivered', stats?.delivered)}
          {stat('Success rate', stats?.success_rate == null ? null : `${stats.success_rate}%`)}
          {stat('Delivery latency p50', latency(stats?.latency_p50_ms))}
          {stat('Delivery latency p95', latency(stats?.latency_p95_ms))}
        </div>
      </section>

      <section className="section" id="how">
        <p className="eyebrow">How it works</p>
        <h2>One pipeline, four honest stages</h2>
        <div className="flow">
          <div className="flow-step"><strong>1 · Signed ingress</strong><span>OpsBridge signs each webhook with HMAC-SHA256. Bad signature or stale timestamp? Rejected, nothing stored.</span></div>
          <div className="flow-arrow">→</div>
          <div className="flow-step"><strong>2 · Validate &amp; map</strong><span>Required fields checked, source fields mapped to one normalized ticket schema. Bad payloads fail loudly — and visibly.</span></div>
          <div className="flow-arrow">→</div>
          <div className="flow-step"><strong>3 · Route</strong><span>Rules send ticket.created to CRM Sync and Slack Alerts. The event is stored in the database first — the queue is durable, never memory.</span></div>
          <div className="flow-arrow">→</div>
          <div className="flow-step"><strong>4 · Deliver &amp; retry</strong><span>Each attempt is logged with response code and latency. Transient failures back off exponentially; exhausted events wait in dead-letter.</span></div>
        </div>
        <pre className="flow-diagram">{`OpsBridge  ──HMAC──▶  IntegrationHub  ──map──▶  CRM Sync ✓ 200 in 8 ms
(ticket.created)   verify + validate        route      Slack Alerts ✓ 200 in 6 ms`}</pre>
      </section>

      <section className="section">
        <p className="eyebrow">Why it stands out</p>
        <h2>Built like a real integration platform</h2>
        <div className="features">
          {FEATURES.map((f) => (
            <div className="feature" key={f.title}>
              <h3>{f.title}</h3>
              <p>{f.body}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="section story" id="story">
        <p className="eyebrow">Demo story</p>
        <h2>Run the whole story in 2 minutes</h2>
        <p className="muted">No real third-party accounts needed — the destinations are built-in mocks you can break and fix at will.</p>
        <ol className="steps">
          {DEMO_STORY.map((s, i) => (
            <li key={s.title}>
              <span className="step-no">{i + 1}</span>
              <div><strong>{s.title}</strong><p>{s.body}</p></div>
            </li>
          ))}
        </ol>
      </section>

      <section className="section">
        <p className="eyebrow">Try it as any role</p>
        <h2>Three demo accounts, one password</h2>
        <table className="table">
          <thead><tr><th>Login</th><th>Role</th><th>Can do</th></tr></thead>
          <tbody>
            {DEMO_LOGINS.map(([email, role, can]) => (
              <tr key={email}><td>{email}</td><td>{role}</td><td>{can}</td></tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">Password for every demo account is <strong>demo1234</strong>. The webhook HMAC secret for the OpsBridge source is <code>whsec_opsbridge_demo_2026</code> — use it to sign your own requests from curl.</p>
      </section>

      <section className="section">
        <p className="eyebrow">Under the hood</p>
        <h2>FastAPI · React · SQLite / Postgres · 58 tests</h2>
        <p className="muted">FastAPI + React (Vite) · SQLAlchemy · pytest — 58 tests covering signatures, idempotency, retries, dead-letter and secret handling · CI on GitHub Actions · Deployed on Render (API) and Vercel (frontend).</p>
        <p className="muted small">Demo data is public seed data — never real customer data.</p>
      </section>

      <footer className="footer">
        <span>◆ IntegrationHub — a demo integration platform.</span>
        <span><a href="https://github.com/alfrid420/integrationhub">GitHub</a> · <a href={`${API_URL}/docs`}>API docs</a></span>
      </footer>
    </div>
  )
}

/* ---------------- Dashboard ---------------- */

function Dashboard({ refreshKey }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api('/api/dashboard').then(setData).catch((e) => setError(e.message))
  }, [refreshKey])
  if (error) return <p className="error">{error}</p>
  if (!data) return <p>Loading…</p>
  const maxHour = Math.max(1, ...(data.events_per_hour || []).map((h) => h.events))
  const latency = (v) => (v == null ? null : v < 1 ? '<1 ms' : `${v} ms`)
  const kpi = (label, value) => (
    <div className="kpi"><span>{value ?? '—'}</span>{label}</div>
  )
  return (
    <div>
      <div className="kpis">
        {kpi('Events (24h)', data.events_24h)}
        {kpi('Delivered', data.delivered)}
        {kpi('Failed', data.failed)}
        {kpi('Dead-letter', data.dead_letter)}
        {kpi('Success rate', data.success_rate == null ? null : `${data.success_rate}%`)}
        {kpi('Latency p50', latency(data.latency_p50_ms))}
        {kpi('Latency p95', latency(data.latency_p95_ms))}
      </div>
      <div className="grid-2">
        <section className="card">
          <h3>Events per hour (last 12h)</h3>
          <div className="bars">
            {(data.events_per_hour || []).map((h) => (
              <div className="bar-col" key={h.hour} title={`${h.hour}: ${h.events} events`}>
                <div className="bar" style={{ height: `${Math.max(4, (h.events / maxHour) * 90)}px` }} />
                <span>{h.hour}</span>
              </div>
            ))}
          </div>
        </section>
        <section className="card">
          <h3>Connector health</h3>
          <table className="table">
            <thead><tr><th>Connector</th><th>Kind</th><th>24h events</th><th>Success</th><th>Status</th></tr></thead>
            <tbody>
              {(data.connectors || []).map((c) => (
                <tr key={c.id}>
                  <td>{c.name}</td>
                  <td>{c.kind}</td>
                  <td>{c.events_24h}</td>
                  <td>{c.success_rate == null ? '—' : `${c.success_rate}%`}</td>
                  <td>{c.simulate_down ? <span className="pill pill-red">simulated down</span> : <span className="pill pill-green">healthy</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  )
}

/* ---------------- Connectors ---------------- */

function ConnectorForm({ initial, onSaved, onCancel }) {
  const [name, setName] = useState(initial?.name || '')
  const [kind, setKind] = useState(initial?.kind || 'destination')
  const [systemType, setSystemType] = useState(initial?.system_type || 'generic')
  const [endpointUrl, setEndpointUrl] = useState(initial?.endpoint_url || '')
  const [webhookKey, setWebhookKey] = useState(initial?.webhook_key || '')
  const [secret, setSecret] = useState('')
  const [mode, setMode] = useState(initial?.mode || 'mock')
  const [mapping, setMapping] = useState(pretty(initial?.mapping || []))
  const [routes, setRoutes] = useState(pretty(initial?.routes || []))
  const [retryMax, setRetryMax] = useState(initial?.retry_max_attempts ?? 5)
  const [retryBase, setRetryBase] = useState(initial?.retry_base_seconds ?? 5)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e) => {
    e.preventDefault()
    setError('')
    let mappingJson, routesJson
    try {
      mappingJson = JSON.parse(mapping || '[]')
      routesJson = JSON.parse(routes || '[]')
    } catch {
      setError('Mapping or routes are not valid JSON.')
      return
    }
    const body = {
      name, kind, system_type: systemType,
      endpoint_url: endpointUrl || null,
      webhook_key: webhookKey || null,
      mode, mapping: mappingJson, routes: routesJson,
      retry_max_attempts: Number(retryMax), retry_base_seconds: Number(retryBase),
    }
    if (secret) body.secret = secret
    setBusy(true)
    try {
      if (initial) await api(`/api/connectors/${initial.id}`, { method: 'PATCH', body })
      else await api('/api/connectors', { method: 'POST', body })
      onSaved()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form className="card" onSubmit={submit}>
      <h3>{initial ? `Edit ${initial.name}` : 'New connector'}</h3>
      <div className="form-grid">
        <label>Name<input value={name} onChange={(e) => setName(e.target.value)} required /></label>
        <label>Kind
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="source">source (sends webhooks in)</option>
            <option value="destination">destination (receives events)</option>
          </select>
        </label>
        <label>System type<input value={systemType} onChange={(e) => setSystemType(e.target.value)} placeholder="opsbridge, crm, slack…" /></label>
        <label>Mode
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="mock">mock (built-in fake destination)</option>
            <option value="http">http (real endpoint)</option>
          </select>
        </label>
        <label>Endpoint URL<input value={endpointUrl} onChange={(e) => setEndpointUrl(e.target.value)} placeholder="https://… (http mode)" /></label>
        <label>Webhook key<input value={webhookKey} onChange={(e) => setWebhookKey(e.target.value)} placeholder="opsbridge (sources only)" /></label>
        <label>{initial ? 'Rotate secret (leave blank to keep)' : 'HMAC secret'}<input value={secret} onChange={(e) => setSecret(e.target.value)} placeholder="whsec_…" /></label>
        <label>Retry max attempts<input type="number" min="1" max="10" value={retryMax} onChange={(e) => setRetryMax(e.target.value)} /></label>
        <label>Retry base seconds<input type="number" min="0" step="0.5" value={retryBase} onChange={(e) => setRetryBase(e.target.value)} /></label>
      </div>
      <label>Mapping (JSON — source field → normalized field)
        <textarea rows="7" value={mapping} onChange={(e) => setMapping(e.target.value)} spellCheck="false" />
      </label>
      <label>Routes (JSON — event type → destination id)
        <textarea rows="3" value={routes} onChange={(e) => setRoutes(e.target.value)} spellCheck="false" />
      </label>
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="btn-primary" type="submit" disabled={busy}>{busy ? 'Saving…' : (initial ? 'Save changes' : 'Create connector')}</button>
        <button type="button" className="btn-ghost" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}

function Connectors({ refreshKey, onChanged }) {
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState(null)
  const [editing, setEditing] = useState(false)
  const [creating, setCreating] = useState(false)
  const [notice, setNotice] = useState('')
  const [testBusy, setTestBusy] = useState(false)
  const load = () => {
    api('/api/connectors').then(setList).catch((e) => setError(e.message))
  }
  useEffect(load, [refreshKey])
  if (error) return <p className="error">{error}</p>
  if (!list) return <p>Loading…</p>
  const user = currentUser()
  const canWrite = user && user.role !== 'viewer'
  const toggleDown = async (c) => {
    setNotice('')
    try {
      await api(`/api/connectors/${c.id}`, { method: 'PATCH', body: { simulate_down: !c.simulate_down } })
      setNotice(`${c.name} is now ${!c.simulate_down ? 'SIMULATED DOWN — deliveries will fail and retry' : 'back up'}.`)
      load()
      onChanged()
    } catch (e) { setError(e.message) }
  }
  const sendTest = async (c) => {
    setNotice('')
    setTestBusy(true)
    try {
      const res = await api(`/api/connectors/${c.id}/test`, { method: 'POST', body: {} })
      setNotice(`Test webhook sent — event #${res.event_id} (${res.status}). Watch it on the Events page.`)
      onChanged()
    } catch (e) { setError(e.message) }
    finally { setTestBusy(false) }
  }
  const remove = async (c) => {
    if (!window.confirm(`Delete connector "${c.name}"? Its events stay, but it will stop receiving.`)) return
    try {
      await api(`/api/connectors/${c.id}`, { method: 'DELETE' })
      setSelected(null)
      load()
      onChanged()
    } catch (e) { setError(e.message) }
  }
  const detail = selected ? list.find((c) => c.id === selected) : null
  return (
    <div>
      {notice && <p className="notice">{notice}</p>}
      <div className="row between">
        <h3>Connectors</h3>
        {canWrite && !creating && <button className="btn-primary" onClick={() => setCreating(true)}>+ New connector</button>}
      </div>
      {creating && <ConnectorForm onSaved={() => { setCreating(false); load(); onChanged() }} onCancel={() => setCreating(false)} />}
      <table className="table">
        <thead><tr><th>Name</th><th>Kind</th><th>Mode</th><th>Webhook key</th><th>Secret</th><th>Status</th><th /></tr></thead>
        <tbody>
          {list.map((c) => (
            <tr key={c.id} className="clickable" onClick={() => { setSelected(c.id); setEditing(false) }}>
              <td><strong>{c.name}</strong><br /><span className="muted small">{c.system_type}</span></td>
              <td>{c.kind}</td>
              <td>{c.mode}</td>
              <td><code>{c.webhook_key || '—'}</code></td>
              <td><code>{c.secret_masked}</code></td>
              <td>{!c.enabled ? <span className="pill pill-grey">disabled</span> : c.simulate_down ? <span className="pill pill-red">simulated down</span> : <span className="pill pill-green">live</span>}</td>
              <td>›</td>
            </tr>
          ))}
        </tbody>
      </table>
      {detail && (
        <section className="card">
          <div className="row between">
            <h3>{detail.name}</h3>
            {canWrite && <span className="row">
              <button className="btn-secondary" onClick={() => setEditing(!editing)}>{editing ? 'Close editor' : 'Edit'}</button>
              {user?.role === 'admin' && <button className="btn-danger" onClick={() => remove(detail)}>Delete</button>}
            </span>}
          </div>
          {detail.kind === 'source' && (
            <p className="muted">Receiver URL: <code>{API_URL}/api/webhooks/{detail.webhook_key}</code><br />
            Headers: <code>X-Hub-Signature: sha256=&lt;hmac&gt;</code> · <code>X-Hub-Timestamp: &lt;unix seconds&gt;</code> · <code>X-Idempotency-Key: &lt;optional&gt;</code></p>
          )}
          <div className="row">
            {detail.kind === 'source' && canWrite && (
              <button className="btn-primary" onClick={() => sendTest(detail)} disabled={testBusy}>
                {testBusy ? 'Sending…' : '↗ Send test webhook'}
              </button>
            )}
            {detail.kind === 'destination' && detail.mode === 'mock' && canWrite && (
              <button className={detail.simulate_down ? 'btn-primary' : 'btn-danger'} onClick={() => toggleDown(detail)}>
                {detail.simulate_down ? '✓ Restore destination' : '⚠ Simulate destination down'}
              </button>
            )}
          </div>
          <div className="grid-2">
            <div>
              <h4>Mapping</h4>
              <pre className="code">{pretty(detail.mapping)}</pre>
            </div>
            <div>
              <h4>Routes</h4>
              <pre className="code">{pretty(detail.routes)}</pre>
              <p className="muted small">Retries: up to {detail.retry_max_attempts} attempts, base delay {detail.retry_base_seconds}s (exponential backoff).</p>
            </div>
          </div>
          {editing && <ConnectorForm initial={detail} onSaved={() => { setEditing(false); load(); onChanged() }} onCancel={() => setEditing(false)} />}
        </section>
      )}
    </div>
  )
}

/* ---------------- Events ---------------- */

function Events({ onOpen, refreshKey }) {
  const [events, setEvents] = useState(null)
  const [connectors, setConnectors] = useState([])
  const [status, setStatus] = useState('')
  const [connectorId, setConnectorId] = useState('')
  const [error, setError] = useState('')
  const load = () => {
    const q = new URLSearchParams()
    if (status) q.set('status', status)
    if (connectorId) q.set('connector_id', connectorId)
    api(`/api/events?${q}`).then(setEvents).catch((e) => setError(e.message))
  }
  useEffect(() => { api('/api/connectors').then(setConnectors).catch(() => {}) }, [])
  useEffect(load, [refreshKey, status, connectorId])
  if (error) return <p className="error">{error}</p>
  if (!events) return <p>Loading…</p>
  return (
    <div>
      <div className="toolbar">
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          <option value="delivered">delivered</option>
          <option value="failed">failed</option>
          <option value="dead_letter">dead_letter</option>
          <option value="mapped">in progress</option>
        </select>
        <select value={connectorId} onChange={(e) => setConnectorId(e.target.value)}>
          <option value="">All connectors</option>
          {connectors.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <button className="btn-ghost" onClick={load}>Refresh</button>
      </div>
      <table className="table">
        <thead><tr><th>Event</th><th>Type</th><th>Connector</th><th>Status</th><th>Deliveries</th><th>Received</th></tr></thead>
        <tbody>
          {(events || []).map((e) => (
            <tr key={e.id} className="clickable" onClick={() => onOpen(e.id)}>
              <td><code>{e.event_id}</code></td>
              <td>{e.event_type}</td>
              <td>{e.connector_name}</td>
              <td><StatusPill status={e.status} /></td>
              <td>{e.deliveries_count}</td>
              <td className="muted small">{new Date(e.created_at).toLocaleString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {events.length === 0 && <p className="muted">No events yet — send a test webhook from the Connectors page.</p>}
    </div>
  )
}

function EventDetail({ id, onBack, onChanged }) {
  const [event, setEvent] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  // NOTE: load must NOT return the fetch promise — useEffect treats a
  // returned value as the cleanup function, and calling a Promise on
  // unmount crashes the whole app ("n is not a function" blank page).
  const load = () => { api(`/api/events/${id}`).then(setEvent).catch((e) => setError(e.message)) }
  useEffect(load, [id])
  if (error) return <p className="error">{error}</p>
  if (!event) return <p>Loading…</p>
  const user = currentUser()
  const canReplay = user && user.role !== 'viewer'
    && event.deliveries.some((d) => d.status === 'failed' || d.status === 'dead_letter')
  const replay = async () => {
    setBusy(true)
    setNotice('')
    try {
      await api(`/api/events/${id}/replay`, { method: 'POST', body: {} })
      setNotice('Replay started — deliveries are being retried now.')
      setTimeout(() => { load(); onChanged() }, 1500)
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  return (
    <div>
      <button className="btn-ghost" onClick={onBack}>← Back to events</button>
      <h3>Event <code>{event.event_id}</code> <StatusPill status={event.status} /></h3>
      <p className="muted">{event.event_type} · via {event.connector_name} · {new Date(event.created_at).toLocaleString()}</p>
      {event.error_detail && <p className="error">Validation failed: {event.error_detail}</p>}
      {notice && <p className="notice">{notice}</p>}
      <div className="grid-2">
        <section className="card">
          <h4>Raw payload (as received)</h4>
          <pre className="code">{pretty(event.raw_payload)}</pre>
        </section>
        <section className="card">
          <h4>Normalized payload (after mapping)</h4>
          <pre className="code">{event.normalized_payload ? pretty(event.normalized_payload) : '— mapping did not run —'}</pre>
        </section>
      </div>
      <section className="card">
        <div className="row between">
          <h4>Deliveries</h4>
          {canReplay && <button className="btn-primary" onClick={replay} disabled={busy}>{busy ? 'Replaying…' : '↻ Replay failed deliveries'}</button>}
        </div>
        {(event.deliveries || []).map((d) => (
          <div key={d.id} className="delivery">
            <div className="row between">
              <strong>→ {d.destination_name}</strong>
              <StatusPill status={d.status} />
            </div>
            <p className="muted small">
              {d.attempts} attempt{d.attempts === 1 ? '' : 's'}
              {d.last_response_code != null && ` · last response HTTP ${d.last_response_code}`}
              {d.last_latency_ms != null && ` · ${d.last_latency_ms} ms`}
              {d.next_retry_at && ` · next retry ${new Date(d.next_retry_at).toLocaleTimeString()}`}
              {d.delivered_at && ` · delivered ${new Date(d.delivered_at).toLocaleTimeString()}`}
            </p>
            {d.last_error && <p className="error small">{d.last_error}</p>}
            <ol className="attempts">
              {(d.attempts_log || []).map((a) => (
                <li key={a.attempt_no}>
                  Attempt {a.attempt_no} — {a.response_code != null ? `HTTP ${a.response_code}` : 'no response'}
                  {a.latency_ms != null && ` · ${a.latency_ms} ms`}
                  {a.error && ` · ${a.error}`}
                  <span className="muted"> · {new Date(a.attempted_at).toLocaleTimeString()}</span>
                </li>
              ))}
            </ol>
          </div>
        ))}
      </section>
    </div>
  )
}

/* ---------------- App shell ---------------- */

export default function App() {
  const [user, setUser] = useState(currentUser())
  const [view, setView] = useState('dashboard')
  const [openEventId, setOpenEventId] = useState(null)
  const [refreshKey, setRefreshKey] = useState(0)
  const [showLogin, setShowLogin] = useState(false)

  if (!user) {
    if (showLogin) return <ErrorBoundary onReset={() => { setShowLogin(false) }}><LoginForm onLogin={setUser} onBack={() => setShowLogin(false)} /></ErrorBoundary>
    return <ErrorBoundary onReset={() => { setShowLogin(false) }}><Landing onLogin={setUser} onSignIn={() => setShowLogin(true)} /></ErrorBoundary>
  }
  const bump = () => setRefreshKey((k) => k + 1)

  return (
    <ErrorBoundary onReset={() => { setView('dashboard'); setOpenEventId(null) }}>
    <div className="app">
      <header className="topnav dark">
        <a className="brand" href="#" onClick={(e) => { e.preventDefault(); setView('dashboard'); setOpenEventId(null) }}>◆ IntegrationHub</a>
        <nav>
          <button className={view === 'dashboard' ? 'active' : ''} onClick={() => { setView('dashboard'); setOpenEventId(null) }}>Dashboard</button>
          <button className={view === 'connectors' ? 'active' : ''} onClick={() => { setView('connectors'); setOpenEventId(null) }}>Connectors</button>
          <button className={view === 'events' ? 'active' : ''} onClick={() => { setView('events'); setOpenEventId(null) }}>Events</button>
        </nav>
        <span className="muted user-chip">{user.full_name} ({user.role})</span>
        <button className="btn-ghost" onClick={() => { logout(); setUser(null); setShowLogin(false) }}>Sign out</button>
      </header>
      <main>
        {view === 'dashboard' && <Dashboard refreshKey={refreshKey} />}
        {view === 'connectors' && <Connectors refreshKey={refreshKey} onChanged={bump} />}
        {view === 'events' && !openEventId && <Events onOpen={setOpenEventId} refreshKey={refreshKey} />}
        {view === 'events' && openEventId && (
          <EventDetail id={openEventId} onBack={() => setOpenEventId(null)} onChanged={bump} />
        )}
      </main>
    </div>
    </ErrorBoundary>
  )
}
