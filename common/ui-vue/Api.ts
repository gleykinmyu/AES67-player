import type { Command } from './View'

type Session = {
  csrf: () => string | null
  expire: () => void
  revision: () => number | undefined
  errors: Record<string, string>
  repaint: () => void
}
type Pending = { acknowledged: boolean; finish: () => void }

export function createApi(session: Session) {
  async function api<T>(path: string, method = 'GET', data?: unknown,
                        key?: string, signal?: AbortSignal): Promise<T> {
    const token = session.csrf()
    const headers: Record<string,string> = { 'X-CSRF': token || '' }
    if (key) headers['Idempotency-Key'] = key
    let body: BodyInit | undefined
    if (data instanceof FormData) body = data
    else if (data !== undefined) {
      headers['Content-Type'] = 'application/json'
      body = JSON.stringify(data)
    }
    const response = await fetch('/api/v2/' + path, {
      method, headers, body, signal, cache: 'no-store',
    })
    if (response.status === 401 && token && session.csrf() === token) session.expire()
    const value = await response.json().catch(() => {
      throw Error('Неверный ответ сервера · HTTP ' + response.status)
    })
    if (!response.ok)
      throw Error(
        session.errors[value.code] ||
        (typeof value.detail === 'string'
          ? value.detail : 'Проверьте параметры · HTTP ' + response.status),
      )
    return value
  }
  const post = <T>(path: string, data?: unknown) => api<T>(path, 'POST', data)
  const pending = new Map<number, Pending>()
  const busy = (id: number) => pending.has(id)
  function confirmCommands(clear = false) {
    for (const item of pending.values()) {
      if (clear || item.acknowledged) item.finish()
    }
    if (clear) pending.clear()
  }
  const command: Command = async (ids, action, extra = {}) => {
    const revision = session.revision()
    if (!revision) throw Error('Дождитесь подтверждения активной редакции')
    const players = ids == null ? undefined : Array.isArray(ids) ? ids : [ids]
    const payload = { revision, action, ...extra, players }
    const send = (signal?: AbortSignal) =>
      api('command', 'POST', payload, crypto.randomUUID(), signal)
    if (!players || !['play','pause','resume','restart','random'].includes(action))
      return send()
    if (players.some(busy)) return
    let finish!: () => void
    const confirmed = new Promise<void>(resolve => { finish = resolve })
    const item = { acknowledged: false, finish }
    for (const id of players) pending.set(id, item)
    session.repaint()
    const timeout = AbortSignal.timeout(5000)
    timeout.addEventListener('abort', finish, { once: true })
    try {
      const response = await send(timeout)
      item.acknowledged = true
      await confirmed
      if (timeout.aborted) throw timeout.reason
      return response
    } catch (e) {
      if (timeout.aborted)
        throw Error('Нет подтверждения команды. Проверьте состояние плеера.')
      throw e
    } finally {
      timeout.removeEventListener('abort', finish)
      for (const id of players)
        if (pending.get(id) === item) pending.delete(id)
      session.repaint()
    }
  }
  return { api, post, command, busy, confirmCommands }
}
