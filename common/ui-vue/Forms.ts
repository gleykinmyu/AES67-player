import { createApp, h, ref, type VNode, type VNodeChild } from 'vue'
export function field(label: string, node: VNode) {
  return h('label', [label, node])
}

export function choices(
  options: Record<string, string>,
  value: string,
  update: (v: string) => void,
) {
  return h(
    'select',
    {
      value,
      onChange: (e: Event) => update((e.target as HTMLSelectElement).value),
    },
    Object.entries(options).map(([v, name]) => h('option', { value: v }, name)),
  )
}

export function entry(
  value: string | number,
  update: (v: string) => void,
  props: object = {},
) {
  return h('input', {
    value,
    required: true,
    onInput: (e: Event) => update((e.target as HTMLInputElement).value),
    ...props,
  })
}

export function checkbox(
  label: string,
  checked: boolean,
  change: (v: boolean) => void,
) {
  return h('label', { class: 'line' }, [
    h('input', {
      type: 'checkbox',
      checked,
      onChange: (e: Event) => change((e.target as HTMLInputElement).checked),
    }),
    label,
  ])
}
export function checkList(
  items: [number, string][],
  values: number[],
  update: (ids: number[]) => void,
) {
  return h(
    'div',
    { class: 'scroll' },
    items.map(([id, name]) =>
      checkbox(name, values.includes(id), (on) => {
        update(on ? [...values, id] : values.filter((x) => x !== id))
      }),
    ),
  )
}
export function button(name: string, fn: () => void, cls = '') {
  return h('button', { type: 'button', class: cls, onClick: fn }, name)
}
export function level(value: number, update: (n: number) => void, max = 12) {
  const props = { min: -80, max, step: 0.1 }
  return h('div', { class: 'grade' }, [
    entry(value, (v) => update(Number(v)), {
      ...props,
      type: 'range',
      'aria-label': 'Уровень, дБ',
      style: { '--fill': ((value + 80) * 100) / (max + 80) + '%' },
    }),
    h('div', { class: 'line' }, [
      h('input', {
        ...props,
        type: 'number',
        required: true,
        class: 'db',
        value,
        onChange: (e: Event) => {
          const target = e.target as HTMLInputElement
          if (target.checkValidity()) update(target.valueAsNumber)
        },
      }),
      h('small', 'дБ'),
    ]),
  ])
}

export function form(
  root: HTMLElement,
  name: string,
  content: () => VNodeChild[],
  submit: () => void | Promise<void>,
) {
  const busy = ref(false),
    error = ref('')
  const app = createApp({
    name,
    setup: () => () =>
      h(
        'form',
        {
          onSubmit: async (e: Event) => {
            e.preventDefault()
            if (busy.value) return
            busy.value = true
            error.value = ''
            try {
              await submit()
            } catch (e) {
              error.value = e instanceof Error ? e.message : 'Ошибка операции'
            } finally {
              busy.value = false
            }
          },
        },
        [
          h(
            'fieldset',
            { class: 'stack hostFields', disabled: busy.value },
            content(),
          ),
          error.value && h('p', { role: 'alert', class: 'bad' }, error.value),
        ],
      ),
  })
  app.mount(root)
  return () => app.unmount()
}
