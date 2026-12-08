import { useState } from 'react'
import { BookOpen, Search } from 'lucide-react'
import { api, ApiError } from '../api'
import { Markdown } from '../components/Markdown'
import { Badge, Card, ErrorBanner, PageHeader, Skeleton, useFriendly } from '../components/legacy'
import { Button } from '../components/ui/button'
import { EmptyState } from '../components/ui/empty-state'
import { Input } from '../components/ui/input'
import { useI18n } from '../context'

interface Hit { source: string; title: string; content: string; score: number }
const SUGGEST = ['churn definition', 'what counts as revenue', 'cancellation rate', 'estimated profit', 'forecast accuracy']

export default function Knowledge() {
  const { t } = useI18n()
  const friendly = useFriendly()
  const [q, setQ] = useState('')
  const [res, setRes] = useState<{ mode: string; results: Hit[]; q: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const search = async (query: string) => {
    if (!query.trim()) return
    setBusy(true); setErr(null)
    try { const r = await api.post<{ mode: string; results: Hit[] }>('/agent/docs/search', { query, k: 6 }); setRes({ ...r, q: query }) }
    catch (e) { setErr(e instanceof ApiError ? e.message : 'SERVER') } finally { setBusy(false) }
  }
  return (
    <>
      <PageHeader title={t('nav.knowledge')} subtitle={t('kb.subtitle')} />
      <Card>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void search(q) }}>
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('kb.placeholder')} maxLength={500} aria-label={t('kb.placeholder')} />
          <Button variant="primary" type="submit" loading={busy}><Search className="h-4 w-4" />{t('kb.search')}</Button>
        </form>
        <div className="mt-3 flex flex-wrap gap-2">{SUGGEST.map((s) => <button key={s} className="rounded-full border border-line px-3 py-1 text-xs text-slate-400 hover:border-primary/50 hover:text-fg" onClick={() => { setQ(s); void search(s) }}>{s}</button>)}</div>
      </Card>
      <div className="mt-4 space-y-3">
        {err && <ErrorBanner message={friendly(err)} />}
        {busy && <Skeleton className="h-28" />}
        {!busy && !res && !err && <EmptyState icon={<BookOpen className="h-6 w-6" />} title={t('kb.idle')} hint={t('kb.idleHint')} />}
        {!busy && res && res.results.length === 0 && <EmptyState title={t('kb.none')} />}
        {!busy && res && res.results.length > 0 && <div className="flex items-center gap-2 text-xs text-slate-400"><Badge tone={res.mode === 'fulltext' ? 'amber' : 'green'}>{res.mode}</Badge>{res.mode === 'fulltext' ? t('kb.fulltext') : t('kb.semantic')}</div>}
        {!busy && res?.results.map((h, i) => (
          <Card key={i} title={<span dir="auto">{h.title}</span>} subtitle={<code className="text-[11px]">{h.source}</code>} action={<Badge tone="slate">{t('kb.score')} <span className="num">{h.score.toFixed(3)}</span></Badge>}><div className="text-sm text-slate-300"><Markdown text={h.content} /></div></Card>
        ))}
      </div>
    </>
  )
}
