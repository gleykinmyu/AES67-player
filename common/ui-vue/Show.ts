import type { Player, Track } from './Draft'

type Slot = Omit<Player, 'name' | 'protected'>
const defaults = {
  gainDb: 0, mute: false, loop: false, normalize: false,
  startup: 'stop', inMs: null, outMs: null,
} as const
const fields = {
  role: 'Роль', mode: 'Режим', gainDb: 'Уровень, дБ', mute: 'Mute',
  normalize: 'Нормализация', loop: 'Повтор', startup: 'При включении',
  inMs: 'Нарастание, мс', outMs: 'Спад, мс',
}
const values: Record<string, string> = {
  true: 'вкл.', false: 'выкл.', null: 'по умолчанию',
  music: 'музыка', messages: 'сообщения', playlist: 'плейлист', single: 'по одному',
  stop: 'стоп', always: 'всегда', restore: 'восстановить', random: 'случайно',
  mix: 'моно', left: 'левый', right: 'правый', equal: 'сумма',
}
function value(v: unknown) {
  return values[String(v)] ?? String(v)
}
function trackLabel(t: Track, name: (track: Track) => string) {
  const file = name(t)
  return '#' + t.id + ' · ' + t.storage + ' · ' + (file || 'нет файла') +
    ' (' + t.file + ') · ' + value(t.mode) + ' · ' + t.gainDb + ' дБ · поток ' + value(t.stream)
}
export function differences(before: Player, slot: Slot, name: (track: Track) => string) {
  const after = Object.assign({}, defaults, slot)
  const result: string[] = []
  for (const key of Object.keys(fields) as (keyof typeof fields)[]) {
    if (before[key] !== after[key])
      result.push(fields[key] + ' ' + value(before[key]) + ' → ' + value(after[key]))
  }
  for (let i = 0; i < Math.max(before.tracks.length, after.tracks.length); i++) {
    const a = before.tracks[i], b = after.tracks[i]
    const next = b && Object.assign({ storage: 'media', gainDb: 0, mode: 'mix', stream: false }, b)
    if (a && next && a.id === next.id && a.file === next.file && a.mode === next.mode &&
      a.stream === next.stream && a.storage === next.storage && a.gainDb === next.gainDb) continue
    result.push('Трек ' + (i + 1) + ' · ' +
      (a ? trackLabel(a, name) : '—') + ' → ' + (next ? trackLabel(next, name) : '—'))
  }
  return result
}
