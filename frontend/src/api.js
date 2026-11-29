// API client for the IntegrationHub backend.
// Base URL comes from VITE_API_URL, defaulting to the local dev server.
export const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

function getToken() {
  return localStorage.getItem('hub_token')
}

export async function api(path, { method = 'GET', body = null } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : null,
  })
  const text = await res.text()
  let data = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = text
  }
  if (!res.ok) {
    const message = (data && data.detail) || `Request failed (${res.status})`
    throw new Error(typeof message === 'string' ? message : JSON.stringify(message))
  }
  return data
}

export async function login(email, password) {
  const data = await api('/api/auth/login', { method: 'POST', body: { email, password } })
  localStorage.setItem('hub_token', data.access_token)
  localStorage.setItem('hub_user', JSON.stringify(data.user))
  return data.user
}

export function logout() {
  localStorage.removeItem('hub_token')
  localStorage.removeItem('hub_user')
}

export function currentUser() {
  try {
    return JSON.parse(localStorage.getItem('hub_user') || 'null')
  } catch {
    return null
  }
}

export async function publicStats() {
  const res = await fetch(`${API_URL}/api/dashboard/public/stats`)
  if (!res.ok) return null
  return res.json()
}
