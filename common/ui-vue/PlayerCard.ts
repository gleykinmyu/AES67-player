import { createApp, h, reactive, ref, type VNodeChild } from 'vue'
import {
  button,
  checkbox,
  checkList,
  choices,
  entry,
  field,
  level,
} from './Forms'
import type { Installation, Player, Role, Track } from './Draft'

type Context = {
  notifyChange: () => void
  rename: (name: string) => void
  refresh: () => void
  copy: () => void
  pick: () => void
  label: (t: Track) => string
  fileName: (t: Track) => string
  note: (message: string) => void
  icon: { pen: string; settings: string }
}

const line = (...children: VNodeChild[]) =>
  h('div', { class: 'line' }, children)
const small = (text: string) => h('small', text)
const badge = (text: string) => h('span', { class: 'tag' }, text)
const icon = (d: string) =>
  h('svg', { class: 'icon', viewBox: '0 0 24 24', 'aria-hidden': true }, [
    h('path', { d }),
  ])

export function mountPlayer(
  root: HTMLElement,
  doc: Installation,
  source: Player,
  ctx: Context,
) {
  const player = reactive(source)
  const open = ref(false)
  const expanded = reactive(new Set<number>())
  const selected = () => doc.groups.filter((g) => g.players.includes(player.id))
  const label = ref(player.name)
  const timestamps = (key: 'inMs' | 'outMs', fallback: number) =>
    h('input', {
      type: 'number',
      min: 0,
      max: 60000,
      required: true,
      value: player[key] ?? fallback,
      onChange: (e: Event) => {
        const input = e.target as HTMLInputElement
        if (!input.checkValidity()) {
          input.value = String(player[key] ?? fallback)
          return ctx.note('Проверьте диапазон значения')
        }
        player[key] = input.valueAsNumber
        ctx.notifyChange()
      },
    })
  function change<T extends keyof Player>(k: T, value: Player[T]) {
    player[k] = value
    ctx.notifyChange()
  }
  function changeRole(v: string) {
    if (
      player.tracks.length ||
      doc.routes.some(
        (r) => r.player === player.id || r.sources.includes(player.id),
      )
    ) {
      ctx.note('Сначала освободите треки и маршруты')
      return ctx.refresh()
    }
    player.role = v as Role
    player.startup = 'stop'
    ctx.refresh()
  }
  function remove() {
    const id = player.id
    if (!confirm('Удалить P' + id + ' с маршрутами и назначениями?')) return
    doc.players = doc.players.filter((p) => p.id !== id)
    for (const group of doc.groups)
      group.players = group.players.filter((i) => i !== id)
    doc.routes = doc.routes.filter((r) => r.player !== id)
    for (const r of doc.routes) r.sources = r.sources.filter((i) => i !== id)
    ctx.refresh()
  }
  function inspector() {
    const music = player.role === 'music'
    return h('div', { class: 'fields', hidden: !open.value }, [
      h('h2', 'Параметры P' + player.id),
      field(
        'Название',
        entry(
          label.value,
          (v) => {
            label.value = v
            if (v.trim()) {
              change('name', v.trim())
              ctx.rename(player.name)
            }
          },
          {
            maxlength: 128,
            onBlur: () => {
              label.value = player.name
            },
          },
        ),
      ),
      field(
        'Роль',
        choices(
          { music: 'Музыка', messages: 'Сообщения' },
          player.role,
          changeRole,
        ),
      ),
      field(
        'Режим',
        choices(
          { playlist: 'Плейлист', single: 'По одному' },
          player.mode,
          (v) => {
            player.mode = v as Player['mode']
            ctx.refresh()
          },
        ),
      ),
      player.mode === 'playlist' &&
        checkbox('Повторять', player.loop, (v) => change('loop', v)),
      music &&
        field(
          'При включении',
          choices(
            {
              stop: 'Стоп',
              always: 'Всегда запускать',
              restore: 'Восстановить позицию',
              random: 'Случайная позиция',
            },
            player.startup,
            (v) => change('startup', v as Player['startup']),
          ),
        ),
      checkbox('Нормализация', player.normalize, (v) => change('normalize', v)),
      field('Появление, мс', timestamps('inMs', music ? 2000 : 10)),
      field('Затухание, мс', timestamps('outMs', music ? 3000 : 100)),
      checkbox('Защитить от загрузки шоу', player.protected, (v) => {
        player.protected = v
        ctx.refresh()
      }),
      h('h2', 'Группы'),
      checkList(
        doc.groups.map((g) => [g.id, g.name]),
        selected().map((g) => g.id),
        (ids) => {
          for (const group of doc.groups) {
            const member = group.players.includes(player.id)
            if (ids.includes(group.id) === member) continue
            if (member)
              group.players = group.players.filter((i) => i !== player.id)
            else group.players.push(player.id)
          }
          ctx.refresh()
        },
      ),
      line(button('Копировать', ctx.copy), button('Удалить', remove, 'remove')),
    ])
  }
  function move(from: number, to: number) {
    if (from < 0 || from === to || to < 0 || to >= player.tracks.length) return
    player.tracks.splice(to, 0, ...player.tracks.splice(from, 1))
    ctx.notifyChange()
  }
  function trackRow(track: Track, index: number) {
    const key = 'application/x-player-track'
    const description = 'Параметры трека ' + track.id
    const show = expanded.has(track.id)
    return [
      h(
        'div',
        {
          class: 'row',
          key: track.id,
          'data-track-id': track.id,
          draggable: true,
          onDragstart: (e: DragEvent) => {
            if (!e.dataTransfer) return
            e.dataTransfer.effectAllowed = 'move'
            e.dataTransfer.setData(key, String(track.id))
          },
          onDragover: (e: DragEvent) => {
            if (e.dataTransfer?.types.includes(key)) e.preventDefault()
          },
          onDrop: (e: DragEvent) => {
            e.preventDefault()
            const id = Number(e.dataTransfer?.getData(key))
            move(
              player.tracks.findIndex((t) => t.id === id),
              index,
            )
          },
        },
        [
          badge('#' + track.id),
          h('span', { class: 'grow' }, ctx.label(track)),
          small(track.gainDb + ' дБ'),
          h(
            'button',
            {
              type: 'button',
              class: 'tool',
              title: description,
              'aria-label': description,
              'aria-expanded': show,
              'data-edit-track': track.id,
              onClick: () =>
                show ? expanded.delete(track.id) : expanded.add(track.id),
            },
            [icon(ctx.icon.pen)],
          ),
        ],
      ),
      show &&
        h('div', { class: 'stack', key: 'edit-' + track.id }, [
          level(track.gainDb, (v) => {
            track.gainDb = v
            ctx.notifyChange()
          }),
          h('details', [
            h('summary', 'Параметры файла'),
            small(ctx.fileName(track)),
            field(
              'Канал',
              choices(
                { mix: 'Моно', left: 'Левый', right: 'Правый', equal: 'Сумма' },
                track.mode,
                (v) => {
                  track.mode = v
                  ctx.notifyChange()
                },
              ),
            ),
            checkbox('Потоковое чтение', track.stream, (v) => {
              track.stream = v
              ctx.notifyChange()
            }),
          ]),
          line(
            button('Выше', () => move(index, index - 1)),
            button('Ниже', () => move(index, index + 1)),
            button(
              'Убрать',
              () => {
                expanded.delete(track.id)
                player.tracks.splice(index, 1)
                ctx.notifyChange()
              },
              'remove',
            ),
          ),
        ]),
    ]
  }
  const app = createApp({
    name: 'PlayerCard',
    setup: () => () => [
      line(
        h('h2', { class: 'grow' }, player.name),
        small('ID ' + player.id),
        h(
          'details',
          {
            class: 'options',
            open: open.value,
            onToggle: (e: Event) =>
              (open.value = (e.target as HTMLDetailsElement).open),
          },
          h('summary', { class: 'inline' }, [
            icon(ctx.icon.settings),
            'Настройки плеера',
          ]),
        ),
      ),
      h('small', { id: 'slotOrigin' }),
      inspector(),
      line(
        small('Группы'),
        ...selected().map((g) => badge(g.name)),
        button('Изменить', () => (open.value = true), 'compact'),
      ),
      line(
        h(
          'span',
          { class: 'grow' },
          (player.mode === 'playlist' ? 'Плейлист' : 'Записи') +
            ' · ' +
            player.tracks.length,
        ),
        button('+ Треки', ctx.pick),
      ),
      h('div', { class: 'scroll' }, player.tracks.flatMap(trackRow)),
      h('div', { class: 'line volume' }, [
        checkbox('Mute', player.mute, (v) => change('mute', v)),
        level(player.gainDb, (v) => change('gainDb', v)),
      ]),
    ],
  })
  app.mount(root)
  return () => app.unmount()
}
