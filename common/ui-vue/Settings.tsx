import { ref } from 'vue'
import type { Installation, Player } from './Draft'
import { actions } from './Host'
import { view, icon, type Api, type Notify } from './View'
import { button, checkbox, checkList, field, entry, form } from './Forms'

type Host = {
  version?: number
  temperatureC?: number
  interfaces: string[]
  links?: Record<string, { carrier?: boolean; speedMbps?: number }>
  pending?: boolean
  audioInterfaces?: string[]
  actions?: string[]
  usb?: { name: string; size: number; uuid?: string; mountpoints?: string[] }[]
}
type Storage = { storage: string; free: number; available: boolean }
type Session = { id: string; ip: string; current: boolean }
type Token = { id: string; name: string }
type Hooks = {
  api: Api
  note: Notify
  nav: (page: string) => void
  logout: () => void
  replace: (data: Installation, restore: boolean) => Promise<void>
  close: () => void
  render: () => void
  showEditor: (title: string, fn: (root: HTMLElement) => () => void) => void
  showToken: (secret: string) => void
  openHost: (action: string | null, adapters: string[]) => void
  label: (p: Player) => string
}
const tabs = [
  'Устройство',
  'Сеть',
  'Состояние AES67 и PTP',
  'Хранение',
  'Доступ и API',
  'Копия конфигурации',
  'Обслуживание',
]
const metrics = {
  ptp: 'Синхронизация',
  rtp: 'Передача RTP',
  packetRate: 'Пакетов в секунду',
  gmChanges: 'Смены ведущих часов',
}

function documentEditor(doc: Installation, ctx: Hooks, pick = false) {
  const value = ref(JSON.stringify(doc, null, 2)),
    restore = ref(false),
    busy = ref(false)
  async function load(e: Event) {
    const file = (e.target as HTMLInputElement).files?.[0]
    if (!file) return
    if (file.size > 8 * 1024 * 1024) return ctx.note('Слишком большой файл')
    busy.value = true
    try {
      const data = JSON.parse(await file.text())
      if (
        data.schemaVersion !== 2 ||
        data.installationId !== doc.installationId ||
        !Array.isArray(data.groups) ||
        !Array.isArray(data.outputs)
      )
        return ctx.note('Нужна копия конфигурации этой установки')
      value.value = JSON.stringify(data, null, 2)
      restore.value = true
    } catch {
      ctx.note('Проверьте формат JSON')
    } finally {
      busy.value = false
    }
  }
  ctx.showEditor('Документ установки', (node) =>
    form(
      node,
      'Document',
      () => [
        <label>
          Открыть резервную копию
          <input
            type="file"
            disabled={busy.value}
            accept=".json,application/json"
            onChange={load}
            onVnodeMounted={(v) => { if (pick) (v.el as HTMLInputElement).click() }}
          />
        </label>,
        <small>
          Проверьте данные перед заменой черновика. Звук изменится только после
          применения.
        </small>,
        <textarea
          rows={16}
          disabled={busy.value}
          value={value.value}
          onInput={(e) =>
            (value.value = (e.target as HTMLTextAreaElement).value)
          }
        />,
        <button disabled={busy.value}>Проверить и сохранить черновик</button>,
      ],
      async () => {
        let parsed: Installation
        try {
          parsed = JSON.parse(value.value)
        } catch {
          throw Error('Проверьте формат JSON')
        }
        if (!confirm('Заменить текущий черновик документом из редактора?'))
          return
        await ctx.replace(parsed, restore.value)
        ctx.close()
        ctx.render()
      },
    ),
  )
}
export function settings(
  root: HTMLElement,
  pict: string[],
  active: Installation,
  doc: Installation,
  rev: number,
  version: number,
  ctx: Hooks,
) {
  const versionInfo = ref('Нет данных')
  ctx.api<{version: string}>('version').then(v => { versionInfo.value = v.version }).catch(() => {})
  const tab = ref(0),
    host = ref<Host | null>(),
    storage = ref<Storage[]>([]),
    sessions = ref<Session[]>([]),
    tokens = ref<Token[]>([])
  const old = ref(''),
    pass = ref('')
  function report(e: Error) {
    if (root.isConnected) ctx.note(e.message)
  }
  const loadTokens = () =>
    ctx.api<Token[]>('auth/tokens').then((data) => (tokens.value = data))
  const loadSessions = () =>
    ctx.api<Session[]>('auth/sessions').then((data) => (sessions.value = data))
  loadTokens().catch(report)
  loadSessions().catch(report)
  ctx
    .api<Storage[]>('storage')
    .then((data) => (storage.value = data))
    .catch(report)
  ctx
    .api<Host>('device')
    .then((data) => (host.value = data))
    .catch(() => (host.value = null))
  async function password() {
    await ctx.api('auth/password', 'POST', {
      old: { password: old.value },
      new: { password: pass.value },
    })
    ctx.logout()
  }
  function tokenEditor() {
    const name = ref(''),
      control = ref(false),
      ids = ref<number[]>([])
    ctx.showEditor('Доступ к плеерам', (node) =>
      form(
        node,
        'Token',
        () => [
          field(
            'Название',
            entry(name.value, (v) => (name.value = v), { type: 'text' }),
          ),
          checkbox('Управление', control.value, (v) => (control.value = v)),
          checkList(
            active.players.map((p) => [p.id, ctx.label(p)]),
            ids.value,
            (v) => (ids.value = v),
          ),
          <button>Создать на сутки</button>,
        ],
        async () => {
          const data = await ctx.api<{ secret: string }>(
            'auth/tokens',
            'POST',
            { name: name.value, players: ids.value, control: control.value },
          )
          if (!node.isConnected) return
          ctx.showToken(data.secret)
          await loadTokens()
        },
      ),
    )
  }
  function commands(usb: boolean) {
    return host.value?.actions
      ?.filter((a) => Object.hasOwn(actions, a) && (a === 'eject-usb') === usb)
      .map((a) => (
        <button
          class="remove"
          disabled={!!host.value?.pending}
          onClick={() => ctx.openHost(a, host.value?.audioInterfaces || [])}
        >
          {actions[a]}
        </button>
      ))
  }
  function network(device: Host | null | undefined) {
    if (device === null)
      return <small>Host Agent недоступен. Управление сетью отключено.</small>
    if (!device) return <small>Получение данных…</small>
    const adapters = device.audioInterfaces || []
    return [
      <div class="grid">
        {device.interfaces.map((name) => {
          const link = device.links?.[name]
          const speed =
            link?.speedMbps && link.speedMbps > 0
              ? ' · ' + link.speedMbps + ' Мбит/с'
              : ''
          return (
            <article>
              <div class="line">
                {icon(pict[6])}
                <h2 class="grow">{name}</h2>
              </div>
              <small>
                {link?.carrier == null
                  ? 'Нет данных'
                  : link.carrier
                    ? 'Есть связь' + speed
                    : 'Нет связи'}
              </small>
            </article>
          )
        })}
      </div>,
      device.pending ? (
        <small>Сетевой профиль ожидает подтверждения</small>
      ) : adapters.length ? (
        button('Новый аудиопрофиль', () => ctx.openHost(null, adapters))
      ) : (
        <small>Изменение сети отключено на устройстве</small>
      ),
    ]
  }
  const item = (label: string, value: string | number) => (
    <div class="line">
      <small>{label}</small>
      <span class="grow">{value}</span>
    </div>
  )
  return view(
    root,
    'Settings',
    () => (
      <div class="split preferences">
        <div class="stack menu" aria-label="Параметры">
          {tabs.map((name, i) => (
            <button
              class={i === tab.value ? 'on' : ''}
              aria-pressed={i === tab.value}
              onClick={() => (tab.value = i)}
            >
              {icon(pict[[0, 6, 4, 5, 1, 3, 8][i]])}
              {name}
            </button>
          ))}
        </div>
        <div class="stack">
          <article hidden={tab.value !== 0}>
            <h2 class="grow">Устройство</h2>
            {item('Установка', active.installationId)}
            {item('Версия поставки', versionInfo.value)}
            {item('Схема установки', active.schemaVersion)}
            {item('Агент хоста', host.value === undefined ? 'Проверка…' : host.value
              ? 'Доступен' + (host.value.version ? ' · API ' + host.value.version : '') : 'Нет связи')}
            {item('Рабочая редакция', rev)}
            {item('Черновик', version)}
            {item(
              'Температура процессора',
              host.value?.temperatureC == null
                ? 'Нет данных'
                : host.value.temperatureC.toFixed(1) + ' °C',
            )}
          </article>
          <article hidden={tab.value !== 1}>
            <h2 class="grow">Сетевые интерфейсы</h2>
            {network(host.value)}
          </article>
          <article hidden={tab.value !== 2}>
            <h2 class="grow">AES67 и PTP</h2>
            <small>Только просмотр. Профиль L24 · 8 каналов · 48 кГц · 1 мс.
              Интерфейс и VLAN задаются в разделе «Сеть» через агент хоста.
              Для передачи инженер указывает AUDIO_IF в профиле запуска player/live.yaml
              и сверяет daemon.conf и status.json до переключения.</small>
            {button('Открыть сеть', () => { tab.value = 1 })}
            {Object.entries(metrics).map(([k, t]) => (
              <div class="row">
                <span class="grow">{t}</span>
                <small data-metric={k}>—</small>
              </div>
            ))}
            {button('Диагностика', () => ctx.nav('Диагностика'))}
          </article>
          <article hidden={tab.value !== 3}>
            <h2 class="grow">Хранилища</h2>
            {storage.value.map((v) => (
              <div class="line">
                <span class="grow">{{media: 'Внутренний диск', usb: 'USB', ram: 'Оперативная память'}[v.storage] || v.storage} · {v.storage}</span>
                <small>
                  {v.available
                    ? (v.free / 1073741824).toFixed(2) + ' ГиБ свободно'
                    : 'Недоступно'}
                </small>
              </div>
            ))}
            <h2 class="grow">USB</h2>
            {!host.value?.usb?.length && (
              <small>
                {host.value?.usb ? 'Нет накопителей' : 'Нет данных'}
              </small>
            )}
            {host.value?.usb?.map((disk) => (
              <div class="line">
                <span class="grow">{disk.name}</span>
                <small>{(disk.size / 1073741824).toFixed(2)} ГиБ</small>
                <small>{disk.uuid || 'Нет UUID'}</small>
                <small>
                  {disk.mountpoints?.some(Boolean)
                    ? 'Подключён'
                    : 'Не смонтирован'}
                </small>
              </div>
            ))}
            {commands(true)}
          </article>
          <article hidden={tab.value !== 4}>
            <h2 class="grow">Администратор</h2>
            {field(
              'Действующий пароль',
              entry(old.value, (v) => (old.value = v), {
                type: 'password',
                autocomplete: 'current-password',
              }),
            )}
            {field(
              'Новый пароль · от 12 символов',
              entry(pass.value, (v) => (pass.value = v), {
                type: 'password',
                autocomplete: 'new-password',
              }),
            )}
            {button('Сменить пароль', password)}
          </article>
          <article hidden={tab.value !== 4}>
            <h2 class="grow">Сеансы</h2>
            {sessions.value.map((s) => (
              <div class="line">
                <span class="grow">{s.ip}</span>
                {s.current ? (
                  <small>Этот сеанс</small>
                ) : (
                  button('Завершить', async () => {
                    await ctx.api('auth/sessions/' + s.id, 'DELETE')
                    await loadSessions()
                  })
                )}
              </div>
            ))}
          </article>
          <article hidden={tab.value !== 4}>
            <h2 class="grow">Доступ к API</h2>
            {tokens.value.map((t) => (
              <div class="line">
                <span class="grow">{t.name}</span>
                {button('Отозвать', async () => {
                  await ctx.api('auth/tokens/' + t.id, 'DELETE')
                  await loadTokens()
                })}
              </div>
            ))}
            {button('Создать токен', tokenEditor)}
          </article>
          <article hidden={tab.value !== 5}>
            <h2 class="grow">Конфигурация</h2>
            <small>
              JSON активной установки. Файлы, системные параметры и пароли не
              включены.
            </small>
            <a download="" href="/api/v2/backup">
              Скачать конфигурацию
            </a>
            {button('Восстановить из файла', () => documentEditor(doc, ctx, true))}
            <details><summary>Дополнительно</summary>
              {button('Редактор JSON', () => documentEditor(doc, ctx))}
            </details>
          </article>
          <article hidden={tab.value !== 6}>
            <h2 class="grow">Обслуживание</h2>
            {button('Открыть диагностику', () => ctx.nav('Диагностика'))}
            <a download="" href="/api/v2/diagnostics/export">
              Экспорт ZIP
            </a>
            {!host.value && <small>Команды недоступны без связи с агентом хоста</small>}
            {commands(false)}
          </article>
        </div>
      </div>
    ),
    ctx.note,
  )
}
