import { useEffect } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight } from 'lucide-react'
import { useI18n } from '../context'
import { bi, DOCS, modelOf } from '../components/workflow/model'
import { PublicBar } from '../components/workflow/PublicBar'
import { WorkflowDetail } from '../components/workflow/WorkflowDetail'

export default function WorkflowsDetail() {
  const { id = '' } = useParams()
  const { t, lang } = useI18n()
  const m = modelOf(id.toUpperCase())
  useEffect(() => { window.scrollTo(0, 0) }, [id])
  useEffect(() => {
    if (m) document.title = `${m.doc.id} ${bi(m.doc.title, lang)} | InsightFlow AI`
    return () => { document.title = 'InsightFlow AI' }
  }, [m, lang])
  if (!m) return <Navigate to="/workflows" replace />
  const i = DOCS.findIndex((d) => d.id === m.id)
  const prev = DOCS[i - 1]
  const next = DOCS[i + 1]
  return (
    <div className="min-h-screen">
      <PublicBar />
      <main className="mx-auto max-w-7xl px-4 pb-24 pt-24 sm:px-6 sm:pt-28 lg:px-8">
        <Link to="/workflows" className="mb-8 inline-flex items-center gap-1.5 rounded-full py-1 text-[14px] text-muted transition-colors hover:text-fg">
          <ArrowLeft className="h-4 w-4 rtl:-scale-x-100" />{t('wf.all')}
        </Link>
        <WorkflowDetail key={m.id} m={m} linkBase="/workflows" />
        <nav aria-label={t('wf.more')} className="mt-20 grid gap-3 border-t border-line/80 pt-8 sm:grid-cols-2">
          {prev ? (
            <Link to={`/workflows/${prev.id}`} className="group rounded-2xl p-3 transition-colors hover:bg-fg/[0.04]">
              <span className="flex items-center gap-1.5 text-[13px] text-muted"><ArrowLeft className="h-3.5 w-3.5 rtl:-scale-x-100" />{t('wf.prev')}</span>
              <span className="mt-1 block text-[18px] font-semibold tracking-[-0.02em] text-fg group-hover:text-primary">{bi(prev.title, lang)}</span>
            </Link>
          ) : <span />}
          {next && (
            <Link to={`/workflows/${next.id}`} className="group rounded-2xl p-3 text-end transition-colors hover:bg-fg/[0.04]">
              <span className="flex items-center justify-end gap-1.5 text-[13px] text-muted">{t('wf.next')}<ArrowRight className="h-3.5 w-3.5 rtl:-scale-x-100" /></span>
              <span className="mt-1 block text-[18px] font-semibold tracking-[-0.02em] text-fg group-hover:text-primary">{bi(next.title, lang)}</span>
            </Link>
          )}
        </nav>
      </main>
    </div>
  )
}
