import { createApp, defineComponent, h, ref } from 'vue'

type Player = { id: number; name: string; role: 'music' | 'messages' }
type Output = { name: string }
type Position = { player: number; output: number }
type Route = Position & {
  gainDb: number
  mute: boolean
  effect: 'OFF' | 'DUCK' | 'MUTE'
  depthDb: number
}
const key = (p: number, ch: number) => p + ':' + ch
export const channelName = (output: Output, channel: number) => {
  const id = 'CH' + channel
  return output.name === id ? id : id + ' · ' + output.name
}

export function matrixAddress(
  table: HTMLElement, players: Player[], outputs: Output[],
) {
  const tools = document.createElement('div')
  tools.className = 'line'
  const input = document.createElement('input')
  input.type = 'search'
  input.placeholder = 'Имя или ID плеера'
  input.setAttribute('aria-label', 'Найти плеер в матрице')
  const address = document.createElement('small')
  address.className = 'grow'
  address.style.overflowWrap = 'anywhere'
  address.setAttribute('aria-live', 'polite')
  function show(e: Event) {
    const button = (e.target as Element).closest<HTMLButtonElement>('[data-cell]')
    if (button) address.textContent = button.title
  }
  table.addEventListener('focusin', show)
  table.addEventListener('pointerover', show)
  table.addEventListener('pointerdown', show)
  const find = document.createElement('button')
  find.type = 'button'
  find.textContent = 'Найти'
  find.onclick = () => {
    const text = input.value.trim().toLocaleLowerCase()
    const target = players.find((p) => String(p.id) === text.replace(/^p/, '')) ||
      players.find((p) => text && p.name.toLocaleLowerCase().includes(text))
    if (!target) {
      address.textContent = 'В этой выборке плеер не найден'
      return
    }
    const selected = table.querySelector<HTMLElement>('.chosen')
    const row = Number(selected?.dataset.cell?.split(':')[1]) || 1
    const cell = table.querySelector<HTMLElement>('[data-cell="' + key(target.id, row) + '"]')
    cell?.focus({ preventScroll: true })
    cell?.scrollIntoView({ block: 'nearest', inline: 'center' })
    address.textContent = 'P' + target.id + ' · ' + target.name +
      ' → ' + channelName(outputs[row - 1], row)
  }
  input.onkeydown = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      find.click()
    }
  }
  tools.append(input, find, address)
  return tools
}

export const RoutingMatrix = defineComponent({
  name: 'RoutingMatrix',
  props: {
    players: { type: Array<Player>, required: true },
    outputs: { type: Array<Output>, required: true },
    routes: { type: Array<Route>, required: true },
    selected: String,
  },
  emits: {
    choose: (player: Player, channel: number) => channel > 0 && !!player.id,
  },
  setup(props, { emit }) {
    const hover = ref<number>()
    const highlight = (p: Player) => ({ highlight: p.id === hover.value })
    function button(p: Player, out: Output, n: number, route?: Route) {
      const gain = !route ? '+' : route.mute ? 'Mute' : route.gainDb + ' дБ'
      const depth =
        !route || route.effect === 'OFF'
          ? ''
          : route.effect === 'DUCK'
            ? '↓ ' + route.depthDb + ' дБ'
            : '↓ Mute'
      const address = key(p.id, n)
      const label = 'P' + p.id + ' · ' + p.name + ' → ' + channelName(out, n)
      return h(
        'td',
        { key: p.id, class: highlight(p) },
        h(
          'button',
          {
            type: 'button',
            title: label,
            'aria-label': [label, route ? gain : 'Добавить маршрут', depth]
              .filter(Boolean)
              .join(' · '),
            'aria-pressed': props.selected === address,
            'data-cell': address,
            class: {
              routed: !!route,
              duck: !!depth,
              chosen: props.selected === address,
            },
            onClick: () => emit('choose', p, n),
            onMouseenter: () => (hover.value = p.id),
            onFocus: () => (hover.value = p.id),
            onBlur: () => (hover.value = undefined),
          },
          [
            gain,
            depth && h('div', depth),
            depth && h('strong', { class: 'warn', 'data-duck': address }),
          ],
        ),
      )
    }
    return () => {
      const routes = new Map(
        props.routes.map((r) => [key(r.player, r.output), r]),
      )
      return props.players.length === 0
        ? h('small', 'Нет плееров для отображения')
        : h(
            'table',
            {
              'aria-label': 'Маршрутизация',
              onMouseleave: () => (hover.value = undefined),
            },
            [
              h(
                'thead',
                h('tr', [
                  h('th', { scope: 'col' }, [
                    h('small', 'Источники →'),
                    h('div', 'Выходы ↓'),
                  ]),
                  ...props.players.map((p) =>
                    h(
                      'th',
                      {
                        key: p.id,
                        scope: 'col',
                        title: 'P' + p.id + ' · ' + p.name,
                        class: [p.role, highlight(p)],
                      },
                      [h('span', p.name), h('small', 'P' + p.id)],
                    ),
                  ),
                ]),
              ),
              h(
                'tbody',
                props.outputs.map((out, i) => {
                  const n = i + 1
                  return h('tr', { key: n }, [
                    h('th', { scope: 'row', title: channelName(out, n) }, [
                      'CH' + n,
                      out.name !== 'CH' + n && h('small', out.name),
                    ]),
                    ...props.players.map((p) =>
                      button(p, out, n, routes.get(key(p.id, n))),
                    ),
                  ])
                }),
              ),
            ],
          )
    }
  },
})

export function mountMatrix(
  root: HTMLElement,
  players: Player[],
  outputs: Output[],
  routes: Route[],
  initial: Position | undefined,
  edit: (player: Player, channel: number) => void,
) {
  const selected = ref(initial && key(initial.player, initial.output))
  const choose = (p: Player, n: number) => {
    selected.value = key(p.id, n)
    edit(p, n)
  }
  const app = createApp({
    setup: () => () =>
      h(RoutingMatrix, {
        players,
        outputs,
        routes,
        selected: selected.value,
        onChoose: choose,
      }),
  })
  app.mount(root)
  return { choose, unmount: () => app.unmount() }
}
