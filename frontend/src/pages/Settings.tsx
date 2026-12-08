import { useState } from 'react'
import { Link } from 'react-router-dom'
import { PlayCircle } from 'lucide-react'
import { Callout } from '../components/bits'
import { Card, PageHeader, Tabs as SegTabs } from '../components/legacy'
import { Button } from '../components/ui/button'
import { Input } from '../components/ui/input'
import { useToast } from '../components/ui/toast'
import { useI18n } from '../context'

export const applyDensity = (d: string) => { document.documentElement.dataset.density = d }

export default function Settings() {
  const { t, lang, setLang } = useI18n()
  const { toast } = useToast()
  const [density, setDensity] = useState(localStorage.getItem('insightflow.density') || 'comfortable')
  const [api, setApi] = useState(localStorage.getItem('insightflow.apiBase') || '')
  const [n8n, setN8n] = useState(localStorage.getItem('insightflow.n8nUrl') || '')
  const save = (k: string, v: string) => { if (v.trim()) localStorage.setItem(k, v.trim()); else localStorage.removeItem(k) }
  return (
    <>
      <PageHeader title={t('nav.settings')} subtitle={t('set.subtitle')} />
      <div className="grid max-w-3xl gap-4">
        <Card title={t('set.language')}><SegTabs value={lang} onChange={setLang} items={[{ id: 'en', label: 'English' }, { id: 'ar', label: 'العربية' }]} /></Card>
        <Card title={t('set.density')} subtitle={t('set.densitySub')}>
          <SegTabs value={density} onChange={(v) => { setDensity(v); localStorage.setItem('insightflow.density', v); applyDensity(v) }} items={[{ id: 'comfortable', label: t('set.comfortable') }, { id: 'compact', label: t('set.compact') }]} />
        </Card>
        <Card title={t('set.connections')} subtitle={t('set.connSub')}>
          <div className="space-y-4">
            <label className="block"><span className="label">{t('set.apiBase')}</span><Input dir="ltr" value={api} onChange={(e) => setApi(e.target.value)} placeholder="/api" /></label>
            <label className="block"><span className="label">{t('set.n8nUrl')}</span><Input dir="ltr" value={n8n} onChange={(e) => setN8n(e.target.value)} placeholder="https://n8n.example.com" /></label>
            <Callout tone="amber">{t('set.reloadNote')}</Callout>
            <div className="flex gap-2"><Button variant="primary" onClick={() => { save('insightflow.apiBase', api); save('insightflow.n8nUrl', n8n); toast({ kind: 'success', title: t('set.saved') }); window.setTimeout(() => window.location.reload(), 600) }}>{t('set.save')}</Button></div>
          </div>
        </Card>
        <Card title={t('shell.demo')}><Link to="/demo" className="btn-ghost inline-flex"><PlayCircle className="h-4 w-4 text-cyan" />{t('set.openDemo')}</Link></Card>
      </div>
    </>
  )
}
