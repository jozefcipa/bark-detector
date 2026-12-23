// Dev-only stand-in for the Python detector's HTTP API, so the dashboard can be built
// before the Pi side exists. Fake history for 90 days; a fake dog barks for 20 s every 90 s.
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http'
import type { Episode, Info, State } from '../src/api.ts'
import { dateKey, dayRange, nowTs, quietWindows, shiftDay } from '../src/time.ts'

const DAY = 86400
const HM = /^([01]\d|2[0-3]):[0-5]\d$/
const DATE = /^\d{4}-\d{2}-\d{2}$/

// Access codes: log in with this one (the real detector keeps hashed codes in SQLite)
const CODE = 'dev'
const COOKIE_MAX_AGE = 60 * DAY

const settings = { quiet_from: '22:00', quiet_to: '07:00', relay_delay_s: 5, bark_gap_s: 3, relay_hold_s: 0 }
const TIMING = { relay_delay_s: [0, 30], bark_gap_s: [1, 10], relay_hold_s: [0, 60] } as const  // (min, max) seconds, like web.py
const info: Info = { commit: 'mock', started_at: nowTs() }
let override: boolean | null = null
let overrideUntil = 0
let stoppedEpisode: number | null = null
let testUntil = 0

const inSchedule = (t: number) =>
  quietWindows(t - 1, t + 1, settings.quiet_from, settings.quiet_to).some(([a, b]) => a <= t && t < b)

// Next schedule start/end times after t
const boundaries = (t: number) =>
  quietWindows(t, t + 3 * DAY, settings.quiet_from, settings.quiet_to).flat().filter((b) => b > t)

const episodes: Episode[] = []
for (let t = nowTs() - 90 * DAY; t < nowTs() - 300; t += 600 + Math.random() * 6 * 3600) {
  const hour = new Date(t * 1000).getHours()
  if (hour < 6 && Math.random() < 0.8) {
    continue
  }
  const duration = 3 + Math.random() ** 3 * 240
  episodes.push({
    id: episodes.length + 1,
    start_ts: t,
    end_ts: t + duration,
    duration_s: duration,
    hits: Math.max(2, Math.round(duration * 1.2)),
    peak_score: 0.5 + Math.random() * 0.48,
    quiet: inSchedule(t),
    relay_stopped: Math.random() < 0.06,
    relay_delayed: duration < settings.relay_delay_s,
  })
}

function state(): State {
  const t = nowTs()
  if (override !== null && t >= overrideUntil) {
    override = null
  }
  const scheduled = inSchedule(t)
  const quiet = override ?? scheduled
  const cycle = t % 90
  const barking = cycle < 20
  const episodeStart = barking ? t - cycle : null
  const relayStopped = episodeStart !== null && stoppedEpisode === episodeStart
  const relayDelayed = barking && cycle < settings.relay_delay_s
  // after the 20 s episode the relay stays on for relay_hold_s, unless quiet or stopped
  const heldUntil = t - cycle + 20 + settings.relay_hold_s
  const held = !barking && t < heldUntil && !quiet && stoppedEpisode !== t - cycle
  const testActive = t < testUntil
  // A manual override lasts until the next boundary, after which the schedule keeps the same
  // state until the boundary after that, so the visible state flips at b[1]
  const b = boundaries(t)
  return {
    mic_ok: true,
    barking,
    episode_start: episodeStart,
    score: barking ? 0.6 + Math.random() * 0.35 : Math.random() * 0.15,
    relay_on: testActive || (barking && !relayDelayed && !quiet && !relayStopped) || held,
    relay_stopped: relayStopped,
    relay_delayed: relayDelayed,
    relay_held_until: held ? heldUntil : null,
    test_active: testActive,
    quiet,
    quiet_reason: override !== null ? 'manual' : scheduled ? 'schedule' : null,
    quiet_until: (override !== null ? b[1] : b[0]) ?? null,
    ...settings,
  }
}

// Every authenticated response renews the cookie (Secure only behind HTTPS, like web.py)
function json(res: ServerResponse, status: number, body: unknown, code?: string) {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (code) {
    const secure = res.req.headers['x-forwarded-proto'] === 'https' ? '; Secure' : ''
    headers['Set-Cookie'] = `code=${code}; Max-Age=${COOKIE_MAX_AGE}; HttpOnly; SameSite=Strict; Path=/${secure}`
  }
  res.writeHead(status, headers)
  res.end(status === 204 ? undefined : JSON.stringify(body))
}

const cookieCode = (req: IncomingMessage) => req.headers.cookie?.match(/(?:^|;\s*)code=([^;]*)/)?.[1]

async function readBody(req: IncomingMessage): Promise<Record<string, unknown>> {
  let raw = ''
  for await (const chunk of req) {
    raw += chunk
  }
  try {
    const parsed: unknown = raw ? JSON.parse(raw) : {}
    return typeof parsed === 'object' && parsed !== null ? parsed as Record<string, unknown> : {}
  } catch {
    return {}
  }
}

createServer(async (req, res) => {
  const url = new URL(req.url ?? '/', 'http://localhost')
  const route = `${req.method} ${url.pathname}`

  if (route === 'POST /api/login') {
    const { code } = await readBody(req)
    if (typeof code !== 'string') {
      return json(res, 400, { error: 'Body must be {"code": "..."}' })
    }
    if (code.trim() !== CODE) {
      return json(res, 401, { error: 'Unknown code' })
    }
    return json(res, 204, null, CODE)
  }
  if (cookieCode(req) !== CODE) {
    return json(res, 401, { error: 'Enter your access code' })
  }
  const send = (status: number, body: unknown) => json(res, status, body, CODE)

  if (route === 'GET /api/state') {
    return send(200, state())
  }
  if (route === 'GET /api/info') {
    return send(200, info)
  }
  if (route === 'GET /api/episodes') {
    const to = Number(url.searchParams.get('to') ?? nowTs())
    const from = Number(url.searchParams.get('from') ?? to - DAY)
    return send(200, {
      from,
      to,
      episodes: episodes.filter((e) => e.end_ts > from && e.start_ts < to),
    })
  }
  if (route === 'GET /api/stats') {
    const to = url.searchParams.get('to') ?? dateKey(new Date())
    const from = url.searchParams.get('from') ?? shiftDay(to, -29)
    if (!DATE.test(from) || !DATE.test(to) || from > to) {
      return send(400, { error: 'from and to must be YYYY-MM-DD, from <= to' })
    }
    const days = []
    for (let date = from; date <= to && days.length < 366; date = shiftDay(date, 1)) {
      const [start, end] = dayRange(date)
      const inDay = episodes.filter((e) => e.start_ts >= start && e.start_ts < end)
      days.push({ date, episodes: inDay.length, barking_s: inDay.reduce((sum, e) => sum + e.duration_s, 0) })
    }
    return send(200, { days })
  }
  if (route === 'POST /api/relay/stop') {
    const s = state()
    if (s.relay_on && !s.test_active) {
      const t = nowTs()
      stoppedEpisode = t - (t % 90)  // the open episode, or the one whose hold is running
    }
    return send(200, state())
  }
  if (route === 'POST /api/relay/test') {
    testUntil = nowTs() + 3
    return send(200, state())
  }
  if (route === 'POST /api/quiet') {
    const { on } = await readBody(req)
    if (typeof on !== 'boolean') {
      return send(400, { error: 'Body must be {"on": true | false}' })
    }
    const t = nowTs()
    override = on === inSchedule(t) ? null : on
    overrideUntil = boundaries(t)[0] ?? Infinity
    return send(200, state())
  }
  if (route === 'PUT /api/settings') {
    // quiet hours, timing values, or both
    const body = await readBody(req)
    const { quiet_from, quiet_to } = body
    const timing = Object.entries(TIMING).filter(([k]) => k in body)
    if (timing.length === 0 && !('quiet_from' in body)) {
      return send(400, { error: `Body needs quiet_from and quiet_to, or one of ${Object.keys(TIMING).join(', ')}` })
    }
    for (const [k, [lo, hi]] of timing) {
      const v = body[k]
      if (typeof v !== 'number' || v < lo || v > hi) {
        return send(400, { error: `${k} must be ${lo} to ${hi} seconds` })
      }
    }
    const quietSent = 'quiet_from' in body || 'quiet_to' in body
    if (quietSent && (typeof quiet_from !== 'string' || typeof quiet_to !== 'string' || !HM.test(quiet_from) || !HM.test(quiet_to))) {
      return send(400, { error: 'quiet_from and quiet_to must be HH:MM' })
    }
    for (const [k] of timing) {
      settings[k as keyof typeof TIMING] = body[k] as number
    }
    if (quietSent) {
      Object.assign(settings, { quiet_from, quiet_to })
      override = null
    }
    return send(200, state())
  }
  send(404, { error: `No route for ${route}` })
}).listen(Number(process.env.PORT ?? 8090))
