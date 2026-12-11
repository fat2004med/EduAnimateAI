// Small fetch wrapper for the FastAPI backend.
export class ApiError extends Error {
  constructor(message, status, data) {
    super(message)
    this.status = status
    this.data = data
  }
}

async function request(method, url, body, opts = {}) {
  const init = { method, headers: {} }
  if (body instanceof FormData) init.body = body
  else if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch(url, init)
  } catch (e) {
    throw new ApiError('Cannot reach the EduAnimate backend. Is it running? (start.bat)', 0)
  }
  if (opts.raw) {
    if (!res.ok) throw new ApiError(await errorText(res), res.status)
    return res
  }
  const text = await res.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = text }
  if (!res.ok) {
    const detail = data && data.detail
    const msg = typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map((d) => d.msg).join('; ') : `Request failed (${res.status})`
    throw new ApiError(msg, res.status, data)
  }
  return data
}

async function errorText(res) {
  try { const d = await res.json(); return d.detail || res.statusText } catch { return res.statusText }
}

export const api = {
  get: (u) => request('GET', u),
  post: (u, b) => request('POST', u, b ?? {}),
  put: (u, b) => request('PUT', u, b),
  patch: (u, b) => request('PATCH', u, b),
  del: (u) => request('DELETE', u),
  upload: (u, form) => request('POST', u, form),
  raw: (method, u, b) => request(method, u, b, { raw: true }),
}

export const fileUrl = (path, download = false) => `/api/files?path=${encodeURIComponent(path)}${download ? '&download=true' : ''}`
export const vttUrl = (path) => `/api/files/vtt?path=${encodeURIComponent(path)}`

export function fmtDuration(s) {
  if (s == null || isNaN(s)) return '—'
  s = Math.round(s)
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60
  return h ? `${h}h ${m}m ${sec}s` : m ? `${m}m ${sec}s` : `${sec}s`
}

export function fmtDate(iso) {
  if (!iso) return '—'
  try { return new Date(iso).toLocaleString() } catch { return iso }
}

export function estimateSeconds(text, wpm = 140) {
  const words = (text || '').trim().split(/\s+/).filter(Boolean).length
  return Math.max(2, (words / Math.max(60, wpm)) * 60 + 0.8)
}

export const LANG_LABELS = { en: 'English', ur: 'Urdu', roman_ur: 'Roman Urdu', hi: 'Hindi' }
