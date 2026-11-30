import { useState, type CSSProperties } from 'react'
import { Link, useParams } from 'react-router'
import { useTranslation } from 'react-i18next'
import { useEpisodes, useLiveState, useStats } from '../api'
import { EpisodeTable, QueryError, Timeline } from '../components'
import {
  dateKey, dayRange, fmtDay, fmtDuration, fmtMonth, monthGrid, monthKey, monthRange, shiftDay, shiftMonth, weekdayNames,
} from '../time'

const DATE = /^\d{4}-\d{2}-\d{2}$/

const Chevron = ({ flip = false }: { flip?: boolean }) => (
  <svg viewBox='0 0 16 16' width='16' height='16' aria-hidden='true' style={flip ? { transform: 'scaleX(-1)' } : undefined}>
    <path d='M10 3 L5 8 L10 13' fill='none' stroke='currentColor' strokeWidth='2' strokeLinecap='round' strokeLinejoin='round' />
  </svg>
)

// Month heatmap: each day's fill strength follows its episode count, relative to the busiest day shown
function Calendar({ selected, today }: { selected: string, today: string }) {
  const { t } = useTranslation()
  const [month, setMonth] = useState(monthKey(selected))
  const [first, last] = monthRange(month)
  const stats = useStats(first, last)

  const days = new Map((stats.data?.days ?? []).map((d) => [d.date, d]))
  const max = Math.max(1, ...[...days.values()].map((d) => d.episodes))
  const count = [...days.values()].reduce((sum, d) => sum + d.episodes, 0)
  const seconds = [...days.values()].reduce((sum, d) => sum + d.barking_s, 0)

  return (
    <div className='calendar'>
      <div className='cal-head'>
        <button className='icon-btn' aria-label={t('history.prevMonth')} onClick={() => setMonth(shiftMonth(month, -1))}><Chevron /></button>
        <h2 aria-live='polite'>{fmtMonth(month)}</h2>
        <button className='icon-btn' aria-label={t('history.nextMonth')} disabled={month >= monthKey(today)} onClick={() => setMonth(shiftMonth(month, 1))}><Chevron flip /></button>
      </div>
      <p className='cal-summary'>{stats.data ? t('history.summary', { count, duration: fmtDuration(seconds) }) : ' '}</p>
      {stats.isError && <QueryError error={stats.error} />}

      <div className='cal-grid'>
        {weekdayNames().map((name) => <span key={name} className='cal-weekday' aria-hidden='true'>{name}</span>)}
        {monthGrid(month).map((date, i) => {
          if (date === null) {
            return <span key={`blank-${i}`} />
          }
          const day = Number(date.slice(8))
          if (date > today) {
            return <span key={date} className='cal-day is-future'>{day}</span>
          }
          const n = days.get(date)?.episodes ?? 0
          const intensity = n === 0 ? 0 : 0.2 + 0.8 * (n / max)
          const classes = ['cal-day', intensity > 0.6 && 'is-strong', date === today && 'is-today'].filter(Boolean).join(' ')
          return (
            <Link
              key={date}
              to={`/history/${date}`}
              className={classes}
              style={{ '--i': intensity } as CSSProperties}
              aria-current={date === selected ? 'date' : undefined}
              aria-label={t('history.dayLabel', { day: fmtDay(date), count: n, duration: fmtDuration(days.get(date)?.barking_s ?? 0) })}
              title={t('history.dayLabel', { day: fmtDay(date), count: n, duration: fmtDuration(days.get(date)?.barking_s ?? 0) })}
            >
              {day}
            </Link>
          )
        })}
      </div>

      <div className='cal-legend' aria-hidden='true'>
        {t('history.fewer')}
        {[0, 0.2, 0.47, 0.73, 1].map((i) => <i key={i} style={{ '--i': i } as CSSProperties} />)}
        {t('history.more')}
      </div>
    </div>
  )
}

export function HistoryPage() {
  const { t } = useTranslation()
  const { date: param } = useParams()
  const today = dateKey(new Date())
  const valid = param === undefined || DATE.test(param)
  const date = param !== undefined && valid ? param : today
  const [from, to] = dayRange(date)
  const data = useEpisodes(from, to)
  const state = useLiveState()

  if (!valid) {
    return <p className='notice'>{t('day.invalid')} <Link to='/history'>{t('day.back')}</Link></p>
  }

  const episodes = data.data?.episodes ?? []
  const seconds = episodes.reduce((sum, e) => sum + e.duration_s, 0)

  return (
    <section className='block'>
      <nav className='day-nav' aria-label={t('day.nav')}>
        <Link to={`/history/${shiftDay(date, -1)}`}>{t('day.previous')}</Link>
        {date < today && <Link to={`/history/${shiftDay(date, 1)}`}>{t('day.next')}</Link>}
      </nav>
      <h1>{fmtDay(date)}</h1>
      <p className='lede'>
        {!data.data
          ? ' '
          : episodes.length === 0
            ? t('day.none')
            : t('day.summary', { count: episodes.length, duration: fmtDuration(seconds) })}
      </p>
      {data.isError && <QueryError error={data.error} />}
      <Timeline
        from={from}
        to={to}
        episodes={episodes}
        quietFrom={state.data?.quiet_from ?? '00:00'}
        quietTo={state.data?.quiet_to ?? '00:00'}
      />

      <div className='history-grid'>
        <Calendar key={monthKey(date)} selected={date} today={today} />
        <div>
          {data.data && <EpisodeTable episodes={episodes} empty={t('day.none')} timeOnly />}
        </div>
      </div>
    </section>
  )
}
