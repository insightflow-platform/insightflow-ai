import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, runWithSignal } from './api'

export interface ApiState<T> {
  data: T | null
  loading: boolean
  error: string | null
  reload: () => void
}

/** Runs `fetcher` whenever `deps` change. The previous request is aborted; the latest request wins. */
export function useApi<T>(fetcher: () => Promise<T>, deps: unknown[]): ApiState<T> {
  const [data, setData] = useState<T | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  const fn = useRef(fetcher)
  fn.current = fetcher

  useEffect(() => {
    const ctl = new AbortController()
    setLoading(true)
    setError(null)
    runWithSignal(ctl.signal, () => fn.current())
      .then((d) => {
        if (!ctl.signal.aborted) setData(d)
      })
      .catch((e: unknown) => {
        if (ctl.signal.aborted || (e as Error)?.name === 'AbortError' || (e instanceof ApiError && e.status === 401)) return
        setError(e instanceof ApiError ? e.message : 'SERVER')
      })
      .finally(() => {
        if (!ctl.signal.aborted) setLoading(false)
      })
    return () => ctl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick])

  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { data, loading, error, reload }
}
