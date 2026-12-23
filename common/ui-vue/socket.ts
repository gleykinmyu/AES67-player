type Snapshot = { engine?: string; seq?: number; revision?: number; error?: string }
type Cursor = { engine: string; since: number }

export function createConnection(
  update: (s: Snapshot) => void,
  logout: () => void,
  checkSession: () => Promise<unknown>,
) {
  let socket: WebSocket | null = null
  let cursor: Cursor | undefined
  let retry: number | undefined
  let expiry: number | undefined

  function disconnect() {
    clearTimeout(retry)
    clearTimeout(expiry)
    socket?.close()
    socket = null
    cursor = undefined
  }

  function listen() {
    clearTimeout(retry)
    if (socket) return
    const ws = (socket = new WebSocket('wss://' + location.host + '/ws/v2'))
    function expire() {
      if (socket !== ws) return
      update({ error: 'STALE' })
      ws.close()
    }
    expiry = window.setTimeout(expire, 5000)
    ws.onopen = () => {
      if (socket !== ws) return
      ws.send(
        JSON.stringify({
          action: 'subscribe',
          channels: ['meters', 'health', 'player'],
          ...cursor,
        }),
      )
    }
    ws.onmessage = (e) => {
      if (socket !== ws) return
      const s: Snapshot = JSON.parse(e.data)
      if (s.engine && typeof s.seq === 'number')
        cursor = { engine: s.engine, since: s.seq }
      clearTimeout(expiry)
      expiry = window.setTimeout(expire, 3000)
      update(s)
    }
    ws.onclose = (e) => {
      if (socket !== ws) return
      socket = null
      clearTimeout(expiry)
      update({ error: 'WSS' })
      if (e.code === 4401 || e.code === 4403) return logout()
      // A rejection before accept appears as 1006. Only HTTP 401 ends
      // this session. A network failure leaves reconnection enabled.
      checkSession().catch(() => {})
      retry = window.setTimeout(listen, 1500)
    }
  }
  return { listen, disconnect }
}
