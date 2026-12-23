import { createApp, h, onUnmounted, reactive, ref, type VNodeChild } from 'vue'
import {
  button,
  checkbox,
  checkList,
  choices,
  entry,
  field,
  form,
} from './Forms'
import type { Installation } from './Draft'

export type Broker = {
  client: string
  host: string
  port: number
  username: string
  prefix: string
  bind: string
  tls: boolean
  commands: boolean
  states: boolean
  events: boolean
  wb: boolean
  ha: boolean
  players: number[] | null
}
type Status = Broker & {
  online: boolean
  error?: string
  journal: { time: number; type: string; client: string }[]
}

const flags = [
  ['tls', 'TLS'],
  ['commands', 'Управление'],
  ['states', 'Состояния'],
  ['events', 'События'],
  ['wb', 'Wiren Board'],
  ['ha', 'Home Assistant'],
] as const

export function brokerDialog(
  root: HTMLElement,
  installation: Installation,
  original: Status | undefined,
  save: (
    client: string,
    password: string,
    config: (Broker & { password: string }) | null,
  ) => Promise<void>,
) {
  const b = reactive<Broker>({
    client: '',
    host: '',
    port: 8883,
    prefix: 'aes67',
    username: '',
    bind: '',
    tls: true,
    commands: false,
    states: true,
    events: true,
    wb: false,
    ha: false,
    players: null,
  })
  if (original)
    for (const key of Object.keys(b))
      Object.assign(b, { [key]: original[key as keyof Broker] })
  const password = ref(''),
    admin = ref(''),
    remove = ref(false)
  const players = installation.players
  const text = (
    key: 'client' | 'host' | 'username' | 'prefix' | 'bind',
    label: string,
  ) =>
    field(
      label,
      entry(b[key], (v) => (b[key] = v), {
        name: key,
        required: key !== 'bind',
        disabled: key === 'client' && !!original,
      }),
    )
  return form(
    root,
    'BrokerEditor',
    () => [
      !remove.value &&
        h('div', { class: 'fields' }, [
          text('client', 'Client ID'),
          text('host', 'Адрес'),
          field(
            'Порт',
            entry(b.port, (v) => (b.port = Number(v)), {
              type: 'number',
              name: 'port',
              min: 1,
              max: 65535,
            }),
          ),
          text('username', 'Пользователь'),
          text('prefix', 'Префикс'),
          text('bind', 'Локальный IP'),
          ...flags.map(([k, name]) => checkbox(name, b[k], (v) => (b[k] = v))),
          field(
            'Пароль брокера',
            entry(password.value, (v) => (password.value = v), {
              name: 'brokerPassword',
              type: 'password',
              autocomplete: 'new-password',
            }),
          ),
          checkbox(
            'Все плееры и выходы',
            b.players === null,
            (v) => (b.players = v ? null : []),
          ),
          b.players !== null &&
            checkList(
              players.map((p) => [p.id, 'P' + p.id + ' · ' + p.name]),
              b.players,
              (v) => (b.players = v),
            ),
        ]),
      remove.value &&
        h(
          'p',
          { class: 'warn' },
          'Отключить и удалить подключение ' + b.client + '?',
        ),
      field(
        'Пароль администратора',
        entry(admin.value, (v) => (admin.value = v), {
          type: 'password',
          name: 'admin',
          autocomplete: 'current-password',
        }),
      ),
      h('div', { class: 'line' }, [
        h(
          'button',
          { class: remove.value ? 'danger' : 'primary' },
          remove.value ? 'Подтвердить удаление' : 'Сохранить',
        ),
        original &&
          button(
            remove.value ? 'Отмена' : 'Удалить',
            () => (remove.value = !remove.value),
            'remove',
          ),
      ]),
    ],
    async () => {
      try {
        await save(
          b.client,
          admin.value,
          remove.value ? null : { ...b, password: password.value },
        )
      } finally {
        admin.value = ''
      }
    },
  )
}

const line = (...children: VNodeChild[]) =>
  h('div', { class: 'line' }, children)
const title = (s: string) => h('h2', { class: 'grow' }, s)

export function brokerList(
  root: HTMLElement,
  logs: HTMLElement,
  id: string,
  list: Status[],
  edit: (b: Status) => void,
  fetch: () => Promise<Status[]>,
) {
  const brokers = ref(list)
  const selected = ref(list[0]?.client ?? '')
  const error = ref('')
  let stopped = false
  let timer: number
  async function poll() {
    if (stopped) return
    try {
      if (
        document.visibilityState === 'visible' &&
        (!root.hidden || !logs.hidden)
      ) {
        const latest = await fetch()
        if (
          latest.length !== list.length ||
          latest.some((b, i) => b.client !== list[i].client)
        ) {
          error.value = 'Список подключений изменился. Обновите раздел.'
          return
        }
        brokers.value = latest
        error.value = ''
      }
    } catch {
      error.value = 'Не удалось обновить состояние брокеров.'
    } finally {
      if (!stopped) timer = window.setTimeout(poll, 2500)
    }
  }
  const status = createApp({
    name: 'BrokerList',
    setup() {
      timer = window.setTimeout(poll, 2500)
      onUnmounted(() => {
        stopped = true
        clearTimeout(timer)
      })
      return () => [
        error.value && h('p', { class: 'warn' }, error.value),
        !brokers.value.length &&
          h('article', [
            title('Нет подключений'),
            h('small', 'Локальное управление доступно без брокера.'),
          ]),
        ...brokers.value.map((b) =>
          h('article', { key: b.client }, [
            line(
              title(b.client),
              h(
                'b',
                { class: error.value || !b.online ? 'warn' : 'good' },
                error.value
                  ? 'Нет данных'
                  : b.online
                    ? 'Подключён'
                    : b.error || 'Нет связи',
              ),
            ),
            h('span', b.host + ' · ' + b.port + (b.tls ? ' · TLS' : '')),
            h('small', b.prefix + '/' + id + '/v2/'),
            h(
              'small',
              flags
                .slice(1)
                .filter(([k]) => b[k])
                .map(([, name]) => name)
                .join(' · '),
            ),
            button('Редактировать', () => edit(b)),
          ]),
        ),
      ]
    },
  })
  status.mount(root)
  const history = createApp({
    name: 'BrokerHistory',
    setup: () => () => {
      const entries =
        brokers.value.find((b) => b.client === selected.value)?.journal || []
      return [
        title('Журнал MQTT'),
        error.value && h('small', { class: 'warn' }, error.value),
        brokers.value.length > 0 &&
          choices(
            Object.fromEntries(brokers.value.map((b) => [b.client, b.client])),
            selected.value,
            (v) => (selected.value = v),
          ),
        !entries.length && h('small', 'Нет зарегистрированных событий MQTT'),
        ...entries
          .slice()
          .reverse()
          .map((e) =>
            h('div', { class: 'row' }, [
              h('small', new Date(e.time * 1000).toLocaleTimeString()),
              h('span', e.client),
              h('small', e.type),
            ]),
          ),
      ]
    },
  })
  history.mount(logs)
  return () => {
    status.unmount()
    history.unmount()
  }
}
