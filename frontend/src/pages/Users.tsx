import { useState } from 'react'
import { Info, KeyRound, UserPlus } from 'lucide-react'
import { api } from '../api'
import { Async, Callout, SkeletonBlock, useAction } from '../components/bits'
import { Badge, Card, PageHeader, Table } from '../components/legacy'
import { Button } from '../components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../components/ui/dialog'
import { Input } from '../components/ui/input'
import { Select } from '../components/ui/select'
import { useAuth, useI18n } from '../context'
import { useApi } from '../hooks'
import { dateTime } from '../format'

const ROLES = ['viewer', 'analyst', 'manager', 'admin'] as const
interface U { username: string; display_name: string; role: string; created_at: string }
const tone = (r: string) => (r === 'admin' ? 'amber' : r === 'manager' ? 'purple' : r === 'analyst' ? 'cyan' : 'slate') as 'amber' | 'purple' | 'cyan' | 'slate'

export default function Users() {
  const { t, td } = useI18n()
  const { user, can } = useAuth()
  const admin = can('admin')
  return (
    <>
      <PageHeader title={t('nav.users')} subtitle={admin ? t('usr.admin.sub') : t('usr.subtitle')} />
      <div className="space-y-4">
        {admin ? <Manager /> : <><Callout icon={<Info className="mt-0.5 h-3.5 w-3.5" />}>{t('usr.readOnly')}</Callout><Me name={user?.display_name} /></>}
        <Card title={t('usr.roles')} subtitle={t('usr.rolesSub')}>
          <Table><thead><tr><th className="th">{t('usr.role')}</th><th className="th">{t('usr.can')}</th></tr></thead>
            <tbody className="divide-y divide-line/60">{ROLES.map((r) => <tr key={r}><td className="td"><Badge tone={tone(r)}>{td('role', r)}</Badge></td><td className="td text-sm text-slate-300">{t(`usr.r.${r}` as 'usr.can')}</td></tr>)}</tbody></Table>
        </Card>
      </div>
    </>
  )
}

function Me({ name }: { name?: string }) {
  const { t, td } = useI18n()
  const me = useApi(() => api.get<{ username: string; role: string; kind: string; channel: string }>('/auth/me'), [])
  return (
    <Card title={t('usr.current')}>
      <Async state={me} skeleton={<SkeletonBlock rows={2} h="h-8" />}>
        {(m) => (
          <dl className="grid grid-cols-2 gap-4 text-sm md:grid-cols-4">
            <div><dt className="label">{t('sec.user')}</dt><dd className="font-medium text-fg" dir="ltr">@{m.username}</dd></div>
            <div><dt className="label">{t('usr.name')}</dt><dd>{name}</dd></div>
            <div><dt className="label">{t('usr.role')}</dt><dd><Badge tone="amber">{td('role', m.role)}</Badge></dd></div>
            <div><dt className="label">{t('usr.session')}</dt><dd className="text-slate-300">{m.kind}, {m.channel}</dd></div>
          </dl>
        )}
      </Async>
    </Card>
  )
}

function Manager() {
  const { t, td } = useI18n()
  const { user } = useAuth()
  const { busy, run } = useAction()
  const st = useApi(() => api.get<{ users: U[] }>('/users'), [])
  const [creating, setCreating] = useState(false)
  const [pwFor, setPwFor] = useState<string | null>(null)
  const [hideTest, setHideTest] = useState(true)
  const setRole = async (u: string, role: string) => { if (await run('r' + u, () => api.patch(`/users/${u}`, { role }), t('usr.saveRole'))) st.reload() }
  return (
    <Card title={t('usr.list')} action={<div className="flex items-center gap-3">
      <label className="flex items-center gap-1.5 text-xs text-slate-400"><input type="checkbox" checked={hideTest} onChange={(e) => setHideTest(e.target.checked)} />{t('usr.hideTest')}</label>
      <Button size="sm" variant="primary" onClick={() => setCreating(true)}><UserPlus className="h-3.5 w-3.5" />{t('usr.new')}</Button></div>}>
      <Async state={st} skeleton={<SkeletonBlock rows={5} h="h-9" />}>
        {(d) => (
          <Table><thead className="bg-card"><tr><th className="th">{t('usr.username')}</th><th className="th">{t('usr.name')}</th><th className="th">{t('usr.role')}</th><th className="th">{t('usr.created')}</th><th className="th" /></tr></thead>
            <tbody className="divide-y divide-line/60">{d.users.filter((u) => !hideTest || !u.username.startsWith('pytest_')).map((u) => (
              <tr key={u.username}>
                <td className="td font-medium text-fg" dir="ltr">@{u.username}{u.username === user?.username && <Badge tone="blue" className="ms-2 !py-0">{t('usr.you')}</Badge>}</td>
                <td className="td">{u.display_name}</td>
                <td className="td w-44"><Select aria-label={t('usr.role')} value={u.role} onValueChange={(r) => r !== u.role && setRole(u.username, r)} options={ROLES.map((r) => ({ value: r, label: td('role', r) }))} /></td>
                <td className="td text-xs text-slate-400 num">{dateTime(u.created_at)}</td>
                <td className="td text-end"><Button size="sm" variant="outline" loading={busy === 'r' + u.username} onClick={() => setPwFor(u.username)}><KeyRound className="h-3.5 w-3.5" />{t('usr.reset')}</Button></td>
              </tr>))}</tbody></Table>
        )}
      </Async>
      <UserDialog open={creating} onClose={() => setCreating(false)} onDone={st.reload} />
      <UserDialog open={!!pwFor} target={pwFor ?? undefined} onClose={() => setPwFor(null)} onDone={st.reload} />
    </Card>
  )
}

function UserDialog({ open, target, onClose, onDone }: { open: boolean; target?: string; onClose: () => void; onDone: () => void }) {
  const { t, td } = useI18n()
  const { busy, run } = useAction()
  const [f, setF] = useState({ username: '', display_name: '', role: 'viewer', password: '' })
  const set = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }))
  const valid = f.password.length >= 12 && (target || (/^[a-z0-9._-]+$/.test(f.username) && f.display_name.trim()))
  const submit = async () => {
    const r = target
      ? await run('u', () => api.patch(`/users/${target}`, { password: f.password }), t('usr.pwOk'))
      : await run('u', () => api.post('/users', f), t('usr.createdOk'))
    if (r !== undefined) { setF({ username: '', display_name: '', role: 'viewer', password: '' }); onClose(); onDone() }
  }
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent closeLabel={t('common.close')}>
        <DialogTitle>{target ? `${t('usr.reset')}: @${target}` : t('usr.new')}</DialogTitle>
        <DialogDescription>{target ? t('usr.password') : t('usr.usernameHint')}</DialogDescription>
        <div className="mt-4 space-y-3">
          {!target && <>
            <Input dir="ltr" placeholder={t('usr.username')} value={f.username} onChange={(e) => set('username', e.target.value)} autoComplete="off" />
            <Input placeholder={t('usr.name')} value={f.display_name} onChange={(e) => set('display_name', e.target.value)} />
            <Select value={f.role} onValueChange={(v) => set('role', v)} options={ROLES.map((r) => ({ value: r, label: td('role', r) }))} />
          </>}
          <Input dir="ltr" type="password" placeholder={t('usr.password')} value={f.password} onChange={(e) => set('password', e.target.value)} autoComplete="new-password" />
          <Button variant="primary" disabled={!valid} loading={busy === 'u'} onClick={submit}>{target ? t('usr.reset') : t('usr.create')}</Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
