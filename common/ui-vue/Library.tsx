import { computed, ref, reactive, Teleport, h, watch } from 'vue'
import { view, icon, direct, type Api, type Notify } from './View'
import { checkList, entry, form, choices, button, field } from './Forms'
import type { FileItem, Player } from './Draft'

type Batch = { total: number; failed: {file: File; reason: string}[]; dest: string; folder: string }
type MediaFile = FileItem & { folder: string; used: string[]; analysis?: { lufs?: number } }
type Storage = { storage: string; available: boolean; free: number }
type Hooks = {
  api: Api
  note: Notify
  refresh: () => Promise<void>
  nav: (page: string) => void
  audition: (
    monitor: HTMLAudioElement,
    f: FileItem,
    play: () => Promise<void>,
  ) => HTMLElement
  showEditor: (title: string, fn: (root: HTMLElement) => () => void) => void
  close: () => void
  label: (p: Player) => string
  addFile: (p: Player, f: FileItem) => void
  mediaURL: (f: FileItem) => string
  clock: (s: number) => string
  playIcon: string
}
const key = (f: FileItem) => f.storage + f.file
const size = (f: FileItem) => (f.size / 1048576).toFixed(2) + ' МиБ'
const stores = {
  '': 'Все файлы',
  media: 'Внутренний диск',
  usb: 'USB',
  ram: 'RAM',
}
const usage = { '': 'Все', used: 'Используются', free: 'Без связей' }
const order = { name: 'По имени', size: 'По размеру', length: 'По времени' }

export function library(
  root: HTMLElement,
  heading: Element,
  files: MediaFile[],
  players: Player[],
  selection: Set<string>,
  filters: { folder?: string; batch?: Batch; storage: string; use: string; sort: string; key: string },
  ctx: Hooks,
) {
  const active = reactive(filters),
    selected = reactive(selection),
    search = ref(''),
    format = ref(''),
    storage = ref(filters.batch?.dest || 'media'),
    folders = ref<string[]>(['']),
    folder = computed(() => active.folder || ''),
    target = ref('')
  const available = (id: string) => info.value.some(s => s.storage === id && s.available)
  const info = ref<Storage[]>([]),
    busy = ref(false)
  const formats: Record<string, string> = { '': 'Все форматы' }
  for (const f of files) {
    const ext = f.name.split('.').pop()?.toLowerCase()
    if (ext) formats[ext] = ext.toUpperCase()
  }
  const filtered = computed(() =>
    files
      .filter(
        (f) =>
          (search.value.trim() || f.folder === folder.value) &&
          (!active.storage || active.storage === f.storage) &&
          (!active.use || (active.use === 'used') === !!f.used.length) &&
          (!format.value ||
            f.name.toLowerCase().endsWith('.' + format.value)) &&
          [f.name, ...f.used]
            .join(' ')
            .toLowerCase()
            .includes(search.value.toLowerCase()),
      )
      .sort((a, b) =>
        active.sort === 'name'
          ? a.name.localeCompare(b.name, 'ru')
          : active.sort === 'size'
            ? b.size - a.size
            : (b.analysis?.frames || 0) - (a.analysis?.frames || 0),
      ),
  )
  const current = computed(
    () =>
      filtered.value.find((f) => key(f) === active.key) || filtered.value[0],
  )
  const monitor = new Audio()
  monitor.preload = 'none'
  const player = computed(() => {
    const f = current.value
    if (!f) return
    return (
      <div key={key(f)} style="display:contents">
        {direct(monitor)}
        {direct(ctx.audition(monitor, f, () => monitor.play()))}
      </div>
    )
  })
  const stop = watch(
    current,
    (f) => {
      monitor.pause()
      if (f) {
        active.key = key(f)
        monitor.src = ctx.mediaURL(f)
      } else monitor.removeAttribute('src')
    },
    { immediate: true, flush: 'sync' },
  )
  const keys = new Set(files.map(key))
  for (const k of selected) if (!keys.has(k)) selected.delete(k)
  async function volumes() {
    try { info.value = await ctx.api<Storage[]>('storage') }
    catch { info.value = [] }
  }
  async function directories() {
    folders.value = await ctx.api<string[]>('folders')
  }
  async function mkdir() {
    const name = prompt('Имя новой папки')?.trim()
    if (!name) return
    const result = await ctx.api<{path:string}>('folders?' + new URLSearchParams({folder: folder.value, name}), 'POST')
    await directories()
    active.folder = result.path
    search.value = ''
  }
  volumes()
  directories().catch(e => ctx.note(e.message))
  const timer = setInterval(volumes, 5000)
  let picker: HTMLInputElement
  async function upload(retry = false) {
    if (busy.value) return
    const prior = retry ? active.batch : undefined
    const batch = prior?.failed.map(i => i.file) || Array.from(picker.files || [])
    if (!batch.length) return
    busy.value = true
    const result: Batch = {total: prior?.total || batch.length, failed: [],
      dest: prior?.dest || storage.value, folder: prior?.folder ?? folder.value}
    try {
      for (const file of batch) {
        if (!root.isConnected) return
        const data = new FormData()
        data.append('file', file)
        try {
          await ctx.api('files?' + new URLSearchParams({storage: result.dest, folder: result.folder}), 'POST', data)
        } catch (e) {
          result.failed.push({file, reason: (e as Error).message})
        }
      }
      if (!root.isConnected) return
      active.batch = result
      await ctx.refresh()
      if (!result.failed.length) ctx.note('Файлы загружены')
    } finally {
      picker.value = ''
      busy.value = false
    }
  }
  function assign() {
    const picked = files.filter((f) => selected.has(key(f)))
    if (!picked.length) return ctx.note('Отметьте файлы')
    const ids = ref<number[]>([])
    const music = players.filter((p) => p.role === 'music')
    ctx.showEditor('Добавить в плейлисты', (node) =>
      form(
        node,
        'AddTracks',
        () => [
          <small>Файлов · {picked.length}</small>,
          checkList(
            music.map((p) => [p.id, ctx.label(p)]),
            ids.value,
            (v) => (ids.value = v),
          ),
          <button class="primary" disabled={!ids.value.length}>
            Добавить
          </button>,
        ],
        () => {
          for (const p of music)
            if (ids.value.includes(p.id))
              for (const f of picked) ctx.addFile(p, f)
          selected.clear()
          ctx.close()
          ctx.nav('Плееры')
        },
      ),
    )
  }
  function card(f: MediaFile) {
    const action = (name: string, extra = '') =>
      ctx.api(
        'files/' + f.file + '/' + name + '?storage=' + f.storage + extra,
        'POST',
      )
    function rename() {
      const n = ref(f.name)
      ctx.showEditor('Переименовать', (node) =>
        form(
          node,
          'RenameFile',
          () => [
            entry(n.value, (v) => (n.value = v)),
            <button class="primary">Сохранить</button>,
          ],
          async () => {
            await action('rename', '&name=' + encodeURIComponent(n.value))
            ctx.close()
            await ctx.refresh()
          },
        ),
      )
    }
    return (
      <article>
        <div class="line">
          <h2 class="grow">{f.name}</h2>
          {button('Переименовать', rename)}
          <a download="" href={ctx.mediaURL(f)}>
            Скачать
          </a>
          <button disabled={!available(storage.value) || f.storage === storage.value}
            onClick={async () => {
              await volumes()
              if (!available(storage.value)) return ctx.note('Носитель недоступен')
              try {
                await action('copy', '&' + new URLSearchParams({target:storage.value, folder:f.folder, name:f.name}))
                await ctx.refresh()
              } finally { await volumes() }
            }}>Копировать</button>
          {field('Перенести в папку', choices(Object.fromEntries(folders.value.map(p => [p, '/' + p])),
            target.value, v => { target.value = v }))}
          <button disabled={target.value === f.folder} onClick={async () => {
            await action('move', '&folder=' + encodeURIComponent(target.value))
            active.folder = target.value
            await ctx.refresh()
          }}>Переместить</button>
          {button('Анализ', async () => {
            await action('analyse')
            ctx.note('Анализ запущен')
          })}
          {button(
            'Удалить',
            async () => {
              if (confirm(['Удалить ' + f.name + '?', ...f.used].join('\n'))) {
                await action('delete')
                await ctx.refresh()
              }
            },
            'remove',
          )}
        </div>
        <small>{[stores[f.storage as keyof typeof stores], '/' + f.folder, size(f)].join(' · ')}</small>
        {!!f.used.length && <details><summary>Используется · {f.used.length}</summary>
          {f.used.map(u => <div>{u}</div>)}</details>}
        {player.value}
        <small>Прослушивание в браузере · без передачи в AES67</small>
      </article>
    )
  }
  function row(f: MediaFile) {
    const id = key(f)
    function activate() {
      active.key = id
    }
    return (
      <div key={id} class={['fileRow', { selected: f === current.value }]}>
        <label class="line">
          <input
            type="checkbox"
            aria-label={'Выбрать ' + f.name}
            checked={selected.has(id)}
            onChange={(e) =>
              (e.target as HTMLInputElement).checked
                ? selected.add(id)
                : selected.delete(id)
            }
          />
        </label>
        <button
          class="tool mini round"
          title={'Прослушать ' + f.name}
          aria-label={'Прослушать ' + f.name}
          onClick={() => {
            activate()
            return monitor.play()
          }}
        >
          {icon(ctx.playIcon, 'solid')}
        </button>
        {button(f.name, activate, 'bare')}
        <small>
          {f.analysis?.frames
            ? ctx.clock(f.analysis.frames / 48000)
            : 'Анализ…'}
        </small>
        <small>{f.analysis?.lufs?.toFixed(1) ?? '—'}</small>
        <small>{size(f)}</small>
        <small>{f.used.length ? f.used.length + ' · ' + f.used.slice(0,2).map(u => u.split(' ')[0]).join(', ') : '—'}</small>
      </div>
    )
  }
  const unmount = view(
    root,
    'Library',
    () => [
      h(Teleport, { to: heading }, [
        <input
          type="file"
          multiple
          accept="audio/*"
          hidden
          onChange={() => upload()}
          onVnodeMounted={(v) => (picker = v.el as HTMLInputElement)}
        />,
        <button
          class="primary"
          disabled={busy.value || !available(storage.value)}
          onClick={() => picker.click()}
        >
          + Загрузить
        </button>,
        button('Назначить выбранные', assign),
        button('Назначить сообщения', () => ctx.nav('Сообщения')),
      ]),
      active.batch && <article role="status">
        Загружено {active.batch.total-active.batch.failed.length} из {active.batch.total}
        {active.batch.failed.map(i => <div>{i.file.name} · {i.reason}</div>)}
        {!!active.batch.failed.length && <button disabled={busy.value} onClick={() => upload(true)}>Повторить неудачные</button>}
      </article>,
      <div class="split library">
        <article>
          <h2 class="grow">Медиатека</h2>
          {Object.entries(stores).map(([k, label]) => {
            const details = info.value.find((i) => i.storage === k)
            return [
              <button
                data-storage={k}
                class={active.storage === k ? 'on' : ''}
                onClick={() => (active.storage = k)}
              >
                {label} · {files.filter((f) => !k || k === f.storage).length}
              </button>,
              details && (
                <small>
                  {details.available
                    ? (details.free / 1073741824).toFixed(2) + ' ГиБ свободно'
                    : 'Недоступно'}
                </small>
              ),
            ]
          })}
          {field(
            'Загрузить или копировать на',
            <select value={storage.value} onChange={e => { storage.value = (e.target as HTMLSelectElement).value }}>
              {Object.entries(stores).filter(([id]) => id).map(([id,name]) =>
                <option value={id} disabled={!available(id)}>{name}{!available(id) ? ' · Недоступно' : ''}</option>)}
            </select>,
          )}
        </article>
        <article>
          <div class="line filters">
            {field('Папка', choices(Object.fromEntries(folders.value.map(p => [p, '/' + p])),
              folder.value, v => { active.folder = v; search.value = '' }))}
            {button('Создать папку', mkdir)}
          </div>
          <div class="line filters">
            {entry(search.value, (v) => (search.value = v), {
              required: false,
              placeholder: 'Имя файла или плеера',
              type: 'search',
            })}
            {choices(formats, format.value, (v) => (format.value = v))}
            {choices(order, active.sort, (v) => (active.sort = v))}
          </div>
          <div class="line filters">
            {Object.entries(usage).map(([k, label]) => (
              <button
                data-use={k}
                class={active.use === k ? 'on' : ''}
                onClick={() => (active.use = k)}
              >
                {label}
              </button>
            ))}
          </div>
          <div class="scroll">
            <div class="fileRow">
              {['', '', 'Файл', 'Время', 'LUFS', 'Размер', 'Плееры'].map(
                (t) => (
                  <small>{t}</small>
                ),
              )}
            </div>
            {filtered.value.map(row)}
          </div>
          <small>
            Найдено {filtered.value.length} из {files.length} · Выбрано{' '}
            {selected.size}
          </small>
        </article>
      </div>,
      current.value && card(current.value),
    ],
    ctx.note,
  )
  return () => {
    clearInterval(timer)
    stop()
    monitor.pause()
    monitor.removeAttribute('src')
    monitor.load()
    unmount()
  }
}
