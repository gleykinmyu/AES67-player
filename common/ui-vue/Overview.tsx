import { direct, icon, meter, view, type Command, type Notify } from './View'
import type { Player, Track, Installation } from './Draft'

type Voice = {
  track?: number
  duration: number
  position: number
  mute: boolean
  gainDb: number
  status: string
}
type Hooks = {
  paths: Record<string, string>
  state: (id: number) => Voice | undefined
  go: (name: string) => void
  open: (p: Player, track?: Track) => void
  label: (p: Player, t: Track) => string
  command: Command
  note: Notify
  status: (s?: string) => string
  time: (t?: number) => string
  swap: (b: Element, icon: string, title: string) => void
  level: (value: number, update: (value: number) => void) => HTMLElement
}
export function overview(
  root: HTMLElement,
  active: Installation,
  shown: Player[],
  scope: number[],
  ctx: Hooks,
) {
  const ids = shown.map((p) => p.id)
  const affected = active.groups.filter(
    (g) =>
      scope.length &&
      !scope.includes(g.id) &&
      g.players.some((id) => ids.includes(id)),
  )
  const muted = () => ids.every((id) => ctx.state(id)?.mute)
  const batch = (
    <div class="line batch">
      <small id="playing" />
      <details class="batchMenu">
        <summary>Группа</summary>
        <div class="line">
          {['Пуск', 'Пауза', 'Продолжить', 'Стоп'].map((label, i) => (
            <button
              disabled={!ids.length}
              class="compact"
              onClick={() =>
                ctx.command(ids, ['play', 'pause', 'resume', 'stop'][i])
              }
            >
              {label}
            </button>
          ))}
        </div>
      </details>
      <button
        id="silence"
        disabled={!ids.length}
        onClick={() => ctx.command(ids, 'mute', { value: !muted() })}
      />
      {affected.length > 0 && (
        <small class="warn">
          Общие плееры также изменятся в группах «
          {affected.map((g) => g.name).join('», «')}»
        </small>
      )}
    </div>
  )

  function deck(p: Player) {
    const msg = p.role === 'messages'
    const current = () => ctx.state(p.id)
    const play = (action: string, data?: object) =>
      ctx.command(p.id, action, data)
    const channels = active.routes
      .filter((r) => r.player === p.id && !r.mute)
      .map((r) => 'CH' + r.output)
    const groups = active.groups.filter((g) => g.players.includes(p.id))
    const info = [
      'ID ' + p.id,
      channels.join(' · ') || 'Нет выходов',
      groups.map((g) => g.name).join(' / '),
    ]
      .filter(Boolean)
      .join(' · ')
    function seek(e: Event) {
      const v = current()
      if (v?.track && v.duration > 0)
        return play('seek', {
          track: v.track,
          position: Math.min(
            Math.floor((e.target as HTMLInputElement).valueAsNumber * 48000),
            Math.ceil(v.duration * 48000) - 1,
          ),
        })
    }
    const stop = (
      <button
        title={'Стоп · ' + p.name}
        aria-label={'Стоп · ' + p.name}
        class={'tool round stop' + (msg ? ' compact' : '')}
        onClick={() => play('stop')}
      >
        {icon(ctx.paths.stop, 'solid')}
        {msg ? 'Стоп' : ''}
      </button>
    )
    const timeline = (
      <div class="line timeline">
        <small class="position" />
        <input
          type="range"
          class="seek"
          title="Позиция трека"
          step=".01"
          onChange={seek}
        />
        <small class="duration" />
        <button
          class="tool round"
          title="С начала"
          aria-label="С начала"
          onClick={() => play('restart')}
        >
          {icon(ctx.paths.start, 'solid')}
        </button>
        <button
          class="tool round mainPlay"
          onClick={() =>
            play(
              current()?.status === 'playing'
                ? 'pause'
                : current()?.status === 'paused'
                  ? 'resume'
                  : 'play',
            )
          }
        />
        {!msg && stop}
      </div>
    )
    const edit = (name: string, t?: Track) => (
      <button
        class="tool"
        title={name}
        aria-label={name}
        onClick={() =>
          ctx.open(
            p,
            t || p.tracks.find((t) => t.id === current()?.track) || p.tracks[0],
          )
        }
      >
        {icon(ctx.paths.pen)}
      </button>
    )
    const rows = (
      <div class="tracks">
        {p.tracks.map((t) => (
          <div class="row" data-track={t.id} key={t.id}>
            <small>#{t.id}</small>
            <button
              class="tool round mini"
              title={'Запустить ' + ctx.label(p, t)}
              aria-label={'Запустить ' + ctx.label(p, t)}
              onClick={() => play('play', { track: t.id })}
            >
              {icon(ctx.paths.play, 'solid')}
            </button>
            <span class="grow">{ctx.label(p, t)}</span>
            <small>{t.gainDb} дБ</small>
            {edit('Изменить ' + ctx.label(p, t), t)}
          </div>
        ))}
        {!p.tracks.length && (
          <button onClick={() => ctx.open(p)}>Добавить записи</button>
        )}
      </div>
    )
    function mounted(el: HTMLElement) {
      const find = (q: string) => el.querySelector(q)!
      const status = find('.status'),
        pos = find('.position'),
        dur = find('.duration'),
        slider = find('.seek') as HTMLInputElement
      const main = find('.mainPlay'),
        mute = find('.mute'),
        summary = el.querySelector('.playlist summary')
      const refresh = (
        s: Voice | undefined,
        set: (e: Element, t: string) => void,
        pending: boolean,
      ) => {
        const on = s?.status === 'playing',
          paused = s?.status === 'paused'
        if (el.ariaBusy !== String(pending)) {
          el.ariaBusy = String(pending)
          for (const b of el.querySelectorAll<HTMLButtonElement>('.mainPlay, .mini'))
            b.disabled = pending
        }
        set(status, pending ? 'Ожидание…' : msg && s?.status === 'stopped' ? '' : ctx.status(s?.status))
        set(pos, ctx.time(s?.position))
        set(dur, ctx.time(s?.duration))
        slider.disabled = !s?.track || !s.duration
        ctx.swap(
          main,
          on ? 'pause' : 'play',
          (on ? 'Пауза' : paused ? 'Продолжить' : 'Пуск') + ' · ' + p.name,
        )
        ctx.swap(
          mute,
          s?.mute ? 'mute' : 'sound',
          s?.mute ? 'Включить звук' : 'Отключить звук',
        )
        if (summary) {
          const t = p.tracks.find((t) => t.id === s?.track) || p.tracks[0]
          set(summary.children[0], t ? '#' + t.id : '')
          set(summary.children[1], t ? ctx.label(p, t) : 'Нет записей')
          set(summary.children[3], t ? t.gainDb + ' дБ' : '')
        }
      }
      Object.assign(el, { refresh })
    }
    return (
      <article
        class={'deck' + (msg ? ' speech' : '')}
        data-voice={p.id}
        onVnodeMounted={(v) => mounted(v.el as HTMLElement)}
      >
        <div class="line">
          {icon(ctx.paths[msg ? 'bell' : 'note'], 'roleIcon')}
          <div class="stack grow">
            <h2 class="grow">{p.name}</h2>
            <small>{info}</small>
          </div>
          <small class="status" />
          {msg && stop}
        </div>
        {msg ? (
          rows
        ) : (
          <div class="line">
            <details class="playlist">
              <summary class="line">
                <small />
                <span class="grow" />
                {icon(ctx.paths.down)}
                <small />
              </summary>
              {rows}
            </details>
            {edit('Изменить трек')}
          </div>
        )}
        {!msg && timeline}
        <div class="line volume">
          <button
            class="tool mute"
            data-mute={p.id}
            onClick={() => play('mute', { value: !current()?.mute })}
          />
          {direct(
            ctx.level(current()?.gainDb ?? p.gainDb, (value) =>
              play('gainDb', { value }),
            ),
          )}
          <details class="extra">
            <summary>Ещё</summary>
            <div class="line">
              <button onClick={() => play('reshuffle')}>Случайно</button>
              <button onClick={() => ctx.open(p)}>Настройки плеера</button>
              {meter('p:' + p.id)}
            </div>
            {msg && timeline}
          </details>
        </div>
      </article>
    )
  }
  const outputs = (
    <article>
      <div class="line">
        <h2 class="grow">Выходы</h2>
        <small>Пик · дБFS</small>
      </div>
      <div class="banks">
        {active.outputs.map((_, i) => (
          <div class="out">
            <small>CH{i + 1}</small>
            {meter('post:' + i)}
            <small />
          </div>
        ))}
      </div>
      <div class="line">
        <small class="grow duckInfo" />
        <button onClick={() => ctx.go('Матрица')}>Матрица →</button>
        <button onClick={() => ctx.go('Аудио')}>Аудио →</button>
      </div>
    </article>
  )
  return view(
    root,
    'Overview',
    () => [
      batch,
      <div class="desk">
        <div class="stack decks">
          {shown.filter((p) => p.role === 'music').map(deck)}
          {!shown.length && (
            <article>
              <h2>Нет плееров в выборке</h2>
              <button onClick={() => ctx.go('Плееры')}>Настроить плееры</button>
            </article>
          )}
          {outputs}
        </div>
        <div class="stack decks">
          {shown.filter((p) => p.role === 'messages').map(deck)}
        </div>
      </div>,
    ],
    ctx.note,
  )
}
