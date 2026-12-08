import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import * as D from '@radix-ui/react-dialog'
import { CornerDownLeft, MessageSquareText, Search, Sparkles } from 'lucide-react'
import { useAuth, useI18n } from '../context'
import type { Key } from '../i18n'
import { ALL_ITEMS } from '../nav'
import { cn } from '../lib/cn'

const QUESTIONS: Key[] = ['suggest.1', 'suggest.2', 'suggest.3', 'suggest.4', 'suggest.5', 'suggest.6']

interface Entry { id: string; label: string; hint?: string; group: string; icon: typeof Search; run: () => void }

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const { t } = useI18n()
  const { can } = useAuth()
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [cursor, setCursor] = useState(0)
  const list = useRef<HTMLDivElement>(null)

  useEffect(() => { if (open) { setQ(''); setCursor(0) } }, [open])

  const entries = useMemo<Entry[]>(() => {
    const go = (to: string) => () => { onOpenChange(false); nav(to) }
    const needle = q.trim().toLowerCase()
    const pages: Entry[] = ALL_ITEMS.filter((i) => can(i.min)).map((i) => ({ id: i.to, label: t(i.key), hint: i.to.replace('/app', '') || '/', group: t('pal.pages'), icon: i.icon, run: go(i.to) }))
    const questions: Entry[] = QUESTIONS.map((k) => ({ id: k, label: t(k), group: t('pal.questions'), icon: MessageSquareText, run: go(`/app/analyst?q=${encodeURIComponent(t(k))}`) }))
    const match = (e: Entry, words?: string) => !needle || `${e.label} ${words ?? ''}`.toLowerCase().includes(needle)
    const out: Entry[] = []
    if (needle) out.push({ id: 'ask', label: t('pal.ask', { q: q.trim() }), group: t('pal.analyst'), icon: Sparkles, run: go(`/app/analyst?q=${encodeURIComponent(q.trim())}`) })
    out.push(...pages.filter((e) => match(e, ALL_ITEMS.find((i) => i.to === e.id)?.words)))
    out.push(...questions.filter((e) => match(e)))
    return out
  }, [q, t, can, nav, onOpenChange])

  useEffect(() => setCursor(0), [q])
  useEffect(() => { list.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: 'nearest' }) }, [cursor])

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setCursor((c) => Math.min(entries.length - 1, c + 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setCursor((c) => Math.max(0, c - 1)) }
    else if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); entries[cursor]?.run() }
  }

  let lastGroup = ''
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-[60] bg-black/60 backdrop-blur-sm" />
        <D.Content aria-describedby={undefined} className="fixed start-1/2 top-[12vh] z-[60] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 glass-strong overflow-hidden focus:outline-none rtl:translate-x-1/2" onKeyDown={onKey}>
          <D.Title className="sr-only">{t('pal.title')}</D.Title>
          <div className="flex items-center gap-2 border-b border-line px-4">
            <Search className="h-4 w-4 shrink-0 text-muted" />
            <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} dir="auto" placeholder={t('pal.placeholder')} aria-label={t('pal.placeholder')} className="h-12 flex-1 bg-transparent text-sm text-fg placeholder:text-slate-500 focus:outline-none" />
            <kbd className="rounded border border-line px-1.5 py-0.5 text-[10px] text-muted">Esc</kbd>
          </div>
          <div ref={list} className="max-h-[50vh] overflow-y-auto p-2" role="listbox">
            {entries.length === 0 && <p className="px-3 py-8 text-center text-sm text-muted">{t('pal.none')}</p>}
            {entries.map((e, i) => {
              const head = e.group !== lastGroup
              lastGroup = e.group
              const Icon = e.icon
              return (
                <div key={e.id}>
                  {head && <div className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide text-muted">{e.group}</div>}
                  <button role="option" aria-selected={i === cursor} data-active={i === cursor} onMouseMove={() => setCursor(i)} onClick={e.run}
                    className={cn('flex w-full items-center gap-3 rounded-lg px-3 py-2 text-start text-sm', i === cursor ? 'bg-surface text-white' : 'text-slate-300')}>
                    <Icon className="h-4 w-4 shrink-0 text-muted" />
                    <span className="min-w-0 flex-1 truncate" dir="auto">{e.label}</span>
                    {e.hint && <span className="num text-xs text-slate-500">{e.hint}</span>}
                    {i === cursor && <CornerDownLeft className="h-3.5 w-3.5 text-muted rtl:-scale-x-100" />}
                  </button>
                </div>
              )
            })}
          </div>
        </D.Content>
      </D.Portal>
    </D.Root>
  )
}
