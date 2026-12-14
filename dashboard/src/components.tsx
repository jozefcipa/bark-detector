import { useEffect, useState, type FormEvent } from 'react'
import { Link, NavLink, Outlet } from 'react-router'
import { useTranslation } from 'react-i18next'
import { isUnauthorized, useInfo, useLiveState, useLogin, type Episode } from './api'
import { dateKey, fmtDay, fmtDuration, fmtPercent, fmtTime, fmtWhen, hourTicks, nowTs, quietWindows } from './time'

export function Layout() {
  const { t } = useTranslation()
  const { data, error, dataUpdatedAt, errorUpdatedAt, isFetching } = useLiveState()
  // Without data, TanStack Query clears `error` at the start of every 2 s refetch, so a 401 alone would
  // flash the page between polls: stay locked from a 401 until real data arrives or another error
  const [locked, setLocked] = useState(false)
  const nowLocked = isUnauthorized(error) || (locked && data === undefined && error === null)
  if (nowLocked !== locked) {
    setLocked(nowLocked)
  }
  // Same for an unreachable API: down from the last failed poll until one succeeds
  const [lastError, setLastError] = useState<Error | null>(null)
  if (error !== null && error !== lastError) {
    setLastError(error)
  }
  const down = !locked && errorUpdatedAt > dataUpdatedAt
  // Until the first answer we don't know whether to show the page or the login: show neither,
  // so the nav and "Connecting…" don't flash before the login form
  const [settled, setSettled] = useState(false)
  if (!settled && (data !== undefined || error !== null)) {
    setSettled(true)
  }
  // the menu and footer only while the API answers
  const page = settled && !locked && !down
  return (
    <div className='app'>
      <header className='topbar'>
        <Link to='/' className='brand'>
          <DogHead on={data?.relay_on ?? false} />
          {t('app.name')}
        </Link>
        {page && (
          <nav aria-label={t('nav.label')}>
            <NavLink to='/' end>{t('nav.live')}</NavLink>
            <NavLink to='/history'>{t('nav.history')}</NavLink>
            <NavLink to='/settings'>{t('nav.settings')}</NavLink>
          </nav>
        )}
      </header>
      <main>
        {!settled && <Spinner />}
        {settled && locked && <Login />}
        {settled && down && (
          <>
            {lastError && <QueryError error={lastError} />}
            {/* only while an attempt is running, not during the 20 s wait */}
            {isFetching && <p className='notice'>{t('live.connecting')}</p>}
          </>
        )}
        {page && <Outlet />}
      </main>
      {page && <Footer />}
      {/* on the login screen too: an installed app keeps its own cookies, so installing first saves a second login */}
      {settled && <InstallHint banner />}
    </div>
  )
}

// Fades in only after a moment (CSS), so a fast answer doesn't flash it
function Spinner() {
  const { t } = useTranslation()
  return <div className='spinner' role='status' aria-label={t('app.loading')} />
}

// Shown instead of every page while the API answers 401
function Login() {
  const { t } = useTranslation()
  const [code, setCode] = useState('')
  const login = useLogin()

  // Checking the code, then (logged in) waiting for the refetched state, when Layout unlocks;
  // a wrong code brings the form back with its error
  if (login.isPending || login.isSuccess) {
    return <Spinner />
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    login.mutate(code.trim())
  }

  return (
    <section className='block'>
      <form className='card login' onSubmit={submit} aria-labelledby='login-title'>
        <h1 id='login-title'>{t('login.title')}</h1>
        <p className='hint'>{t('login.hint')}</p>
        {/* Password managers save a username + password pair: a fixed hidden username labels the entry */}
        <input type='text' name='username' autoComplete='username' value='bark-detector' readOnly hidden />
        <div className='fields'>
          <label>
            {t('login.code')}
            <input
              type='password'
              name='password'
              required
              autoFocus
              autoComplete='current-password'
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </label>
        </div>
        <div className='form-actions'>
          <button className='btn primary' type='submit' disabled={login.isPending}>{t('login.submit')}</button>
          <span role='status' className='error-text'>
            {login.isError && (isUnauthorized(login.error) ? t('login.wrong') : t('live.failed', { message: login.error.message }))}
          </span>
        </div>
      </form>
    </section>
  )
}

const REPO_URL = 'https://github.com/jozefcipa/bark-detector'

// Deployed commit (linked to GitHub) and uptime, start time on hover; re-renders with the 2 s state poll in Layout
function Footer() {
  const { t } = useTranslation()
  const { data } = useInfo()
  if (!data) {
    return null
  }
  const started = new Date(data.started_at * 1000)
  return (
    <footer className='footer'>
      {data.commit
        ? (
            <span>
              {t('footer.version')}{' '}
              {/* `git describe --dirty` marks local changes: link the commit underneath */}
              <a href={`${REPO_URL}/commit/${data.commit.replace(/-dirty$/, '')}`}>{data.commit}</a>
            </span>
          )
        : <span>{t('footer.dev')}</span>}
      <time
        dateTime={started.toISOString()}
        title={t('footer.startedAt', { when: `${fmtDay(dateKey(started), 'short')} ${fmtTime(data.started_at)}` })}
      >
        {t('footer.uptime', { duration: fmtDuration(nowTs() - data.started_at) })}
      </time>
    </footer>
  )
}

// The app icon's wolfdog head; glows while the relay is on
function DogHead({ on }: { on: boolean }) {
  return (
    <svg className={on ? 'brand-icon on' : 'brand-icon'} viewBox='143 16 96 96' aria-hidden='true'>
      <path d='M180 52 C 184 40, 190 31, 197 24 C 201 34, 202 45, 199 56 Z' fill='var(--dog-fur-dark)' />
      <path d='M161 60 C 161 46, 165 33, 170 21 C 180 29, 188 39, 193 50 Z' fill='var(--dog-ear)' />
      <circle cx='180' cy='72' r='28' fill='var(--dog-fur)' />
      <path d='M168 47 C 168 41, 169.5 35, 171.5 30 C 176 34, 180 39, 183 45 C 178 44, 172 45, 168 47 Z' fill='var(--dog-ear-inner)' />
      <path d='M198 90 C 210 90, 224 89, 229 87 C 224 95, 210 99, 198 98 Z' fill='var(--dog-light-dark)' />
      <path d='M198 61 C 214 60, 229 66, 234 76 C 235 85, 223 90, 201 92 C 192 86, 191 68, 198 61 Z' fill='var(--dog-light)' />
      <ellipse cx='230' cy='74' rx='5.5' ry='4.5' fill='var(--dog-ink)' />
      <ellipse cx='190' cy='64' rx='4.6' ry='3.6' fill='var(--dog-eye)' />
      <circle cx='190.4' cy='64' r='2' fill='var(--dog-ink)' />
    </svg>
  )
}

export function RelayChip({ on }: { on: boolean }) {
  const { t } = useTranslation()
  return (
    <span className={on ? 'relay-chip on' : 'relay-chip'}>
      <span className={on ? 'relay-dot on' : 'relay-dot'} aria-hidden='true' />
      {t(on ? 'relay.on' : 'relay.off')}
    </span>
  )
}

export function QueryError({ error }: { error: Error }) {
  const { t } = useTranslation()
  return (
    <p className='notice error' role='alert'>
      {t('app.unreachable')}
      <small>{error.message}</small>
    </p>
  )
}

type TimelineProps = {
  from: number
  to: number
  episodes: Episode[]
  quietFrom: string
  quietTo: string
}

// Bars are full height and as wide as the episode lasted; hover or focus shows how long.
export function Timeline({ from, to, episodes, quietFrom, quietTo }: TimelineProps) {
  const { t } = useTranslation()
  const span = to - from
  const clamp = (ts: number) => Math.min(Math.max(ts, from), to)
  const pct = (ts: number) => ((clamp(ts) - from) / span) * 100
  const width = (a: number, b: number) => `${pct(b) - pct(a)}%`

  return (
    <figure className='timeline' aria-label={t('timeline.label', { from: fmtWhen(from), to: fmtWhen(to) })}>
      <div className='track'>
        <div className='track-quiet' aria-hidden='true'>
          {quietWindows(from, to, quietFrom, quietTo).map(([a, b]) => (
            <div key={a} className='tl-quiet' style={{ left: `${pct(a)}%`, width: width(a, b) }} />
          ))}
        </div>
        {episodes.map((e) => {
          const at = pct(e.start_ts)
          // Keep the tooltip on screen near the edges of the track
          const side = at < 12 ? 'tip-start' : at > 88 ? 'tip-end' : ''
          return (
            <div
              key={e.id}
              tabIndex={0}
              className={['tl-episode', e.quiet && 'is-quiet', e.relay_stopped && 'is-stopped', side].filter(Boolean).join(' ')}
              style={{ left: `${at}%`, width: width(e.start_ts, e.end_ts) }}
              aria-label={t('timeline.episode', { when: fmtWhen(e.start_ts), duration: fmtDuration(e.duration_s) })}
            >
              <span className='tl-tip' aria-hidden='true'>
                <strong>{fmtDuration(e.duration_s)}</strong>
                {t('timeline.range', { from: fmtWhen(e.start_ts), to: fmtTime(e.end_ts) })}
              </span>
            </div>
          )
        })}
      </div>
      <div className='ticks' aria-hidden='true'>
        {hourTicks(from, to).map((ts) => <span key={ts} style={{ left: `${pct(ts)}%` }}>{fmtTime(ts)}</span>)}
      </div>
      <figcaption className='legend'>
        <span><i className='sw sw-bark' />{t('timeline.legendBarking')}</span>
        <span><i className='sw sw-bark-quiet' />{t('timeline.legendBarkingQuiet')}</span>
        <span><i className='sw sw-quiet' />{t('timeline.legendQuiet')}</span>
      </figcaption>
    </figure>
  )
}

type EpisodeTableProps = { episodes: Episode[], empty: string, timeOnly?: boolean }

export function EpisodeTable({ episodes, empty, timeOnly = false }: EpisodeTableProps) {
  const { t } = useTranslation()
  if (episodes.length === 0) {
    return <p className='notice'>{empty}</p>
  }
  const outcome = (e: Episode) =>
    t(e.quiet ? 'table.relayQuiet' : e.relay_stopped ? 'table.relayStopped' : e.relay_delayed ? 'table.relayDelayed' : 'table.relayOn')
  return (
    <table className='episodes'>
      <thead>
        <tr>
          <th scope='col'>{t('table.started')}</th>
          <th scope='col'>{t('table.duration')}</th>
          <th scope='col'>{t('table.peak')}</th>
          <th scope='col'>{t('table.relay')}</th>
        </tr>
      </thead>
      <tbody>
        {[...episodes].sort((a, b) => b.start_ts - a.start_ts).map((e) => (
          <tr key={e.id}>
            <td>{timeOnly ? fmtTime(e.start_ts) : fmtWhen(e.start_ts)}</td>
            <td>{fmtDuration(e.duration_s)}</td>
            <td>{fmtPercent(e.peak_score)}</td>
            <td className={e.quiet || e.relay_stopped || e.relay_delayed ? 'muted' : undefined}>{outcome(e)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// Phone OS for the install instructions; null on desktops and inside the installed app
function installPlatform(): 'ios' | 'android' | null {
  if (matchMedia('(display-mode: standalone)').matches || (navigator as { standalone?: boolean }).standalone) {
    return null
  }
  const ua = navigator.userAgent
  // iPadOS reports itself as a Mac: touch gives it away
  if (/iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) {
    return 'ios'
  }
  if (/Android/.test(ua)) {
    return 'android'
  }
  return null
}

const INSTALL_DISMISSED = 'install-hint-dismissed'

// Chrome (Android) offers its own install dialog through this event; it can fire before React renders.
// Safari has no such event, so iPhones only get the instructions.
type InstallPrompt = Event & { prompt: () => Promise<void> }
let installPrompt: InstallPrompt | null = null
const installListeners = new Set<() => void>()
addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault()  // no mini-infobar: the banner has the button
  installPrompt = e as InstallPrompt
  installListeners.forEach((f) => f())
})
addEventListener('appinstalled', () => {
  installPrompt = null
  installListeners.forEach((f) => f())
})

function useInstallPrompt() {
  const [prompt, setPrompt] = useState(installPrompt)
  useEffect(() => {
    const update = () => setPrompt(installPrompt)
    installListeners.add(update)
    return () => {
      installListeners.delete(update)
    }
  }, [])
  return prompt
}

// How to add the dashboard to the home screen: a dismissible banner on every page, a permanent card in Settings
export function InstallHint({ banner = false }: { banner?: boolean }) {
  const { t } = useTranslation()
  const [dismissed, setDismissed] = useState(() => banner && localStorage.getItem(INSTALL_DISMISSED) !== null)
  const prompt = useInstallPrompt()
  const platform = installPlatform()
  if (!platform || dismissed) {
    return null
  }
  if (!banner) {
    return (
      <div className='card'>
        <h2>{t('install.title')}</h2>
        <p className='hint'>{t(`install.${platform}`)}</p>
      </div>
    )
  }
  return (
    <aside className='install-banner' aria-label={t('install.title')}>
      <button
        type='button'
        className='install-close'
        aria-label={t('install.dismiss')}
        onClick={() => {
          localStorage.setItem(INSTALL_DISMISSED, '1')
          setDismissed(true)
        }}
      >
        ✕
      </button>
      <p>
        <strong>{t('install.title')}</strong>
        {/* with Chrome's dialog available the button says it all */}
        {prompt ? t('install.short') : t(`install.${platform}`)}
      </p>
      {prompt && (
        <button type='button' className='install-btn' onClick={() => prompt.prompt()}>
          {t('install.button')}
        </button>
      )}
    </aside>
  )
}
