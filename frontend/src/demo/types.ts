export interface L { en: string; ar: string }
export type Msg = string | L
export type Flag = 'injected' | 'simulated'

export interface StepResult {
  /** unavailable = the endpoint does not exist yet (HTTP 404/405/501); blocked = refused by a safety guard (expected in demos). */
  status: 'ok' | 'unavailable' | 'failed' | 'blocked'
  summary: Msg
  kv?: { k: string; v: string }[]
  table?: { columns: string[]; rows: (string | number)[][] }
  timeline?: { at: string; label: Msg; tone?: 'ok' | 'warn' | 'bad'; flag?: Flag }[]
  flags?: Flag[]
  /** Endpoints the step used, shown in the "not available yet" state. */
  endpoints?: string[]
  /** API error code (NETWORK, SERVER, ...) when status is failed. */
  errorCode?: string
  ms?: number
}

export interface DemoCtx {
  /** Values handed from one step to the next (ids, cached responses). Cleared on reset. */
  store: Record<string, unknown>
  signal: AbortSignal
  lang: 'en' | 'ar'
  /** Timeline of what really happened so far (appended by the runner after each step). */
  log: { at: string; label: Msg; tone: 'ok' | 'warn' | 'bad'; flag?: Flag }[]
}

export interface DemoStep {
  id: string
  title: Msg
  /** Workflow ids active during the step (drives the pipeline strip). */
  workflows: string[]
  narration: Msg
  presenter: Msg
  /** Which panel leads the step view. */
  view: 'metrics' | 'table' | 'timeline' | 'text'
  run: (ctx: DemoCtx) => Promise<StepResult>
}

export interface Demo {
  id: 'demo1' | 'demo2'
  title: Msg
  subtitle: Msg
  steps: DemoStep[]
}

export const pick = (m: Msg, lang: 'en' | 'ar') => (typeof m === 'string' ? m : m[lang])
