import { shallowReactive } from 'vue'

export type Named = { id: number; name: string }
export type Message = Named & { category: string | null; favorite: boolean }
export type FileItem = Media & {
  name: string
  size: number
  analysis?: { frames: number }
}
export type Group = Named & { players: number[] }
export type Role = 'music' | 'messages'
export type Media = { file: string; storage: string }
export type Track = {
  id: number
  stream: boolean
  mode: string
  gainDb: number
} & Media
export type Player = Named & {
  role: Role
  mode: 'playlist' | 'single'
  tracks: Track[]
  gainDb: number
  mute: boolean
  normalize: boolean
  loop: boolean
  startup: 'stop' | 'always' | 'random' | 'restore'
  protected: boolean
  inMs: number | null
  outMs: number | null
}
export type Route = {
  player: number
  output: number
  gainDb: number
  mute: boolean
  effect: 'OFF' | 'DUCK' | 'MUTE'
  depthDb: number
  trigger: 'AUTO' | 'MANUAL'
  sources: number[]
  attackMs: number
  holdMs: number
  releaseMs: number
  before: boolean
}
export type Installation = {
  schemaVersion: number
  installationId: string
  players: Player[]
  groups: Group[]
  messages: Message[]
  routes: Route[]
  outputs: {
    name: string
    gainDb: number
    mute: boolean
    bypass: boolean
    ceiling: number
  }[]
}
type Kind = 'players' | 'groups' | 'messages'
type Ids = Record<Kind, number | null>
type Origins = Record<string, { name: string | null; revision: number; modified: boolean }>
type Response = {
  document: Installation
  active: Installation
  origins: Origins
  version: number
  activeRevision: number
  nextId: Ids
}

type Dependencies = {
  api: <T>(endpoint: string, method?: string, data?: unknown) => Promise<T>
  session: () => string | null
  loading: (files: Media[], active: Installation) => void
  notify: (msg: string) => void
  refresh: () => void
  blocked: () => boolean
  invalidate: () => void
}

export function useDraft(ctx: Dependencies) {
  // Only top-level replacements are reactive. Object identity is kept for live controls.
  const draft = shallowReactive({
    doc: undefined as Installation | undefined,
    active: undefined as Installation | undefined,
    version: 0,
    rev: 0,
    activeRev: 0,
    origins: {} as Origins,
    pending: false,
  })
  let saved: Installation
  let reserved: Ids
  let timer: number | undefined
  let lastAttempt: string | undefined

  const dirty = () => JSON.stringify(draft.doc) !== JSON.stringify(saved)
  const changed = () =>
    JSON.stringify(draft.doc) !== JSON.stringify(draft.active)
  const params = () => '?revision=' + draft.rev + '&version=' + draft.version

  function cancelDraft() {
    clearTimeout(timer)
    lastAttempt = undefined
  }
  function scheduleDraft() {
    clearTimeout(timer)
    if (!ctx.session() || draft.pending || draft.rev !== draft.activeRev || !dirty()) return
    const data = JSON.stringify(draft.doc)
    if (data === lastAttempt) return
    timer = window.setTimeout(() => {
      if (draft.pending || !ctx.session() || draft.rev !== draft.activeRev || !dirty()) return
      if (ctx.blocked()) return scheduleDraft()
      persist(false, true).catch((e) => ctx.notify(e.message))
    }, 2500)
  }
  function adopt(d: Response) {
    cancelDraft()
    saved = structuredClone(d.document)
    draft.doc = d.document
    draft.version = d.version
    draft.rev = d.activeRevision
    reserved = d.nextId
  }
  function activate(d: Response) {
    draft.active = d.active
    draft.activeRev = d.activeRevision
    draft.origins = d.origins
  }
  async function reload(preserve = false) {
    const session = ctx.session()
    const local = JSON.stringify(draft.doc)
    const before = params()
    const [d, files] = await Promise.all([
      ctx.api<Response>('draft'),
      ctx.api<Media[]>('files'),
    ])
    if (!session || ctx.session() !== session) return
    if (
      draft.pending ||
      params() !== before ||
      JSON.stringify(draft.doc) !== local
    )
      throw Error(
        'Во время обновления появились новые изменения. Они сохранены в этой вкладке.',
      )
    if (!preserve || draft.doc?.installationId !== d.active.installationId) adopt(d)
    activate(d)
    ctx.loading(files, d.active)
    ctx.refresh()
  }
  async function synchronize(revision: number, current: () => boolean) {
    const session = ctx.session()
    const [d, files] = await Promise.all([
      ctx.api<Response>('draft'),
      ctx.api<Media[]>('files'),
    ])
    if (!session || session !== ctx.session() || !current() ||
        draft.pending || d.activeRevision !== revision) return false
    // Keep the base of a local edit for optimistic concurrency. A command
    // always targets the separately confirmed active revision.
    // Reconnecting to the same document must not remount the current view
    // (for example, an open incident log or a file upload in progress).
    if (d.activeRevision === draft.activeRev && d.version === draft.version &&
        JSON.stringify(d.active) === JSON.stringify(draft.active)) {
      draft.origins = d.origins
      ctx.loading(files, d.active)
      return true
    }
    const keep = dirty() || changed() || ctx.blocked()
    if (!keep) adopt(d)
    activate(d)
    ctx.loading(files, d.active)
    if (keep) ctx.invalidate()
    else ctx.refresh()
    return true
  }
  async function persist(apply: boolean, auto = false) {
    if (draft.pending) return
    draft.pending = true
    ctx.invalidate()
    const submitted = JSON.stringify(draft.doc)
    lastAttempt = submitted
    const session = ctx.session()
    const currentSession = () => !!session && session === ctx.session()
    function acknowledge(response: Response) {
      if (!currentSession()) throw Error('Сеанс завершён')
      const local = draft.doc
      const later = JSON.stringify(local) !== submitted
      adopt(response)
      activate(response)
      if (auto) saved = JSON.parse(submitted)
      if (later || auto || apply) draft.doc = local
    }
    let complete = false
    try {
      if (dirty())
        acknowledge(
          await ctx.api<Response>('draft' + params(), 'PUT', draft.doc),
        )
      if (apply) {
        acknowledge(await ctx.api<Response>('apply' + params(), 'POST'))
        if (JSON.stringify(draft.doc) === submitted)
          draft.doc = structuredClone(saved)
      }
      complete = true
      if (!auto) ctx.notify(apply ? 'Редакция применена' : 'Черновик сохранён')
    } finally {
      draft.pending = false
      if (currentSession()) {
        // Preserve focus, scroll and unsaved form values on API failures.
        if (auto || !complete) ctx.invalidate()
        else ctx.refresh()
      }
    }
  }
  async function replace(data: Installation, restore: boolean) {
    if (draft.pending) throw Error('Дождитесь записи черновика')
    const session = ctx.session()
    draft.pending = true
    ctx.invalidate()
    try {
      const response = await ctx.api<Response>(
        (restore ? 'backup/restore' : 'draft') + params(),
        restore ? 'POST' : 'PUT',
        data,
      )
      if (!session || ctx.session() !== session) throw Error('Сеанс завершён')
      adopt(response)
      activate(response)
    } finally {
      draft.pending = false
      ctx.invalidate()
    }
  }
  async function restore() {
    if (
      draft.pending ||
      !draft.active ||
      !confirm('Вернуть черновик к активной редакции?')
    )
      return
    await replace(draft.active, false)
    ctx.refresh()
  }
  function discard() {
    if (draft.pending) return
    cancelDraft()
    draft.doc = structuredClone(saved)
    ctx.refresh()
  }
  function idFor(kind: Kind) {
    let id = reserved[kind]
    if (!id || !draft.doc) throw Error('Свободные номера закончились')
    const used = new Set(draft.doc[kind].map((item) => item.id))
    while (used.has(id)) id++
    if (id > 65535) throw Error('Свободные номера закончились')
    return id
  }
  return {
    draft,
    dirty,
    changed,
    synchronize,
    reload,
    persist,
    replace,
    restore,
    discard,
    idFor,
    scheduleDraft,
    cancelDraft,
  }
}
