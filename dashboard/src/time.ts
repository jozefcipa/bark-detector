// All timestamps are unix seconds. Display uses the browser's local timezone,
// which is assumed to match the Pi's (same household).

// Set from the i18n language so dates and times follow the chosen UI language
let locale: string | undefined
export const setLocale = (lng: string) => {
  locale = lng
}

const toDate = (ts: number) => new Date(ts * 1000)
const toTs = (d: Date) => d.getTime() / 1000

export const nowTs = () => Date.now() / 1000

// 0.83 -> '83%' (en) / '83 %' (sk)
export const fmtPercent = (value: number) =>
  new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 0 }).format(value)

export const fmtTime = (ts: number) =>
  toDate(ts).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

// Time only for today, weekday + time otherwise
export function fmtWhen(ts: number, now = nowTs()) {
  const d = toDate(ts)
  if (d.toDateString() === toDate(now).toDateString()) {
    return fmtTime(ts)
  }
  return `${d.toLocaleDateString(locale, { weekday: 'short' })} ${fmtTime(ts)}`
}

export function fmtDuration(seconds: number) {
  const s = Math.round(seconds)
  if (s < 60) {
    return `${s} s`
  }
  if (s < 3600) {
    const m = Math.floor(s / 60)
    const rest = s % 60
    return rest ? `${m} min ${rest} s` : `${m} min`
  }
  const h = Math.floor(s / 3600)
  const m = Math.round((s % 3600) / 60)
  return m ? `${h} h ${m} min` : `${h} h`
}

// 'YYYY-MM-DD' keys in local time
export function dateKey(d: Date) {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

const parseKey = (key: string) => key.split('-').map(Number) as [number, number, number]

export function shiftDay(key: string, days: number) {
  const [y, m, d] = parseKey(key)
  return dateKey(new Date(y, m - 1, d + days))
}

// Local midnight to next local midnight (correct across DST changes)
export function dayRange(key: string): [number, number] {
  const [y, m, d] = parseKey(key)
  return [toTs(new Date(y, m - 1, d)), toTs(new Date(y, m - 1, d + 1))]
}

export function fmtDay(key: string, style: 'long' | 'short' = 'long') {
  const [y, m, d] = parseKey(key)
  return new Date(y, m - 1, d).toLocaleDateString(locale, style === 'long'
    ? { weekday: 'long', day: 'numeric', month: 'long' }
    : { day: 'numeric', month: 'short' })
}

// Quiet-hours windows ('HH:MM' local) clipped to [from, to]. Handles windows that cross midnight.
// Same start and end means the schedule is off.
export function quietWindows(from: number, to: number, quietFrom: string, quietTo: string): Array<[number, number]> {
  if (quietFrom === quietTo) {
    return []
  }
  const [fh, fm] = quietFrom.split(':').map(Number)
  const [th, tm] = quietTo.split(':').map(Number)
  const overnight = th * 60 + tm <= fh * 60 + fm
  const windows: Array<[number, number]> = []
  const first = toDate(from)
  // Start a day early so a window that began yesterday evening is included
  for (let day = new Date(first.getFullYear(), first.getMonth(), first.getDate() - 1); toTs(day) < to; day = new Date(day.getFullYear(), day.getMonth(), day.getDate() + 1)) {
    const start = toTs(new Date(day.getFullYear(), day.getMonth(), day.getDate(), fh, fm))
    const end = toTs(new Date(day.getFullYear(), day.getMonth(), day.getDate() + (overnight ? 1 : 0), th, tm))
    const a = Math.max(start, from)
    const b = Math.min(end, to)
    if (a < b) {
      windows.push([a, b])
    }
  }
  return windows
}

// Whole-hour ticks every `stepH` hours (00, 03, 06, ...)
export function hourTicks(from: number, to: number, stepH = 3) {
  const d = toDate(from)
  d.setMinutes(0, 0, 0)
  if (toTs(d) < from) {
    d.setHours(d.getHours() + 1)
  }
  while (d.getHours() % stepH !== 0) {
    d.setHours(d.getHours() + 1)
  }
  const ticks: number[] = []
  while (toTs(d) <= to) {
    ticks.push(toTs(d))
    d.setHours(d.getHours() + stepH)
  }
  return ticks
}

// --- calendar ('YYYY-MM' month keys, weeks start on Monday) ---

export const monthKey = (dateKeyOrDate: string | Date) =>
  typeof dateKeyOrDate === 'string' ? dateKeyOrDate.slice(0, 7) : dateKey(dateKeyOrDate).slice(0, 7)

export function shiftMonth(month: string, n: number) {
  const [y, m] = month.split('-').map(Number)
  return monthKey(new Date(y, m - 1 + n, 1))
}

// First and last day of the month as date keys
export function monthRange(month: string): [string, string] {
  const [y, m] = month.split('-').map(Number)
  return [dateKey(new Date(y, m - 1, 1)), dateKey(new Date(y, m, 0))]
}

// Date keys laid out Monday-first, with null for the blank cells before the 1st
export function monthGrid(month: string): Array<string | null> {
  const [y, m] = month.split('-').map(Number)
  const blanks = (new Date(y, m - 1, 1).getDay() + 6) % 7
  const days = new Date(y, m, 0).getDate()
  return [
    ...Array<null>(blanks).fill(null),
    ...Array.from({ length: days }, (_, i) => dateKey(new Date(y, m - 1, i + 1))),
  ]
}

export const fmtMonth = (month: string) => {
  const [y, m] = month.split('-').map(Number)
  return new Date(y, m - 1, 1).toLocaleDateString(locale, { month: 'long', year: 'numeric' })
}

// Short weekday names, Monday first (1 Jan 2024 was a Monday)
export const weekdayNames = () =>
  Array.from({ length: 7 }, (_, i) => new Date(2024, 0, 1 + i).toLocaleDateString(locale, { weekday: 'short' }))
