import { ref, Teleport, h } from 'vue'
import { view, icon, type Api, type Notify } from './View'

type Diagnostics = {
  issues: {
    severity: string
    active: boolean
    ack: boolean
    code: string
    last: string
    count: number
  }[]
  events: [string, string, string][]
}

const blocks = [
  [
    'Аудиодвижок',
    {
      revision: 'Редакция',
      frame: 'Кадр',
      renderUs: 'Рендер, мкс',
      wakeUs: 'Пробуждение, мкс',
      xruns: 'XRUN',
      drops: 'Потери',
      configSource: 'Конфигурация',
    },
  ],
  [
    'AES67',
    {
      rtp: 'Передача RTP',
      packetRate: 'Пакетов в секунду',
      rtpGaps: 'Разрывы нумерации RTP',
      rtpTimestamps: 'Отклонения шага RTP',
    },
  ],
  [
    'PTP',
    { ptp: 'PTP', gmChanges: 'Смены ведущих часов', jitter: 'Джиттер PTP' },
  ],
] as const
const labels: Record<string, string> = {
  engine: 'Движок',
  revision: 'Редакция',
  ptp: 'PTP',
  media: 'Медиа',
  routes: 'Маршруты',
  rtp: 'RTP',
  receiver: 'Приёмник',
}

export function diagnostics(
  root: HTMLElement,
  heading: Element,
  icons: string[],
  api: Api,
  note: Notify,
) {
  const tab = ref(0),
    data = ref<Diagnostics>(),
    checks = ref<Record<string, boolean | null>>({})
  const checking = ref(false), result = ref(''), last = ref(''), stale = ref(false)
  const words: Record<string, string> = {
    LOGIN: 'Вход', ok: 'Успешно', denied: 'Отказано', changed: 'Изменено',
    HOST_REQUEST: 'Команда хосту', MQTT_CONFIG: 'Настройки MQTT',
    MQTT_CLEANUP: 'Очистка тем MQTT', pending: 'Ожидает подтверждения',
    CHECKPOINT: 'Запись позиции', FALLBACK: 'Резервная конфигурация',
    MEDIA: 'Чтение аудиофайла', RTP_UNKNOWN: 'Нет данных о передаче',
    XRUN: 'Прерывание аудиобуфера', CAPTURE: 'Потеря записи',
    SPACE: 'Недостаточно места', STORAGE_STATUS: 'Состояние диска неизвестно',
    STORAGE_WRITE_USB: 'Ошибка записи на USB', STORAGE_WRITE_RAM: 'Ошибка записи в память',
    STORAGE_WRITE_MEDIA: 'Ошибка записи на внутренний диск',
    V2_SEEK: 'Перемотка', V2_RESTART: 'Запуск сначала', V2_RANDOM: 'Случайный запуск',
    V2_RESHUFFLE: 'Перемешивание',
    ENGINE: 'Нет связи с аудиодвижком', OUTPUT: 'Аудиовыход не готов',
    STALL: 'Остановка аудиопотока', PTP: 'Синхронизация часов', RTP: 'Передача звука',
    MQTT: 'Связь MQTT', JOB_FAILED: 'Ошибка фонового задания',
    V2_PLAY: 'Пуск', V2_PAUSE: 'Пауза', V2_STOP: 'Остановка', V2_RESUME: 'Продолжение',
    V2_APPLY: 'Применение редакции', V2_MUTE: 'Отключение звука',
    V2_GAINDB: 'Изменение уровня', STOP_ALL: 'Общая остановка',
    active: 'Активна', resolved: 'Устранена', critical: 'Критическая',
    error: 'Ошибка', warning: 'Предупреждение', ack: 'Подтверждено',
    media: 'Внутренний диск', ram: 'Оперативная память', usb: 'USB',
  }
  const describe = (code: string) => words[code] ? words[code] + ' · ' + code : code
  let loading = false
  async function update() {
    if (loading || document.hidden) return
    loading = true
    try {
      data.value = await api<Diagnostics>('diagnostics', 'GET', undefined, undefined, AbortSignal.timeout(5000))
      last.value = new Date().toLocaleTimeString()
      stale.value = false
    } catch {
      stale.value = true
    } finally {
      loading = false
    }
  }
  async function acknowledge(code: string) {
    await api('diagnostics/' + encodeURIComponent(code) + '/ack', 'POST')
    await update()
  }
  async function check() {
    if (checking.value) return
    checking.value = true
    checks.value = {}
    const timeout = AbortSignal.timeout(10000)
    try {
      checks.value = (await api<{ checks: Record<string, boolean | null> }>(
        'preflight', 'POST', undefined, undefined, timeout)).checks
      result.value = 'Проверено в ' + new Date().toLocaleTimeString()
    } catch (e) {
      result.value = timeout.aborted ? 'Время ожидания истекло' : 'Ошибка проверки · ' + (e as Error).message
    } finally {
      checking.value = false
    }
  }
  update()
  const timer = setInterval(update, 3000)
  window.addEventListener('runtime-change', update)
  document.addEventListener('visibilitychange', update)
  const unmount = view(
    root,
    'Diagnostics',
    () => [
      h(
        Teleport,
        { to: heading },
        <div class="line tabs">
          {['Монитор', 'Готовность', 'Журнал'].map((name, index) => (
            <button
              class={tab.value === index ? 'on' : ''}
              aria-pressed={tab.value === index}
              onClick={() => { tab.value = index; if (index === 2) update() }}
            >
              {name}
            </button>
          ))}
        </div>,
      ),
      <article class="banner line" hidden={tab.value !== 0}>
        <h2 class="grow">Ожидание данных</h2>
        <button onClick={() => (tab.value = 1)}>Готовность →</button>
      </article>,
      <div class="grid units" hidden={tab.value !== 0}>
        {blocks.map(([name, metrics], i) => (
          <article>
            <h2>
              {icon(icons[i])}
              {name}
            </h2>
            {Object.entries(metrics).map(([k, t]) => (
              <div class="row">
                <span class="grow">{t}</span>
                <h2 data-metric={k}>—</h2>
              </div>
            ))}
          </article>
        ))}
      </div>,
      <article hidden={tab.value !== 0}>
        <div class="line">
          <h2 class="grow">Аудиоцикл · мкс</h2>
          <span class="good">Рендер</span>
          <span class="ice">Пробуждение</span>
          <small>Последняя минута</small>
        </div>
        <canvas class="cycle" width={1200} height={180} />
      </article>,
      <div class="line" hidden={tab.value !== 1}>
        <button class="primary" disabled={checking.value} onClick={check}>
          Проверить готовность
        </button>
        <span role="status">{checking.value ? "Идёт проверка…" : result.value}</span>
        <a download="" href="/api/v2/diagnostics/export">
          Экспорт ZIP
        </a>
      </div>,
      <div class="grid" hidden={tab.value !== 1}>
        {Object.entries(checks.value).map(([k, v]) => (
          <span class={v === null ? 'idle' : v ? 'good' : 'warn'}>
            {labels[k] || k} ·{' '}
            {v === null ? 'Нет данных' : v ? 'Готово' : 'Проверить'}
          </span>
        ))}
      </div>,
      <article>
        <h2>Неисправности</h2>
        <small>{stale.value ? "Данные устарели · " : ""}{last.value && "Обновлено в " + last.value}</small>
        <div class="stack">
          {!data.value ? (
            <small>Нет данных</small>
          ) : !data.value.issues.length ? (
            'Зарегистрированных неисправностей нет'
          ) : (
            data.value.issues.map((i) => (
              <div class="line">
                <strong class={i.active ? 'warn' : 'good'}>{describe(i.code)}</strong>
                <span>{describe(i.severity)}</span>
                {!!i.ack && <small>Подтверждено</small>}
                <span class="grow">{i.active ? 'Активна' : 'Устранена'}</span>
                <small>
                  {i.last} · {i.count}
                </small>
                {!i.ack && (
                  <button onClick={() => acknowledge(i.code)}>
                    Квитировать
                  </button>
                )}
              </div>
            ))
          )}
        </div>
      </article>,
      <article hidden={tab.value !== 2}>
        <h2>Журнал</h2>
        <div class="scroll">
          {data.value?.events
            .slice()
            .reverse()
            .map(([ts, code, s]) => (
              <div class="row">
                <small>{ts}</small>
                <span class="grow">{describe(code)}</span>
                <small>{describe(s)}</small>
              </div>
            ))}
        </div>
      </article>,
    ],
    note,
  )
  return () => {
    clearInterval(timer)
    window.removeEventListener('runtime-change', update)
    document.removeEventListener('visibilitychange', update)
    unmount()
  }
}
