import { createApp, h, onUnmounted, reactive, ref, type VNode } from 'vue'

export const actions: Record<string, string> = {
  'restart-control': 'Перезапустить управление',
  'restart-engine': 'Перезапустить движок',
  'restart-aes67': 'Перезапустить AES67',
  'eject-usb': 'Извлечь USB',
  reboot: 'Перезагрузить устройство',
  poweroff: 'Выключить устройство',
}

type Profile = {
  parent: string
  vid?: number
  method: 'auto' | 'manual' | 'link-local'
  address: string
  metric: number
}

type Api = {
  (
    path: 'network/plan',
    body: Profile,
  ): Promise<{ command: string[]; timeout: number }>
  (
    path: 'network/stage',
    body: { profile: Profile; credentials: { password: string } },
  ): Promise<{ pending: string; expiresIn: number }>
  (path: string, body?: { password: string }): Promise<unknown>
}

function field(label: string, node: VNode) {
  return h('label', [label, node])
}

function choices(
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

function entry(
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

export function hostDialog(
  root: HTMLElement,
  post: Api,
  finish: (msg: string) => void,
  action: string | null,
  interfaces: string[],
) {
  const app = createApp({
    name: 'HostDialog',
    setup() {
      const profile = reactive<Profile>({
        parent: interfaces[0],
        vid: 1,
        method: 'auto',
        address: '',
        metric: 1000,
      })
      const password = ref('')
      const busy = ref(false)
      const error = ref('')
      const plan = ref<{ command: string[]; timeout: number }>()
      const seconds = ref(0)
      const pending = ref('')
      let timer: number | undefined
      let closed = false
      onUnmounted(() => {
        closed = true
        clearInterval(timer)
        password.value = ''
      })

      async function submit(rollback = false) {
        if (busy.value || closed) return
        busy.value = true
        error.value = ''
        try {
          if (action) {
            if (
              !Object.hasOwn(actions, action) ||
              !confirm(actions[action] + '?')
            )
              return
            await post(
              'device/action?action=' +
                encodeURIComponent(action) +
                '&confirm=true',
              { password: password.value },
            )
            if (!closed)
              finish('Команда принята. Проверьте состояние устройства.')
          } else if (pending.value) {
            const path = rollback ? 'rollback' : 'confirm'
            await post(
              'network/' + path + '?name=' + encodeURIComponent(pending.value),
            )
            if (!closed)
              finish(
                rollback ? 'Профиль отменён' : 'Сетевой профиль подтверждён',
              )
          } else if (plan.value) {
            const result = await post('network/stage', {
              profile,
              credentials: { password: password.value },
            })
            if (closed) return
            pending.value = result.pending
            seconds.value = result.expiresIn
            const end = performance.now() + seconds.value * 1000
            timer = window.setInterval(() => {
              seconds.value = Math.max(
                0,
                Math.ceil((end - performance.now()) / 1000),
              )
              if (!seconds.value) clearInterval(timer)
            }, 250)
          } else {
            plan.value = await post('network/plan', profile)
          }
        } catch (e) {
          error.value =
            e instanceof Error ? e.message : 'Операция не подтверждена'
        } finally {
          password.value = ''
          busy.value = false
        }
      }

      function body() {
        if (pending.value)
          return seconds.value > 0
            ? [
                h(
                  'p',
                  'Проверьте доступ по сети управления и новый аудиоинтерфейс. До автоматического возврата ' +
                    seconds.value +
                    ' с.',
                ),
                h('button', { class: 'primary' }, 'Подтвердить'),
                h(
                  'button',
                  { type: 'button', onClick: () => submit(true) },
                  'Отменить профиль',
                ),
              ]
            : [
                h(
                  'p',
                  { class: 'warn' },
                  'Время подтверждения истекло. Обновите состояние сети.',
                ),
              ]
        if (action || plan.value)
          return [
            plan.value && h('strong', plan.value.command.join(' · ')),
            h(
              'p',
              { class: 'warn' },
              action === 'restart-control'
                ? 'Во время перезапуска управление будет недоступно.'
                : 'Возможно прерывание звука. Требуется согласованное окно работ.',
            ),
            field(
              'Пароль администратора',
              entry(password.value, (v) => (password.value = v), {
                type: 'password',
                autocomplete: 'current-password',
              }),
            ),
            h(
              'button',
              { class: 'danger' },
              action
                ? actions[action]
                : 'Применить на ' + plan.value?.timeout + ' секунд',
            ),
          ]
        return [
          field(
            'Интерфейс',
            choices(
              Object.fromEntries(interfaces.map((x) => [x, x])),
              profile.parent,
              (v) => (profile.parent = v),
            ),
          ),
          field(
            'Тип подключения',
            choices(
              { tagged: 'VLAN', untagged: 'Без тега' },
              profile.vid === undefined ? 'untagged' : 'tagged',
              (v) => (profile.vid = v === 'tagged' ? 1 : undefined),
            ),
          ),
          profile.vid !== undefined &&
            field(
              'VLAN ID',
              entry(profile.vid, (v) => (profile.vid = Number(v)), {
                type: 'number',
                min: 1,
                max: 4094,
              }),
            ),
          field(
            'IPv4',
            choices(
              { auto: 'DHCP', manual: 'Вручную', 'link-local': 'AutoIP' },
              profile.method,
              (v) => {
                profile.method = v as Profile['method']
                profile.address = ''
              },
            ),
          ),
          profile.method === 'manual' &&
            field(
              'Адрес с маской',
              entry(profile.address, (v) => (profile.address = v)),
            ),
          field(
            'Метрика',
            entry(profile.metric, (v) => (profile.metric = Number(v)), {
              type: 'number',
              min: 1,
              max: 4294967295,
            }),
          ),
          h('button', { class: 'primary' }, 'Предпросмотр'),
        ]
      }
      return () =>
        h(
          'form',
          {
            onSubmit: (e: Event) => {
              e.preventDefault()
              void submit()
            },
          },
          [
            h(
              'fieldset',
              { disabled: busy.value, class: 'stack hostFields' },
              body(),
            ),
            error.value && h('p', { role: 'alert', class: 'bad' }, error.value),
          ],
        )
    },
  })
  app.mount(root)
  return () => app.unmount()
}
