import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useControls, useLiveState, type QuietHours, type Timing } from '../api'
import { InstallHint } from '../components'
import { languages } from '../i18n'
import { getTheme, setTheme, themes } from '../theme'

function QuietHoursForm({ initial }: { initial: QuietHours }) {
  const { t } = useTranslation()
  const [form, setForm] = useState(initial)
  const { settings } = useControls()

  const submit = (e: FormEvent) => {
    e.preventDefault()
    settings.mutate(form)
  }

  return (
    <form className='card' onSubmit={submit} role='group' aria-labelledby='quiet-hours-title'>
      <h2 id='quiet-hours-title'>{t('settings.quietHours')}</h2>
      <p className='hint'>{t('settings.quietHint')}</p>
      <div className='fields'>
        <label>
          {t('settings.from')}
          <input type='time' required value={form.quiet_from} onChange={(e) => setForm({ ...form, quiet_from: e.target.value })} />
        </label>
        <label>
          {t('settings.to')}
          <input type='time' required value={form.quiet_to} onChange={(e) => setForm({ ...form, quiet_to: e.target.value })} />
        </label>
      </div>
      <div className='form-actions'>
        <button className='btn primary' type='submit' disabled={settings.isPending}>{t('settings.save')}</button>
        <span role='status'>
          {settings.isSuccess && t('settings.saved')}
          {settings.isError && <span className='error-text'>{t('settings.notSaved', { message: settings.error.message })}</span>}
        </span>
      </div>
    </form>
  )
}

type SliderProps = { label: string, hint: string, min: number, max: number, step: number, value: number, onChange: (v: number) => void }

function Slider({ label, hint, min, max, step, value, onChange }: SliderProps) {
  const { t } = useTranslation()
  const text = t('settings.seconds', { count: value })
  return (
    <label className='range'>
      <span className='range-label'>{label}</span>
      <span className='range-row'>
        <input type='range' min={min} max={max} step={step} value={value} aria-valuetext={text} onChange={(e) => onChange(Number(e.target.value))} />
        <output>{text}</output>
      </span>
      <span className='range-hint'>{hint}</span>
    </label>
  )
}

// Limits match TIMING in web.py
function TimingForm({ initial }: { initial: Timing }) {
  const { t } = useTranslation()
  const [form, setForm] = useState(initial)
  const { settings } = useControls()

  const submit = (e: FormEvent) => {
    e.preventDefault()
    settings.mutate(form)
  }

  return (
    <form className='card' onSubmit={submit} role='group' aria-labelledby='timing-title'>
      <h2 id='timing-title'>{t('settings.timing')}</h2>
      <p className='hint'>{t('settings.timingHint')}</p>
      <Slider
        label={t('settings.relayDelay')}
        hint={t('settings.relayDelayHint')}
        min={0}
        max={30}
        step={1}
        value={form.relay_delay_s}
        onChange={(v) => setForm({ ...form, relay_delay_s: v })}
      />
      <Slider
        label={t('settings.barkGap')}
        hint={t('settings.barkGapHint')}
        min={1}
        max={10}
        step={0.5}
        value={form.bark_gap_s}
        onChange={(v) => setForm({ ...form, bark_gap_s: v })}
      />
      <Slider
        label={t('settings.relayHold')}
        hint={t('settings.relayHoldHint')}
        min={0}
        max={60}
        step={5}
        value={form.relay_hold_s}
        onChange={(v) => setForm({ ...form, relay_hold_s: v })}
      />
      <div className='form-actions'>
        <button className='btn primary' type='submit' disabled={settings.isPending}>{t('settings.saveDelay')}</button>
        <span role='status'>
          {settings.isSuccess && t('settings.delaySaved')}
          {settings.isError && <span className='error-text'>{t('settings.notSaved', { message: settings.error.message })}</span>}
        </span>
      </div>
    </form>
  )
}

type ChoiceProps<T extends string> = {
  id: string
  title: string
  hint: string
  value: T
  options: Array<{ value: T, label: string, lang?: string }>
  onChange: (value: T) => void
}

// A titled card with a segmented control (native radios underneath)
function Choice<T extends string>({ id, title, hint, value, options, onChange }: ChoiceProps<T>) {
  return (
    <div className='card' role='group' aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>{title}</h2>
      <p className='hint'>{hint}</p>
      <div className='segmented'>
        {options.map((o) => (
          <label key={o.value}>
            <input type='radio' name={id} value={o.value} checked={value === o.value} onChange={() => onChange(o.value)} />
            <span lang={o.lang}>{o.label}</span>
          </label>
        ))}
      </div>
    </div>
  )
}

function ThemePicker() {
  const { t } = useTranslation()
  const [theme, setThemeState] = useState(getTheme)
  const labels = { system: t('settings.themeSystem'), light: t('settings.themeLight'), dark: t('settings.themeDark') }
  return (
    <Choice
      id='theme'
      title={t('settings.theme')}
      hint={t('settings.themeHint')}
      value={theme}
      options={themes.map((value) => ({ value, label: labels[value] }))}
      onChange={(value) => {
        setTheme(value)
        setThemeState(value)
      }}
    />
  )
}

function LanguagePicker() {
  const { t, i18n } = useTranslation()
  return (
    <Choice
      id='language'
      title={t('settings.language')}
      hint={t('settings.languageHint')}
      value={i18n.resolvedLanguage ?? 'en'}
      options={Object.entries(languages).map(([value, label]) => ({ value, label, lang: value }))}
      onChange={(code) => i18n.changeLanguage(code)}
    />
  )
}

export function SettingsPage() {
  const { t } = useTranslation()
  const state = useLiveState()

  return (
    <section className='block'>
      <h1>{t('settings.title')}</h1>
      <div className='settings'>
        <div className='settings-col'>
          {!state.data && <p className='notice'>{t('settings.loading')}</p>}
          {state.data && (
            <>
              <QuietHoursForm initial={{ quiet_from: state.data.quiet_from, quiet_to: state.data.quiet_to }} />
              <TimingForm initial={{ relay_delay_s: state.data.relay_delay_s, bark_gap_s: state.data.bark_gap_s, relay_hold_s: state.data.relay_hold_s }} />
            </>
          )}
        </div>
        <div className='settings-col'>
          <ThemePicker />
          <LanguagePicker />
          <InstallHint />
        </div>
      </div>
    </section>
  )
}
