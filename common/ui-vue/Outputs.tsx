import { ref, h, Teleport } from 'vue'
import { choices, field, entry, button, form } from './Forms'
import { view, type Api, type Notify, type Command } from './View'
import type { Installation } from './Draft'

type Output = Installation['outputs'][number]
type Options = {
  channels: Output[]
  active: Output[]
  live: boolean
  index: number
  select: (i: number) => void
  change: <K extends keyof Output>(i: number, key: K, value: Output[K]) => void
  command: (i: number, key: string, value: unknown) => Promise<unknown>
  test: (i: number) => void
  edit: (i: number) => void
}
type Hooks = {
  mixer: (root: HTMLElement, options: Options) => unknown
  select: (i: number) => void
  mode: (live: boolean) => void
  notify: () => void
  render: () => void
  api: Api
  note: Notify
  command: Command
  showEditor: (title: string, fn: (root: HTMLElement) => () => void) => void
  close: () => void
}

function testTone(channel: number, ctx: Hooks) {
  const kind = ref('0'),
    hz = ref('400'),
    seconds = ref('2'),
    gainDb = ref('-36')
  ctx.showEditor('Проверка CH' + channel, (node) =>
    form(
      node,
      'TestTone',
      () => [
        <small>Сигнал пойдёт на реальный выход.</small>,
        field(
          'Сигнал',
          choices(
            { '0': 'Синус', '1': 'Белый шум', '2': 'Розовый шум' },
            kind.value,
            (v) => (kind.value = v),
          ),
        ),
        field(
          'Частота, Гц',
          entry(hz.value, (v) => (hz.value = v), {
            disabled: kind.value !== '0',
            type: 'number',
            min: 20,
            max: 20000,
          }),
        ),
        field(
          'Длительность, с',
          entry(seconds.value, (v) => (seconds.value = v), {
            type: 'number',
            min: 1,
            max: 60,
          }),
        ),
        field(
          'Уровень, дБ',
          entry(gainDb.value, (v) => (gainDb.value = v), {
            type: 'number',
            min: -80,
            max: -12,
          }),
        ),
        <button class="danger">Подать тон</button>,
      ],
      async () => {
        const query = new URLSearchParams({
          confirm: 'true',
          channel: String(channel),
          kind: kind.value,
          hz: kind.value === '0' ? hz.value : '400',
          seconds: seconds.value,
          gainDb: gainDb.value,
        })
        await ctx.api('generator?' + query, 'POST')
        ctx.close()
      },
    ),
  )
}

export function outputs(
  root: HTMLElement,
  heading: Element,
  channels: Output[],
  active: Output[],
  live: boolean,
  index: number,
  ctx: Hooks,
) {
  function rename(i: number) {
    const name = ref(channels[i].name)
    ctx.showEditor('Выход CH' + (i + 1), (node) =>
      form(
        node,
        'OutputName',
        () => [
          field(
            'Название',
            entry(name.value, (v) => (name.value = v), {
              type: 'text',
              maxlength: 128,
            }),
          ),
          <button class="primary">Готово</button>,
        ],
        () => {
          if (!name.value.trim()) throw Error('Введите имя выхода')
          channels[i].name = name.value.trim()
          ctx.close()
          ctx.render()
        },
      ),
    )
  }
  function mount(element: HTMLElement) {
    const update = ctx.mixer(element, {
      channels,
      active,
      live,
      index,
      select: ctx.select,
      change: (i, key, v) => {
        channels[i][key] = v
        ctx.notify()
      },
      command: (i, key, value) =>
        ctx.command(null, key, { output: i + 1, value }),
      edit: rename,
      test: (i) => testTone(i + 1, ctx),
    })
    Object.assign(element, { update })
  }
  return view(
    root,
    'Outputs',
    () => [
      h(Teleport, { to: '#outputMode' }, live ? 'Эфир' : 'Черновик'),
      h(Teleport, { to: heading }, [
        <small>{channels.length} выходов · 48 кГц</small>,
        <small>
          {live
            ? 'Фейдер и Mute сразу меняют звук. Лимитер изменится после применения.'
            : 'Правки в черновике. Индикаторы показывают эфир.'}
        </small>,
        button('Эфир', () => ctx.mode(true), live ? 'on' : ''),
        button('Настройки', () => ctx.mode(false), live ? '' : 'on'),
        button('Стоп тест', () => ctx.api('generator/stop', 'POST'), 'remove'),
      ]),
      <div
        class="mixer"
        id="aes67-outputs"
        onVnodeMounted={(v) => mount(v.el as HTMLElement)}
      />,
    ],
    ctx.note,
  )
}
