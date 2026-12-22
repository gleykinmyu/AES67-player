const $ = (q) => document.querySelector(q),
  body = $('#body'),
  dialog = $('dialog'),
  content = $('#content')
const pages = [
  'Обзор',
  'Плееры',
  'Сообщения',
  'Матрица',
  'Аудио',
  'Файлы',
  'MQTT',
  'Диагностика',
  'Настройки',
]
let page = pages[0],
  active,
  doc,
  saved,
  version,
  rev,
  csrf,
  next,
  files = [],
  state = {},
  ws,
  retry,
  expiry,
  toastTimer,
  pending = false
let pid = 0,
  mid = 0,
  scope = [],
  intersection = false,
  filter = '',
  category = '',
  favorite = false,
  selected = new Set(),
  assign = new Set(),
  perPlayer = false
const audio = new Audio()
let preview = 0,
  target = 0
const errors = {
  CONFLICT: 'Редакция изменилась. Загрузите данные заново.',
  STALE: 'Состояние изменилось. Повторите просмотр.',
  PROTECTED: 'Плеер защищён',
  ENGINE: 'Движок недоступен',
  PENDING_DRAFT: 'Сначала примените черновик.',
  BATCH: 'Выберите от 1 до 16 плееров',
  UNAVAILABLE: 'Нет доступных треков',
  TRACK: 'У одного из плееров нет такого трека',
  TRANSPORT: 'Нет готовности транспорта',
  RESERVED_ID: 'Номер уже зарезервирован',
  INSTALLATION: 'Шоу от другой установки',
  ANALYSIS_REQUIRED: 'Дождитесь анализа файла',
  ROUTES: 'Проверьте маршруты и источники дакинга',
  EXPIRED: 'Предпросмотр устарел',
}
function el(tag, cls = '', text = '') {
  const a = document.createElement(tag)
  a.className = cls
  a.textContent = text
  return a
}
function box(cls, ...children) {
  const a = el('div', cls)
  a.append(...children.filter(Boolean))
  return a
}
const line = (...xs) => box('line', ...xs),
  stack = (...xs) => box('stack', ...xs),
  title = (t) => el('h2', 'grow', t),
  text = (t) => el('span', 'grow', t),
  small = (t) => el('small', '', t),
  badge = (t) => el('span', 'tag', t)
function card(...xs) {
  const a = el('article')
  a.append(...xs.filter(Boolean))
  return a
}
function btn(t, fn, cls = '') {
  const a = el('button', cls, t)
  a.type = 'button'
  a.onclick = fn
  return a
}
function field(name, input) {
  const l = el('label', '', name)
  l.append(input)
  return l
}
function input(value, fn, type = 'text') {
  const a = el('input')
  a.type = type
  a.value = value ?? ''
  a.onchange = () => fn(type === 'number' ? a.valueAsNumber : a.value)
  return a
}
function flag(t, v, fn) {
  const a = el('input')
  a.type = 'checkbox'
  a.checked = v
  a.onchange = () => fn(a.checked)
  const l = el('label', 'line')
  l.append(a, t)
  return l
}
function select(rows, value, fn) {
  const a = el('select')
  for (const [id, t] of rows)
    a.add(new Option(t, id, false, String(value) === String(id)))
  a.onchange = () => fn(a.value)
  return a
}
function num(value, fn, min = 0, max = 60000, step = 1) {
  const a = input(
    value,
    (v) => {
      if (a.checkValidity() && Number.isFinite(v)) fn(v)
      else {
        a.value = value
        note('Проверьте диапазон значения')
      }
    },
    'number',
  )
  Object.assign(a, { min, max, step })
  return a
}
function level(value, fn, min = -80, max = 12, vertical = false) {
  const r = input(value, () => {}, 'range'),
    n = num(
      value,
      (v) => {
        r.value = v
        fn(v)
      },
      min,
      max,
      0.1,
    )
  Object.assign(r, { min, max, step: 0.1, value })
  r.setAttribute('aria-label', 'Уровень, дБ')
  n.className = 'db'
  n.title = 'Уровень, дБ'
  r.oninput = () => (n.value = r.value)
  r.onchange = () => fn(+r.value)
  return vertical ? [r, n] : box('grade', r, line(n, small('дБ')))
}
function meter(id) {
  const m = el('meter')
  Object.assign(m, {
    min: -80,
    max: 0,
    low: -12,
    high: -3,
    optimum: -24,
    value: -80,
  })
  m.dataset.meter = id
  return m
}
const db = (x) => (x > 0 ? 20 * Math.log10(x) : -80),
  clock = (s) =>
    Math.floor((s || 0) / 60) +
    ':' +
    String(Math.floor((s || 0) % 60)).padStart(2, '0')
const fileOf = (t) =>
  files.find((f) => f.file === t?.file && f.storage === t?.storage)
const mediaURL = (f) => '/api/v2/files/' + f.file + '?storage=' + f.storage
const label = (p) => 'P' + p.id + ' · ' + p.name
const player = (id, d = doc) => d.players.find((p) => p.id === id)
const members = (id, d = doc) => d.groups.filter((g) => g.players.includes(id))
const dirty = () => JSON.stringify(doc) !== JSON.stringify(saved)
const changed = () => JSON.stringify(doc) !== JSON.stringify(active)
function notifyChange() {
  $('#revision').textContent =
    'В работе № ' +
    rev +
    '   /   Черновик ' +
    version +
    ' · ' +
    (dirty() ? 'Не сохранено' : changed() ? 'Ожидает применения' : 'Применён') +
    (state.revision > rev ? '   ·   Есть новая редакция' : '')
  $('#apply').disabled = pending || !changed()
  $('#save').disabled = pending || !dirty()
  $('#discard').disabled = !dirty()
}
function note(t) {
  const a = $('#toast')
  ;(dialog.open ? dialog : document.body).append(a)
  a.textContent = t
  a.hidden = false
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => (a.hidden = true), 5200)
}
function modal(t, ...xs) {
  $('dialog h2').textContent = t
  content.replaceChildren(...xs)
  if (!dialog.open) dialog.showModal()
}
$('#close').onclick = () => dialog.close()
dialog.onclose = () => {
  document.body.append($('#toast'))
  content.replaceChildren()
}
window.onunhandledrejection = (e) => {
  e.preventDefault()
  note(e.reason?.message || 'Ошибка операции')
}
async function api(path, method = 'GET', data, key) {
  const headers = { 'X-CSRF': csrf || '' }
  if (key) headers['Idempotency-Key'] = key
  if (data && !(data instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
    data = JSON.stringify(data)
  }
  const response = await fetch('/api/v2/' + path, {
    method,
    headers,
    body: data,
    cache: 'no-store',
  })
  const value = await response.json()
  if (!response.ok) {
    if (response.status === 401) logout()
    throw Error(errors[value.code] || value.detail || 'Ошибка запроса')
  }
  return value
}
const post = (path, data) => api(path, 'POST', data)
async function command(ids, action, extra = {}) {
  const payload = { revision: rev, action, ...extra }
  if (ids) payload.players = Array.isArray(ids) ? ids : [ids]
  return api('command', 'POST', payload, crypto.randomUUID())
}
function logout() {
  csrf = null
  clearTimeout(retry)
  clearTimeout(expiry)
  ws?.close()
  ws = null
  audio.pause()
  dialog.close()
  $('main').hidden = true
  $('#login').hidden = false
  body.replaceChildren()
  state = {}
  selected.clear()
  assign.clear()
  audio.removeAttribute('src')
  audio.load()
}
$('#exit').onclick = async () => {
  await post('auth/logout')
  logout()
}
$('#panic').onclick = async () => {
  audio.pause()
  await post('stopAll')
  note('Команда остановки отправлена всем плеерам')
}
function listen() {
  const socket = (ws = new WebSocket('wss://' + location.host + '/ws/v2'))
  socket.onopen = () =>
    socket.send(
      JSON.stringify({
        action: 'subscribe',
        channels: ['meters', 'health', 'player'],
      }),
    )
  socket.onmessage = (e) => {
    if (ws !== socket) return
    state = JSON.parse(e.data)
    clearTimeout(expiry)
    expiry = setTimeout(() => {
      state = { error: 'STALE' }
      meters()
    }, 3000)
    meters()
  }
  socket.onclose = (e) => {
    if (ws !== socket) return
    clearTimeout(expiry)
    state = { error: 'WSS' }
    meters()
    if (e.code === 4401 || e.code === 4403) return logout()
    retry = setTimeout(listen, 1500)
  }
}
const statusName = (s) =>
  ({
    playing: 'Играет',
    paused: 'Пауза',
    stopped: 'Стоп',
    empty: 'Пусто',
    error: 'Ошибка',
  })[s] || '—'
function meters() {
  const s = state,
    local = s.ptp === 'disabled',
    ok = !!s.engine
  const set = (a, t) => {
    if (a && a.textContent !== t) a.textContent = t
  }
  function lamp(id, t, c) {
    const a = $('#' + id)
    set(a, t)
    if (a.className !== c) a.className = c
  }
  lamp(
    'engine',
    !ok
      ? s.error === 'STALE'
        ? 'Данные устарели'
        : 'Нет связи'
      : s.degraded || s.xruns || s.drops
        ? 'Движок · проверить'
        : 'Движок',
    !ok ? 'bad' : s.degraded || s.xruns || s.drops ? 'warn' : 'good',
  )
  lamp(
    'rtp',
    local
      ? 'AES67 выкл.'
      : s.rtp === true
        ? 'AES67 · RTP'
        : s.rtp === false
          ? 'AES67 · сбой'
          : 'AES67 · нет данных',
    s.rtp === true ? 'good' : s.rtp === false ? 'bad' : 'idle',
  )
  lamp(
    'ptp',
    local
      ? 'PTP выкл.'
      : s.ptp === 'locked'
        ? 'PTP · синхр.'
        : 'PTP · нет синхр.',
    local ? 'idle' : s.ptp === 'locked' ? 'good' : 'warn',
  )
  for (const a of document.querySelectorAll('[data-voice]')) {
    const v = s.players?.[a.dataset.voice]
    syncGain(a, v)
    a.classList.toggle('live', v?.status === 'playing')
    set(
      a.querySelector('.status'),
      statusName(v?.status) +
        ' · ' +
        clock(v?.position) +
        ' / ' +
        clock(v?.duration),
    )
    const seek = a.querySelector('.seek')
    if (seek && document.activeElement !== seek) {
      seek.max = v?.duration || 1
      seek.value = v?.position || 0
    }
    for (const row of a.querySelectorAll('[data-track]'))
      row.classList.toggle('selected', v?.track === +row.dataset.track)
  }
  for (const a of document.querySelectorAll('[data-meter]')) {
    const [kind, id] = a.dataset.meter.split(':'),
      out = s.outputs?.[id]
    const x = kind === 'p' ? s.players?.[id]?.meter?.peak : out?.[kind]?.peak
    a.value = db(x)
    a.title = a.value.toFixed(1) + ' дБFS'
  }
  for (const a of document.querySelectorAll('[data-output]')) {
    const out = s.outputs?.[a.dataset.output],
      gr = -20 * Math.log10(Math.max(0.0001, 1 - (out?.reduction || 0)))
    if (liveOutput) syncGain(a, out)
    set(
      a.querySelector('.peak'),
      out ? db(out.post.peak).toFixed(1) + ' дБFS' : '—',
    )
    set(a.querySelector('.reduction'), 'GR ' + gr.toFixed(1) + ' дБ')
    a.querySelector('.reduction').classList.toggle('warn', Math.abs(gr) > 0.01)
  }
  for (const a of document.querySelectorAll('[data-metric]'))
    set(a, String(s[a.dataset.metric] ?? '—'))
  for (const a of document.querySelectorAll('[data-duck]')) {
    const r = s.routes?.find(
      (r) => r.player + ':' + r.output === a.dataset.duck,
    )
    set(
      a,
      r?.attenuationDb < -0.05
        ? ' ↓ ' + r.attenuationDb.toFixed(1) + ' дБ'
        : '',
    )
  }
  for (const a of document.querySelectorAll('[data-mute]'))
    a.classList.toggle('warn', !!s.players?.[a.dataset.mute]?.mute)
  if ($('#transport')) updateTransport()
  if (s.revision > rev)
    set(
      $('#revision'),
      'Доступна редакция № ' + s.revision + ' · обновите данные',
    )
}
function adopt(d) {
  saved = structuredClone(d.document)
  doc = d.document
  version = d.version
  rev = d.activeRevision
  next = d.nextId
  nextSaved = structuredClone(next)
}
async function reload() {
  const [d, a, f] = await Promise.all([
    api('draft'),
    api('installation'),
    api('files'),
  ])
  adopt(d)
  active = a
  files = f
  scope = scope.filter((i) => a.groups.some((g) => g.id === i))
  $('#identity').textContent = a.installationId
  render()
}
async function persist(apply) {
  if (pending) return
  pending = true
  notifyChange()
  try {
    if (dirty())
      adopt(
        await api('draft?revision=' + rev + '&version=' + version, 'PUT', doc),
      )
    if (apply) {
      adopt(await post('apply?revision=' + rev + '&version=' + version))
      active = structuredClone(doc)
    }
    note(apply ? 'Редакция применена' : 'Черновик сохранён')
  } finally {
    pending = false
    render()
  }
}
$('#save').onclick = () => persist(false)
$('#apply').onclick = () => persist(true)
$('#discard').onclick = () => {
  doc = structuredClone(saved)
  next = structuredClone(nextSaved)
  render()
}
let nextSaved
function edit(fn) {
  fn()
  render()
}
function mutate(fn) {
  fn()
  notifyChange()
}
function idFor(kind) {
  const id = next[kind]
  if (!id) throw Error('Свободные номера закончились')
  next[kind] = id < 65535 ? id + 1 : null
  return id
}
function nav(name) {
  if (page !== name) audio.pause()
  page = name
  render()
  window.scrollTo(0, 0)
}
for (const id of ['engine', 'rtp', 'ptp'])
  $('#' + id).onclick = () => nav('Диагностика')
function render() {
  if (!doc) return
  $('nav').replaceChildren(
    ...pages.map((t) => {
      const b = btn(t, () => nav(t))
      if (t === page) b.setAttribute('aria-current', 'page')
      return b
    }),
  )
  body.replaceChildren(
    line(
      el('h1', 'grow', page),
      btn(
        'Обновить',
        () => {
          if (!dirty() || confirm('Сбросить локальные правки?')) return reload()
        },
        'compact',
      ),
    ),
  )
  notifyChange()
  ;[
    overview,
    players,
    messages,
    matrix,
    outputs,
    library,
    brokers,
    diagnostics,
    settings,
  ][pages.indexOf(page)]()
  meters()
}
function checks(list, selected, change) {
  return box(
    'scroll',
    ...list.map(([id, label]) =>
      flag(label, selected.includes(id), (v) => change(id, v)),
    ),
  )
}
function toggle(list, id, on) {
  return on ? [...new Set([...list, id])] : list.filter((i) => i !== id)
}
function filtered(d) {
  return d.players.filter(
    (p) =>
      !scope.length ||
      (intersection
        ? scope.every((i) => members(p.id, d).some((g) => g.id === i))
        : scope.some((i) => members(p.id, d).some((g) => g.id === i))),
  )
}
function scopeBar(d) {
  return line(
    btn(
      'Все',
      () => {
        scope = []
        render()
      },
      !scope.length ? 'on' : '',
    ),
    ...d.groups.map((g) =>
      btn(
        g.name + ' · ' + g.players.length,
        () => {
          scope = toggle(scope, g.id, !scope.includes(g.id))
          render()
        },
        scope.includes(g.id) ? 'on' : '',
      ),
    ),
    flag('Только общие', intersection, (v) => {
      intersection = v
      render()
    }),
  )
}
function trackLabel(p, t, d) {
  return (
    (p.role === 'messages'
      ? d.messages.find((m) => m.id === t.id)?.name
      : fileOf(t)?.name) || 'Трек № ' + t.id
  )
}
function overview() {
  const shown = filtered(active),
    ids = shown.map((p) => p.id)
  body.append(
    scopeBar(active),
    line(
      small('Выбрано ' + ids.length + ' из ' + active.players.length),
      ...['Пуск', 'Пауза', 'Продолжить', 'Стоп'].map((name, i) =>
        btn(name, () => command(ids, ['play', 'pause', 'resume', 'stop'][i])),
      ),
    ),
  )
  const grid = box('cards')
  for (const p of shown) {
    const s = state.players?.[p.id],
      transport = line(
        btn('▶ Пуск', () => command(p.id, 'play'), 'primary'),
        btn('Ⅱ', () => command(p.id, 'pause')),
        btn('▷', () => command(p.id, 'resume')),
        btn('■', () => command(p.id, 'stop')),
        btn('↻', () => command(p.id, 'restart')),
        btn('Случайно', () => command(p.id, 'reshuffle')),
      )
    const tracks = box(
      'tracks',
      ...p.tracks.map((t) => {
        const row = box(
          'row',
          badge('#' + t.id),
          text(trackLabel(p, t, active)),
          btn('▶', () => command(p.id, 'play', { track: t.id })),
        )
        row.dataset.track = t.id
        return row
      }),
    )
    const seek = input(
      0,
      (v) => {
        const a = state.players?.[p.id]
        if (a?.track)
          command(p.id, 'seek', {
            track: a.track,
            position: Math.min(
              Math.floor(+v * 48000),
              Math.ceil(a.duration * 48000) - 1,
            ),
          })
      },
      'range',
    )
    seek.className = 'seek'
    seek.step = '.01'
    seek.title = 'Позиция трека'
    const mute = btn('Mute', async () => {
      await command(p.id, 'mute', { value: !state.players?.[p.id]?.mute })
    })
    mute.dataset.mute = p.id
    const a = card(
      line(
        badge('P' + p.id),
        title(p.name),
        btn('✎', () => {
          pid = p.id
          nav('Плееры')
        }),
      ),
      small(
        (p.mode === 'playlist' ? 'Плейлист' : 'По одному') +
          ' · ' +
          members(p.id, active)
            .map((g) => g.name)
            .join(' / '),
      ),
      el('strong', 'status'),
      seek,
      transport,
      tracks,
      meter('p:' + p.id),
      level(s?.gainDb ?? p.gainDb, (v) =>
        command(p.id, 'gainDb', { value: v }),
      ),
      line(
        mute,
        small(
          'Выходы ' +
            active.routes
              .filter((r) => r.player === p.id && !r.mute)
              .map((r) => 'CH' + r.output)
              .join(' · '),
        ),
      ),
    )
    a.dataset.voice = p.id
    a.classList.toggle('speech', p.role === 'messages')
    grid.append(a)
  }
  if (!shown.length)
    grid.append(
      card(
        title('Нет плееров в выборке'),
        btn('Настроить плееры', () => nav('Плееры')),
      ),
    )
  body.append(
    grid,
    card(
      line(
        title('Выходы · дБFS'),
        btn('Открыть пульт', () => nav('Аудио')),
      ),
      box(
        'fields meterbank',
        ...active.outputs.map((o, i) =>
          stack(small(o.name), meter('post:' + i)),
        ),
      ),
    ),
  )
}
function nameField(obj, key = 'name') {
  const n = input(obj[key], (v) => {
    if (v.trim()) mutate(() => (obj[key] = v.trim()))
    else n.value = obj[key]
  })
  n.maxLength = 128
  n.oninput = () => {
    if (n.value.trim()) mutate(() => (obj[key] = n.value.trim()))
  }
  return n
}
function groupEditor(g) {
  const chosen = new Set(g?.players || []),
    n = input(g?.name || '', () => {})
  n.maxLength = 128
  modal(
    g ? 'Группа G' + g.id : 'Новая группа',
    field('Название', n),
    checks(
      doc.players.map((p) => [p.id, label(p)]),
      [...chosen],
      (id, v) => (v ? chosen.add(id) : chosen.delete(id)),
    ),
    btn(
      'Готово',
      () => {
        if (!n.value.trim()) return note('Укажите название')
        const item = g || { id: idFor('groups') }
        item.name = n.value.trim()
        item.players = [...chosen]
        if (!g) doc.groups.push(item)
        dialog.close()
        render()
      },
      'primary',
    ),
    g &&
      btn(
        'Удалить группу',
        () => {
          if (confirm('Убрать группу, сохранив её плееры?')) {
            doc.groups = doc.groups.filter((x) => x !== g)
            scope = scope.filter((id) => id !== g.id)
            dialog.close()
            render()
          }
        },
        'remove',
      ),
  )
}
function newPlayer(copy) {
  const n = input(copy ? copy.name + ' · копия' : '', () => {}),
    role = select(
      [
        ['music', 'Музыка'],
        ['messages', 'Сообщения'],
      ],
      copy?.role || 'music',
      () => {},
    )
  n.maxLength = 128
  modal(
    copy ? 'Копия плеера' : 'Новый плеер',
    field('Название', n),
    !copy && field('Роль', role),
    btn(
      'Создать',
      () => {
        if (!n.value.trim()) return note('Укажите название')
        pid = idFor('players')
        scope = []
        const p = copy
          ? structuredClone(copy)
          : {
              role: role.value,
              mode: role.value === 'music' ? 'playlist' : 'single',
              tracks: [],
              mute: false,
              normalize: false,
              gainDb: 0,
              loop: false,
              inMs: 10,
              outMs: 100,
            }
        Object.assign(p, {
          id: pid,
          name: n.value.trim(),
          startup: 'stop',
          protected: false,
        })
        doc.players.push(p)
        dialog.close()
        nav('Плееры')
      },
      'primary',
    ),
  )
}
function addFile(p, f, tid) {
  const id = tid ?? Math.max(0, ...p.tracks.map((t) => t.id)) + 1
  if (id > 65535) return note('Достигнут предел номеров')
  const old = p.tracks.find((t) => t.id === id)
  const item = {
    file: f.file,
    id,
    storage: f.storage,
    gainDb: old?.gainDb || 0,
    mode: 'mix',
    stream: false,
  }
  if (old) Object.assign(old, item)
  else p.tracks.push(item)
}
function filePicker(p) {
  if (p.role === 'messages') {
    assign = new Set([p.id])
    nav('Сообщения')
    return
  }
  const picked = new Set()
  modal(
    'Добавить треки',
    checks(
      files.map((f, i) => [i, f.name + ' · ' + f.storage]),
      [],
      (i, v) => (v ? picked.add(i) : picked.delete(i)),
    ),
    btn(
      'Добавить',
      () => {
        for (const i of picked) addFile(p, files[i])
        dialog.close()
        render()
      },
      'primary',
    ),
  )
}
function players() {
  body.append(
    line(
      btn('+ Плеер', () => newPlayer(), 'primary'),
      btn('+ Группа', () => groupEditor()),
      ...doc.groups.map((g) =>
        btn('G' + g.id + ' · ' + g.name + ' ✎', () => groupEditor(g)),
      ),
    ),
    scopeBar(doc),
  )
  const list = filtered(doc)
  if (!list.some((p) => p.id === pid)) pid = list[0]?.id
  const side = card(
    title('Плееры · ' + list.length),
    box(
      'scroll stack',
      ...list.map((p) =>
        btn(
          label(p) + (p.protected ? ' · 🔒' : ''),
          () => {
            pid = p.id
            render()
          },
          pid === p.id ? 'on' : '',
        ),
      ),
    ),
  )
  const p = player(pid)
  if (!p) {
    body.append(side)
    return
  }
  const inspector = card(
    title('Параметры P' + pid),
    field('Название', nameField(p)),
    field(
      'Роль',
      select(
        [
          ['music', 'Музыка'],
          ['messages', 'Сообщения'],
        ],
        p.role,
        (v) => {
          if (
            p.tracks.length ||
            doc.routes.some((r) => r.player === pid || r.sources.includes(pid))
          ) {
            note('Сначала освободите треки и маршруты')
            render()
            return
          }
          edit(() => {
            p.role = v
            p.startup = 'stop'
          })
        },
      ),
    ),
    field(
      'Режим',
      select(
        [
          ['playlist', 'Плейлист'],
          ['single', 'По одному'],
        ],
        p.mode,
        (v) => edit(() => (p.mode = v)),
      ),
    ),
    p.mode === 'playlist' &&
      flag('Повторять', p.loop, (v) => mutate(() => (p.loop = v))),
    p.role === 'music' &&
      field(
        'При включении',
        select(
          [
            ['stop', 'Стоп'],
            ['always', 'Всегда запускать'],
            ['restore', 'Восстановить позицию'],
            ['random', 'Случайная позиция'],
          ],
          p.startup,
          (v) => mutate(() => (p.startup = v)),
        ),
      ),
    flag('Нормализация', p.normalize, (v) => mutate(() => (p.normalize = v))),
    field(
      'Появление, мс',
      num(p.inMs ?? (p.role === 'music' ? 2000 : 10), (v) =>
        mutate(() => (p.inMs = v)),
      ),
    ),
    field(
      'Затухание, мс',
      num(p.outMs ?? (p.role === 'music' ? 3000 : 100), (v) =>
        mutate(() => (p.outMs = v)),
      ),
    ),
    flag('Защитить от загрузки шоу', p.protected, (v) =>
      edit(() => (p.protected = v)),
    ),
    title('Группы'),
    checks(
      doc.groups.map((g) => [g.id, g.name]),
      members(pid).map((g) => g.id),
      (id, v) => {
        const g = doc.groups.find((x) => x.id === id)
        edit(() => (g.players = toggle(g.players, pid, v)))
      },
    ),
    line(
      btn('Копировать', () => newPlayer(p)),
      btn(
        'Удалить',
        () => {
          if (!confirm('Удалить P' + pid + ' с маршрутами и назначениями?'))
            return
          doc.players = doc.players.filter((x) => x !== p)
          for (const g of doc.groups)
            g.players = g.players.filter((i) => i !== pid)
          doc.routes = doc.routes.filter((r) => r.player !== pid)
          for (const r of doc.routes)
            r.sources = r.sources.filter((i) => i !== pid)
          render()
        },
        'remove',
      ),
    ),
  )
  const tracks = box('scroll')
  p.tracks.forEach((t, i) => {
    const move = (k) => {
      if (i + k < 0 || i + k >= p.tracks.length) return
      edit(() => p.tracks.splice(i + k, 0, ...p.tracks.splice(i, 1)))
    }
    const detail = el('details'),
      summary = el('summary', '', 'Параметры файла')
    detail.append(
      summary,
      small(fileOf(t)?.name || 'Файл недоступен'),
      field(
        'Канал',
        select(
          [
            ['mix', 'Моно'],
            ['left', 'Левый'],
            ['right', 'Правый'],
            ['equal', 'Сумма'],
          ],
          t.mode,
          (v) => mutate(() => (t.mode = v)),
        ),
      ),
      flag('Потоковое чтение', t.stream, (v) => mutate(() => (t.stream = v))),
    )
    tracks.append(
      stack(
        line(
          badge('#' + t.id),
          text(trackLabel(p, t, doc)),
          btn('↑', () => move(-1)),
          btn('↓', () => move(1)),
          btn('×', () => edit(() => p.tracks.splice(i, 1)), 'remove'),
        ),
        level(t.gainDb, (v) => mutate(() => (t.gainDb = v))),
        detail,
        el('hr'),
      ),
    )
  })
  const center = card(
    line(
      title(p.name),
      btn('+ Треки', () => filePicker(p), 'primary'),
    ),
    level(p.gainDb, (v) => mutate(() => (p.gainDb = v))),
    flag('Mute', p.mute, (v) => mutate(() => (p.mute = v))),
    tracks,
    line(
      title('Маршрутизация'),
      btn('Матрица', () => nav('Матрица')),
    ),
    line(
      ...doc.outputs.map((o, i) =>
        btn(
          'CH' + (i + 1),
          () => routeEditor(p, i + 1),
          routeFor(p.id, i + 1) ? 'on' : '',
        ),
      ),
    ),
  )
  body.append(box('split3', side, center, inspector))
}
function messageName() {
  return doc.messages.find((m) => m.id === mid)
}
function messages() {
  const pList = doc.players.filter((p) => p.role === 'messages')
  if (!pList.some((p) => p.id === target)) target = pList[0]?.id
  const cats = [...new Set(doc.messages.map((m) => m.category).filter(Boolean))]
  const search = input(
    filter,
    (v) => {
      filter = v
      render()
    },
    'search',
  )
  search.placeholder = 'Название или ID'
  const list = box('scroll stack')
  const m = messageName()
  const draw = () => {
    const rows = doc.messages.filter(
      (x) =>
        (!favorite || x.favorite) &&
        (!category || x.category === category) &&
        (x.name + ' ' + x.id).toLowerCase().includes(filter.toLowerCase()),
    )
    list.replaceChildren(
      ...rows.map((x) =>
        btn(
          '#' + x.id + '   ' + x.name + (x.favorite ? '   ★' : ''),
          () => {
            mid = x.id
            audio.pause()
            preview = 0
            render()
          },
          mid === x.id ? 'on' : '',
        ),
      ),
    )
  }
  search.oninput = () => {
    filter = search.value
    draw()
  }
  draw()
  const left = card(
    line(
      title('Реестр'),
      btn(
        '+ Сообщение',
        () => {
          mid = idFor('messages')
          doc.messages.push({
            id: mid,
            name: 'Сообщение ' + mid,
            category: null,
            favorite: false,
          })
          filter = category = ''
          favorite = false
          render()
        },
        'primary',
      ),
    ),
    search,
    select(
      [['', 'Все категории'], ...cats.map((c) => [c, c])],
      category,
      (v) => {
        category = v
        draw()
      },
    ),
    flag('Избранное', favorite, (v) => {
      favorite = v
      draw()
    }),
    list,
  )
  if (!m) {
    if (doc.messages.length) {
      mid = doc.messages[0].id
      return render()
    }
    body.append(left)
    return
  }
  const current = player(target),
    track = current?.tracks.find((t) => t.id === mid)
  const transport = line(
    btn(
      'Браузер',
      () => {
        perPlayer = false
        audio.pause()
        render()
      },
      !perPlayer ? 'on' : '',
    ),
    btn(
      'Плеер',
      () => {
        perPlayer = true
        audio.pause()
        render()
      },
      perPlayer ? 'on' : '',
    ),
    select(
      pList.map((p) => [p.id, label(p)]),
      target,
      (v) => {
        target = +v
        audio.pause()
        render()
      },
    ),
  )
  const bar = el('progress')
  bar.max = 1
  bar.id = 'transport'
  const play = async () => {
    if (!track) return note('Сначала назначьте файл')
    if (perPlayer) {
      if (changed()) return note('Сначала примените изменения')
      return command(target, 'play', { track: mid })
    }
    audio.src = mediaURL(track)
    preview = mid
    await audio.play()
  }
  const center = card(
    line(badge('#' + m.id), title(m.name)),
    transport,
    small(fileOf(track)?.name || 'Нет назначения'),
    line(
      btn('▶', play, perPlayer ? 'warn' : 'primary'),
      btn('Ⅱ', () => (perPlayer ? command(target, 'pause') : audio.pause())),
      btn('▷', () => (perPlayer ? command(target, 'resume') : audio.play())),
      btn('■', () => {
        if (perPlayer) return command(target, 'stop')
        audio.pause()
        audio.currentTime = 0
      }),
    ),
    bar,
    title('Назначения'),
    box(
      'scroll',
      ...pList.map((p) => {
        const t = p.tracks.find((x) => x.id === mid)
        return stack(
          box(
            'row',
            text(label(p)),
            small(fileOf(t)?.name || (t ? 'Файл отсутствует' : 'Пусто')),
            t &&
              btn(
                'Убрать',
                () => edit(() => p.tracks.splice(p.tracks.indexOf(t), 1)),
                'remove',
              ),
          ),
          t && level(t.gainDb, (v) => mutate(() => (t.gainDb = v))),
        )
      }),
    ),
  )
  const name = nameField(m)
  name.className = 'wide'
  const categoryInput = input(m.category, (v) =>
    edit(() => (m.category = v.trim() || null)),
  )
  categoryInput.maxLength = 128
  center.append(
    title('Инспектор сообщения'),
    field('Название во всех шоу', name),
    field('Категория', categoryInput),
    flag('Избранное', m.favorite, (v) => edit(() => (m.favorite = v))),
    btn(
      'Удалить из реестра',
      () => {
        if (pList.some((p) => p.tracks.some((t) => t.id === mid)))
          return note('Сначала уберите назначения')
        if (confirm('Удалить сообщение?'))
          edit(() => (doc.messages = doc.messages.filter((x) => x !== m)))
      },
      'remove',
    ),
  )
  const file = select(
    [
      ['', 'Выберите файл'],
      ...files.map((f, i) => [i, f.name + ' · ' + f.storage]),
    ],
    '',
    () => {},
  )
  const right = card(
    title('Назначить файл'),
    file,
    checks(
      pList.map((p) => [p.id, label(p)]),
      [...assign],
      (id, v) => (v ? assign.add(id) : assign.delete(id)),
    ),
    btn(
      'Проверить назначения',
      () => {
        const f = files[file.value],
          chosen = pList.filter((p) => assign.has(p.id))
        if (!f || !chosen.length) return note('Выберите файл и плееры')
        const replace = new Set()
        modal(
          'Назначение · ' + f.name,
          ...chosen.map((p) =>
            p.tracks.some((t) => t.id === mid)
              ? flag('Заменить · ' + label(p), false, (v) =>
                  v ? replace.add(p.id) : replace.delete(p.id),
                )
              : text('Добавить · ' + label(p)),
          ),
          btn(
            'Внести в черновик',
            () => {
              for (const p of chosen)
                if (!p.tracks.some((t) => t.id === mid) || replace.has(p.id))
                  addFile(p, f, mid)
              dialog.close()
              render()
            },
            'primary',
          ),
        )
      },
      'primary',
    ),
    btn('Медиатека', () => nav('Файлы')),
  )
  body.append(box('split3', left, center, right))
}
function updateTransport() {
  const v = state.players?.[target],
    p = $('#transport')
  if (p)
    p.value =
      (perPlayer
        ? v?.track === mid
          ? v.position / v.duration
          : 0
        : preview === mid
          ? audio.currentTime / audio.duration
          : 0) || 0
}
audio.ontimeupdate = updateTransport
function routeFor(id, n) {
  return doc.routes.find((r) => r.player === id && r.output === n)
}
function triggers(r) {
  return doc.players.filter(
    (p) =>
      p.role === 'messages' &&
      (r.trigger === 'MANUAL'
        ? r.sources.includes(p.id)
        : routeFor(p.id, r.output)),
  )
}
function routeEditor(p, n) {
  const old = routeFor(p.id, n),
    r = structuredClone(
      old || {
        player: p.id,
        output: n,
        gainDb: 0,
        mute: false,
        effect: 'OFF',
        trigger: 'AUTO',
        depthDb: -20,
        attackMs: 200,
        holdMs: 300,
        releaseMs: 1500,
        before: true,
        sources: [],
      },
    )
  function draw() {
    const options = box(
      'fields',
      field(
        'Маршрут, дБ',
        level(r.gainDb, (v) => (r.gainDb = v)),
      ),
      flag('Mute', r.mute, (v) => (r.mute = v)),
    )
    if (p.role === 'music') {
      options.append(
        field(
          'При сообщениях',
          select(
            [
              ['OFF', 'Без приглушения'],
              ['DUCK', 'Приглушить'],
              ['MUTE', 'Отключить'],
            ],
            r.effect,
            (v) => {
              r.effect = v
              draw()
            },
          ),
        ),
      )
      if (r.effect !== 'OFF') {
        options.append(
          field(
            'Источник',
            select(
              [
                ['AUTO', 'На том же выходе'],
                ['MANUAL', 'Выбрать вручную'],
              ],
              r.trigger,
              (v) => {
                r.trigger = v
                if (v === 'AUTO') r.sources = []
                draw()
              },
            ),
          ),
        )
        if (r.trigger === 'MANUAL')
          options.append(
            checks(
              doc.players
                .filter((x) => x.role === 'messages')
                .map((x) => [x.id, label(x)]),
              r.sources,
              (i, v) => (r.sources = toggle(r.sources, i, v)),
            ),
          )
        if (r.effect === 'DUCK')
          options.append(
            field(
              'Глубина',
              level(r.depthDb, (v) => (r.depthDb = v), -80, 0),
            ),
          )
        for (const [key, name] of [
          ['attackMs', 'Атака'],
          ['holdMs', 'Удержание'],
          ['releaseMs', 'Возврат'],
        ])
          options.append(
            field(
              name + ', мс',
              num(r[key], (v) => (r[key] = v)),
            ),
          )
        options.append(
          flag('Приглушить до запуска', r.before, (v) => (r.before = v)),
        )
      }
    }
    modal(
      label(p) + ' → CH' + n,
      options,
      line(
        btn(
          'Готово',
          () => {
            if (old) Object.assign(old, r)
            else doc.routes.push(r)
            dialog.close()
            render()
          },
          'primary',
        ),
        old &&
          btn(
            'Убрать маршрут',
            () => {
              doc.routes.splice(doc.routes.indexOf(old), 1)
              dialog.close()
              render()
            },
            'remove',
          ),
      ),
    )
  }
  draw()
}
function matrix() {
  body.append(
    scopeBar(doc),
    small('Строки — плееры, столбцы — выходы. Нажмите ячейку для настройки.'),
  )
  const table = el('table'),
    h = el('tr')
  h.append(el('th', '', 'Источник'))
  doc.outputs.forEach((o, i) =>
    h.append(el('th', '', 'CH' + (i + 1) + ' · ' + o.name)),
  )
  table.append(h)
  const rules = box('grid')
  for (const p of filtered(doc)) {
    const row = el('tr')
    row.append(el('th', '', label(p)))
    doc.outputs.forEach((o, i) => {
      const r = routeFor(p.id, i + 1),
        cell = el('td')
      const b = btn(
        !r ? '+' : r.mute ? 'Mute' : r.gainDb + ' дБ',
        () => routeEditor(p, i + 1),
        r ? 'routed' : '',
      )
      if (r && r.effect !== 'OFF') {
        b.className = 'duck'
        const amount = r.effect === 'DUCK' ? r.depthDb + ' дБ' : 'Mute',
          src = triggers(r)
        b.append(
          el(
            'div',
            '',
            amount + ' ← ' + (src.map((x) => 'P' + x.id).join(', ') || '—'),
          ),
        )
        const live = el('strong', 'warn')
        live.dataset.duck = p.id + ':' + (i + 1)
        b.append(live)
        rules.append(
          card(
            badge('CH' + (i + 1) + ' · ' + amount),
            text(
              (src.map(label).join(' + ') || 'Нет источников') +
                ' → ' +
                label(p),
            ),
            small(r.attackMs + ' / ' + r.holdMs + ' / ' + r.releaseMs + ' мс'),
          ),
        )
      }
      cell.append(b)
      row.append(cell)
    })
    table.append(row)
  }
  body.append(box('scroll', table), title('Кто кого приглушает'), rules)
}
let liveOutput = false
function syncGain(card, row) {
  if (!row || !Number.isFinite(row.gainDb)) return
  const range = card.querySelector('input[type=range]:not(.seek)')
  const input = card.querySelector('.db')
  if (
    range &&
    input &&
    document.activeElement !== range &&
    document.activeElement !== input
  ) {
    range.value = input.value = Number(row.gainDb).toFixed(1)
  }
  if (card.dataset.output !== undefined)
    card.querySelector('input[type=checkbox]').checked = !!row.mute
}
function outputs() {
  const strip = box('strips')
  doc.outputs.forEach((o, i) => {
    const [f, n] = level(
      liveOutput ? (state.outputs?.[i]?.gainDb ?? o.gainDb) : o.gainDb,
      (v) =>
        liveOutput
          ? command(null, 'gainDb', { output: i + 1, value: v })
          : mutate(() => (o.gainDb = v)),
      -80,
      0,
      true,
    )
    const ch = card(
      badge('CH' + (i + 1)),
      nameField(o),
      el('b', 'peak'),
      box(
        'fader',
        meter('pre:' + i),
        box(
          'scale',
          ...['0', '−12', '−24', '−36', '−48', '−60', '−80'].map((t) =>
            small(t),
          ),
        ),
        f,
        meter('post:' + i),
      ),
      line(n, small('дБ')),
      flag('Mute', liveOutput ? state.outputs?.[i]?.mute : o.mute, (v) =>
        liveOutput
          ? command(null, 'mute', { output: i + 1, value: v })
          : mutate(() => (o.mute = v)),
      ),
      el('b', 'reduction'),
      flag('Лимитер', !o.bypass, (v) => mutate(() => (o.bypass = !v))),
      field(
        'Потолок, дБ',
        num(o.ceiling, (v) => mutate(() => (o.ceiling = v)), -24, 0, 0.1),
      ),
      btn('Тест', () => testTone(i + 1)),
    )
    ch.dataset.output = i
    strip.append(ch)
  })
  body.append(
    line(
      btn(
        'Эфир',
        () => {
          liveOutput = true
          render()
        },
        liveOutput ? 'on' : '',
      ),
      btn(
        'Настройки',
        () => {
          liveOutput = false
          render()
        },
        liveOutput ? '' : 'on',
      ),
      text(
        liveOutput
          ? 'Фейдер и Mute меняют звук сразу. Лимитер — после применения.'
          : 'Изменения вступят в силу после применения.',
      ),
      btn('Стоп тест', () => post('generator/stop'), 'remove'),
    ),
    strip,
  )
}
function testTone(ch) {
  const hz = num(400, () => {}, 20, 20000),
    seconds = num(2, () => {}, 1, 60),
    gain = num(-36, () => {}, -80, -12)
  modal(
    'Проверка CH' + ch,
    small('Сигнал пойдёт на реальный выход.'),
    field('Частота, Гц', hz),
    field('Длительность, с', seconds),
    field('Уровень, дБ', gain),
    btn(
      'Подать тон',
      async () => {
        await post(
          'generator?confirm=true&channel=' +
            ch +
            '&hz=' +
            hz.value +
            '&seconds=' +
            seconds.value +
            '&gainDb=' +
            gain.value,
        )
        dialog.close()
      },
      'danger',
    ),
  )
}
function link(t, url) {
  const a = el('a', '', t)
  a.href = url
  a.download = ''
  return a
}
function saveJSON(data, name) {
  const u = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
  )
  const a = link('Скачать', u)
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(u), 30000)
}
$('#export').onclick = () => {
  const ids = new Set(filtered(active).map((p) => p.id))
  const all = checks(
    active.players.map((p) => [p.id, label(p)]),
    [...ids],
    (i, v) => (v ? ids.add(i) : ids.delete(i)),
  )
  const name = input('Шоу', () => {})
  modal(
    'Сохранить как…',
    field('Имя файла', name),
    small(
      'Содержимое выбранных плееров из активной редакции. Медиа остаются на устройстве.',
    ),
    line(
      ...active.groups.map((g) =>
        btn('+ ' + g.name, () => {
          for (const i of g.players) ids.add(i)
          all
            .querySelectorAll('input')
            .forEach((a, i) => (a.checked = ids.has(active.players[i].id)))
        }),
      ),
    ),
    all,
    btn(
      'Сохранить файл',
      async () => {
        if (!ids.size) return note('Выберите плееры')
        saveJSON(
          await post('shows/export', { players: [...ids] }),
          (name.value.trim() || 'Шоу') + '.show.json',
        )
        dialog.close()
      },
      'primary',
    ),
  )
}
$('#open').onclick = () => {
  if (changed() || dirty())
    return note('Сначала примените изменения или отмените их')
  $('#pick').click()
}
$('#pick').onchange = async (e) => {
  const file = e.target.files[0]
  e.target.value = ''
  if (!file) return
  if (file.size > 8 * 1024 * 1024) return note('Слишком большой файл')
  let show
  try {
    show = JSON.parse(await file.text())
  } catch {
    return note('Проверьте формат JSON')
  }
  const r = await post('shows/preview', show)
  const labels = {
    unknown: 'Нет такого ID',
    protected: 'Защищён',
    same: 'Без изменений',
    message: 'Неизвестное сообщение',
    media: 'Нет файла',
  }
  const ids = new Set()
  const rows = r.rows.map((p) => {
    const choose = !p.reason && p.groups.length < 2 && p.status === 'stopped'
    if (choose) ids.add(p.id)
    const f = flag('P' + p.id + ' · ' + p.name, choose, (v) =>
      v ? ids.add(p.id) : ids.delete(p.id),
    )
    f.querySelector('input').disabled = !!p.reason
    const before = player(p.id, active),
      after = show.players.find((x) => x.id === p.id)
    return card(
      f,
      small(
        'Треки ' +
          p.before +
          ' → ' +
          p.after +
          ' · ' +
          (before?.gainDb ?? '—') +
          ' → ' +
          (after.gainDb ?? 0) +
          ' дБ · ' +
          p.groups.map((i) => 'G' + i).join(', '),
      ),
      el(
        'span',
        p.reason ? 'dim' : 'warn',
        labels[p.reason] ||
          (p.status === 'playing'
            ? 'Играет · возможна остановка'
            : 'Изменение') + (p.groups.length > 1 ? ' · общий плеер' : ''),
      ),
    )
  })
  modal(
    'Открыть · ' + file.name,
    box('scroll stack', ...rows),
    btn(
      'Загрузить выбранные',
      async () => {
        if (!ids.size) return note('Выберите хотя бы один плеер')
        if (
          !confirm(
            'Применить изменения к ' +
              [...ids].map((i) => 'P' + i).join(', ') +
              '?',
          )
        )
          return
        await post('shows/recall', { ticket: r.ticket, players: [...ids] })
        dialog.close()
        await reload()
        note('Шоу загружено')
      },
      'primary',
    ),
  )
}
async function refreshFiles() {
  files = await api('files')
  if (page === 'Файлы') render()
}
function library() {
  const list = box('scroll'),
    search = input('', () => {}, 'search'),
    storage = select(
      [
        ['media', 'Диск'],
        ['usb', 'USB'],
        ['ram', 'RAM'],
      ],
      'media',
      () => {},
    )
  const choose = input('', () => {}, 'file')
  choose.multiple = true
  choose.accept = 'audio/*'
  choose.hidden = true
  choose.onchange = async () => {
    for (const file of choose.files) {
      const data = new FormData()
      data.append('file', file)
      await post('files?storage=' + storage.value, data)
    }
    await refreshFiles()
    note('Файлы загружены')
  }
  const monitor = el('audio')
  monitor.controls = true
  function draw() {
    list.replaceChildren()
    for (const f of files.filter((x) =>
      x.name.toLowerCase().includes(search.value.toLowerCase()),
    )) {
      const base = 'files/' + f.file + '/',
        key = '?storage=' + f.storage
      const action = (name, extra = '') => post(base + name + key + extra)
      const check = flag('', selected.has(f.storage + f.file), (v) =>
        v
          ? selected.add(f.storage + f.file)
          : selected.delete(f.storage + f.file),
      )
      list.append(
        box(
          'row',
          check,
          stack(
            text(f.name),
            small(
              f.storage +
                ' · ' +
                (f.size / 1048576).toFixed(2) +
                ' МиБ · ' +
                (f.analysis.frames
                  ? clock(f.analysis.frames / 48000)
                  : 'Анализ…'),
            ),
            small(f.used.join(' · ') || 'Без назначений'),
          ),
          btn('▶', () => {
            audio.pause()
            monitor.src = mediaURL(f)
            return monitor.play()
          }),
          btn('✎', () => {
            const n = input(f.name, () => {})
            modal(
              'Переименовать',
              n,
              btn(
                'Сохранить',
                async () => {
                  await action('rename', '&name=' + encodeURIComponent(n.value))
                  dialog.close()
                  await refreshFiles()
                },
                'primary',
              ),
            )
          }),
          link('↓', mediaURL(f)),
          btn('Копировать', async () => {
            if (f.storage === storage.value)
              return note('Выберите другой носитель')
            await action('copy', '&target=' + storage.value)
            await refreshFiles()
          }),
          btn('Анализ', async () => {
            await action('analyse')
            note('Анализ запущен')
          }),
          btn(
            'Удалить',
            async () => {
              if (confirm('Удалить ' + f.name + '?')) {
                await action('delete')
                await refreshFiles()
              }
            },
            'remove',
          ),
        ),
      )
    }
  }
  search.placeholder = 'Поиск файлов'
  search.oninput = draw
  draw()
  body.append(
    card(
      line(
        search,
        storage,
        choose,
        btn('+ Загрузить', () => choose.click(), 'primary'),
        btn('Назначить выбранные', () => {
          const picked = files.filter((f) => selected.has(f.storage + f.file))
          if (!picked.length) return note('Отметьте файлы')
          const ids = new Set(),
            ps = doc.players.filter((p) => p.role === 'music')
          modal(
            'Добавить в плейлисты',
            small('Файлов · ' + picked.length),
            checks(
              ps.map((p) => [p.id, label(p)]),
              [],
              (i, v) => (v ? ids.add(i) : ids.delete(i)),
            ),
            btn(
              'Добавить',
              () => {
                for (const id of ids)
                  for (const f of picked) addFile(player(id), f)
                selected.clear()
                dialog.close()
                nav('Плееры')
              },
              'primary',
            ),
          )
        }),
        btn('Назначить сообщения', () => nav('Сообщения')),
      ),
      monitor,
      list,
    ),
  )
}
async function brokers() {
  const grid = box('grid')
  body.append(
    line(
      btn('+ Подключение', () => brokerForm(), 'primary'),
      small('Каждое подключение настраивается независимо.'),
    ),
    grid,
  )
  const list = await api('mqtt')
  if (!list.length)
    grid.append(
      card(
        title('Нет подключений'),
        small('Локальное управление доступно без брокера.'),
      ),
    )
  for (const b of list)
    grid.append(
      card(
        line(
          title(b.client),
          el(
            'b',
            b.online ? 'good' : 'warn',
            b.online ? 'Подключён' : b.error || 'Нет связи',
          ),
        ),
        text(b.host + ' · ' + b.port + (b.tls ? ' · TLS' : '')),
        small(b.prefix + '/' + active.installationId + '/v2/'),
        small(
          (b.commands ? 'Управление · ' : '') +
            (b.states ? 'Состояния · ' : '') +
            (b.events ? 'События' : ' '),
        ),
        btn('Редактировать', () => brokerForm(b)),
      ),
    )
}
function brokerForm(b) {
  const cfg = {
    prefix: 'aes67',
    port: 8883,
    username: '',
    client: '',
    host: '',
    tls: true,
    commands: false,
    states: true,
    events: true,
    wb: false,
    ha: false,
    bind: '',
    players: null,
    ...b,
  }
  delete cfg.online
  delete cfg.error
  const password = input('', () => {}, 'password'),
    admin = input('', () => {}, 'password')
  const fields = box('fields')
  for (const [k, t] of [
    ['client', 'Client ID'],
    ['host', 'Адрес'],
    ['port', 'Порт'],
    ['username', 'Пользователь'],
    ['prefix', 'Префикс'],
    ['bind', 'Локальный IP'],
  ]) {
    const n =
      k === 'port'
        ? num(cfg[k], (v) => (cfg[k] = v), 1, 65535)
        : input(cfg[k], (v) => (cfg[k] = v))
    n.disabled = k === 'client' && !!b
    fields.append(field(t, n))
  }
  const rights = input(cfg.players?.join(',') ?? '*', () => {})
  for (const [k, t] of [
    ['tls', 'TLS'],
    ['commands', 'Управление'],
    ['states', 'Состояния'],
    ['events', 'События'],
    ['wb', 'Wiren Board'],
    ['ha', 'Home Assistant'],
  ])
    fields.append(flag(t, cfg[k], (v) => (cfg[k] = v)))
  async function submit(remove) {
    if (!cfg.client) return note('Укажите Client ID')
    cfg.password = password.value
    cfg.players =
      rights.value.trim() === '*' ? null : rights.value.split(',').map(Number)
    await api('mqtt/' + encodeURIComponent(cfg.client), 'PUT', {
      credentials: { password: admin.value },
      config: remove ? null : cfg,
    })
    dialog.close()
    render()
  }
  modal(
    'Брокер MQTT',
    fields,
    field('Пароль брокера', password),
    field('ID плееров через запятую или *', rights),
    field('Пароль администратора', admin),
    line(
      btn('Сохранить', () => submit(false), 'primary'),
      b &&
        btn(
          'Удалить',
          () => {
            if (confirm('Отключить брокер?')) return submit(true)
          },
          'remove',
        ),
    ),
  )
}
async function diagnostics() {
  const issues = box('stack'),
    events = box('scroll'),
    result = box('grid')
  const grid = box('grid')
  for (const [k, t] of [
    ['revision', 'Редакция'],
    ['frame', 'Кадр'],
    ['renderUs', 'Рендер, мкс'],
    ['wakeUs', 'Пробуждение, мкс'],
    ['xruns', 'XRUN'],
    ['drops', 'Потери'],
    ['ptp', 'PTP'],
    ['rtp', 'Передача RTP'],
    ['packetRate', 'Пакетов в секунду'],
    ['rtpGaps', 'Разрывы нумерации RTP'],
    ['rtpTimestamps', 'Отклонения шага RTP'],
    ['gmChanges', 'Смены ведущих часов'],
    ['jitter', 'Джиттер PTP'],
    ['configSource', 'Конфигурация'],
  ]) {
    const val = title('—')
    val.dataset.metric = k
    grid.append(card(small(t), val))
  }
  body.append(
    grid,
    line(
      btn(
        'Проверить готовность',
        async () => {
          const r = await post('preflight'),
            names = {
              engine: 'Движок',
              revision: 'Редакция',
              ptp: 'PTP',
              media: 'Медиа',
              routes: 'Маршруты',
              rtp: 'RTP',
              receiver: 'Приёмник',
            }
          result.replaceChildren(
            ...Object.entries(r.checks).map(([k, v]) =>
              el(
                'span',
                v === null ? 'idle' : v ? 'good' : 'warn',
                names[k] +
                  ' · ' +
                  (v === null ? 'Нет данных' : v ? 'Готово' : 'Проверить'),
              ),
            ),
          )
        },
        'primary',
      ),
      link('Экспорт ZIP', '/api/v2/diagnostics/export'),
    ),
    result,
    card(title('Неисправности'), issues),
    card(title('Журнал'), events),
  )
  const d = await api('diagnostics')
  if (!d.issues.length)
    issues.append(text('Зарегистрированных неисправностей нет'))
  for (const i of d.issues)
    issues.append(
      line(
        el('strong', i.active ? 'warn' : 'good', i.code),
        text(i.active ? 'Активна' : 'Устранена'),
        small(i.last + ' · ' + i.count),
        !i.ack &&
          btn('Квитировать', async () => {
            await post('diagnostics/' + encodeURIComponent(i.code) + '/ack')
            render()
          }),
      ),
    )
  for (const [ts, code, s] of d.events.reverse())
    events.append(box('row', small(ts), text(code), small(s)))
}
async function settings() {
  const storage = card(title('Хранилища')),
    sessions = card(title('Сеансы')),
    tokens = card(title('Доступ к API')),
    device = card(title('Сеть и устройство'))
  const old = input('', () => {}, 'password'),
    pass = input('', () => {}, 'password')
  body.append(
    box(
      'grid',
      device,
      storage,
      card(
        title('Администратор'),
        field('Действующий пароль', old),
        field('Новый пароль · от 12 символов', pass),
        btn('Сменить пароль', async () => {
          await post('auth/password', {
            old: { password: old.value },
            new: { password: pass.value },
          })
          logout()
        }),
      ),
      sessions,
      tokens,
      card(
        title('Конфигурация'),
        small(
          'JSON активной установки. Файлы, системные параметры и пароли не включены.',
        ),
        link('Скачать JSON', '/api/v2/backup'),
        btn('Редактор JSON', () => {
          const area = el('textarea')
          const backup = el('input')
          backup.type = 'file'
          backup.accept = '.json,application/json'
          backup.onchange = async () => {
            const file = backup.files[0]
            if (!file) return
            if (file.size > 8 * 1024 * 1024) return note('Слишком большой файл')
            try {
              const restored = JSON.parse(await file.text())
              if (
                restored.schemaVersion !== 2 ||
                restored.installationId !== doc.installationId ||
                !Array.isArray(restored.groups) ||
                !Array.isArray(restored.outputs)
              )
                return note('Нужна копия конфигурации этой установки')
              area.value = JSON.stringify(restored, null, 2)
            } catch {
              note('Проверьте формат JSON')
            }
          }
          area.rows = 16
          area.value = JSON.stringify(doc, null, 2)
          modal(
            'Документ установки',
            field('Открыть резервную копию', backup),
            small(
              'Проверьте данные перед заменой черновика. Звук изменится только после применения.',
            ),
            area,
            btn('Проверить и сохранить черновик', async () => {
              if (
                !confirm('Заменить текущий черновик документом из редактора?')
              )
                return
              adopt(
                await api(
                  'draft?revision=' + rev + '&version=' + version,
                  'PUT',
                  JSON.parse(area.value),
                ),
              )
              dialog.close()
              render()
            }),
          )
        }),
      ),
    ),
  )
  for (const v of await api('storage'))
    storage.append(
      line(
        text(v.storage),
        small(
          v.available
            ? (v.free / 1073741824).toFixed(2) + ' ГиБ свободно'
            : 'Недоступно',
        ),
      ),
    )
  for (const s of await api('auth/sessions'))
    sessions.append(
      line(
        text(s.ip),
        s.current
          ? small('Этот сеанс')
          : btn('Завершить', async () => {
              await api('auth/sessions/' + s.id, 'DELETE')
              render()
            }),
      ),
    )
  for (const t of await api('auth/tokens'))
    tokens.append(
      line(
        text(t.name),
        btn('Отозвать', async () => {
          await api('auth/tokens/' + t.id, 'DELETE')
          render()
        }),
      ),
    )
  tokens.append(
    btn('Создать токен', () => {
      const ids = new Set(),
        name = input('', () => {})
      let control = false
      modal(
        'Доступ к плеерам',
        field('Название', name),
        flag('Управление', false, (v) => (control = v)),
        checks(
          active.players.map((p) => [p.id, label(p)]),
          [],
          (i, v) => (v ? ids.add(i) : ids.delete(i)),
        ),
        btn('Создать на сутки', async () => {
          const data = await post('auth/tokens', {
            name: name.value,
            players: [...ids],
            control,
          })
          const a = input(data.secret, () => {})
          a.readOnly = true
          modal('Скопируйте токен', a)
          a.select()
          render()
        }),
      )
    }),
  )
  try {
    const deviceState = await api('device')
    device.append(
      small('Интерфейсы · ' + deviceState.interfaces.join(', ')),
      btn('Новый аудио VLAN', () => {
        const parent = select(
            deviceState.interfaces.map((i) => [i, i]),
            '',
            () => {},
          ),
          vid = num(1, () => {}, 1, 4094),
          ip = input('', () => {}),
          admin = input('', () => {}, 'password')
        modal(
          'Параметры VLAN',
          field('Интерфейс', parent),
          field('VLAN ID', vid),
          field('Адрес с маской или пусто для DHCP', ip),
          btn('Предпросмотр', async () => {
            const profile = {
              parent: parent.value,
              vid: +vid.value,
              address: ip.value,
            }
            const plan = await post('network/plan', profile)
            modal(
              'Проверка сетевого профиля',
              small(plan.command.join(' ')),
              field('Пароль администратора', admin),
              btn('Применить на 60 секунд', async () => {
                const response = await post('network/stage', {
                  profile,
                  credentials: { password: admin.value },
                })
                modal(
                  'Автовозврат через 60 секунд',
                  btn('Подтвердить', async () => {
                    await post(
                      'network/confirm?name=' +
                        encodeURIComponent(response.pending),
                    )
                    dialog.close()
                    render()
                  }),
                )
              }),
            )
          }),
        )
      }),
    )
  } catch {
    device.append(small('Host Agent недоступен. Управление сетью отключено.'))
  }
}
async function enter(session) {
  csrf = session.csrf
  await reload()
  $('#login').hidden = true
  $('main').hidden = false
  listen()
}
$('#login').onsubmit = async (e) => {
  e.preventDefault()
  const a = $('#login input'),
    password = a.value
  a.value = ''
  await enter(await post('auth/login', { password }))
}
window.addEventListener('beforeunload', (e) => {
  if (doc && csrf && dirty()) {
    e.preventDefault()
    e.returnValue = ''
  }
})
api('auth/session').then(enter).catch(logout)
