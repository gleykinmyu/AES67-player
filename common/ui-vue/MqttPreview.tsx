import { ref } from 'vue'
import { field, entry, choices, button } from './Forms'
import { view, icon, type Notify } from './View'
import type { Installation, Track, FileItem, Player } from './Draft'
import type { Broker } from './Brokers'

type Connection = Pick<
  Broker,
  'client' | 'prefix' | 'players' | 'commands' | 'states'
>
const outputActions = { gainDb: 'Уровень', mute: 'Отключить звук' }
const actions = {
  play: 'Пуск',
  track: 'Запустить сообщение',
  pause: 'Пауза',
  resume: 'Продолжить',
  stop: 'Стоп',
  ...outputActions,
}
const kinds = { player: 'Плеер', group: 'Группа', output: 'Выход' }
type Kind = keyof typeof kinds

export function mqttPreview(
  root: HTMLElement,
  active: Installation,
  list: Connection[],
  icons: Record<string, string>,
  note: Notify,
  label: (p: Player) => string,
  fileOf: (t?: Track) => FileItem | undefined,
) {
  const brokers = list.length
    ? list
    : [
        {
          prefix: 'aes67',
          client: 'Без подключения',
          commands: false,
          states: false,
          players: null,
        },
      ]
  const connection = ref('0'),
    kind = ref<Kind>('player'),
    address = ref(String(active.players[0]?.id || '')),
    action = ref('play')
  const message = ref(String(active.messages[0]?.id || '')),
    gain = ref('-12'),
    mute = ref('1')
  const addresses = {
    player: active.players,
    group: active.groups,
    output: active.outputs.map((o, i) => ({ ...o, id: i + 1 })),
  }
  function change(k: Kind) {
    kind.value = k
    address.value = String(addresses[k][0]?.id || '')
    action.value = k === 'output' ? 'gainDb' : 'play'
    gain.value = '-12'
  }
  const copy = (value: string) =>
    button(
      'Копировать',
      async () => {
        await navigator.clipboard.writeText(value)
        note('Скопировано')
      },
      'compact',
    )
  const select = (
    entries: { id: number; name: string }[],
    value: string,
    update: (v: string) => void,
    showId = false,
  ) => (
    <select
      value={value}
      onChange={(e) => update((e.target as HTMLSelectElement).value)}
    >
      {entries.map(({ id, name }) => (
        <option value={String(id)}>
          {showId ? id + ' · ' : ''}
          {name}
        </option>
      ))}
    </select>
  )
  return view(
    root,
    'MqttPreview',
    () => {
      const b = brokers[+connection.value],
        base = b.prefix + '/' + active.installationId + '/v2/'
      const out = kind.value === 'output',
        group = kind.value === 'group'
      const id = Number(address.value),
        op = action.value,
        tid = Number(message.value)
      const topic = id
        ? base +
          kind.value +
          '/' +
          id +
          '/cmd/' +
          (op === 'track' ? 'play' : op)
        : 'Нет адресатов'
      const payload =
        op === 'gainDb'
          ? gain.value
          : op === 'track'
            ? tid
              ? JSON.stringify({ track: tid })
              : 'Нет сообщений'
            : op === 'mute'
              ? mute.value
              : '1'
      const dest = addresses[kind.value].find((x) => x.id === id)
      const recipients = active.groups.find((g) => g.id === id)?.players
      const ps = out
        ? []
        : active.players.filter((p) =>
            group ? recipients?.includes(p.id) : p.id === id,
          )
      const allowed = (p: Player) => !b.players || b.players.includes(p.id)
      const track = (p: Player) => p.tracks.find((t) => t.id === tid)
      const reject =
        group &&
        (!ps.length ||
          (['play', 'track', 'resume'].includes(op) &&
            (ps.length > 32 || ps.filter(p => p.role === 'music').length > 24)) ||
          ps.some(
            (p) =>
              (!p.tracks.length && ['play', 'track'].includes(op)) || !allowed(p) || (op === 'track' && !track(p)),
          ))
      const stateField = op === 'mute' || op === 'gainDb' ? op : 'status'
      const publication = (value: boolean) =>
        value ? 'Публикация включена' : 'Публикация отключена'
      const state = (topic: string, text: string) => (
        <div class="line">
          <span class="tag">OUT</span>
          <code>{topic}</code>
          <small>{text}</small>
        </div>
      )
      return [
        <div class="line">
          <small>Подключение</small>
          {choices(
            Object.fromEntries(brokers.map((x, i) => [i, x.client])),
            connection.value,
            (v) => (connection.value = v),
          )}
          <small>Предпросмотр без отправки в MQTT</small>
        </div>,
        <article>
          <div class="line">
            <h2 class="grow">Проверка команды</h2>
            <div class="line tabs">
              {(Object.keys(kinds) as Kind[]).map((k) => (
                <button
                  data-kind={k}
                  class={kind.value === k ? 'on' : ''}
                  aria-pressed={kind.value === k}
                  onClick={() => change(k)}
                >
                  {icon(icons[k])}
                  {kinds[k]}
                </button>
              ))}
            </div>
          </div>
          <div class="fields">
            {field(
              'Адресат',
              select(
                addresses[kind.value],
                address.value,
                (v) => (address.value = v),
                true,
              ),
            )}
            {field(
              'Действие',
              choices(
                out ? outputActions : actions,
                op,
                (v) => (action.value = v),
              ),
            )}
            {field(
              'Параметры',
              <div class="line">
                {op === 'track' ? (
                  select(
                    active.messages,
                    message.value,
                    (v) => (message.value = v),
                  )
                ) : op === 'gainDb' ? (
                  entry(gain.value, (v) => (gain.value = v), {
                    type: 'number',
                    min: -80,
                    max: out ? 0 : 12,
                    step: 0.1,
                  })
                ) : op === 'mute' ? (
                  <select
                    value={mute.value}
                    onChange={(e) =>
                      (mute.value = (e.target as HTMLSelectElement).value)
                    }
                  >
                    <option value="1">Заглушить</option>
                    <option value="0">Включить звук</option>
                  </select>
                ) : (
                  <small>QoS 1 · Retain выкл.</small>
                )}
              </div>,
            )}
          </div>
          <div class="row">
            <small>Топик</small>
            <code>{topic}</code>
            {copy(topic)}
            <small>Payload</small>
            <code>{payload}</code>
            {copy(payload)}
          </div>
        </article>,
        <article>
          <div class="stack mqttRows">
            <h2 class="grow">
              {group ? 'Состав группы · ' : 'Адресат · '}
              {dest ? id + ' · ' + dest.name : 'Нет адресатов'}
            </h2>
            {out && (
              <small>
                {b.players
                  ? 'Нет доступа к выходам'
                  : !b.commands
                    ? 'Команды отключены'
                    : 'Управление выходом разрешено'}
              </small>
            )}
            {reject && (
              <strong class="warn">
                Команда будет отклонена для всей группы. Проверьте состав, права
                и назначения.
              </strong>
            )}
            {ps.length > 0 && (
              <div class="row columns">
                <small>Плеер</small>
                <small>Записи</small>
                <small>Выходы</small>
                <small>Проверка</small>
              </div>
            )}
            {ps.map((p) => (
              <div class="row">
                <span class="grow">{label(p)}</span>
                <span class="grow">
                  {op === 'track'
                    ? fileOf(track(p))?.name || 'Нет назначения'
                    : p.tracks.length + ' записей'}
                </span>
                <span class="grow">
                  {active.routes
                    .filter((r) => r.player === p.id && !r.mute)
                    .map((r) => 'CH' + r.output)
                    .join(' · ') || 'Нет выхода'}
                </span>
                <small>
                  {!allowed(p)
                    ? 'Нет доступа'
                    : !b.commands
                      ? 'Команды отключены'
                      : !p.tracks.length
                        ? 'Плеер пуст'
                        : op === 'track' && !track(p)
                          ? 'Нет трека · команда отклоняется'
                          : 'В составе'}
                </small>
              </div>
            ))}
          </div>
        </article>,
        <article>
          <div class="stack">
            <h2 class="grow">Ожидаемое состояние</h2>
            {ps.map((p) => {
              const prefix = base + 'player/' + p.id + '/state/'
              return [
                state(prefix + stateField, publication(b.states && allowed(p))),
                op === 'track' && state(prefix + 'track', 'ID ' + tid),
              ]
            })}
            {out && id
              ? state(
                  base + 'output/' + id + '/state/' + stateField,
                  publication(b.states && !b.players),
                )
              : !ps.length && (
                  <small>
                    Состояние плеера для этого адресата не публикуется.
                  </small>
                )}
          </div>
        </article>,
      ]
    },
    note,
  )
}
