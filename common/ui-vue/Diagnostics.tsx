import { ref, Teleport, h } from 'vue'
import { view, icon, type Api, type Notify } from './View'

type Diagnostics = {
  issues: {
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
  async function update() {
    data.value = await api<Diagnostics>('diagnostics')
  }
  async function acknowledge(code: string) {
    await api('diagnostics/' + encodeURIComponent(code) + '/ack', 'POST')
    await update()
  }
  async function check() {
    checks.value = {}
    checks.value = (
      await api<{ checks: Record<string, boolean | null> }>('preflight', 'POST')
    ).checks
  }
  update().catch((e) => {
    if (root.isConnected) note(e.message)
  })
  return view(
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
              onClick={() => (tab.value = index)}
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
        <button class="primary" onClick={check}>
          Проверить готовность
        </button>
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
        <div class="stack">
          {!data.value ? (
            <small>Нет данных</small>
          ) : !data.value.issues.length ? (
            'Зарегистрированных неисправностей нет'
          ) : (
            data.value.issues.map((i) => (
              <div class="line">
                <strong class={i.active ? 'warn' : 'good'}>{i.code}</strong>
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
                <span class="grow">{code}</span>
                <small>{s}</small>
              </div>
            ))}
        </div>
      </article>,
    ],
    note,
  )
}
