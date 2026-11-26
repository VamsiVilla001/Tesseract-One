export class ApiError extends Error {
  constructor(public code: string, message: string, public details: Record<string, unknown> = {}, public status = 0) { super(message) }
}

const BASE = '/api/method/tesseract_central.api.'

function csrf(): string {
  return (window as any).csrf_token || (window as any).frappe?.csrf_token || ''
}

function serverMessage(body: any): string {
  try {
    const msgs = JSON.parse(body._server_messages || '[]')
    if (msgs.length) return msgs.map((m: string) => JSON.parse(m).message).join(' ').replace(/<[^>]+>/g, '')
  } catch { /* fall through */ }
  return body.exception?.split(':').slice(1).join(':').trim() || body.message || 'Request failed'
}

/** Every call hits a real server endpoint. Failures surface as ApiError (never swallowed). */
export async function call<T = any>(path: string, args: Record<string, unknown> = {}, post = false): Promise<T> {
  const body = new URLSearchParams()
  for (const [k, v] of Object.entries(args)) {
    if (v === undefined || v === null || v === '') continue
    body.set(k, typeof v === 'object' ? JSON.stringify(v) : String(v))
  }
  const url = BASE + path + (post ? '' : '?' + body.toString())
  let res: Response
  try {
    res = await fetch(url, {
      method: post ? 'POST' : 'GET', credentials: 'same-origin',
      headers: post ? { 'X-Frappe-CSRF-Token': csrf(), 'Content-Type': 'application/x-www-form-urlencoded' } : { 'X-Frappe-CSRF-Token': csrf() },
      body: post ? body.toString() : undefined,
    })
  } catch {
    throw new ApiError('network', 'Cannot reach the server. Check your connection and retry.')
  }
  if (res.status === 401 || (res.status === 403 && path.startsWith('organisation.my_context'))) {
    window.location.href = '/login?redirect-to=/tc'
    throw new ApiError('auth', 'Please sign in.', {}, res.status)
  }
  const json = await res.json().catch(() => ({}))
  if (!res.ok) {
    const e = json.tc_error || {}
    throw new ApiError(e.code || 'error', serverMessage(json), e, res.status)
  }
  return json.message as T
}

export const newKey = () => (crypto as any).randomUUID?.() ?? String(Date.now()) + Math.random()

/** Multipart upload to a real endpoint; same error contract as call(). */
export async function upload<T = any>(path: string, file: File, args: Record<string, string> = {}): Promise<T> {
  const body = new FormData()
  body.set('file', file)
  for (const [k, v] of Object.entries(args)) if (v) body.set(k, v)
  let res: Response
  try {
    res = await fetch(BASE + path, { method: 'POST', credentials: 'same-origin', headers: { 'X-Frappe-CSRF-Token': csrf() }, body })
  } catch {
    throw new ApiError('network', 'Cannot reach the server. Check your connection and retry.')
  }
  const json = await res.json().catch(() => ({}))
  if (!res.ok) {
    const e = json.tc_error || {}
    throw new ApiError(e.code || 'error', serverMessage(json), e, res.status)
  }
  return json.message as T
}
