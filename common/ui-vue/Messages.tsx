import { ref, reactive, h, Teleport } from 'vue'
import { button, entry, level, checkList, checkbox, field, form } from './Forms'
import type { Installation, FileItem, Player, Track } from './Draft'
import { view, icon, direct, type Notify, type Command } from './View'

type Hooks = {
  note: Notify
  command: Command
  paths: Record<string, string>
  files: FileItem[]
  label: (p: Player) => string
  fileOf: (track?: Track) => FileItem | undefined
  clock: (s: number) => string
  changed: () => boolean
  notify: () => void
  addFile: (p: Player, f: FileItem, id: number) => void
  create: () => void
  choose: (id: number, target: number, live: boolean) => void
  assign: (ids: number[]) => void
  edit: (fn: () => void) => void
  library: () => void
  play: () => Promise<void>
  audition: (f?: FileItem) => HTMLElement
  showEditor: (title: string, fn: (root: HTMLElement) => () => void) => void
  close: () => void
}

export function messages(
  root: HTMLElement,
  heading: Element,
  doc: Installation,
  active: Installation,
  mid: number,
  target: number,
  live: boolean,
  filters: { query: string; kind: string; category: string },
  selected: number[],
  ctx: Hooks,
) {
  const players = doc.players.filter((p) => p.role === 'messages')
  const m = doc.messages.find((x) => x.id === mid)
  const headingButtons = h(Teleport, { to: heading }, [
    <small>Реестр · {doc.messages.length}</small>,
    button('+ Сообщение', ctx.create, 'primary'),
  ])
  if (!m)
    return view(
      root,
      'Messages',
      () => [
        headingButtons,
        <article>
          <small>Реестр пуст. Добавьте сообщение.</small>
        </article>,
      ],
      ctx.note,
    )
  const index = players.map((p) => new Map(p.tracks.map((t) => [t.id, t])))
  const current = players.find((p) => p.id === target)
  const track = current?.tracks.find((t) => t.id === mid)
  const choice = ctx.fileOf(track)
  const routes = doc.routes.filter((r) => r.player === target && !r.mute)
  const categories = [
    '',
    ...new Set(doc.messages.flatMap((x) => (x.category ? [x.category] : []))),
  ]
  const search = reactive(filters)
  const gain = ref(track?.gainDb || 0),
    name = ref(m.name),
    ids = ref(selected),
    bulkFile = ref('')
  const options = players.map((p): [number, string] => [p.id, ctx.label(p)])
  const picker = (
    value: string,
    update: (value: string) => void,
    disabled = false,
  ) => (
    <select
      value={value}
      disabled={disabled}
      onChange={(e) => update((e.target as HTMLSelectElement).value)}
    >
      <option value="">Выберите файл</option>
      {ctx.files.map((f, i) => (
        <option value={String(i)}>
          {f.name} · {f.storage}
        </option>
      ))}
    </select>
  )
  const chooseFile = picker(
    choice ? String(ctx.files.indexOf(choice)) : '',
    (v) => {
      if (!current) return
      if (v === '') return ctx.choose(mid, target, live)
      const f = ctx.files[+v]
      ctx.edit(() => {
        if (track) Object.assign(track, { file: f.file, storage: f.storage })
        else ctx.addFile(current, f, mid)
      })
    },
    !current,
  )
  const preview = live ? null : direct(ctx.audition(choice))
  function review() {
    const file =
      bulkFile.value === '' ? undefined : ctx.files[Number(bulkFile.value)]
    const chosen = players.filter((p) => ids.value.includes(p.id))
    if (!file || !chosen.length) return ctx.note('Выберите файл и плееры')
    const replace = reactive(new Set<number>())
    const has = (p: Player) => p.tracks.some((t) => t.id === mid)
    ctx.showEditor('Назначение · ' + file.name, (node) =>
      form(
        node,
        'Assignments',
        () => [
          ...chosen.map((p) =>
            has(p) ? (
              checkbox('Заменить · ' + ctx.label(p), replace.has(p.id), (v) =>
                v ? replace.add(p.id) : replace.delete(p.id),
              )
            ) : (
              <span class="grow">Добавить · {ctx.label(p)}</span>
            ),
          ),
          <button class="primary">Внести в черновик</button>,
        ],
        () =>
          ctx.edit(() => {
            for (const p of chosen)
              if (!has(p) || replace.has(p.id)) ctx.addFile(p, file, mid)
            ctx.close()
          }),
      ),
    )
  }
  function remove() {
    if (index.some((i) => i.has(mid)))
      return ctx.note('Сначала уберите назначения')
    if (confirm('Удалить сообщение?'))
      ctx.edit(() => (doc.messages = doc.messages.filter((x) => x.id !== mid)))
  }
  function transport() {
    const lock = !current || ctx.changed()
    const action = (
      kind: string,
      title: string,
      fn: () => unknown,
      disabled = lock,
    ) => (
      <button
        class={'tool ' + (kind === 'play' ? 'primary' : '')}
        disabled={disabled}
        title={title}
        aria-label={title}
        onClick={fn}
      >
        {icon(ctx.paths[kind], 'solid')}
      </button>
    )
    return (
      <div class="line">
        {action('play', 'Запустить сообщение в эфире', ctx.play)}
        {action('pause', 'Пауза в эфире', () => ctx.command(target, 'pause'))}
        <button disabled={lock} onClick={() => ctx.command(target, 'resume')}>
          Продолжить
        </button>
        {action(
          'stop',
          'Остановить плеер',
          () => ctx.command(target, 'stop'),
          !active.players.some((p) => p.id === target),
        )}
        <progress max={1} id="transport" />
        <small>В эфире</small>
      </div>
    )
  }
  function registry() {
    return doc.messages.map((x) => {
      const tracks = index.map((i) => i.get(x.id))
      if (
        (search.category && x.category !== search.category) ||
        (search.kind === 'fav' && !x.favorite) ||
        (search.kind === 'empty' && tracks.some(Boolean)) ||
        (search.kind === 'lost' && !tracks.some((t) => t && !ctx.fileOf(t)))
      )
        return null
      if (
        ![x.name, x.id, ...tracks.map((t) => ctx.fileOf(t)?.name)]
          .join(' ')
          .toLowerCase()
          .includes(search.query.toLowerCase())
      )
        return null
      return (
        <tr key={x.id}>
          <th>
            <div class="line">
              <button
                class="star"
                title={x.favorite ? 'Убрать из избранного' : 'В избранное'}
                onClick={() => ctx.edit(() => (x.favorite = !x.favorite))}
              >
                {x.favorite ? '★' : '☆'}
              </button>
              {button(
                x.id === mid ? name.value.trim() || m!.name : x.name,
                () => ctx.choose(x.id, target, false),
                'bare',
              )}
              <small>
                #{x.id} · {x.category || 'Без категории'}
              </small>
            </div>
          </th>
          {players.map((p, i) => {
            const t = tracks[i],
              f = ctx.fileOf(t)
            return (
              <td>
                <button
                  aria-label={x.name + ' → ' + ctx.label(p)}
                  onClick={() => ctx.choose(x.id, p.id, false)}
                  class={[
                    t ? (f ? 'routed' : 'duck') : '',
                    { chosen: p.id === target && x.id === mid },
                  ]}
                >
                  {t ? f?.name || 'Нет файла' : '+'}
                  {t && (
                    <small>
                      {f?.analysis?.frames
                        ? ctx.clock(f.analysis.frames / 48000) + ' · '
                        : ''}
                      {t === track ? gain.value : t.gainDb} дБ
                    </small>
                  )}
                </button>
              </td>
            )
          })}
        </tr>
      )
    })
  }
  requestAnimationFrame(() => {
    if (!root.isConnected) return
    const list = root.querySelector('.scroll'),
      cell = list?.querySelector('.chosen')
    if (list && cell) {
      const rect = cell.getBoundingClientRect(),
        bounds = list.getBoundingClientRect()
      list.scrollTop += Math.max(0, rect.bottom - bounds.bottom + 8)
      list.scrollLeft += Math.max(0, rect.right - bounds.right + 6)
    }
  })
  return view(
    root,
    'Messages',
    () => [
      headingButtons,
      <article>
        <div class="line filters">
          {entry(search.query, (v) => (search.query = v), {
            type: 'search',
            required: false,
            placeholder: 'Название, ID или файл',
          })}
          {Object.entries({
            '': 'Все',
            fav: '☆ Избранные',
            empty: 'Без назначений',
            lost: 'Нет файла',
          }).map(([k, s]) =>
            button(s, () => (search.kind = k), k === search.kind ? 'on' : ''),
          )}
        </div>
        <div class="line filters">
          {categories.map((c) =>
            button(
              c || 'Все категории',
              () => (search.category = c),
              c === search.category ? 'on' : '',
            ),
          )}
        </div>
        <div class="scroll">
          <table class="registry">
            <thead>
              <tr>
                <th>ID · Название</th>
                {players.map((p) => (
                  <th>
                    {ctx.label(p)}
                    <small>
                      {doc.routes
                        .filter((r) => r.player === p.id && !r.mute)
                        .map((r) => 'CH' + r.output)
                        .join(' · ') || 'Нет выходов'}
                    </small>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>{registry()}</tbody>
          </table>
        </div>
      </article>,
      <article class="messageEditor">
        <div class="line">
          <span class="tag">#{mid}</span>
          <h2 class="grow">{name.value.trim() || m.name}</h2>
          <div class="line">
            {button(
              'Браузер',
              () => ctx.choose(mid, target, false),
              live ? '' : 'on',
            )}
            {button(
              'Плеер',
              () => ctx.choose(mid, target, true),
              live ? 'on' : '',
            )}
            <select
              value={target}
              onChange={(e) =>
                ctx.choose(
                  mid,
                  Number((e.target as HTMLSelectElement).value),
                  live,
                )
              }
            >
              {options.map(([id, label]) => (
                <option value={id}>{label}</option>
              ))}
            </select>
          </div>
        </div>
        <div class="fields">
          {field('Файл в плеере', chooseFile)}
          {current &&
            track && [
              field(
                'Уровень записи',
                level(gain.value, (v) => {
                  track.gainDb = gain.value = v
                  ctx.notify()
                }),
              ),
              button(
                'Снять назначение',
                () =>
                  ctx.edit(() =>
                    current.tracks.splice(current.tracks.indexOf(track), 1),
                  ),
                'remove',
              ),
            ]}
        </div>
        {live ? transport() : preview}
        <div class="line">
          <small>Выходы</small>
          {routes.map((r) => (
            <span class="tag">
              CH{r.output} · {doc.outputs[r.output - 1].name}
            </span>
          ))}
          {!routes.length && <small>Нет активных маршрутов</small>}
        </div>
        {!live && (
          <small>Прослушивание только в браузере · без передачи в AES67</small>
        )}
        <div class="line">
          <details>
            <summary>Инспектор сообщения</summary>
            <div class="fields">
              {field(
                'Название во всех шоу',
                entry(
                  name.value,
                  (v) => {
                    name.value = v
                    if (v.trim()) {
                      m.name = v.trim()
                      ctx.notify()
                    }
                  },
                  {
                    class: 'wide messageName',
                    maxlength: 128,
                    onChange: () => (name.value = m.name),
                  },
                ),
              )}
              <label>
                Категория
                <input
                  value={m.category || ''}
                  maxlength={128}
                  onChange={(e) =>
                    ctx.edit(
                      () =>
                        (m.category =
                          (e.target as HTMLInputElement).value.trim() || null),
                    )
                  }
                />
              </label>
              {checkbox('Избранное', m.favorite, (v) =>
                ctx.edit(() => (m.favorite = v)),
              )}
              {button('Удалить из реестра', remove, 'remove')}
            </div>
          </details>
          <details>
            <summary>Назначить нескольким</summary>
            <article>
              <h2 class="grow">Назначить файл</h2>
              {picker(bulkFile.value, (v) => (bulkFile.value = v))}
              {checkList(options, ids.value, (v) => {
                ids.value = v
                ctx.assign(v)
              })}
              {button('Проверить назначения', review, 'primary')}
              {button('Медиатека', ctx.library)}
            </article>
          </details>
        </div>
      </article>,
    ],
    ctx.note,
  )
}
