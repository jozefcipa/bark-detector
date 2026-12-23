import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { nowTs } from './time'

// API contract with the Python detector (see README, section 7). Timestamps are unix seconds.

export type State = {
  mic_ok: boolean                   // false while the detector can't open the microphone (it keeps retrying)
  barking: boolean
  episode_start: number | null      // start of the ongoing episode
  score: number                     // latest bark score, 0..1
  relay_on: boolean
  relay_stopped: boolean              // Stop relay pressed during the ongoing episode
  relay_delayed: boolean              // the ongoing episode hasn't barked for relay_delay_s yet
  relay_held_until: number | null   // after an episode: the relay stays on until then (relay_hold_s)
  test_active: boolean
  quiet: boolean
  quiet_reason: 'schedule' | 'manual' | null
  quiet_until: number | null        // when `quiet` flips next, null if never
  quiet_from: string                // 'HH:MM'
  quiet_to: string
  relay_delay_s: number             // barking must last this long before the relay turns on
  bark_gap_s: number                // longest pause between barks within one episode
  relay_hold_s: number              // the relay stays on this long after an episode ends
}

export type Episode = {
  id: number
  start_ts: number
  end_ts: number
  duration_s: number
  hits: number
  peak_score: number
  quiet: boolean
  relay_stopped: boolean
  relay_delayed: boolean            // ended before barking for relay_delay_s, so the relay stayed off
}

export type EpisodesResponse = { from: number, to: number, episodes: Episode[] }
export type DayStat = { date: string, episodes: number, barking_s: number }
export type QuietHours = { quiet_from: string, quiet_to: string }
export type Timing = { relay_delay_s: number, bark_gap_s: number, relay_hold_s: number }
export type Settings = QuietHours | Timing
// The deployed commit (null when not deployed by Ansible) and when the detector started
export type Info = { commit: string | null, started_at: number }

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

// No valid access code cookie: the dashboard shows the login screen
export const isUnauthorized = (e: unknown) => e instanceof ApiError && e.status === 401

// An unreachable Pi (e.g. offline on Tailscale) never answers, so a fetch would hang forever
export const isTimeout = (e: unknown) => e instanceof DOMException && e.name === 'TimeoutError'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, { ...init, signal: AbortSignal.timeout(5000) })
  if (!res.ok) {
    throw new ApiError(`${init?.method ?? 'GET'} /api${path} answered ${res.status}`, res.status)
  }
  return (res.status === 204 ? undefined : res.json()) as Promise<T>
}

const send = <T>(method: 'POST' | 'PUT', path: string, body?: unknown) =>
  request<T>(path, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })

export const useLiveState = () => useQuery({
  queryKey: ['state'],
  queryFn: () => request<State>('/state'),
  // every 2 s; while the detector is unreachable, try again 20 s after each failure
  refetchInterval: (query) => query.state.errorUpdatedAt > query.state.dataUpdatedAt ? 20_000 : 2000,
})

// Fixed while the detector runs: fetched once
export const useInfo = () => useQuery({
  queryKey: ['info'],
  queryFn: () => request<Info>('/info'),
  staleTime: Infinity,
})

// Rolling window ending now, refreshed every 10 s
export const useRecentEpisodes = (hours: number) => useQuery({
  queryKey: ['episodes', 'recent', hours],
  queryFn: () => {
    const to = nowTs()
    return request<EpisodesResponse>(`/episodes?from=${to - hours * 3600}&to=${to}`)
  },
  refetchInterval: 10_000,
})

export const useEpisodes = (from: number, to: number) => useQuery({
  queryKey: ['episodes', from, to],
  queryFn: () => request<EpisodesResponse>(`/episodes?from=${from}&to=${to}`),
})

// Per-day totals between two 'YYYY-MM-DD' dates, inclusive
export const useStats = (from: string, to: string) => useQuery({
  queryKey: ['stats', from, to],
  queryFn: () => request<{ days: DayStat[] }>(`/stats?from=${from}&to=${to}`),
})

// Every control answers with the new State, so the UI updates without waiting for the next poll
export function useControls() {
  const client = useQueryClient()
  const onSuccess = (state: State) => {
    client.setQueryData(['state'], state)
    client.invalidateQueries({ queryKey: ['episodes'] })
  }
  return {
    stop: useMutation({ mutationFn: () => send<State>('POST', '/relay/stop'), onSuccess }),
    test: useMutation({ mutationFn: () => send<State>('POST', '/relay/test'), onSuccess }),
    quiet: useMutation({ mutationFn: (on: boolean) => send<State>('POST', '/quiet', { on }), onSuccess }),
    settings: useMutation({ mutationFn: (s: Settings) => send<State>('PUT', '/settings', s), onSuccess }),
  }
}

// Sets the access code cookie; then every query is refetched with it
export function useLogin() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (code: string) => send<void>('POST', '/login', { code }),
    onSuccess: () => client.invalidateQueries(),
  })
}
