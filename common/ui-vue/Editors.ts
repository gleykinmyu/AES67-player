import { h, ref, reactive, toRaw } from 'vue'
import {
  button,
  checkbox,
  checkList,
  choices,
  entry,
  field,
  form,
  level,
} from './Forms'
import type { Group, Installation, Media, Player, Role, Route } from './Draft'
import { channelName } from './Routing'

const accept = (title: string) => h('button', { class: 'primary' }, title)
const nameEditor = (name: string, update: (v: string) => void) =>
  field(
    'Название',
    entry(name, update, { type: 'text', maxlength: 128, pattern: '.*\\S.*' }),
  )
const label = (p: Player) => 'P' + p.id + ' · ' + p.name

export function editGroup(
  root: HTMLElement,
  doc: Installation,
  group: Group | undefined,
  commit: (name: string, players: number[]) => void,
  remove: () => void,
) {
  const name = ref(group?.name || ''),
    selected = ref(group?.players.slice() || [])
  return form(
    root,
    'EditGroup',
    () => [
      nameEditor(name.value, (v) => (name.value = v)),
      checkList(
        doc.players.map((p) => [p.id, label(p)]),
        selected.value,
        (v) => (selected.value = v),
      ),
      accept('Готово'),
      group &&
        button(
          'Удалить группу',
          () => {
            if (confirm('Убрать группу, сохранив её плееры?')) remove()
          },
          'remove',
        ),
    ],
    () => commit(name.value.trim(), selected.value.slice()),
  )
}

export function createPlayer(
  root: HTMLElement,
  copy: Player | undefined,
  commit: (p: Omit<Player, 'id'>) => void,
) {
  const name = ref(copy ? copy.name.slice(0, 120) + ' · копия' : ''),
    role = ref<Role>(copy?.role ?? 'music')
  return form(
    root,
    'CreatePlayer',
    () => [
      nameEditor(name.value, (v) => (name.value = v)),
      !copy &&
        field(
          'Роль',
          choices(
            { music: 'Музыка', messages: 'Сообщения' },
            role.value,
            (v) => (role.value = v as Role),
          ),
        ),
      accept('Создать'),
    ],
    () =>
      commit({
        ...(copy
          ? structuredClone(copy)
          : {
              role: role.value,
              mode: role.value === 'music' ? 'playlist' : 'single',
              tracks: [],
              mute: false,
              normalize: false,
              gainDb: 0,
              loop: false,
              inMs: null,
              outMs: null,
            }),
        name: name.value.trim(),
        startup: 'stop',
        protected: false,
      }),
  )
}

export function pickFiles(
  root: HTMLElement,
  files: (Media & { name: string })[],
  save: (ids: number[]) => void,
) {
  const selected = ref<number[]>([])
  return form(
    root,
    'PickFiles',
    () => [
      checkList(
        files.map((f, i) => [i, f.name + ' · ' + f.storage]),
        selected.value,
        (v) => (selected.value = v),
      ),
      !files.length &&
        h('small', 'Сначала загрузите материалы в разделе «Файлы».'),
      h(
        'button',
        { class: 'primary', disabled: !selected.value.length },
        'Добавить',
      ),
    ],
    () => save(selected.value),
  )
}

export function editRoute(
  root: HTMLElement,
  doc: Installation,
  p: Player,
  output: number,
  done: () => void,
) {
  const original = doc.routes.find(
    (r) => r.player === p.id && r.output === output,
  )
  const r = reactive<Route>(
    original
      ? structuredClone(original)
      : {
          player: p.id,
          output,
          gainDb: 0,
          mute: false,
          effect: 'OFF',
          trigger: 'AUTO',
          depthDb: -20,
          attackMs: 200,
          holdMs: 300,
          releaseMs: 1500,
          before: true,
          sources: [],
        },
  )
  const times = [
    ['attackMs', 'Атака'],
    ['holdMs', 'Удержание'],
    ['releaseMs', 'Возврат'],
  ] as const
  const speech = doc.players.filter((x) => x.role === 'messages')
  const overlaps = speech.filter(
    (x) =>
      x.id !== p.id &&
      doc.routes.some(
        (link) => link.player === x.id && link.output === output && !link.mute,
      ),
  )
  const initial = JSON.stringify(r)
  const dispose = form(
    root,
    'EditRoute',
    () => [
      h(
        'h2',
        label(p) + ' → ' + channelName(doc.outputs[output - 1], output),
      ),
      JSON.stringify(r) !== initial &&
        h('small', { class: 'warn' }, 'Изменения маршрута ещё не внесены в черновик'),
      p.role === 'messages' &&
        !r.mute &&
        overlaps.length > 0 &&
        h(
          'small',
          { class: 'warn' },
          'На этом выходе речь может звучать одновременно с ' +
            overlaps.map(label).join(', '),
        ),
      h('div', { class: 'fields' }, [
        field(
          'Маршрут, дБ',
          level(r.gainDb, (v) => (r.gainDb = v)),
        ),
        checkbox('Mute', r.mute, (v) => (r.mute = v)),
        p.role === 'music' &&
          field(
            'При сообщениях',
            choices(
              { OFF: 'Без приглушения', DUCK: 'Приглушить', MUTE: 'Отключить' },
              r.effect,
              (v) => (r.effect = v as Route['effect']),
            ),
          ),
        ...(r.effect === 'OFF'
          ? []
          : [
              field(
                'Источник',
                choices(
                  { AUTO: 'На том же выходе', MANUAL: 'Выбрать вручную' },
                  r.trigger,
                  (v) => {
                    r.trigger = v as Route['trigger']
                    if (v === 'AUTO') r.sources = []
                  },
                ),
              ),
              r.trigger === 'MANUAL' &&
                checkList(
                  speech.map((x) => [x.id, label(x)]),
                  r.sources,
                  (ids) => (r.sources = ids),
                ),
              r.effect === 'DUCK' &&
                field(
                  'Глубина',
                  level(r.depthDb, (v) => (r.depthDb = v), 0),
                ),
              ...times.map(([k, title]) =>
                field(
                  title + ', мс',
                  entry(r[k], (v) => (r[k] = Number(v)), {
                    type: 'number',
                    min: 0,
                    max: 60000,
                  }),
                ),
              ),
              checkbox(
                'Приглушить до запуска',
                r.before,
                (v) => (r.before = v),
              ),
            ]),
      ]),
      h('div', { class: 'line' }, [
        accept('Готово'),
        button('Отмена', done),
        original &&
          button(
            'Убрать маршрут',
            () => {
              doc.routes.splice(doc.routes.indexOf(original), 1)
              done()
            },
            'remove',
          ),
      ]),
    ],
    () => {
      const route = structuredClone(toRaw(r))
      if (original) Object.assign(original, route)
      else doc.routes.push(route)
      done()
    },
  )
  return {
    dispose,
    dirty: () => JSON.stringify(r) !== initial || !!root.querySelector('input:invalid'),
  }
}
