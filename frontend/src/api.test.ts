import { describe, expect, it, vi, beforeEach } from 'vitest'
import { call, ApiError } from './api'

beforeEach(() => {
  ;(window as any).csrf_token = 'tok'
})

describe('api client', () => {
  it('maps structured server errors to ApiError with code and details', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false, status: 409,
      json: async () => ({ tc_error: { code: 'conflict', current_version: 7 }, exc_type: 'TCConflict', _server_messages: JSON.stringify([JSON.stringify({ message: 'Changed' })]) }),
    }))
    await expect(call('tickets.transition', { ticket: 'T' }, true)).rejects.toMatchObject({ code: 'conflict', message: 'Changed', details: { current_version: 7 } })
  })

  it('never reports success on network failure', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')))
    await expect(call('tickets.get', { ticket: 'T' })).rejects.toBeInstanceOf(ApiError)
  })

  it('sends mutations as POST with the CSRF token', async () => {
    const f = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ message: { ok: 1 } }) })
    vi.stubGlobal('fetch', f)
    const out = await call('tickets.create', { data: { a: 1 } }, true)
    expect(out).toEqual({ ok: 1 })
    expect(f.mock.calls[0][1].method).toBe('POST')
    expect(f.mock.calls[0][1].headers['X-Frappe-CSRF-Token']).toBe('tok')
  })
})
