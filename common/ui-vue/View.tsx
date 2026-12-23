import { createApp, h, type VNodeChild } from 'vue'

export function view(
  root: HTMLElement,
  name: string,
  render: () => VNodeChild,
  error: (message: string) => void,
) {
  const app = createApp({ name, setup: () => render })
  app.config.errorHandler = (e) =>
    error(e instanceof Error ? e.message : 'Ошибка операции')
  app.mount(root)
  return () => app.unmount()
}

// Keep canvases, media elements and the mixer in their own update cycles.
export function direct(node: HTMLElement) {
  return h('div', {
    style: 'display:contents',
    onVnodeMounted: (v) => v.el?.append(node),
  })
}

export function icon(path: string, cls = '') {
  return (
    <svg class={'icon ' + cls} viewBox="0 0 24 24" aria-hidden="true">
      <path d={path} />
    </svg>
  )
}
export function meter(id: string) {
  return (
    <meter
      min={-80}
      max={0}
      low={-12}
      high={-3}
      optimum={-24}
      value={-80}
      data-meter={id}
    />
  )
}
export type Api = <T>(
  endpoint: string,
  method?: string,
  data?: unknown,
  key?: string,
  signal?: AbortSignal,
) => Promise<T>
export type Notify = (message: string) => void
export type Command = (
  ids: number | number[] | null,
  action: string,
  extra?: object,
) => Promise<unknown>
