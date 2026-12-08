import { Component, type ErrorInfo, type ReactNode } from 'react'
import { AlertTriangle, RefreshCw } from 'lucide-react'
import { reportClientError } from '../api'
import { useI18n } from '../context'

// Client-side throttle so a render loop cannot flood the reporting endpoint.
const sent: number[] = []
function report(scope: string, name: string, error: Error, info: ErrorInfo) {
  const now = Date.now()
  while (sent.length && now - sent[0] > 60000) sent.shift()
  if (sent.length >= 5) return
  sent.push(now)
  void reportClientError({
    service: 'frontend',
    operation: `${scope}:${name}`.slice(0, 120),
    error_type: String(error.name).slice(0, 120),
    message: String(error.message || error.name).slice(0, 1000),
    context: { component_stack: (info.componentStack ?? '').slice(0, 1500), url: window.location.pathname, user_agent: navigator.userAgent.slice(0, 200) },
  })
}

function Fallback({ scope, name, onRetry }: { scope: 'page' | 'widget'; name: string; onRetry: () => void }) {
  const { t } = useI18n()
  return (
    <div role="alert" className={scope === 'page' ? 'mx-auto mt-16 max-w-md rounded-xl border border-crit/30 bg-card p-8 text-center' : 'flex h-full min-h-[120px] flex-col items-center justify-center gap-2 rounded-xl border border-crit/30 bg-crit/5 p-5 text-center'}>
      <AlertTriangle className="mx-auto h-6 w-6 text-crit" />
      <p className="text-sm font-medium text-slate-100">{scope === 'page' ? t('err.pageTitle') : t('err.widgetTitle', { name })}</p>
      <p className="text-xs text-muted">{t('err.boundaryHint')}</p>
      <button className="btn-ghost mx-auto mt-1 !py-1.5" onClick={onRetry}><RefreshCw className="h-3.5 w-3.5" /> {t('common.retry')}</button>
    </div>
  )
}

interface Props { scope?: 'page' | 'widget'; name?: string; children: ReactNode; resetKey?: string }
interface State { failed: boolean; key: string | undefined }

/** Catches render errors. Page scope replaces the page; widget scope replaces only that widget. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { failed: false, key: this.props.resetKey }
  static getDerivedStateFromError(): Partial<State> { return { failed: true } }
  static getDerivedStateFromProps(p: Props, s: State): Partial<State> | null {
    return p.resetKey !== s.key ? { failed: false, key: p.resetKey } : null // navigating away clears the error
  }
  componentDidCatch(error: Error, info: ErrorInfo) { report(this.props.scope ?? 'page', this.props.name ?? 'unknown', error, info) }
  render() {
    if (!this.state.failed) return this.props.children
    return <Fallback scope={this.props.scope ?? 'page'} name={this.props.name ?? ''} onRetry={() => this.setState({ failed: false })} />
  }
}

/** Isolates one widget so a failure there leaves the rest of the page rendering. */
export const Widget = ({ name, children }: { name: string; children: ReactNode }) => <ErrorBoundary scope="widget" name={name}>{children}</ErrorBoundary>
