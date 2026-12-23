// Strip geometry, fader law and markup from docs/prototype/player-panel.html.
const curve = [0, 3, 6, 12, 18, 24, 36, 48, 60, 80]
const labels = curve
  .map(
    (n, j) =>
      '<span style="top:' +
      (j * 100) / 9 +
      '%">' +
      (n ? '−' + n : '0') +
      '</span>',
  )
  .join('')
const ticks = curve
  .map((n, j) => '<i style="top:' + (j * 100) / 9 + '%"></i>')
  .join('')
const pos = (v) => {
  let a = Math.max(0, Math.min(80, -v)),
    j = curve.findIndex((n) => n >= a)
  return j <= 0
    ? 0
    : ((j - 1 + (a - curve[j - 1]) / (curve[j] - curve[j - 1])) * 100) / 9
}
const db = (p) => {
  let x = (900 - p) / 100,
    j = Math.min(8, Math.floor(x))
  return -Math.round((curve[j] + (x - j) * (curve[j + 1] - curve[j])) * 10) / 10
}
const fmt = (v) =>
  Number.isFinite(v)
    ? (v <= -0.05 ? '−' : v >= 0.05 ? '+' : '') +
      Math.abs(v).toFixed(1).replace('.', ',')
    : '−∞'
const layout = `<div class="app"> <div class="row bank"><button data-act="first">CH1 – CH4</button><button data-act="second">CH5 – CH8</button></div>
 <div class="strips" aria-label="Фейдеры выходов"></div>
 <div class="row legend">
  <span><strong class="mint">↑ Пик</strong> на выходе, дБFS</span>
  <span><strong class="warm">↓ GR</strong> ослабление, 0–12 дБ</span>
  <span><i class="dot mint"></i>LIM включён</span>
  <span><i class="dot warm"></i>Ограничивает</span>
  <span>Bypass · в обход</span>
 </div>
 <section class="inspector" aria-label="Лимитер выбранного выхода">
  <div class="row inspectHead">
   <h3 aria-live="polite"><span class="id"></span><span class="name"></span> · Лимитер</h3>
   <span class="status"></span>
  </div>
  <div class="params">
   <div>
    <div class="row ceilingRow"><label for="aes67-ceiling">Потолок лимитера</label><span class="ceilingValue"></span></div>
    <div class="slider note"><span>−24</span><input id="aes67-ceiling" type="range" min="-24" max="0" step="0.1"><span>0</span></div>
   </div>
   <div class="flow note">
    <div>До фейдера<b class="pre"></b></div><i>→</i>
    <div>До лимитера<b class="post"></b></div><i>→</i>
    <div>Выход, дБFS<b class="out"></b></div>
   </div>
  </div>
  <div class="row note foot"><span>Атака 5 мс</span><span>Удержание 5 мс</span><span>Восстановление 100 мс</span><span>Фиксация пика 2 с</span></div>
 <div class="row extras"><small class="pending">Лимитер изменён в черновике. Показания из эфира.</small><button class="rename">Имя выхода</button><button class="test">Тест выхода</button></div></section>
</div>`
function stripMarkup(id) {
  const label = id
  return (
    '<button class="channel" aria-label="Выбрать ' +
    label +
    '"><small>' +
    id +
    '</small></button>' +
    '<div class="display"><div>Пик<b class="peak"></b></div><div>GR<b class="reduction"></b></div></div>' +
    '<div class="rack"><div class="rail">' +
    ticks +
    '</div><div class="scale" aria-hidden="true">' +
    labels +
    '</div>' +
    '<div class="leds" aria-hidden="true"><div class="meter"><div class="fill"></div><div class="hold"></div></div><div class="meter gr"><div class="fill"></div></div></div>' +
    '<input type="range" min="0" max="900" step="1" class="fader" aria-orientation="vertical" aria-label="Уровень ' +
    label +
    '"></div>' +
    '<div class="gain"><button></button> <small>дБ</small></div><button class="lim" aria-label="Лимитер ' +
    label +
    '"></button>' +
    '<button class="mute" aria-label="Заглушить ' +
    label +
    '">MUTE</button>'
  )
}

// Meters always refer to the loaded revision, even while a draft is open.
export function readings(row, config) {
  if (!row || !config) return null
  const pre = amplitude(row.pre.peak)
  const measured = Number.isFinite(row.preLimiterPeak)
  const post = measured
    ? amplitude(row.preLimiterPeak)
    : row.mute
      ? -Infinity
      : pre + row.gainDb
  const out = amplitude(row.post.peak)
  const gr =
    config.bypass || !Number.isFinite(row.reduction)
      ? null
      : -20 * Math.log10(Math.max(1e-8, 1 - Math.max(0, row.reduction)))
  return {
    pre,
    post,
    out,
    measured,
    gr,
    hold: amplitude(row.post.hold),
    mute: row.mute,
    bypass: config.bypass,
  }
}
function amplitude(v) {
  return v > 0 ? 20 * Math.log10(v) : -Infinity
}
function show(node, value) {
  if (node.textContent !== value) node.textContent = value
}
function setPressed(node, value) {
  node.setAttribute('aria-pressed', String(value))
}
const reductionLabel = (g) =>
  g === null ? '—' : g.toFixed(1).replace('.', ',')
const valueLabel = (v) => fmt(v) + ' дБ'

export function buildMixer(
  root,
  { channels, active, live, index, select, change, command, note, edit, test },
) {
  root.innerHTML = layout
  const q = (selector) => root.querySelector(selector),
    bank = q('.bank')
  const ceiling = q('#aes67-ceiling')
  ceiling.ariaLabel = 'Потолок лимитера, дБFS'
  const rename = q('.rename')
  const items = []
  let last = [],
    picked = index
  function selectChannel(i) {
    picked = i
    select(i)
    items.forEach(({ strip, head }, j) => {
      strip.classList.toggle('selected', j === i)
      strip.classList.toggle('chosen', j === i)
      strip.classList.toggle('offbank', i < 4 !== j < 4)
      setPressed(head, i === j)
    })
    setPressed(bank.children[0], i < 4)
    setPressed(bank.children[1], i >= 4)
    q('.id').textContent = 'CH' + (i + 1)
    q('.name').textContent = channels[i].name === 'CH' + (i + 1) ? '' : channels[i].name
    showCeiling()
    inspect(items[i].reading)
  }
  function showCeiling() {
    const v = channels[picked].ceiling
    ceiling.value = v
    const str = fmt(v) + ' дБFS'
    q('.ceilingValue').textContent = str
    ceiling.setAttribute('aria-valuetext', str)
    ceiling.style.setProperty('--amount', ((v + 24) * 100) / 24 + '%')
  }
  function inspect(r) {
    const status = q('.status')
    show(q('.pre'), r ? fmt(r.pre) : '—')
    show(q('.post'), r ? (r.measured ? '' : '≈ ') + fmt(r.post) : '—')
    show(q('.out'), r ? fmt(r.out) : '—')
    const reducing = r?.gr > 0.049
    status.className =
      'status ' +
      (!r
        ? 'note'
        : r.clip
          ? 'hot'
          : reducing
            ? 'warm'
            : !r.bypass && !r.mute
              ? 'mint'
              : 'note')
    show(
      status,
      !r
        ? 'Нет данных'
        : r.clip
          ? 'CLIP · срез на 0 дБFS'
          : r.mute
            ? 'Выход заглушён'
            : r.bypass
              ? 'Лимитер в обход'
              : !Number.isFinite(r.pre)
                ? 'Нет сигнала'
                : r.gr === null
                  ? 'Нет данных GR'
                  : reducing
                    ? 'Ослабление ' + reductionLabel(r.gr) + ' дБ'
                    : 'Включён · без ослабления',
    )
    q('.pending').hidden =
      channels[picked].bypass === active[picked].bypass &&
      channels[picked].ceiling === active[picked].ceiling
  }
  bank.children[0].onclick = () => selectChannel(picked % 4)
  bank.children[1].onclick = () => selectChannel(4 + (picked % 4))
  rename.onclick = () => edit(picked)
  q('.test').onclick = () => test(picked)
  ceiling.oninput = () => {
    change(picked, 'ceiling', +ceiling.value)
    showCeiling()
    inspect(items[picked].reading)
  }
  if (live && navigator.maxTouchPoints > 0) {
    const lock = document.createElement('button')
    lock.textContent = 'Разблокировать фейдеры'
    lock.onclick = () => {
      const unlocked = root.classList.toggle('touchUnlocked')
      lock.textContent = unlocked ? 'Заблокировать фейдеры' : 'Разблокировать фейдеры'
    }
    root.classList.remove('touchUnlocked')
    root.classList.add('touchScreen')
    root.querySelector('.app').prepend(lock)
  }
  for (const [i, channel] of channels.entries()) {
    const strip = document.createElement('article')
    strip.className = 'strip'
    strip.dataset.output = i
    const id = 'CH' + (i + 1)
    strip.innerHTML = stripMarkup(id)
    q('.strips').append(strip)
    const find = (k) => strip.querySelector('.' + k)
    const head = find('channel'),
      fader = find('fader'),
      mute = find('mute'),
      lim = find('lim')
    const gain = find('gain button'),
      peak = find('peak'),
      reduction = find('reduction')
    const fill = find('meter .fill'),
      hold = find('hold'),
      red = find('gr .fill')
    const caption = document.createElement('span')
    caption.textContent = channel.name === id ? '' : channel.name
    head.append(caption)
    head.title = channel.name
    const label = caption.textContent ? id + ' ' + channel.name : id
    head.ariaLabel = 'Выбрать ' + label
    fader.ariaLabel = 'Уровень ' + label
    mute.ariaLabel = 'Заглушить ' + label
    lim.ariaLabel = 'Лимитер ' + label
    const item = { strip, head, reading: null }
    items.push(item)
    let drag = false,
      pending = false,
      queuedGain,
      value = channel.gainDb
    function display(v, move = true) {
      value = Math.max(-80, Math.min(0, v))
      if (move) fader.value = 900 - Math.round(pos(value) * 9)
      show(gain, fmt(value))
      fader.setAttribute('aria-valuetext', valueLabel(value))
    }
    function settings() {
      const bypass = channel.bypass
      lim.innerHTML = bypass ? 'Bypass' : '<i class="dot"></i>LIM'
      setPressed(lim, !bypass)
      setPressed(mute, live ? !!last[i]?.mute : channel.mute)
    }
    async function commit(k, v) {
      if (!live) {
        change(i, k, v)
        settings()
        return
      }
      if (!last[i]) return
      if (pending) {
        if (k === 'gainDb') queuedGain = v
        return
      }
      pending = true
      mute.disabled = true
      try {
        await command(i, k, v)
        while (queuedGain !== undefined && last[i] && root.isConnected) {
          const next = queuedGain
          queuedGain = undefined
          await command(i, 'gainDb', next)
        }
      } finally {
        pending = false
        queuedGain = undefined
        mute.disabled = !last[i]
      }
    }
    head.onclick = () => selectChannel(i)
    lim.onclick = () => {
      change(i, 'bypass', !channel.bypass)
      settings()
      selectChannel(i)
    }
    mute.onclick = () => {
      selectChannel(i)
      return commit('mute', !(live ? last[i]?.mute : channel.mute))
    }
    // Limit the command rate while dragging and flush the last position on release.
    let timer
    function sendGain() {
      clearTimeout(timer)
      timer = undefined
      if (root.isConnected) return commit('gainDb', value)
    }
    // Touch users explicitly unlock the live bank before moving a fader.
    if (live) fader.classList.add('touchGuard')
    fader.oninput = () => {
      if (i !== picked) selectChannel(i)
      drag = true
      display(db(+fader.value), false)
      if (live && !timer) timer = setTimeout(sendGain, 60)
    }
    fader.onchange = () => {
      drag = false
      if (timer || !live) return sendGain()
    }
    fader.onpointercancel = fader.onblur = () => {
      clearTimeout(timer)
      timer = undefined
      drag = false
      if (!live) display(channel.gainDb)
    }
    fader.onkeydown = (e) => {
      if (!['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight'].includes(e.key))
        return
      e.preventDefault()
      selectChannel(i)
      const d = ['ArrowUp', 'ArrowRight'].includes(e.key) ? 1 : -1
      display(Math.round(value * 10 + d * (e.shiftKey ? 10 : 1)) / 10)
      return commit('gainDb', value)
    }
    gain.ariaLabel = gain.title = 'Ввести точный уровень ' + id
    gain.onclick = () => {
      selectChannel(i)
      const str = prompt('Уровень ' + id + ' от −80 до 0 дБ', value.toFixed(1))
      if (str === null) return
      const v = Number(str.replace(',', '.').replace('−', '-'))
      if (!str.trim() || !Number.isFinite(v) || v > 0 || v < -80)
        return note('Введите уровень от −80 до 0 дБ')
      display(Math.round(v * 10) / 10)
      return commit('gainDb', value)
    }
    display(channel.gainDb)
    settings()
    let guards,
      clipUntil = 0
    item.update = (row) => {
      const r = (item.reading = readings(row, active[i]))
      if (live) {
        if (!r) {
          clearTimeout(timer)
          timer = queuedGain = undefined
          drag = false
        }
        gain.disabled = fader.disabled = !r
        mute.disabled = !r || pending
        if (r && !pending && !drag && !fader.matches(':active'))
          display(row.gainDb)
        if (r) setPressed(mute, r.mute)
      }
      if (r) {
        if (r.bypass && row.guard > guards) clipUntil = performance.now() + 1000
        guards = row.guard
        r.clip =
          r.bypass && !r.mute && (r.post > 0 || performance.now() < clipUntil)
      }
      strip.classList.toggle('working', r?.gr > 0.049)
      strip.classList.toggle('clipping', !!r?.clip)
      show(peak, !r ? '—' : r.clip ? 'CLIP' : fmt(r.out))
      show(reduction, reductionLabel(r?.gr ?? null))
      fill.style.setProperty('--off', pos(r?.out ?? -Infinity) + '%')
      red.style.setProperty(
        '--off',
        Math.max(0, 100 - ((r?.gr || 0) * 100) / 12) + '%',
      )
      hold.hidden = !r || r.hold <= -80
      if (!hold.hidden) hold.style.top = pos(r.hold) + '%'
    }
  }
  selectChannel(index)
  return (rows) => {
    last = rows || []
    items.forEach((item, i) => item.update(last[i]))
    inspect(items[picked].reading)
  }
}
