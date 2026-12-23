import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { useLiveState, useRecentEpisodes, useControls, type Episode, type State } from '../api'
import { EpisodeTable, RelayChip, QueryError, Timeline } from '../components'
import { Dog, type DogMood } from '../Dog'
import { fmtDuration, fmtPercent, fmtTime, fmtWhen, nowTs } from '../time'

function status(t: TFunction, s: State, last: Episode | undefined): [string, string] {
  if (s.test_active) {
    return [t('live.testingTitle'), t('live.testingDetail')]
  }
  if (!s.mic_ok) {
    return [t('live.micTitle'), t('live.micDetail')]
  }
  if (s.barking && s.episode_start !== null) {
    const relay = s.relay_on ? t('live.relayOn')
      : s.quiet ? t('live.relayQuiet')
      : s.relay_stopped ? t('live.relayStopped')
      : t('live.relayDelayed', { count: s.relay_delay_s })
    return [t('live.barkingTitle'), `${t('live.startedAt', { time: fmtTime(s.episode_start) })} ${relay}`]
  }
  const held = s.relay_held_until === null ? '' : ` ${t('live.relayHeld', { time: fmtTime(s.relay_held_until) })}`
  return [t('live.quietTitle'), (last
    ? t('live.lastBark', { time: fmtWhen(last.end_ts), duration: fmtDuration(last.duration_s) })
    : t('live.noneRecent')) + held]
}

function quietText(t: TFunction, s: State) {
  if (s.quiet) {
    return s.quiet_until === null ? t('live.quietOnForever') : t('live.quietOnUntil', { time: fmtTime(s.quiet_until) })
  }
  return s.quiet_until === null ? t('live.noQuietHours') : t('live.quietStarts', { time: fmtTime(s.quiet_until) })
}

export function LivePage() {
  const { t } = useTranslation()
  const state = useLiveState()
  const recent = useRecentEpisodes(24)
  const controls = useControls()

  if (!state.data) {
    return <p className='notice'>{t('live.connecting')}</p>
  }

  const s = state.data
  const episodes = recent.data?.episodes ?? []
  const last = episodes.reduce<Episode | undefined>((a, e) => (!a || e.end_ts > a.end_ts ? e : a), undefined)
  // The ongoing episode isn't in the database yet, draw it from the live state
  const now = nowTs()
  const ongoing: Episode[] = s.barking && s.episode_start !== null
    ? [{ id: -1, start_ts: s.episode_start, end_ts: now, duration_s: now - s.episode_start, hits: 0, peak_score: s.score, quiet: s.quiet, relay_stopped: s.relay_stopped, relay_delayed: s.relay_delayed }]
    : []
  const mood: DogMood = s.barking ? 'barking' : s.quiet ? 'sleeping' : 'idle'
  const [title, detail] = status(t, s, last)
  const failed = [controls.stop, controls.test, controls.quiet].find((m) => m.isError)?.error

  return (
    <>
      <section className={s.barking ? 'hero is-barking' : 'hero'}>
        <Dog mood={mood} />
        <div className='hero-text' aria-live='polite'>
          <h1>{title}</h1>
          <p>{detail}</p>
          <div className='hero-meta'>
            <RelayChip on={s.relay_on} />
            <div className='score'>
              <span>{t('live.score')}</span>
              <div className='meter' role='meter' aria-label={t('live.score')} aria-valuemin={0} aria-valuemax={1} aria-valuenow={s.score}>
                <span style={{ width: `${s.score * 100}%` }} />
              </div>
              <span className='score-value'>{fmtPercent(s.score)}</span>
            </div>
          </div>
        </div>
        <div className='controls'>
          <button className='btn primary' disabled={!s.relay_on || s.test_active || controls.stop.isPending} onClick={() => controls.stop.mutate()}>
            {t('live.stop')}
          </button>
          <button className='btn' disabled={s.test_active || controls.test.isPending} onClick={() => controls.test.mutate()}>
            {t('live.test')}
          </button>
          <button className='switch' role='switch' aria-checked={s.quiet} disabled={controls.quiet.isPending} onClick={() => controls.quiet.mutate(!s.quiet)}>
            <span className='switch-track' aria-hidden='true'><span className='switch-knob' /></span>
            {t('live.quiet')}
          </button>
          <p className='quiet-note'>{quietText(t, s)}</p>
        </div>
      </section>
      {failed && <p className='notice error'>{t('live.failed', { message: failed.message })}</p>}

      <section className='block'>
        <h2>{t('live.last24')}</h2>
        {recent.isError && <QueryError error={recent.error} />}
        {recent.data && (
          <>
            <Timeline
              from={now - 24 * 3600}
              to={now}
              episodes={[...episodes, ...ongoing]}
              quietFrom={s.quiet_from}
              quietTo={s.quiet_to}
            />
            <EpisodeTable episodes={episodes} empty={t('live.noneRecent')} />
          </>
        )}
      </section>
    </>
  )
}
