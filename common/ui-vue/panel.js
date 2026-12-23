import { actions, hostDialog } from './Host'
import { mountShell } from './Shell'
import { mountMatrix } from './Routing'
import { createConnection } from './socket'
import { buildMixer } from './mixer.js?v=console2'
const pict = [
  'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  'M4 4h16v16H4zM10 8l6 4-6 4z',
  'M3 10h4l12-6v16L7 14H3zM7 14l2 6h4l-2-4',
  'M3 4h6v6H3zM15 4h6v6h-6zM3 15h6v6H3zM15 15h6v6h-6zM9 7h6M6 10v5M18 10v5',
  'M3 9v6M8 4v16M13 2v20M18 6v12M22 9v6',
  'M3 5h6l3 3h9v12H3zM3 11h18',
  'M9 3h6v5H9zM2 16h7v5H2zM15 16h7v5h-7zM12 8v4M5 16v-4h14v4',
  'M2 12h5l4-9 3 17 3-8h5',
  'M3 7h4m4 0h10M3 17h10m4 0h4M7 5h4v4H7zm6 10h4v4h-4z',
]
const paths = {
  play: 'M6 3.6v16.8a1 1 0 0 0 1.5.8l14-8.4a1 1 0 0 0 0-1.6l-14-8.4a1 1 0 0 0-1.5.8Z',
  stop: 'M5 4h14q1 0 1 1v14q0 1-1 1H5q-1 0-1-1V5q0-1 1-1',
  pause: 'M5 4h5v16H5zM14 4h5v16h-5z',
  start: 'M4 4h2v16H4zM20 4 7 12l13 8z',
  note: 'M9 18V5l12-3v13M9 9l12-3M9 18c0 4-7 5-7 1s7-5 7-1m12-3c0 4-7 5-7 1s7-5 7-1',
  bell: 'M4 17h16l-2-4V9a6 6 0 0 0-12 0v4ZM10 20q2 2 4 0M12 1v2',
  mic: 'M3 9h5l11-5v15L8 14H3zM8 9v5m-3 0 2 7h4l-2-6m13-6v5',
  sound: 'M3 9h4l6-5v16l-6-5H3zM16 8q4 4 0 8m3-11q6 7 0 14',
  mute: 'M3 9h4l6-5v16l-6-5H3zM16 10l5 5m0-5-5 5',
  check: 'm4 12 5 5L20 6',
  down: 'm5 9 7 7 7-7',
  x: 'M5 5l14 14M19 5 5 19',
  pen: 'm15 5 4 4M4 20l4-1 13-13a2 2 0 0 0-4-4L4 15z',
  equal: 'M3 10v4m4-8v12m5-16v20m5-15v10m4-7v4',
  common:
    'M15 12a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0M22 12a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0',
}
function glyph(k, cls = '') {
  const ns = 'http://www.w3.org/2000/svg'
  const svg = document.createElementNS(ns, 'svg'),
    path = document.createElementNS(ns, 'path')
  svg.setAttribute('viewBox', '0 0 24 24')
  svg.setAttribute('aria-hidden', 'true')
  svg.setAttribute(
    'class',
    'icon ' +
      cls +
      (['play', 'pause', 'stop', 'start'].includes(k) ? ' solid' : ''),
  )
  path.setAttribute('d', paths[k] || pict[k])
  svg.append(path)
  return svg
}
function swap(b, k, t) {
  if (b.title === t) return
  b.title = t
  b.setAttribute('aria-label', t)
  b.replaceChildren(glyph(k))
}
function tool(k, t, fn, cls = '') {
  const b = btn('', fn, 'tool ' + cls)
  swap(b, k, t)
  return b
}
function heading() {
  return body.firstElementChild
}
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
const ui = mountShell(
  pages.map((name, i) => ({ name, path: pict[i] })),
  nav,
)
const $ = (q) => document.querySelector(q),
  body = $('#body'),
  dialog = $('dialog'),
  content = $('#content')
let unmountMatrix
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
  REVISION_CONFLICT:
    'Редакция изменилась. Локальные правки сохранены в этой вкладке.',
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
  IDENTITY_CONFLICT: 'Копия относится к другой установке',
  MISSING_MEDIA: 'Файл из резервной копии не найден',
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
function paint(r) {
  const frac =
    (+r.value - Number(r.min || 0)) /
    (Number(r.max || 100) - Number(r.min || 0) || 1)
  r.style.setProperty('--fill', 100 * frac + '%')
}
document.addEventListener('input', (e) => {
  if (e.target.type === 'range') paint(e.target)
})
function level(value, fn, min = -80, max = 12) {
  const r = input(value, () => {}, 'range'),
    n = num(
      value,
      (v) => {
        r.value = v
        paint(r)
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
  paint(r)
  r.oninput = () => (n.value = r.value)
  r.onchange = () => fn(+r.value)
  return box('grade', r, line(n, small('дБ')))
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
  Object.assign(ui.changes, {
    revision: rev,
    version,
    dirty: dirty(),
    changed: changed(),
    pending,
  })
  const refresh = body.querySelector('.refresh')
  if (refresh) refresh.disabled = pending
  scheduleDraft()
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
let unmountHost
dialog.onclose = () => {
  unmountHost?.()
  unmountHost = undefined
  document.body.append($('#toast'))
  content.replaceChildren()
}
window.onunhandledrejection = (e) => {
  e.preventDefault()
  note(e.reason?.message || 'Ошибка операции')
}
const { api, post, command } = createApi()
function createApi() {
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
    const value = await response.json().catch(() => {
      throw Error('Неверный ответ сервера · HTTP ' + response.status)
    })
    if (!response.ok) {
      if (response.status === 401) logout()
      throw Error(
        errors[value.code] ||
          (typeof value.detail === 'string'
            ? value.detail
            : 'Проверьте параметры · HTTP ' + response.status),
      )
    }
    return value
  }
  const post = (path, data) => api(path, 'POST', data)
  async function command(ids, action, extra = {}) {
    const payload = { revision: rev, action, ...extra }
    if (ids) payload.players = Array.isArray(ids) ? ids : [ids]
    return api('command', 'POST', payload, crypto.randomUUID())
  }
  return { api, post, command }
}
function logout() {
  cancelDraft()
  unmountMatrix?.()
  unmountMatrix = undefined
  ui.snapshot.value = {}
  liveOutput = perPlayer = false
  clearPreview()
  csrf = null
  disconnect()
  audio.pause()
  dialog.close()
  $('main').hidden = true
  $('#login').hidden = false
  body.querySelectorAll('audio').forEach((a) => a.pause())
  body.replaceChildren()
  historyData.length = 0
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
const { listen, disconnect } = createConnection((snapshot) => {
  state = snapshot
  meters()
}, logout)
const statusName = (s) =>
  ({
    playing: 'Играет',
    paused: 'Пауза',
    stopped: 'Стоп',
    empty: 'Пусто',
    error: 'Ошибка',
  })[s] || '—'
const historyData = []
function plot(s) {
  const now = performance.now()
  if (s.engine && (!historyData.length || now - historyData.at(-1)[0] > 900))
    historyData.push([now, s.renderUs, s.wakeUs])
  while (historyData.length && historyData[0][0] < now - 60000)
    historyData.shift()
  const canvas = body.querySelector('canvas.cycle')
  if (!canvas) return
  const banner = body.querySelector('.banner h2')
  const ok =
    s.engine &&
    s.ready &&
    !s.degraded &&
    s.rtp === true &&
    s.ptp === 'locked' &&
    !s.drops &&
    !s.xruns &&
    !s.rtpGaps &&
    !s.rtpTimestamps
  banner.textContent = ok
    ? 'Передатчик работает штатно · приёмник не проверен'
    : s.ptp === 'disabled'
      ? 'Локальный выход · AES67 выключен'
      : 'Проверьте готовность передатчика'
  banner.className = ok ? 'grow good' : 'grow warn'
  const ctx = canvas.getContext('2d')
  ctx.clearRect(0, 0, 1200, 180)
  const high = Math.max(
    5000,
    ...historyData.flatMap((r) => r.slice(1)).filter(Number.isFinite),
  )
  ctx.font = '13px system-ui'
  for (const v of [0, 2500, 5000]) {
    const y = 166 - (150 * v) / high
    ctx.fillStyle = v === 5000 ? '#b59360' : '#3b5253'
    ctx.fillRect(45, y, 1155, 1)
    ctx.fillText(v, 0, y)
  }
  for (const i of [1, 2]) {
    ctx.beginPath()
    ctx.strokeStyle = i === 1 ? '#88e8c7' : '#99d0f6'
    ctx.lineWidth = 2
    let prev = 0
    for (const r of historyData) {
      if (!Number.isFinite(r[i])) continue
      const x = 1200 - (now - r[0]) * 19.2,
        y = 166 - (150 * r[i]) / high
      if (!prev || r[0] - prev > 2000) ctx.moveTo(x, y)
      else ctx.lineTo(x, y)
      prev = r[0]
    }
    ctx.stroke()
  }
}
function metricLabel(key, value) {
  if (value == null) return '—'
  if (key === 'ptp')
    return (
      {
        locked: 'Синхронизирован',
        disabled: 'Выключен',
        unlocked: 'Нет синхронизации',
      }[value] || value
    )
  if (key === 'rtp') return value ? 'Передача' : 'Нет передачи'
  return String(value)
}
function meters() {
  plot(state)
  ui.snapshot.value = state
  const s = state
  const set = (a, t) => {
    if (a && a.textContent !== t) a.textContent = t
  }
  for (const a of document.querySelectorAll('[data-voice]')) {
    const v = s.players?.[a.dataset.voice]
    syncGain(a, v)
    a.classList.toggle('live', v?.status === 'playing')
    a.refresh(v, set)
    const seek = a.querySelector('.seek')
    if (seek && !seek.matches(':active')) {
      seek.max = v?.duration || 1
      seek.value = v?.position || 0
      paint(seek)
    }
    for (const row of a.querySelectorAll('[data-track]'))
      row.classList.toggle('selected', v?.track === +row.dataset.track)
  }
  if ($('#playing')) {
    const chosen = filtered(active)
    set(
      $('#playing'),
      'Играют ' +
        chosen.filter((p) => s.players?.[p.id]?.status === 'playing').length +
        ' из ' +
        chosen.length,
    )
    set(
      $('#silence'),
      (chosen.length && chosen.every((p) => s.players?.[p.id]?.mute)
        ? 'Включить звук'
        : 'Выключить звук') +
        ' · ' +
        chosen.length,
    )
    set(
      $('.duckInfo'),
      (s.routes || [])
        .filter((r) => r.attenuationDb < -0.05)
        .map((r) => 'CH' + r.output + ' ' + r.attenuationDb.toFixed(1) + ' дБ')
        .join(' · '),
    )
  }
  for (const b of document.querySelectorAll('[data-player-status]'))
    set(b, statusName(s.players?.[b.dataset.playerStatus]?.status))
  for (const a of document.querySelectorAll('[data-meter]')) {
    const [kind, id] = a.dataset.meter.split(':'),
      out = s.outputs?.[id]
    const x = kind === 'p' ? s.players?.[id]?.meter?.peak : out?.[kind]?.peak
    a.value = db(x)
    if (a.parentElement.classList.contains('out'))
      set(a.nextSibling, x == null ? '—' : x ? Math.round(db(x)) : '−∞')
    const label = active.outputs[id]?.name
    if (kind === 'post') a.ariaLabel = 'CH' + (+id + 1) + ' ' + label
    a.title =
      (kind === 'post' ? label + ' · ' : '') +
      (x == null ? 'Нет данных' : x ? a.value.toFixed(1) + ' дБFS' : '−∞')
  }
  $('#aes67-outputs')?.update(s.revision === rev ? s.outputs : null)
  for (const a of document.querySelectorAll('[data-metric]'))
    set(a, metricLabel(a.dataset.metric, s[a.dataset.metric]))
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
}
const { adopt, reload, edit, mutate, idFor, scheduleDraft, cancelDraft } =
  createDraftEditor()
function createDraftEditor() {
  let timer, lastAttempt
  function cancelDraft() {
    clearTimeout(timer)
    lastAttempt = undefined
  }
  function scheduleDraft() {
    clearTimeout(timer)
    if (!csrf || pending || !dirty()) return
    const data = JSON.stringify(doc)
    if (data === lastAttempt) return
    timer = setTimeout(() => {
      if (pending || !csrf || !dirty()) return
      if (dialog.open || body.querySelector('.inlineRoute .fields'))
        return scheduleDraft()
      persist(false, true).catch((e) => note(e.message))
    }, 2500)
  }
  function adopt(d) {
    cancelDraft()
    saved = structuredClone(d.document)
    doc = d.document
    version = d.version
    rev = d.activeRevision
    next = d.nextId
    nextSaved = structuredClone(next)
  }
  async function reload() {
    const session = csrf
    cancelDraft()
    const [d, a, f] = await Promise.all([
      api('draft'),
      api('installation'),
      api('files'),
    ])
    if (!csrf || csrf !== session) return
    adopt(d)
    active = a
    files = f
    scope = scope.filter((i) => a.groups.some((g) => g.id === i))
    $('#identity').textContent = a.installationId
    render()
  }
  async function persist(apply, auto = false) {
    if (pending) return
    pending = true
    notifyChange()
    const submitted = JSON.stringify(doc)
    lastAttempt = submitted
    const session = csrf
    function acknowledge(response) {
      if (!csrf || session !== csrf) throw Error('Сеанс завершён')
      const later = JSON.stringify(doc) !== submitted
      const local = doc
      const ids = next
      adopt(response)
      if (auto) {
        // Keep references held by open controls. The server may add defaults.
        saved = JSON.parse(submitted)
        doc = local
      }
      if (later) {
        doc = local
        next = ids
      }
    }
    try {
      if (dirty())
        acknowledge(
          await api(
            'draft?revision=' + rev + '&version=' + version,
            'PUT',
            doc,
          ),
        )
      if (apply) {
        acknowledge(await post('apply?revision=' + rev + '&version=' + version))
        active = structuredClone(saved)
      }
      if (!auto) note(apply ? 'Редакция применена' : 'Черновик сохранён')
    } finally {
      pending = false
      if (csrf && session === csrf) {
        if (auto) notifyChange()
        else render()
      }
    }
  }
  $('#save').onclick = () => persist(false)
  $('#apply').onclick = () => persist(true)
  $('#restore').onclick = () => {
    if (pending || !confirm('Вернуть черновик к активной редакции?')) return
    doc = structuredClone(active)
    next = structuredClone(nextSaved)
    render()
    return persist(false)
  }
  $('#discard').onclick = () => {
    cancelDraft()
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
  return { adopt, reload, edit, mutate, idFor, scheduleDraft, cancelDraft }
}
function nav(name) {
  body.querySelectorAll('audio').forEach((a) => a.pause())
  if (page !== name) {
    liveOutput = false
    audio.pause()
    perPlayer = false
  }
  resetRoute()
  page = name
  render()
  window.scrollTo(0, 0)
}
function render() {
  if (!doc) return
  ui.current.value = page
  unmountMatrix?.()
  unmountMatrix = undefined
  body.querySelectorAll('audio').forEach((a) => a.pause())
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
  body.dataset.page = page
  heading().classList.add('heading')
  const refresh = heading().lastChild
  refresh.title = 'Обновить'
  refresh.ariaLabel = 'Обновить'
  refresh.className = 'refresh'
  refresh.textContent = '↻'
  notifyChange()
  pageViews[pages.indexOf(page)]()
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
  if (scope.length < 2) intersection = false
  return d.players.filter(
    (p) =>
      !scope.length ||
      (intersection
        ? scope.every((i) => members(p.id, d).some((g) => g.id === i))
        : scope.some((i) => members(p.id, d).some((g) => g.id === i))),
  )
}
function scopeBar(d) {
  return box(
    'line filters',
    btn(
      'Все · ' + d.players.length,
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
    scope.length > 1 &&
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
  const music = box('stack decks'),
    speech = box('stack decks')
  const count = small('')
  count.id = 'playing'
  const muteAll = btn('Выключить звук · ' + ids.length, () => {
    const muted = ids.every((id) => state.players?.[id]?.mute)
    return command(ids, 'mute', { value: !muted })
  })
  muteAll.id = 'silence'
  const batch = el('details', 'batchMenu')
  batch.append(
    el('summary', '', 'Группа'),
    line(
      ...['Пуск', 'Пауза', 'Продолжить', 'Стоп'].map((name, i) =>
        btn(
          name,
          () => command(ids, ['play', 'pause', 'resume', 'stop'][i]),
          'compact',
        ),
      ),
    ),
  )
  const group = box('line batch', count, batch, muteAll)
  if (scope.length) {
    const affected = active.groups.filter(
      (g) => !scope.includes(g.id) && g.players.some((id) => ids.includes(id)),
    )
    if (affected.length)
      group.append(
        el(
          'small',
          'warn',
          'Общие плееры также изменятся в группах «' +
            affected.map((g) => g.name).join('», «') +
            '»',
        ),
      )
  }
  group.querySelectorAll('button').forEach((b) => (b.disabled = !ids.length))
  heading().insertBefore(scopeBar(active), heading().lastChild)
  body.append(group)
  for (const p of shown) {
    const msg = p.role === 'messages',
      v = () => state.players?.[p.id]
    const run = (op, val) => command(p.id, op, val)
    const open = (t) => {
      scope = []
      intersection = false
      if (!player(p.id)) return note('Плеера нет в черновике')
      pid = p.id
      if (msg && t) {
        target = pid
        mid = t.id
        category = filter = assignmentFilter = ''
        favorite = false
        perPlayer = false
        nav('Сообщения')
      } else {
        nav('Плееры')
        if (t) body.querySelector('[data-edit-track="' + t.id + '"]')?.click()
      }
    }
    const channels = active.routes
      .filter((r) => r.player === p.id && !r.mute)
      .map((r) => 'CH' + r.output)
    const info = stack(
      title(p.name),
      small(
        [
          'ID ' + p.id,
          channels.join(' · ') || 'Нет выходов',
          members(p.id, active)
            .map((g) => g.name)
            .join(' / '),
        ]
          .filter(Boolean)
          .join('  ·  '),
      ),
    )
    info.classList.add('grow')
    const head = line(glyph(msg ? 'bell' : 'note', 'roleIcon'), info, small(''))
    const stop = tool(
      'stop',
      'Стоп · ' + p.name,
      () => run('stop'),
      'round stop',
    )
    const primary = tool(
      'play',
      'Пуск · ' + p.name,
      () =>
        run(
          v()?.status === 'playing'
            ? 'pause'
            : v()?.status === 'paused'
              ? 'resume'
              : 'play',
        ),
      'round mainPlay',
    )
    const seek = input(
      0,
      (val) => {
        const a = v()
        if (a?.track && a.duration > 0)
          run('seek', {
            track: a.track,
            position: Math.min(
              Math.floor(+val * 48000),
              Math.ceil(a.duration * 48000) - 1,
            ),
          })
      },
      'range',
    )
    seek.className = 'seek'
    seek.step = '.01'
    seek.title = 'Позиция трека'
    const pos = small(''),
      dur = small(''),
      timeline = box(
        'line timeline',
        pos,
        seek,
        dur,
        tool('start', 'С начала', () => run('restart'), 'round'),
        primary,
      )
    const status = head.lastChild
    status.className = 'status'
    if (msg) {
      stop.append('Стоп')
      stop.classList.add('compact')
      head.append(stop)
    } else timeline.append(stop)
    const rows = box('tracks')
    for (const t of p.tracks) {
      const name = trackLabel(p, t, active)
      const row = box(
        'row',
        small('#' + t.id),
        tool(
          'play',
          'Запустить ' + name,
          () => run('play', { track: t.id }),
          'round mini',
        ),
        text(name),
        small(t.gainDb + ' дБ'),
        tool('pen', 'Изменить ' + name, () => open(t)),
      )
      row.dataset.track = t.id
      rows.append(row)
    }
    if (!p.tracks.length) rows.append(btn('Добавить записи', () => open()))
    const list = el('details', 'playlist'),
      summary = el('summary', 'line')
    if (!msg) {
      summary.append(small(''), text(''), glyph('down'), small(''))
      list.append(summary, rows)
    }
    const details = el('details', 'extra')
    details.append(
      el('summary', '', 'Ещё'),
      line(
        btn('Случайно', () => run('reshuffle')),
        btn('Настройки плеера', () => open()),
        meter('p:' + p.id),
      ),
    )
    if (msg) details.append(timeline)
    const mute = tool(
      'sound',
      'Отключить звук',
      () => run('mute', { value: !v()?.mute }),
      'mute',
    )
    mute.dataset.mute = p.id
    const volume = box(
      'line volume',
      mute,
      level(v()?.gainDb ?? p.gainDb, (value) => run('gainDb', { value })),
      details,
    )
    const a = card(
      head,
      msg
        ? rows
        : line(
            list,
            tool('pen', 'Изменить трек', () =>
              open(p.tracks.find((t) => t.id === v()?.track) || p.tracks[0]),
            ),
          ),
      !msg && timeline,
      volume,
    )
    a.className = 'deck' + (msg ? ' speech' : '')
    a.dataset.voice = p.id
    a.refresh = (s, set) => {
      const on = s?.status === 'playing',
        paused = s?.status === 'paused'
      set(status, msg && s?.status === 'stopped' ? '' : statusName(s?.status))
      set(pos, clock(s?.position))
      set(dur, clock(s?.duration))
      seek.disabled = !s?.track || !s.duration
      swap(
        primary,
        on ? 'pause' : 'play',
        (on ? 'Пауза' : paused ? 'Продолжить' : 'Пуск') + ' · ' + p.name,
      )
      swap(
        mute,
        s?.mute ? 'mute' : 'sound',
        s?.mute ? 'Включить звук' : 'Отключить звук',
      )
      if (!msg) {
        const current = p.tracks.find((t) => t.id === s?.track) || p.tracks[0]
        set(summary.firstChild, current ? '#' + current.id : '')
        set(
          summary.children[1],
          current ? trackLabel(p, current, active) : 'Нет записей',
        )
        set(summary.lastChild, current ? current.gainDb + ' дБ' : '')
      }
    }
    ;(msg ? speech : music).append(a)
  }
  if (!ids.length)
    music.append(
      card(
        title('Нет плееров в выборке'),
        btn('Настроить плееры', () => nav('Плееры')),
      ),
    )
  const outputs = card(
    line(title('Выходы'), small('Пик · дБFS')),
    box(
      'banks',
      ...active.outputs.map((o, i) =>
        box(
          'out',
          el('small', '', 'CH' + (i + 1)),
          meter('post:' + i),
          small(''),
        ),
      ),
    ),
    line(
      el('small', 'grow duckInfo'),
      btn('Матрица →', () => nav('Матрица')),
      btn('Аудио →', () => nav('Аудио')),
    ),
  )
  music.append(outputs)
  body.append(box('desk', music, speech))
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
    target = p.id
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
  const tools = body.children[1]
  heading().append(...Array.from(tools.children).slice(0, 2))
  tools.classList.add('groups')
  body.children[2].append(tools)
  const list = filtered(doc)
  if (!list.some((p) => p.id === pid)) pid = list[0]?.id
  const side = card(
    line(
      title((scope.length ? 'В группе' : 'Все плееры') + ' · ' + list.length),
      small('Состояние'),
    ),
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
  side.className = 'roster'
  side.querySelectorAll('button').forEach((b, i) => {
    const p = list[i],
      status = small('')
    status.dataset.playerStatus = p.id
    b.replaceChildren(
      glyph(p.role === 'music' ? 'note' : 'mic'),
      stack(
        el('strong', '', p.name + (p.protected ? ' · 🔒' : '')),
        small(
          'ID ' +
            p.id +
            ' · ' +
            (p.mode === 'playlist' ? 'Плейлист' : 'По одному'),
        ),
      ),
      status,
    )
  })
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
    const row = box(
      'row',
      badge('#' + t.id),
      text(trackLabel(p, t, doc)),
      small(t.gainDb + ' дБ'),
    )
    const toggle = tool('pen', 'Параметры трека ' + t.id, () => {
      editor.hidden = !editor.hidden
    })
    toggle.dataset.editTrack = t.id
    row.draggable = true
    row.dataset.trackId = t.id
    row.ondragstart = (e) => {
      e.dataTransfer.effectAllowed = 'move'
      e.dataTransfer.setData('application/x-player-track', String(t.id))
    }
    row.ondragover = (e) => {
      if (e.dataTransfer.types.includes('application/x-player-track'))
        e.preventDefault()
    }
    row.ondrop = (e) => {
      e.preventDefault()
      const id = Number(e.dataTransfer.getData('application/x-player-track'))
      const from = p.tracks.findIndex((track) => track.id === id)
      if (from >= 0 && from !== i)
        edit(() => p.tracks.splice(i, 0, ...p.tracks.splice(from, 1)))
    }
    row.append(toggle)
    const editor = stack(
      level(t.gainDb, (v) => {
        mutate(() => (t.gainDb = v))
        row.querySelector('small').textContent = v + ' дБ'
      }),
      detail,
      line(
        btn('Выше', () => move(-1)),
        btn('Ниже', () => move(1)),
        btn('Убрать', () => edit(() => p.tracks.splice(i, 1)), 'remove'),
      ),
    )
    editor.hidden = true
    tracks.append(row, editor)
  })
  const options = el('details', 'options')
  const summary = el('summary', 'inline', 'Настройки плеера')
  summary.prepend(glyph(8))
  inspector.className = 'fields'
  options.append(summary)
  const center = card(
    line(title(p.name), small('ID ' + pid), options),
    line(
      small('Группы'),
      ...members(pid).map((g) => badge(g.name)),
      btn(
        'Изменить',
        () => {
          options.open = true
          inspector
            .querySelector('.scroll')
            ?.scrollIntoView({ block: 'nearest' })
        },
        'compact',
      ),
    ),
    line(
      text(
        (p.mode === 'playlist' ? 'Плейлист' : 'Записи') +
          ' · ' +
          p.tracks.length,
      ),
      btn('+ Треки', () => filePicker(p)),
    ),
    tracks,
    box(
      'line volume',
      flag('Mute', p.mute, (v) => mutate(() => (p.mute = v))),
      level(p.gainDb, (v) => mutate(() => (p.gainDb = v))),
    ),
  )
  center.querySelector('.line').after(inspector)
  inspector.hidden = true
  options.ontoggle = () => (inspector.hidden = !options.open)
  body.append(box('split editor', side, center))
  matrix(true)
}
function messageName() {
  return doc.messages.find((m) => m.id === mid)
}
let assignmentFilter = ''
// Decode only short previews on demand. Do not transfer media when browsing the library.
const { audition, clearPreview } = createAudition()
function createAudition() {
  let previewVolume = 0.3
  const waveCache = new Map()
  function audition(source, file, play, progress = el('progress')) {
    progress.max = 1
    source.volume = previewVolume
    const wave = el('canvas', 'wave')
    wave.width = 900
    wave.height = 44
    const time = small('0:00 / ' + clock((file?.analysis?.frames || 0) / 48000))
    const volume = input(previewVolume, (v) => {}, 'range')
    Object.assign(volume, {
      min: 0,
      max: 1,
      step: 0.01,
      value: previewVolume,
      title: 'Громкость браузера',
    })
    volume.oninput = () => {
      previewVolume = source.volume = +volume.value
    }
    paint(volume)
    let samples,
      requested = false
    const redraw = () => {
      const x = source.currentTime / (source.duration || 1)
      progress.value = x
      time.textContent =
        clock(source.currentTime) + ' / ' + clock(source.duration)
      if (!samples) return
      const ctx = wave.getContext('2d')
      ctx.clearRect(0, 0, 900, 44)
      samples.forEach((v, i) => {
        ctx.fillStyle = i / 180 < x ? '#96dcf2' : '#4b6f78'
        ctx.fillRect(i * 5, 22 - v, 4, v * 2)
      })
    }
    async function load() {
      if (
        requested ||
        !file ||
        !wave.isConnected ||
        file.size > 10 * 1024 * 1024 ||
        !(source.duration > 0 && source.duration <= 240) ||
        !window.OfflineAudioContext
      )
        return
      requested = true
      try {
        const cached = waveCache.get(file.file)
        if (cached) {
          samples = cached
          wave.hidden = false
          progress.hidden = true
          redraw()
          return
        }
        const res = await fetch(mediaURL(file))
        if (!res.ok || !wave.isConnected) return
        const bytes = await res.arrayBuffer()
        if (!wave.isConnected) return
        const buffer = await new OfflineAudioContext(
          1,
          1,
          8000,
        ).decodeAudioData(bytes)
        if (!wave.isConnected) return
        const data = buffer.getChannelData(0)
        samples = Array.from({ length: 180 }, (_, i) => {
          let peak = 0.025
          for (
            let j = Math.floor((i * data.length) / 180);
            j < Math.floor(((i + 1) * data.length) / 180);
            j++
          )
            peak = Math.max(peak, Math.abs(data[j]))
          return 21 * peak
        })
        if (waveCache.size >= 16)
          waveCache.delete(waveCache.keys().next().value)
        waveCache.set(file.file, samples)
        wave.hidden = false
        progress.hidden = true
        redraw()
      } catch {
        /* Native playback still works without decoded peaks. */
      }
    }
    wave.hidden = true
    source.ontimeupdate = redraw
    source.onplaying = load
    source.onloadedmetadata = load
    if (file && file.size <= 10 * 1024 * 1024) {
      source.preload = 'metadata'
      if (source.getAttribute('src') !== mediaURL(file))
        source.src = mediaURL(file)
      requestAnimationFrame(load)
    }
    const timeline = box('waveArea', progress, wave)
    timeline.onclick = (e) => {
      if (source.duration)
        source.currentTime =
          source.duration *
          Math.max(
            0,
            Math.min(
              1,
              (e.clientX - timeline.getBoundingClientRect().left) /
                timeline.clientWidth,
            ),
          )
    }
    const start = tool(
      'play',
      'Прослушать в браузере',
      () =>
        source.paused && source.currentTime && !source.ended
          ? source.play()
          : play(),
      'primary',
    )
    const controls = box(
      'line audition',
      start,
      tool('pause', 'Пауза', () => source.pause()),
      tool('stop', 'Остановить', () => {
        source.pause()
        source.currentTime = 0
      }),
      timeline,
      time,
      glyph('sound'),
      volume,
    )
    return controls
  }
  return { audition, clearPreview: () => waveCache.clear() }
}
function messages() {
  const pList = doc.players.filter((p) => p.role === 'messages')
  if (!pList.some((p) => p.id === target)) target = pList[0]?.id
  const cats = [...new Set(doc.messages.map((m) => m.category).filter(Boolean))]
  const search = input(filter, () => {}, 'search')
  search.placeholder = 'Название, ID или файл'
  const m = messageName()
  const create = btn(
    '+ Сообщение',
    () => {
      mid = idFor('messages')
      doc.messages.push({
        id: mid,
        name: 'Сообщение ' + mid,
        category: null,
        favorite: false,
      })
      filter = category = assignmentFilter = ''
      favorite = false
      render()
      $('.messageName').closest('details').open = true
      $('.messageName').select()
    },
    'primary',
  )
  heading().children[0].after(small('Реестр · ' + doc.messages.length))
  heading().append(create)
  if (!m) {
    if (doc.messages.length) {
      mid = doc.messages[0].id
      return render()
    }
    body.append(card(small('Реестр пуст. Добавьте сообщение.')))
    return
  }
  const table = el('table', 'registry'),
    head = el('tr')
  head.append(el('th', '', 'ID · Название'))
  const records = pList.map((p) => {
    const th = el('th', '', label(p))
    th.append(
      el(
        'small',
        '',
        doc.routes
          .filter((r) => r.player === p.id && !r.mute)
          .map((r) => 'CH' + r.output)
          .join(' · ') || 'Нет выходов',
      ),
    )
    head.append(th)
    return new Map(p.tracks.map((t) => [t.id, t]))
  })
  const draw = () => {
    table.replaceChildren(head)
    for (const x of doc.messages) {
      const ts = records.map((index) => index.get(x.id))
      if ((favorite && !x.favorite) || (category && x.category !== category))
        continue
      if (assignmentFilter === 'empty' && ts.some(Boolean)) continue
      if (assignmentFilter === 'lost' && !ts.some((t) => t && !fileOf(t)))
        continue
      if (
        ![x.name, x.id, ...ts.map((t) => fileOf(t)?.name)]
          .join(' ')
          .toLowerCase()
          .includes(filter.toLowerCase())
      )
        continue
      const row = el('tr'),
        th = el('th')
      const choose = (p) => {
        audio.pause()
        preview = 0
        perPlayer = false
        mid = x.id
        if (p) target = p.id
        render()
      }
      const star = btn(
        x.favorite ? '★' : '☆',
        () => edit(() => (x.favorite = !x.favorite)),
        'star',
      )
      star.title = x.favorite ? 'Убрать из избранного' : 'В избранное'
      th.append(
        line(
          star,
          btn(x.name, () => choose(), 'bare'),
          small('#' + x.id + ' · ' + (x.category || 'Без категории')),
        ),
      )
      row.append(th)
      pList.forEach((p, i) => {
        const t = ts[i],
          f = fileOf(t)
        const cell = el('td')
        const b = btn(
          t ? f?.name || 'Нет файла' : '+',
          () => choose(p),
          t ? (f ? 'routed' : 'duck') : '',
        )
        b.classList.toggle('chosen', p.id === target && x.id === mid)
        b.ariaLabel = x.name + ' → ' + label(p)
        if (t)
          b.append(
            el(
              'small',
              '',
              (f?.analysis?.frames
                ? clock(f.analysis.frames / 48000) + ' · '
                : '') +
                t.gainDb +
                ' дБ',
            ),
          )
        cell.append(b)
        row.append(cell)
      })
      table.append(row)
    }
  }
  const filters = box(
    'line filters',
    search,
    ...[
      ['', 'Все'],
      ['fav', '☆ Избранные'],
      ['empty', 'Без назначений'],
      ['lost', 'Нет файла'],
    ].map(([key, t]) =>
      btn(
        t,
        () => {
          assignmentFilter = key
          favorite = key === 'fav'
          render()
        },
        assignmentFilter === key ? 'on' : '',
      ),
    ),
  )
  const categories = box(
    'line filters',
    ...['', ...cats].map((c) =>
      btn(
        c || 'Все категории',
        () => {
          category = c
          render()
        },
        category === c ? 'on' : '',
      ),
    ),
  )
  search.oninput = () => {
    filter = search.value
    draw()
  }
  draw()
  const list = box('scroll', table)
  const left = card(filters, categories, list)
  requestAnimationFrame(() => {
    if (!list.isConnected) return
    const cell = list.querySelector('.chosen')
    if (cell) {
      const rect = cell.getBoundingClientRect(),
        bounds = list.getBoundingClientRect()
      list.scrollTop += Math.max(0, rect.bottom - bounds.bottom + 8)
      list.scrollLeft += Math.max(0, rect.right - bounds.right + 6)
    }
  })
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
  audio.pause()
  audio.ontimeupdate = audio.onplaying = audio.onloadedmetadata = null
  audio.removeAttribute('src')
  audio.load()
  preview = 0
  const bar = el('progress')
  bar.max = 1
  bar.id = 'transport'
  const play = async () => {
    if (!track) return note('Сначала назначьте файл')
    if (perPlayer) {
      if (changed()) return note('Сначала примените изменения')
      return command(target, 'play', { track: mid })
    }
    if (audio.getAttribute('src') !== mediaURL(track))
      audio.src = mediaURL(track)
    preview = mid
    await audio.play()
  }
  const stopPlayer = tool('stop', 'Остановить плеер', () =>
    command(target, 'stop'),
  )
  const center = card(
    line(badge('#' + m.id), title(m.name)),
    transport,
    small(fileOf(track)?.name || 'Нет назначения'),
    line(
      tool('play', 'Запустить сообщение в эфире', play, 'primary'),
      tool('pause', 'Пауза в эфире', () => command(target, 'pause')),
      btn('Продолжить', () => command(target, 'resume')),
      stopPlayer,
    ),
    bar,
  )
  const assignment = select(
    [
      ['', 'Выберите файл'],
      ...files.map((f, i) => [i, f.name + ' · ' + f.storage]),
    ],
    files.indexOf(fileOf(track)) < 0 ? '' : files.indexOf(fileOf(track)),
    (v) => {
      if (v === '' || !current) {
        render()
        return
      }
      const f = files[+v]
      edit(() => {
        if (track) Object.assign(track, { file: f.file, storage: f.storage })
        else addFile(current, f, mid)
      })
    },
  )
  assignment.disabled = !current
  const editor = box(
    'fields',
    field('Файл в плеере', assignment),
    track &&
      field(
        'Уровень записи',
        level(track.gainDb, (v) => {
          mutate(() => (track.gainDb = v))
          draw()
        }),
      ),
    track &&
      btn(
        'Снять назначение',
        () =>
          edit(() => current.tracks.splice(current.tracks.indexOf(track), 1)),
        'remove',
      ),
  )
  center.className = 'messageEditor'
  center.children[0].append(transport)
  center.children[1].replaceWith(editor)
  const controls = center.children[2]
  controls.append(bar, small(perPlayer ? 'В эфире' : 'Только в браузере'))
  if (perPlayer)
    controls.querySelectorAll('button').forEach((b) => {
      b.disabled =
        b === stopPlayer
          ? !active.players.some((p) => p.id === target)
          : !current || changed()
    })
  const ports = doc.routes.filter((r) => r.player === target && !r.mute)
  center.append(
    line(
      small('Выходы'),
      ...ports.map((r) =>
        badge('CH' + r.output + ' · ' + doc.outputs[r.output - 1].name),
      ),
      !ports.length && small('Нет активных маршрутов'),
    ),
  )
  if (!perPlayer) {
    controls.replaceWith(audition(audio, fileOf(track), play, bar))
    center.append(
      small('Прослушивание только в браузере · без передачи в AES67'),
    )
  }
  const name = nameField(m)
  name.className = 'wide messageName'
  const categoryInput = input(m.category, (v) =>
    edit(() => (m.category = v.trim() || null)),
  )
  categoryInput.maxLength = 128
  const meta = box(
    'fields',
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
  const more = el('details')
  more.append(el('summary', '', 'Назначить нескольким'), right)
  const editName = el('details')
  editName.append(el('summary', '', 'Инспектор сообщения'), meta)
  center.append(line(editName, more))
  body.append(left, center)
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
const { matrix, resetRoute } = createRouting()
function createRouting() {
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
  let selectedRoute
  function routeEditor(p, n, root) {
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
      root.replaceChildren(
        line(
          title(label(p) + ' → CH' + n + ' · ' + doc.outputs[n - 1].name),
          small('Редактирование маршрута · подтвердите кнопкой «Готово»'),
        ),
        options,
        line(
          btn(
            'Готово',
            () => {
              if (old) Object.assign(old, r)
              else doc.routes.push(r)
              selectedRoute = undefined
              render()
            },
            'primary',
          ),
          btn('Отмена', () => {
            selectedRoute = undefined
            render()
          }),
          old &&
            btn(
              'Убрать маршрут',
              () => {
                doc.routes.splice(doc.routes.indexOf(old), 1)
                selectedRoute = undefined
                render()
              },
              'remove',
            ),
        ),
      )
    }
    draw()
  }
  function quickRoute(p, n, root, expand) {
    const r = routeFor(p.id, n)
    if (!r) return
    const gain = level(r.gainDb, (v) => edit(() => (r.gainDb = v)))
    root.append(
      box(
        'line volume',
        text(p.name + ' → CH' + n),
        flag('Mute', r.mute, (v) => edit(() => (r.mute = v))),
        gain,
        btn('Настроить', expand),
        btn(
          'Отключить',
          () => edit(() => doc.routes.splice(doc.routes.indexOf(r), 1)),
          'remove',
        ),
      ),
    )
    if (p.role === 'music' && page === 'Матрица') {
      const effect = select(
        [
          ['OFF', 'Без приглушения'],
          ['DUCK', 'Приглушить'],
          ['MUTE', 'Отключить'],
        ],
        r.effect,
        (v) => edit(() => (r.effect = v)),
      )
      root.append(
        line(
          small('При сообщениях'),
          effect,
          r.effect === 'DUCK' && small('Глубина'),
          r.effect === 'DUCK' &&
            level(r.depthDb, (v) => edit(() => (r.depthDb = v)), -80, 0),
          r.effect !== 'OFF' && btn('Источники и время', expand),
        ),
        r.effect !== 'OFF'
          ? line(
              small(
                r.trigger === 'AUTO'
                  ? 'Авто · на этом выходе'
                  : 'Выбрано вручную',
              ),
              text(
                triggers(r)
                  .map((x) => x.name)
                  .join(' · ') || 'Нет источников',
              ),
              small(
                'Атака ' +
                  r.attackMs +
                  ' мс · удержание ' +
                  r.holdMs +
                  ' мс · возврат ' +
                  r.releaseMs +
                  ' мс',
              ),
            )
          : '',
      )
    }
  }
  function matrix(compact = false) {
    if (!compact) {
      heading().insertBefore(
        small(
          'Плееры · ' +
            doc.players.length +
            '   Выходы · ' +
            doc.outputs.length,
        ),
        heading().lastChild,
      )
      body.append(scopeBar(doc))
    }
    const table = box('scroll routingGrid')
    const rules = box('stack rules')
    const affected = new Set()
    const inline = box('stack inlineRoute')
    const voices = filtered(doc)
    const currentRoute = doc.routes.find(
      (r) =>
        voices.some((p) => p.id === r.player) && (!compact || r.player === pid),
    )
    const selected = voices.some((p) => p.id === selectedRoute?.player)
      ? selectedRoute
      : currentRoute
    const { choose, unmount } = mountMatrix(
      table,
      voices,
      doc.outputs,
      doc.routes,
      selected,
      (p, n) => {
        selectedRoute = { player: p.id, output: n }
        routeEditor(p, n, inline)
        inline.scrollIntoView({ block: 'nearest' })
      },
    )
    unmountMatrix = unmount
    if (!compact) {
      for (const p of voices) {
        doc.outputs.forEach((o, i) => {
          const r = routeFor(p.id, i + 1)
          if (!r || r.effect === 'OFF') return
          const amount = r.effect === 'DUCK' ? r.depthDb + ' дБ' : 'Mute',
            src = triggers(r)
          for (const x of src) affected.add(x.id)
          const port = btn(
            'CH' + (i + 1) + ' · ' + amount,
            () => choose(p, i + 1),
            'depth',
          )
          port.title =
            'Настроить ' +
            p.name +
            ' → ' +
            o.name +
            ' · ' +
            r.attackMs +
            ' / ' +
            r.holdMs +
            ' / ' +
            r.releaseMs +
            ' мс'
          rules.append(
            box(
              'rule',
              line(
                glyph('mic'),
                text(src.map((x) => x.name).join(' + ') || 'Нет источников'),
              ),
              small('→'),
              el('strong', 'good', p.name),
              line(port),
            ),
          )
        })
      }
      for (const p of voices) {
        if (p.role === 'messages' && !affected.has(p.id))
          rules.append(
            box(
              'rule',
              line(glyph('mic'), text(p.name)),
              small('—'),
              small('Нет приглушения'),
            ),
          )
      }
      if (!rules.children.length)
        rules.append(small('Приглушение не настроено'))
      else
        rules.prepend(
          box(
            'rule columns',
            small('Источник · сообщения'),
            small(''),
            small('Приглушает'),
            small('Выход и глубина'),
          ),
        )
    }
    const tableCard = card(
      compact &&
        line(
          title('Маршрутизация'),
          btn('Матрица →', () => nav('Матрица')),
        ),
      box(
        'layout',
        stack(
          table,
          !compact &&
            line(
              small('дБ — уровень маршрута'),
              el('small', 'warn', '↓ — глубина приглушения'),
              small('+ — добавить маршрут'),
            ),
        ),
        stack(
          inline,
          !compact && title('Кто кого приглушает'),
          !compact && rules,
        ),
      ),
    )
    tableCard.className =
      'routing' +
      (compact ? ' compactTable' : '') +
      (voices.length <= 5 ? ' narrow' : '')
    body.append(tableCard)
    if (selected) {
      const p = player(selected.player),
        n = selected.output
      quickRoute(p, n, inline, () => choose(p, n))
    }
  }
  return {
    matrix,
    resetRoute: () => {
      selectedRoute = undefined
    },
  }
}
let liveOutput = false,
  outputIndex = 0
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
    paint(range)
  }
}
function outputs() {
  const root = box('mixer')
  root.id = 'aes67-outputs'
  const mode = (t, v) =>
    btn(
      t,
      () => {
        liveOutput = v
        render()
      },
      liveOutput === v ? 'on' : '',
    )
  heading().children[0].after(
    small('8 выходов · 48 кГц'),
    small(
      liveOutput
        ? 'Фейдер и Mute сразу меняют звук. Лимитер изменится после применения.'
        : 'Правки в черновике. Индикаторы показывают эфир.',
    ),
  )
  heading().append(
    mode('Эфир', true),
    mode('Настройки', false),
    btn('Стоп тест', () => post('generator/stop'), 'remove'),
  )
  body.append(root)
  root.update = buildMixer(root, {
    channels: doc.outputs,
    active: active.outputs,
    live: liveOutput,
    index: outputIndex,
    select: (i) => (outputIndex = i),
    change: (i, key, v) => mutate(() => (doc.outputs[i][key] = v)),
    command: (i, key, value) => command(null, key, { output: i + 1, value }),
    edit: (i) => {
      const o = doc.outputs[i]
      const name = input(o.name, () => {})
      name.maxLength = 128
      modal(
        'Выход CH' + (i + 1),
        field('Название', name),
        btn(
          'Готово',
          () => {
            if (!name.value.trim()) return note('Введите имя выхода')
            dialog.close()
            edit(() => (o.name = name.value.trim()))
          },
          'primary',
        ),
      )
    },
    test: (i) => testTone(i + 1),
  })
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
let fileStorage = '',
  fileUse = '',
  fileKey = '',
  fileSort = 'name'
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
  monitor.controls = false
  monitor.preload = 'none'
  const info = card()
  const side = card(title('Медиатека'))
  const summary = small('')
  const uses = box('line filters')
  const format = select(
    [
      ['', 'Все форматы'],
      ...[
        ...new Set(files.map((f) => f.name.split('.').pop().toLowerCase())),
      ].map((k) => [k, k.toUpperCase()]),
    ],
    '',
    () => draw(),
  )
  for (const [k, name] of [
    ['', 'Все файлы'],
    ['media', 'Внутренний диск'],
    ['usb', 'USB'],
    ['ram', 'RAM'],
  ]) {
    const b = btn(
      name + ' · ' + files.filter((f) => !k || k === f.storage).length,
      () => {
        fileStorage = k
        draw()
      },
      '',
    )
    b.dataset.storage = k
    side.append(b)
  }
  for (const [k, t] of [
    ['', 'Все'],
    ['used', 'Используются'],
    ['free', 'Без связей'],
  ]) {
    const b = btn(t, () => {
      fileUse = k
      draw()
    })
    b.dataset.use = k
    uses.append(b)
  }
  side.append(field('Загрузить или копировать на', storage))
  api('storage').then((items) => {
    for (const v of items) {
      const b = side.querySelector('[data-storage="' + v.storage + '"]')
      if (b)
        b.after(
          small(
            v.available
              ? (v.free / 1073741824).toFixed(2) + ' ГиБ свободно'
              : 'Недоступно',
          ),
        )
    }
  })
  const sort = select(
    [
      ['name', 'По имени'],
      ['size', 'По размеру'],
      ['length', 'По времени'],
    ],
    fileSort,
    (v) => {
      fileSort = v
      draw()
    },
  )
  const activeFile = (f) => fileKey === f.storage + f.file

  function draw() {
    for (const b of side.querySelectorAll('[data-storage]'))
      b.classList.toggle('on', b.dataset.storage === fileStorage)
    for (const b of uses.children)
      b.classList.toggle('on', b.dataset.use === fileUse)
    const filtered = files.filter(
      (f) =>
        (!fileStorage || fileStorage === f.storage) &&
        (!fileUse || (fileUse === 'used') === !!f.used.length) &&
        (!format.value || f.name.toLowerCase().endsWith('.' + format.value)) &&
        [f.name, ...f.used]
          .join(' ')
          .toLowerCase()
          .includes(search.value.toLowerCase()),
    )
    filtered.sort((a, b) =>
      fileSort === 'name'
        ? a.name.localeCompare(b.name, 'ru')
        : fileSort === 'size'
          ? b.size - a.size
          : (b.analysis.frames || 0) - (a.analysis.frames || 0),
    )
    summary.textContent =
      'Найдено ' +
      filtered.length +
      ' из ' +
      files.length +
      ' · Выбрано ' +
      selected.size
    if (!filtered.some(activeFile)) {
      monitor.pause()
      fileKey = filtered.length ? filtered[0].storage + filtered[0].file : ''
    }
    list.replaceChildren(
      box(
        'fileRow',
        small(''),
        small(''),
        small('Файл'),
        small('Время'),
        small('LUFS'),
        small('Размер'),
        small('Плееры'),
      ),
    )
    info.hidden = !filtered.length
    for (const f of filtered) {
      const base = 'files/' + f.file + '/',
        key = '?storage=' + f.storage
      const action = (name, extra = '') => post(base + name + key + extra)
      const check = flag('', selected.has(f.storage + f.file), (v) =>
        v
          ? selected.add(f.storage + f.file)
          : selected.delete(f.storage + f.file),
      )
      const activate = () => {
        if (activeFile(f)) return
        monitor.pause()
        fileKey = f.storage + f.file
        draw()
      }
      const tick = check.firstChild
      tick.ariaLabel = 'Выбрать ' + f.name
      tick.addEventListener('change', () => {
        summary.textContent =
          'Найдено ' +
          filtered.length +
          ' из ' +
          files.length +
          ' · Выбрано ' +
          selected.size
      })
      const size = (f.size / 1048576).toFixed(2) + ' МиБ'
      const row = box(
        'fileRow' + (activeFile(f) ? ' selected' : ''),
        check,
        tool(
          'play',
          'Прослушать ' + f.name,
          () => {
            activate()
            audio.pause()
            return monitor.play()
          },
          'mini round',
        ),
        btn(f.name, activate, 'bare'),
        small(f.analysis.frames ? clock(f.analysis.frames / 48000) : 'Анализ…'),
        small(f.analysis.lufs?.toFixed(1) ?? '—'),
        small(size),
        small(f.used.join(', ') || '—'),
      )
      list.append(row)
      if (!activeFile(f)) continue
      if (!monitor.src.endsWith(mediaURL(f))) monitor.src = mediaURL(f)
      info.replaceChildren(
        line(
          title(f.name),
          btn('Переименовать', () => {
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
          link('Скачать', mediaURL(f)),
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
        small([f.storage, size, ...f.used].join(' · ')),
        monitor,
        audition(monitor, f, () => monitor.play()),
        small('Прослушивание в браузере · без передачи в AES67'),
      )
    }
  }
  search.placeholder = 'Имя файла или плеера'
  search.oninput = draw
  draw()
  heading().append(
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
            for (const id of ids) for (const f of picked) addFile(player(id), f)
            selected.clear()
            dialog.close()
            nav('Плееры')
          },
          'primary',
        ),
      )
    }),
    btn('Назначить сообщения', () => nav('Сообщения')),
  )
  body.append(
    box(
      'split library',
      side,
      card(box('line filters', search, format, sort), uses, list, summary),
    ),
    info,
  )
}
function sectionTabs(items, initial = 0, vertical = false) {
  const bar = box(vertical ? 'stack menu' : 'line tabs')
  const select = (i) => {
    items.forEach(([, parts], index) => {
      for (const part of parts) part.hidden = i !== index
      bar.children[index].classList.toggle('on', i === index)
      bar.children[index].setAttribute('aria-pressed', i === index)
    })
  }
  items.forEach(([name, , icon], i) => {
    const b = btn(name, () => select(i))
    if (icon !== undefined) b.prepend(glyph(icon))
    bar.append(b)
  })
  select(initial)
  return bar
}
function mqttPreview(list) {
  const rows = box('stack mqttRows')
  const brokers = list.length
    ? list
    : [{ prefix: 'aes67', client: 'Без подключения' }]
  const connection = select(
    brokers.map((b, i) => [i, b.client]),
    0,
    draw,
  )
  let kind = 'player'
  const typeBar = box(
    'line tabs',
    ...[
      ['player', 'Плеер', 1],
      ['group', 'Группа', 'common'],
      ['output', 'Выход', 4],
    ].map(([id, name, icon]) => {
      const tab = btn(name, () => {
        kind = id
        draw(true)
      })
      tab.dataset.kind = id
      tab.prepend(glyph(icon))
      return tab
    }),
  )
  const address = el('select'),
    action = el('select'),
    extra = box('line')
  const topic = el('code'),
    payload = el('code'),
    topics = box('stack')
  const copy = (x) =>
    btn(
      'Копировать',
      async () => {
        await navigator.clipboard.writeText(x.textContent)
        note('Скопировано')
      },
      'compact',
    )
  function draw(reset = false) {
    const b = brokers[connection.value],
      base = b.prefix + '/' + active.installationId + '/v2/'
    const out = kind === 'output',
      group = kind === 'group'
    for (const tab of typeBar.children) {
      tab.classList.toggle('on', tab.dataset.kind === kind)
      tab.setAttribute('aria-pressed', tab.dataset.kind === kind)
    }
    if (reset) {
      const entries = out
        ? active.outputs.map((o, i) => [i + 1, o.name])
        : (group ? active.groups : active.players).map((p) => [p.id, p.name])
      address.replaceChildren(
        ...entries.map(([id, name]) => new Option(id + ' · ' + name, id)),
      )
      const ops = [
        ['gainDb', 'Уровень'],
        ['mute', 'Отключить звук'],
      ]
      if (!out)
        ops.unshift(
          ['play', 'Пуск'],
          ['track', 'Запустить сообщение'],
          ['pause', 'Пауза'],
          ['resume', 'Продолжить'],
          ['stop', 'Стоп'],
        )
      action.replaceChildren(...ops.map(([k, n]) => new Option(n, k)))
    }
    const id = Number(address.value),
      op = action.value
    const ps = out
      ? []
      : group
        ? active.players.filter((p) =>
            active.groups.find((g) => g.id === id)?.players.includes(p.id),
          )
        : active.players.filter((p) => p.id === id)
    topic.textContent = id
      ? base + kind + '/' + id + '/cmd/' + (op === 'track' ? 'play' : op)
      : 'Нет адресатов'
    const message = select(
      active.messages.map((m) => [m.id, m.name]),
      '',
      update,
    )
    const gain = num(-12, update, -80, out ? 0 : 12, 0.1)
    const mute = select(
      [
        ['1', 'Заглушить'],
        ['0', 'Включить звук'],
      ],
      '1',
      update,
    )
    function update() {
      const tid = Number(message.value)
      payload.textContent =
        op === 'gainDb'
          ? gain.value
          : op === 'track'
            ? tid
              ? JSON.stringify({ track: tid })
              : 'Нет сообщений'
            : op === 'mute'
              ? mute.value
              : '1'
      const destination = address.selectedOptions[0]?.text || 'Нет адресатов'
      rows.replaceChildren(
        title((group ? 'Состав группы · ' : 'Адресат · ') + destination),
      )
      if (out)
        rows.append(
          small(
            b.players
              ? 'Нет доступа к выходам'
              : !b.commands
                ? 'Команды отключены'
                : 'Управление выходом разрешено',
          ),
        )
      if (
        group &&
        (!ps.length ||
          ps.length > 16 ||
          ps.some(
            (p) =>
              !p.tracks.length ||
              (b.players && !b.players.includes(p.id)) ||
              (op === 'track' && !p.tracks.some((t) => t.id === tid)),
          ))
      )
        rows.append(
          el(
            'strong',
            'warn',
            'Команда будет отклонена для всей группы. Проверьте состав, права и назначения.',
          ),
        )
      if (ps.length)
        rows.append(
          box(
            'row columns',
            small('Плеер'),
            small('Записи'),
            small('Выходы'),
            small('Проверка'),
          ),
        )
      topics.replaceChildren(title('Ожидаемое состояние'))
      for (const p of ps) {
        const t = p.tracks.find((t) => t.id === tid)
        const allowed = !b.players || b.players.includes(p.id)
        const outputs = active.routes
          .filter((r) => r.player === p.id && !r.mute)
          .map((r) => 'CH' + r.output)
        rows.append(
          box(
            'row',
            text(label(p)),
            text(
              op === 'track'
                ? fileOf(t)?.name || 'Нет назначения'
                : p.tracks.length + ' записей',
            ),
            text(outputs.join(' · ') || 'Нет выхода'),
            small(
              !allowed
                ? 'Нет доступа'
                : !b.commands
                  ? 'Команды отключены'
                  : !p.tracks.length
                    ? 'Плеер пуст'
                    : op === 'track' && !t
                      ? 'Нет трека · команда отклоняется'
                      : 'В составе',
            ),
          ),
        )
        const root = base + 'player/' + p.id + '/state/'
        const field = op === 'mute' || op === 'gainDb' ? op : 'status'
        topics.append(
          line(
            badge('OUT'),
            el('code', '', root + field),
            small(
              b.states && allowed
                ? 'Публикация включена'
                : 'Публикация отключена',
            ),
          ),
        )
        if (op === 'track')
          topics.append(
            line(
              badge('OUT'),
              el('code', '', root + 'track'),
              small('ID ' + tid),
            ),
          )
      }
      if (!ps.length)
        topics.append(
          small('Состояние плеера для этого адресата не публикуется.'),
        )
    }
    extra.replaceChildren(
      op === 'track'
        ? message
        : op === 'gainDb'
          ? gain
          : op === 'mute'
            ? mute
            : small('QoS 1 · Retain выкл.'),
    )
    update()
  }
  address.onchange = action.onchange = () => draw()
  draw(true)
  return stack(
    line(
      small('Подключение'),
      connection,
      small('Предпросмотр без отправки в MQTT'),
    ),
    card(
      line(title('Проверка команды'), typeBar),
      box(
        'fields',
        field('Адресат', address),
        field('Действие', action),
        field('Параметры', extra),
      ),
      box(
        'row',
        small('Топик'),
        topic,
        copy(topic),
        small('Payload'),
        payload,
        copy(payload),
      ),
    ),
    card(rows),
    card(topics),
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
  if (!grid.isConnected) return
  const preview = mqttPreview(list),
    logs = card(title('Журнал MQTT')),
    tools = grid.previousElementSibling
  body.append(preview, logs)
  heading().append(
    sectionTabs([
      ['Команды', [preview]],
      ['Подключения', [tools, grid]],
      ['Журнал', [logs]],
    ]),
  )
  const rows = box('stack')
  function history() {
    rows.replaceChildren()
    const entries = list[picker?.value || 0]?.journal || []
    if (!entries.length)
      rows.append(small('Нет зарегистрированных событий MQTT'))
    for (const entry of [...entries].reverse())
      rows.append(
        box(
          'row',
          small(new Date(entry.time * 1000).toLocaleTimeString()),
          text(entry.client),
          small(entry.type),
        ),
      )
  }
  const picker = list.length
    ? select(
        list.map((b, i) => [i, b.client]),
        0,
        history,
      )
    : null
  if (picker) logs.append(picker)
  logs.append(rows)
  history()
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
  delete cfg.journal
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
  const units = ['Аудиодвижок', 'AES67', 'PTP'].map((n) => card(title(n)))
  units.forEach((u, i) => u.firstChild.prepend(glyph(['equal', 6, 7][i])))
  const grid = box('grid units', ...units)
  const banner = card(title('Ожидание данных'))
  const canvas = el('canvas', 'cycle')
  canvas.width = 1200
  canvas.height = 180
  const chart = card(
    line(
      title('Аудиоцикл · мкс'),
      el('span', 'good', 'Рендер'),
      el('span', 'ice', 'Пробуждение'),
      small('Последняя минута'),
    ),
    canvas,
  )
  banner.className = 'banner line'
  body.append(banner)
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
    const idx = ['ptp', 'gmChanges', 'jitter'].includes(k)
      ? 2
      : ['rtp', 'packetRate', 'rtpGaps', 'rtpTimestamps'].includes(k)
        ? 1
        : 0
    units[idx].append(box('row', text(t), val))
  }
  body.append(
    grid,
    chart,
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
  const actions = result.previousElementSibling
  const pages = sectionTabs([
    ['Монитор', [grid, chart, banner]],
    ['Готовность', [actions, result]],
    ['Журнал', [events.parentNode]],
  ])
  heading().append(pages)
  banner.append(btn('Готовность →', () => pages.children[1].click()))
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
    device = card(title('Сетевые интерфейсы'))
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
          let restoring = false
          const backup = el('input')
          backup.type = 'file'
          backup.accept = '.json,application/json'
          backup.onchange = async () => {
            const file = backup.files[0]
            area.value = ''
            restoring = true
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
              let parsed
              try {
                parsed = JSON.parse(area.value)
              } catch {
                return note('Проверьте формат JSON')
              }
              const params = '?revision=' + rev + '&version=' + version
              adopt(
                await (restoring
                  ? post('backup/restore' + params, parsed)
                  : api('draft' + params, 'PUT', parsed)),
              )
              dialog.close()
              render()
            }),
          )
        }),
      ),
    ),
  )
  const group = body.lastChild
  const [network, disks, admin, logins, keys, backup] = group.children
  const system = card(
    title('Устройство'),
    line(small('Установка'), text(active.installationId)),
    line(small('Рабочая редакция'), text(String(rev))),
    line(small('Черновик'), text(String(version))),
  )
  const audioInfo = card(
    title('AES67 и PTP'),
    small('Текущее состояние передатчика'),
    ...['ptp', 'rtp', 'packetRate', 'gmChanges'].map((k, i) => {
      const v = small('—')
      v.dataset.metric = k
      return box(
        'row',
        text(
          [
            'Синхронизация',
            'Передача RTP',
            'Пакетов в секунду',
            'Смены ведущих часов',
          ][i],
        ),
        v,
      )
    }),
    btn('Диагностика', () => nav('Диагностика')),
  )
  const service = card(
    title('Обслуживание'),
    btn('Открыть диагностику', () => nav('Диагностика')),
    link('Экспорт ZIP', '/api/v2/diagnostics/export'),
  )
  group.className = 'stack'
  group.append(system, audioInfo, service)
  const menu = sectionTabs(
    [
      ['Устройство', [system], 0],
      ['Сеть', [network], 6],
      ['AES67 и PTP', [audioInfo], 4],
      ['Хранение', [disks], 5],
      ['Доступ и API', [admin, logins, keys], 1],
      ['Копии и версии', [backup], 3],
      ['Обслуживание', [service], 8],
    ],
    1,
    true,
  )
  menu.setAttribute('aria-label', 'Параметры')
  body.append(box('split preferences', menu, group))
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
    const host = await api('device')
    if (!device.isConnected) return
    const adapters = host.audioInterfaces ?? []
    function openHost(action) {
      const root = box('stack')
      modal(action ? actions[action] : 'Аудиоинтерфейс', root)
      unmountHost = hostDialog(
        root,
        post,
        (message) => {
          dialog.close()
          note(message)
          render()
        },
        action,
        adapters,
      )
    }
    system.append(
      line(
        small('Температура процессора'),
        text(
          host.temperatureC == null
            ? 'Нет данных'
            : host.temperatureC.toFixed(1) + ' °C',
        ),
      ),
    )
    device.append(
      box(
        'grid',
        ...host.interfaces.map((name) => {
          const link = host.links?.[name]
          const speed =
            link?.speedMbps > 0 ? ' · ' + link.speedMbps + ' Мбит/с' : ''
          return card(
            line(glyph(6), title(name)),
            small(
              link?.carrier == null
                ? 'Нет данных'
                : link.carrier
                  ? 'Есть связь' + speed
                  : 'Нет связи',
            ),
          )
        }),
      ),
    )
    if (host.pending)
      device.append(small('Сетевой профиль ожидает подтверждения'))
    else if (adapters.length)
      device.append(btn('Новый аудиопрофиль', () => openHost(null)))
    else device.append(small('Изменение сети отключено на устройстве'))
    storage.append(title('USB'))
    if (!host.usb?.length)
      storage.append(small(host.usb ? 'Нет накопителей' : 'Нет данных'))
    for (const disk of host.usb ?? []) {
      storage.append(
        line(
          text(disk.name),
          small((disk.size / 1073741824).toFixed(2) + ' ГиБ'),
          small(disk.uuid || 'Нет UUID'),
          small(
            disk.mountpoints?.some(Boolean) ? 'Подключён' : 'Не смонтирован',
          ),
        ),
      )
    }
    for (const action of host.actions ?? []) {
      if (!Object.hasOwn(actions, action)) continue
      const trigger = btn(actions[action], () => openHost(action), 'remove')
      trigger.disabled = host.pending
      const section = action === 'eject-usb' ? storage : service
      section.append(trigger)
    }
  } catch {
    device.append(small('Host Agent недоступен. Управление сетью отключено.'))
  }
}
const pageViews = [
  overview,
  players,
  messages,
  matrix,
  outputs,
  library,
  brokers,
  diagnostics,
  settings,
]
async function enter(session) {
  csrf = session.csrf
  await reload()
  if (!csrf || session.csrf !== csrf) return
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
