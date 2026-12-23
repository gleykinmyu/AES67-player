import { createApp, defineComponent, h, reactive, ref, shallowRef } from 'vue'

type Link = { name: string; path: string }
type Snapshot = {
  engine?: string
  revision?: number
  degraded?: boolean
  xruns?: number
  drops?: number
  error?: string
  rtp?: boolean
  ptp?: string
}

function icon(path: string) {
  return h(
    'svg',
    { class: 'icon', viewBox: '0 0 24 24', 'aria-hidden': 'true' },
    [h('path', { d: path })],
  )
}

const Navigation = defineComponent({
  name: 'Navigation',
  props: { links: { type: Array<Link>, required: true }, current: String },
  emits: { select: (name: string) => !!name },
  setup(props, { emit }) {
    return () =>
      h(
        'nav',
        { 'aria-label': 'Разделы' },
        props.links.map(({ name, path }) =>
          h(
            'button',
            {
              key: name,
              'aria-current': name === props.current ? 'page' : undefined,
              onClick: () => emit('select', name),
            },
            [icon(path), name],
          ),
        ),
      )
  },
})

function indicator(id: string, label: string, color: string) {
  return h('button', { id, class: color }, label)
}

function transportIndicators(s: Snapshot) {
  const local = s.ptp === 'disabled'
  const degraded = s.degraded || s.xruns || s.drops
  return [
    !s.engine
      ? indicator(
          'engine',
          s.error === 'STALE' ? 'Данные устарели' : 'Нет связи',
          'bad',
        )
      : degraded
        ? indicator('engine', 'Движок · проверить', 'warn')
        : indicator('engine', 'Движок', 'good'),
    local
      ? indicator('rtp', 'AES67 выкл.', 'idle')
      : s.rtp === true
        ? indicator('rtp', 'AES67 · RTP', 'good')
        : s.rtp === false
          ? indicator('rtp', 'AES67 · сбой', 'bad')
          : indicator('rtp', 'AES67 · нет данных', 'idle'),
    local
      ? indicator('ptp', 'PTP выкл.', 'idle')
      : s.ptp === 'locked'
        ? indicator('ptp', 'PTP · синхр.', 'good')
        : s.ptp
          ? indicator('ptp', 'PTP · нет синхр.', 'warn')
          : indicator('ptp', 'PTP · нет данных', 'idle'),
  ]
}

export function mountShell(links: Link[], navigate: (page: string) => void) {
  const current = ref(links[0].name)
  const snapshot = shallowRef<Snapshot>({})
  const changes = reactive({
    version: 0,
    revision: 0,
    dirty: false,
    changed: false,
    pending: false,
  })
  const Transport = defineComponent({
    name: 'Transport',
    setup: () => () =>
      h(
        'div',
        {
          class: 'line lamps',
          onClick: () => navigate('Диагностика'),
        },
        transportIndicators(snapshot.value),
      ),
  })
  const DraftBar = defineComponent({
    name: 'DraftBar',
    setup: () => () => {
      const { revision, version, dirty, changed, pending } = changes
      const available = snapshot.value.revision ?? 0
      const state = dirty
        ? 'Не сохранено'
        : changed
          ? 'Ожидает применения'
          : available && available !== revision ? 'Другая редакция' : 'Применён'
      return h(
        'div',
        {
          id: 'changes',
          class: 'line',
          hidden: !dirty && !changed && (!available || available === revision),
        },
        [
          h(
            'span',
            { id: 'revision', class: 'grow' },
            'Основа черновика № ' +
              revision +
              ' / Черновик ' +
              version +
              ' · ' +
              state +
              (available && available !== revision
                ? ' · Эфир № ' + available + ' · обновите данные'
                : ''),
          ),
          h(
            'button',
            { id: 'restore', hidden: dirty || !changed, disabled: pending },
            'Вернуть активную',
          ),
          h(
            'button',
            { id: 'discard', hidden: !dirty, disabled: pending || !dirty },
            'Отменить',
          ),
          h(
            'button',
            { id: 'save', disabled: pending || !dirty },
            'В черновик',
          ),
          h(
            'button',
            { id: 'apply', class: 'primary', disabled: pending || !changed },
            'Применить',
          ),
        ],
      )
    },
  })
  createApp({
    name: 'PlayerPanel',
    setup: () => () => [
      h('header', { class: 'line' }, [
        h(
          'svg',
          {
            width: 30,
            height: 32,
            viewBox: '0 0 30 32',
            'aria-hidden': 'true',
          },
          [
            h('path', {
              stroke: 'currentColor',
              'stroke-width': 3,
              'stroke-linecap': 'round',
              d: 'M3 13v6M9 7v18M15 3v26M21 9v14M27 13v6',
            }),
          ],
        ),
        h('div', { class: 'ident' }, [
          h('b', { class: 'brand' }, 'AES67 / PLAYER'),
          h('small', { id: 'identity' }),
        ]),
        h('div', { class: 'line actions' }, [
          h('button', { id: 'open' }, [
            icon('M3 10V5h7l3 3h8v3M2 12h20l-3 8H4Z'),
            'Открыть…',
          ]),
          h('button', { id: 'export' }, [
            icon('M3 3h14l4 4v14H3zM7 3v6h9V3M7 21v-8h10v8'),
            'Сохранить как…',
          ]),
        ]),
        h('div', { class: 'emergency' }, [
          h(Transport),
          h('small', { id: 'outputMode' }),
          h('button', { class: 'danger', id: 'panic' }, '■ Стоп всё'),
        ]),
        h('button', { id: 'exit' }, 'Выйти'),
      ]),
      h(Navigation, { links, current: current.value, onSelect: navigate }),
      h(DraftBar),
      h('section', { id: 'body' }),
    ],
  }).mount('main')
  return { current, snapshot, changes }
}
