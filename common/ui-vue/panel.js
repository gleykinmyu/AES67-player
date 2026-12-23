import { differences } from './Show'
import { createApi } from './Api'
import { outputs as showOutputs } from './Outputs'
import { settings as showSettings } from './Settings'
import { mqttPreview } from './MqttPreview'
import { library as showLibrary } from './Library'
import { messages as showMessages } from './Messages'
import { overview as showOverview } from './Overview'
import { diagnostics as showDiagnostics } from './Diagnostics'
import { mountPlayer } from './PlayerCard'
import { createPlayer, editGroup, editRoute, pickFiles } from './Editors'
import { brokerDialog, brokerList } from './Brokers'
import { useDraft } from './Draft'
import { actions, hostDialog } from './Host'
import { mountShell } from './Shell'
import { mountMatrix, matrixAddress } from './Routing'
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
let unmountMatrix, routeForm, unmountBrokers, unmountPlayer, unmountPage
function pageRoot() {
  const root = box('pageView')
  root.style.display = 'contents'
  body.append(root)
  return root
}
let page = pages[0],
  csrf,
  files = [],
  state = {},
  toastTimer
let pid = 0,
  mid = 0,
  scope = [],
  intersection = false,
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
  BATCH: 'Выберите от 1 до 64 плееров',
  RESOURCES: 'Недостаточно ресурсов для одновременного запуска всех плееров',
  FULL: 'Очередь команд заполнена. Повторите позже',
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
const player = (id, d = draft.doc) => d.players.find((p) => p.id === id)
const members = (id, d = draft.doc) =>
  d.groups.filter((g) => g.players.includes(id))
function notifyChange() {
  Object.assign(ui.changes, {
    revision: draft.rev,
    version: draft.version,
    dirty: dirty(),
    changed: changed(),
    pending: draft.pending,
  })
  const refresh = body.querySelector('.refresh')
  if (refresh) refresh.disabled = draft.pending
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
let unmountDialog
dialog.onclose = () => {
  unmountDialog?.()
  unmountDialog = undefined
  document.body.append($('#toast'))
  content.replaceChildren()
}
window.onunhandledrejection = (e) => {
  e.preventDefault()
  note(e.reason?.message || 'Ошибка операции')
}
let preserveDraft = false
let confirmedEngine, synchronizing, retryAt = 0
function coherent() {
  return state.engine && state.engine === confirmedEngine &&
    state.revision === draft.activeRev
}
const { api, post, command, busy, confirmCommands } = createApi({
  csrf: () => csrf,
  expire: () => logout(true),
  revision: () => coherent() ? draft.activeRev : undefined,
  errors,
  repaint: () => { if (csrf && draft.active) meters() },
})
function logout(expired = false) {
  if (csrf) preserveDraft = expired && dirty()
  confirmedEngine = undefined
  confirmCommands(true)
  cancelDraft()
  unmountPage?.()
  unmountPage = undefined
  unmountPlayer?.()
  unmountPlayer = undefined
  unmountBrokers?.()
  unmountBrokers = undefined
  routeForm?.dispose()
  routeForm = undefined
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
  Object.assign(fileFilters, { folder: '', batch: undefined, storage: '', use: '', key: '' })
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
  const transition = state.engine !== snapshot.engine || state.error !== snapshot.error
  state = snapshot
  if (!snapshot.engine) confirmedEngine = undefined
  if (transition) window.dispatchEvent(new Event('runtime-change'))
  if (coherent()) confirmCommands()
  else if (snapshot.engine && !draft.pending && !synchronizing && performance.now() >= retryAt) {
    const current = () =>
      state.engine === snapshot.engine && state.revision === snapshot.revision
    synchronizing = synchronize(snapshot.revision, current)
      .then((ok) => {
        if (!ok || !current() || !csrf) return
        confirmedEngine = snapshot.engine
        if (page === 'Обзор') render()
        else meters()
      })
      .catch((e) => {
        retryAt = performance.now() + 1500
        if (csrf) note(e.message)
      })
      .finally(() => { synchronizing = undefined })
  }
  meters()
}, () => logout(true), () => api('auth/session', 'GET', undefined, undefined, AbortSignal.timeout(3000)))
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
  const verified = coherent()
  const s = verified ? state : {}
  const notice = $('#syncNotice')
  if (notice) {
    notice.hidden = !!verified
    if (!verified) notice.textContent = 'Состояние и маршруты не подтверждены · ' +
      (state.engine ? 'сверяем редакцию № ' + state.revision : 'ожидаем связь')
  }
  const desk = body.querySelector('.desk')
  if (desk) desk.hidden = !verified
  const batch = body.querySelector('.batch')
  if (batch) batch.hidden = !verified
  const set = (a, t) => {
    if (a && a.textContent !== t) a.textContent = t
  }
  for (const a of document.querySelectorAll('[data-voice]')) {
    const v = s.players?.[a.dataset.voice]
    syncGain(a, v)
    a.classList.toggle('live', v?.status === 'playing')
    a.refresh(v, set, busy(+a.dataset.voice))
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
    const chosen = filtered(draft.active)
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
  const matching = !ui.changes.changed && draft.rev === draft.activeRev
  for (const b of document.querySelectorAll('[data-player-status]'))
    set(b, matching ? statusName(s.players?.[b.dataset.playerStatus]?.status) : 'Проект')
  const originLabel = $('#slotOrigin')
  if (originLabel) {
    const source = draft.origins[pid]
    set(originLabel, source
      ? 'Последний импорт · ' + (source.name || 'без имени') +
        ' · № ' + source.revision + (source.modified ? ' · изменено локально' : '')
      : 'Нет данных об импорте')
  }
  const applied = $('#appliedRoutes')
  if (applied) {
    const players = page === 'Плееры'
      ? draft.active.players.filter((p) => p.id === pid)
      : draft.active.players.filter((p) => s.players?.[p.id]?.status === 'playing')
    set(applied, !verified ? '' : 'Активная редакция № ' + draft.activeRev + ' · ' +
      (players.map((p) => {
        const channels = draft.active.routes.filter((r) => r.player === p.id && !r.mute)
          .map((r) => 'CH' + r.output)
        return label(p) + ' · ' + statusName(s.players?.[p.id]?.status) +
          ' → ' + (channels.join(' · ') || 'Нет выходов')
      }).join(' / ') || (page === 'Плееры' ? 'Плеера нет' : 'Нет играющих плееров')))
  }
  for (const a of document.querySelectorAll('[data-meter]')) {
    const [kind, id] = a.dataset.meter.split(':'),
      out = s.outputs?.[id]
    const x = kind === 'p' ? s.players?.[id]?.meter?.peak : out?.[kind]?.peak
    a.value = db(x)
    if (a.parentElement.classList.contains('out'))
      set(a.nextSibling, x == null ? '—' : x ? Math.round(db(x)) : '−∞')
    const label = draft.active.outputs[id]?.name
    if (kind === 'post') a.ariaLabel = 'CH' + (+id + 1) + ' ' + label
    a.title =
      (kind === 'post' ? label + ' · ' : '') +
      (x == null ? 'Нет данных' : x ? a.value.toFixed(1) + ' дБFS' : '−∞')
  }
  $('#aes67-outputs')?.update(verified ? s.outputs : null)
  for (const a of document.querySelectorAll('[data-metric]'))
    set(a, metricLabel(a.dataset.metric, s[a.dataset.metric]))
  for (const a of document.querySelectorAll('[data-duck]')) {
    const r = matching && s.routes?.find(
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
const {
  draft,
  dirty,
  changed,
  synchronize,
  reload,
  persist,
  replace,
  restore,
  discard,
  idFor,
  scheduleDraft,
  cancelDraft,
} = useDraft({
  api,
  session: () => csrf,
  loading(items, installation) {
    files = items
    scope = scope.filter((i) => installation.groups.some((g) => g.id === i))
    $('#identity').textContent = installation.installationId
  },
  blocked: () => dialog.open || !!body.querySelector('.inlineRoute .fields'),
  notify: note,
  refresh: render,
  invalidate: notifyChange,
})
$('#save').onclick = () => persist(false)
$('#apply').onclick = () => persist(true)
$('#restore').onclick = restore
$('#discard').onclick = discard
function edit(fn) {
  fn()
  render()
}
function mutate(fn) {
  fn()
  notifyChange()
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
  if (!draft.doc) return
  ui.current.value = page
  unmountPage?.()
  unmountPage = undefined
  unmountPlayer?.()
  unmountPlayer = undefined
  unmountBrokers?.()
  unmountBrokers = undefined
  routeForm?.dispose()
  routeForm = undefined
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
  const notice = el('div', 'warn')
  notice.id = 'syncNotice'
  notice.setAttribute('role', 'status')
  heading().after(notice)
  if (page === 'Матрица' || page === 'Плееры') {
    const applied = small('')
    applied.id = 'appliedRoutes'
    heading().after(line(badge('Черновик'), applied))
  }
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
  const shown = filtered(draft.active)
  heading().insertBefore(scopeBar(draft.active), heading().lastChild)
  function open(p, t) {
    const msg = p.role === 'messages'
    scope = []
    intersection = false
    if (!player(p.id)) return note('Плеера нет в черновике')
    pid = p.id
    if (msg && t) {
      target = pid
      mid = t.id
      messageFilters = { query: '', kind: '', category: '' }
      perPlayer = false
      nav('Сообщения')
    } else {
      nav('Плееры')
      if (t) body.querySelector('[data-edit-track="' + t.id + '"]')?.click()
    }
  }

  unmountPage = showOverview(pageRoot(), draft.active, shown, scope, {
    open,
    paths,
    go: nav,
    note,
    command,
    level,
    swap,
    status: statusName,
    time: clock,
    state: (id) => state.players?.[id],
    label: (p, t) => trackLabel(p, t, draft.active),
  })
}
function showEditor(title, mount) {
  const root = box('stack')
  modal(title, root)
  unmountDialog = mount(root)
}
function groupEditor(g) {
  showEditor(g ? 'Группа G' + g.id : 'Новая группа', (root) =>
    editGroup(
      root,
      draft.doc,
      g,
      (name, players) => {
        if (g) Object.assign(g, { name, players })
        else draft.doc.groups.push({ id: idFor('groups'), name, players })
        dialog.close()
        render()
      },
      () => {
        draft.doc.groups = draft.doc.groups.filter((item) => item !== g)
        scope = scope.filter((id) => id !== g.id)
        dialog.close()
        render()
      },
    ),
  )
}
function newPlayer(copy) {
  showEditor(copy ? 'Копия плеера' : 'Новый плеер', (root) =>
    createPlayer(root, copy, (p) => {
      pid = idFor('players')
      scope = []
      draft.doc.players.push({ ...p, id: pid })
      dialog.close()
      nav('Плееры')
    }),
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
  showEditor('Добавить треки', (root) =>
    pickFiles(root, files, (ids) => {
      for (const i of ids) addFile(p, files[i])
      dialog.close()
      render()
    }),
  )
}
function players() {
  body.append(
    line(
      btn('+ Плеер', () => newPlayer(), 'primary'),
      btn('+ Группа', () => groupEditor()),
      ...draft.doc.groups.map((g) =>
        btn('G' + g.id + ' · ' + g.name + ' ✎', () => groupEditor(g)),
      ),
    ),
    scopeBar(draft.doc),
  )
  const tools = body.children[1]
  heading().append(...Array.from(tools.children).slice(0, 2))
  tools.classList.add('groups')
  body.children[2].append(tools)
  const list = filtered(draft.doc)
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
  const center = card()
  body.append(box('split editor', side, center))
  unmountPlayer = mountPlayer(center, draft.doc, p, {
    notifyChange,
    refresh: render,
    copy: () => newPlayer(p),
    pick: () => filePicker(p),
    label: (t) => trackLabel(p, t, draft.doc),
    fileName: (t) => fileOf(t)?.name || 'Файл недоступен',
    note,
    icon: { pen: paths.pen, settings: pict[8] },
    rename: (name) =>
      (side.querySelector('.on strong').textContent =
        name + (p.protected ? ' · 🔒' : '')),
  })
  matrix(true)
}
let messageFilters = { query: '', kind: '', category: '' }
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
  const players = draft.doc.players.filter((p) => p.role === 'messages')
  if (!players.some((p) => p.id === target)) target = players[0]?.id || 0
  if (!draft.doc.messages.some((m) => m.id === mid))
    mid = draft.doc.messages[0]?.id || 0
  audio.pause()
  audio.ontimeupdate = audio.onplaying = audio.onloadedmetadata = null
  audio.removeAttribute('src')
  audio.load()
  preview = 0
  const track = player(target)?.tracks.find((t) => t.id === mid)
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

  unmountPage = showMessages(
    pageRoot(),
    heading(),
    draft.doc,
    draft.active,
    mid,
    target,
    perPlayer,
    messageFilters,
    [...assign],
    {
      note,
      command,
      paths,
      files,
      label,
      fileOf,
      clock,
      changed,
      notify: notifyChange,
      addFile,
      edit,
      play,
      showEditor,
      close: () => dialog.close(),
      library: () => nav('Файлы'),
      choose(id, p, live) {
        mid = id
        target = p
        perPlayer = live
        render()
      },
      assign: (ids) => (assign = new Set(ids)),
      audition(f) {
        const bar = el('progress')
        bar.id = 'transport'
        return audition(audio, f, play, bar)
      },
      create() {
        mid = idFor('messages')
        draft.doc.messages.push({
          id: mid,
          name: 'Сообщение ' + mid,
          category: null,
          favorite: false,
        })
        messageFilters = { query: '', kind: '', category: '' }
        render()
        $('.messageName').closest('details').open = true
        $('.messageName').select()
      },
    },
  )
}
function updateTransport() {
  const v = coherent() && state.players?.[target],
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
    return draft.doc.routes.find((r) => r.player === id && r.output === n)
  }
  function triggers(r) {
    return draft.doc.players.filter(
      (p) =>
        p.role === 'messages' &&
        (r.trigger === 'MANUAL'
          ? r.sources.includes(p.id)
          : routeFor(p.id, r.output)),
    )
  }
  let selectedRoute
  // Ask before any navigation or replacement of the isolated route form.
  // Emergency stop and in-form save/cancel must always remain available.
  document.addEventListener('click', (e) => {
    const target = e.target.closest('button, .filters label, .editor select')
    if (!target || !routeForm?.dirty() ||
        target.closest('.inlineRoute, #panic, dialog, .matrixSearch')) return
    if (!confirm('Сбросить изменения маршрута? Чтобы сохранить их, нажмите «Отмена», затем «Готово» в редакторе маршрута.')) {
      e.preventDefault()
      e.stopImmediatePropagation()
    }
  }, true)
  function routeEditor(p, n, root) {
    routeForm?.dispose()
    const table = body.querySelector('.routingGrid')
    const { scrollTop, scrollLeft } = table
    const pageTop = window.scrollY
    routeForm = editRoute(root, draft.doc, p, n, () => {
      render()
      const grid = body.querySelector('.routingGrid')
      grid.scrollTo(scrollLeft, scrollTop)
      grid.querySelector('[data-cell="' + p.id + ':' + n + '"]')?.focus({ preventScroll: true })
      window.scrollTo(0, pageTop)
    })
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
          () =>
            edit(() => draft.doc.routes.splice(draft.doc.routes.indexOf(r), 1)),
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
            draft.doc.players.length +
            '   Выходы · ' +
            draft.doc.outputs.length,
        ),
        heading().lastChild,
      )
      body.append(scopeBar(draft.doc))
    }
    const table = box('scroll routingGrid')
    const rules = box('stack rules')
    const affected = new Set()
    const inline = box('stack inlineRoute')
    const voices = filtered(draft.doc)
    const currentRoute = draft.doc.routes.find(
      (r) =>
        voices.some((p) => p.id === r.player) && (!compact || r.player === pid),
    )
    const selected = voices.some((p) => p.id === selectedRoute?.player)
      ? selectedRoute
      : currentRoute
    const { choose, unmount } = mountMatrix(
      table,
      voices,
      draft.doc.outputs,
      draft.doc.routes,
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
        draft.doc.outputs.forEach((o, i) => {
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
    const search = matrixAddress(table, voices, draft.doc.outputs)
    search.classList.add('matrixSearch')
    const tableCard = card(
      compact &&
        line(
          title('Маршрутизация'),
          btn('Матрица →', () => nav('Матрица')),
        ),
      box(
        'layout',
        stack(
          search,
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
  unmountPage = showOutputs(
    pageRoot(),
    heading(),
    draft.doc.outputs,
    draft.active.outputs,
    liveOutput,
    outputIndex,
    {
      mixer: buildMixer,
      select: (i) => (outputIndex = i),
      mode: (v) => {
        liveOutput = v
        render()
      },
      notify: notifyChange,
      render,
      api,
      note,
      command,
      showEditor,
      close: () => dialog.close(),
    },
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
  const ids = new Set(filtered(draft.active).map((p) => p.id))
  const all = checks(
    draft.active.players.map((p) => [p.id, label(p)]),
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
      ...draft.active.groups.map((g) =>
        btn('+ ' + g.name, () => {
          for (const i of g.players) ids.add(i)
          all
            .querySelectorAll('input')
            .forEach(
              (a, i) => (a.checked = ids.has(draft.active.players[i].id)),
            )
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
  if (!coherent()) return note('Дождитесь подтверждения активной редакции')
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
  if (r.revision !== draft.activeRev || !coherent()) return note(errors.STALE)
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
    const before = player(p.id, draft.active),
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
          p.groups.map((i) => 'G' + i + ' ' +
            (draft.active.groups.find((g) => g.id === i)?.name || '')).join(', '),
      ),
      ...(before ? differences(before, after, (t) => fileOf(t)?.name)
        .map((diff) => el('span', 'warn', diff)) : []),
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
        if (!coherent() || r.revision !== draft.activeRev || changed() || dirty())
          return note(errors.STALE)
        await post('shows/recall', {
          ticket: r.ticket, players: [...ids], sourceName: file.name,
        })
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
const fileFilters = { storage: '', use: '', sort: 'name', key: '' }
function library() {
  unmountPage = showLibrary(
    pageRoot(),
    heading(),
    files,
    draft.doc.players,
    selected,
    fileFilters,
    {
      api,
      note,
      refresh: refreshFiles,
      nav,
      audition,
      showEditor,
      close: () => dialog.close(),
      label,
      addFile,
      mediaURL,
      clock,
      playIcon: paths.play,
    },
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
async function brokers() {
  const grid = box('grid')
  const tools = line(btn('+ Подключение', () => openBroker(), 'primary'))
  const logs = card()
  const message = small('Получение списка подключений…')
  body.append(message)
  const fetchList = () => api('mqtt')
  let list
  try {
    list = await fetchList()
  } catch (e) {
    if (message.isConnected)
      message.replaceWith(
        card(
          title('Подключения MQTT'),
          text(e.message),
          btn('Повторить', render),
        ),
      )
    return
  }
  if (!message.isConnected) return
  message.remove()
  const preview = box('stack')
  body.append(preview, tools, grid, logs)
  unmountPage = mqttPreview(
    preview,
    draft.active,
    list,
    { player: pict[1], group: paths.common, output: pict[4] },
    note,
    label,
    fileOf,
  )
  heading().append(
    sectionTabs([
      ['Команды', [preview]],
      ['Подключения', [tools, grid]],
      ['Журнал', [logs]],
    ]),
  )
  function openBroker(b) {
    showEditor('Брокер MQTT', (root) =>
      brokerDialog(root, draft.active, b, async (client, password, config) => {
        if (!b && list.some((x) => x.client === client))
          throw Error('Этот Client ID уже используется')
        await api('mqtt/' + encodeURIComponent(client), 'PUT', {
          credentials: { password },
          config,
        })
        if (!root.isConnected) return
        dialog.close()
        render()
      }),
    )
  }
  unmountBrokers = brokerList(
    grid,
    logs,
    draft.active.installationId,
    list,
    openBroker,
    fetchList,
  )
}
function diagnostics() {
  unmountPage = showDiagnostics(
    pageRoot(),
    heading(),
    [paths.equal, pict[6], pict[7]],
    api,
    note,
  )
}
function settings() {
  unmountPage = showSettings(
    pageRoot(),
    pict,
    draft.active,
    draft.doc,
    draft.rev,
    draft.version,
    {
      api,
      note,
      nav,
      logout,
      replace,
      close: () => dialog.close(),
      render,
      showEditor,
      label,
      showToken(secret) {
        const a = input(secret, () => {})
        a.readOnly = true
        modal('Скопируйте токен', a)
        a.select()
      },
      openHost(action, adapters) {
        showEditor(action ? actions[action] : 'Аудиоинтерфейс', (root) =>
          hostDialog(
            root,
            post,
            (message) => {
              dialog.close()
              note(message)
              render()
            },
            action,
            adapters,
          ),
        )
      },
    },
  )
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
  await reload(preserveDraft)
  preserveDraft = false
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
  if (routeForm?.dirty() || (draft.doc && (csrf || preserveDraft) && dirty())) {
    e.preventDefault()
    e.returnValue = ''
  }
})
api('auth/session').then(enter).catch(logout)
