import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { History, MessageSquarePlus, Send, ShieldCheck, Sparkles, MessageSquareText } from 'lucide-react'
import { api } from '../api'
import { AnswerCard, fromChat, fromHistory, type Answer } from '../components/AnswerCard'
import { AuditLog } from '../components/AuditLog'
import { Card, ErrorBanner, PageHeader, Skeleton, Spinner, Tabs, Empty, Badge } from '../components/legacy'
import { useAuth, useI18n } from '../context'
import { dateTime, newSessionId } from '../format'
import { useApi } from '../hooks'
import type { ChatResponse, HistoryResponse } from '../types'
import type { Key } from '../i18n'

interface Turn { id: number; question: string; answer?: Answer; error?: string; pending: boolean }

const SUGGESTIONS: Key[] = ['suggest.1', 'suggest.2', 'suggest.3', 'suggest.4', 'suggest.5', 'suggest.6']

export default function Analyst() {
  const { t } = useI18n()
  const { isAdmin } = useAuth()
  const [tab, setTab] = useState<'chat' | 'audit'>('chat')
  const [session, setSession] = useState(newSessionId)
  const [turns, setTurns] = useState<Turn[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const bottom = useRef<HTMLDivElement>(null)
  const counter = useRef(0)
  const history = useApi(() => api.get<HistoryResponse>('/history', { limit: 30 }), [])

  useEffect(() => { if (turns.length) bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [turns])

  const ask = useCallback(async (question: string) => {
    const q = question.trim()
    if (!q || busy) return
    const id = ++counter.current
    setTurns((p) => [...p, { id, question: q, pending: true }])
    setInput('')
    setBusy(true)
    try {
      const res = await api.post<ChatResponse>('/chat', { question: q, session_id: session }, undefined, { timeoutMs: 120000 })
      setTurns((p) => p.map((x) => (x.id === id ? { ...x, pending: false, answer: fromChat(res) } : x)))
    } catch (e) {
      const m = (e as Error).message
      setTurns((p) => p.map((x) => (x.id === id ? { ...x, pending: false, error: m } : x)))
    } finally {
      setBusy(false)
      history.reload()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy, session, t])

  // Questions arriving from the command palette (?q=...) run once, then the param is removed.
  const [params, setParams] = useSearchParams()
  const handled = useRef<string | null>(null)
  const incoming = params.get('q')
  useEffect(() => {
    if (!incoming || handled.current === incoming) return
    handled.current = incoming
    setParams({}, { replace: true })
    void ask(incoming)
  }, [incoming, ask, setParams])

  const newChat = () => { setSession(newSessionId()); setTurns([]); setInput('') }
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void ask(input) }
  }
  const restore = (i: number) => {
    const h = history.data?.items[i]
    if (!h) return
    setTab('chat')
    setTurns((p) => [...p, { id: ++counter.current, question: h.question, answer: fromHistory(h), pending: false }])
  }

  return (
    <>
      <PageHeader
        title={t('chat.title')}
        subtitle={t('chat.subtitle')}
        actions={
          <>
            {isAdmin && <Tabs value={tab} onChange={setTab} items={[{ id: 'chat', label: t('chat.tabChat'), icon: <MessageSquareText className="h-4 w-4" /> }, { id: 'audit', label: t('chat.tabAudit'), icon: <ShieldCheck className="h-4 w-4" /> }]} />}
            {tab === 'chat' && <button className="btn-ghost" onClick={newChat}><MessageSquarePlus className="h-4 w-4" /> {t('chat.newChat')}</button>}
          </>
        }
      />
      {tab === 'audit' && isAdmin ? <AuditLog /> : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
          <div className={turns.length ? 'flex min-h-[60vh] flex-col' : 'flex flex-col self-start'}>
            <div className="flex-1 space-y-4">
              {turns.length === 0 && (
                <Card bodyClass="px-6 py-10 sm:px-10">
                  <div className="text-center">
                    <span className="mx-auto mb-5 grid h-14 w-14 place-items-center rounded-2xl bg-primary shadow-lg shadow-primary/25"><Sparkles className="h-6 w-6 text-on-primary" /></span>
                    <h2 className="text-[26px] font-semibold tracking-[-0.03em] text-fg">{t('chat.welcome')}</h2>
                    <p className="mx-auto mt-2 max-w-lg text-[15px] text-muted">{t('chat.welcomeHint')}</p>
                  </div>
                  <div className="mx-auto mt-7 flex max-w-2xl flex-wrap justify-center gap-2">
                    {SUGGESTIONS.map((k) => (
                      <button key={k} onClick={() => ask(t(k))} className="rounded-full border border-line/80 bg-card/60 px-4 py-2 text-sm text-fg transition-colors hover:border-primary/50 hover:bg-primary/10">{t(k)}</button>
                    ))}
                  </div>
                </Card>
              )}
              {turns.map((turn) => (
                <div key={turn.id} className="space-y-3">
                  <div className="flex justify-end">
                    <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-ee-md bg-primary px-4 py-2.5 text-sm text-on-primary shadow-sm">{turn.question}</div>
                  </div>
                  {turn.pending && (
                    <div className="glass flex items-center gap-3 p-5 text-sm text-muted"><Spinner className="text-primary" /> {t('chat.thinking')}</div>
                  )}
                  {turn.error && <ErrorBanner message={turn.error} onRetry={() => ask(turn.question)} />}
                  {turn.answer && <AnswerCard a={turn.answer} />}
                </div>
              ))}
              <div ref={bottom} />
            </div>

            {turns.length > 0 && !busy && (
              <div className="mt-4 flex flex-wrap gap-2">
                {SUGGESTIONS.slice(0, 3).map((k) => (
                  <button key={k} onClick={() => ask(t(k))} className="rounded-full border border-line/80 bg-card/60 px-3 py-1.5 text-xs text-fg/80 transition-colors hover:border-primary/50 hover:bg-primary/10">{t(k)}</button>
                ))}
              </div>
            )}

            <form onSubmit={(e) => { e.preventDefault(); void ask(input) }} className="glass-strong sticky bottom-4 mt-4 flex items-end gap-2 rounded-[22px] p-2 focus-within:border-primary/50">
              <textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={onKey}
                rows={1}
                maxLength={2000}
                dir="auto"
                placeholder={t('chat.placeholder')}
                aria-label={t('chat.placeholder')}
                className="max-h-40 min-h-[44px] flex-1 resize-none bg-transparent px-3 py-2.5 text-[15px] text-fg placeholder:text-muted focus:outline-none"
              />
              <button className="btn-primary !h-11 !w-11 !p-0" disabled={busy || !input.trim()} aria-label={t('chat.send')}>
                {busy ? <Spinner /> : <Send className="h-4 w-4 rtl:-scale-x-100" />}
              </button>
            </form>
            <p className="mt-2 text-center text-xs text-muted">{t('chat.disclaimer')}</p>
          </div>

          <aside>
            <Card title={<span className="flex items-center gap-2"><History className="h-4 w-4 text-muted" /> {t('chat.recent')}</span>} bodyClass="!p-2 !pt-2">
              {history.error && <ErrorBanner message={history.error} onRetry={history.reload} />}
              {history.loading && !history.data && <div className="space-y-2 p-2">{Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-12" />)}</div>}
              {history.data && history.data.items.length === 0 && <Empty title={t('chat.noHistory')} />}
              <ul className="max-h-[70vh] space-y-1 overflow-y-auto">
                {history.data?.items.map((h, i) => (
                  <li key={h.history_id}>
                    <button onClick={() => restore(i)} className="w-full rounded-xl px-3 py-2 text-start transition hover:bg-surface/50">
                      <div className="line-clamp-2 text-sm text-fg" dir="auto">{h.question}</div>
                      <div className="mt-1 flex items-center gap-2 text-xs text-muted">
                        <span className="num">{dateTime(h.created_at)}</span>
                        {h.status === 'blocked' && <Badge tone="red" className="!py-0">{t('chat.blockedShort')}</Badge>}
                        {h.status === 'llm_unavailable' && <Badge tone="amber" className="!py-0">{t('chat.unavailableShort')}</Badge>}
                      </div>
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
          </aside>
        </div>
      )}
    </>
  )
}
