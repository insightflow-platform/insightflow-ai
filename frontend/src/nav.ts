import {
  Activity, BookOpen, BrainCircuit, Cpu, Database, FileText, History, KeyRound, LayoutDashboard, MessageSquareText, Radar,
  Settings, ShieldAlert, ShieldCheck, SlidersHorizontal, Siren, Users, Workflow, Wallet, type LucideIcon,
} from 'lucide-react'
import type { Role } from './context'
import type { Key } from './i18n'

export interface NavItem {
  to: string
  key: Key
  icon: LucideIcon
  /** Minimum role needed to see the page. */
  min: Role
  /** Extra search words for the command palette. */
  words?: string
}
export interface NavGroup { key: Key; items: NavItem[] }

export const NAV: NavGroup[] = [
  {
    key: 'grp.overview',
    items: [
      { to: '/app', key: 'nav.command', icon: LayoutDashboard, min: 'viewer', words: 'dashboard executive kpi home' },
      { to: '/app/analyst', key: 'nav.analyst', icon: MessageSquareText, min: 'viewer', words: 'chat ask question sql' },
    ],
  },
  {
    key: 'grp.intelligence',
    items: [
      { to: '/app/predictive', key: 'nav.predictive', icon: BrainCircuit, min: 'viewer', words: 'forecast ml model prediction' },
      { to: '/app/whatif', key: 'nav.whatif', icon: SlidersHorizontal, min: 'analyst', words: 'scenario simulate' },
      { to: '/app/risks', key: 'nav.risks', icon: Radar, min: 'viewer', words: 'risk heatmap leakage' },
      { to: '/app/customers', key: 'nav.customers', icon: Users, min: 'viewer', words: 'churn' },
    ],
  },
  {
    key: 'grp.operations',
    items: [
      { to: '/app/incidents', key: 'nav.incidents', icon: Siren, min: 'viewer', words: 'anomaly alert' },
      { to: '/app/approvals', key: 'nav.approvals', icon: ShieldCheck, min: 'manager', words: 'approve decision' },
      { to: '/app/impact', key: 'nav.impact', icon: Wallet, min: 'viewer', words: 'outcome roi' },
      { to: '/app/automation', key: 'nav.automation', icon: Workflow, min: 'viewer', words: 'n8n workflow' },
      { to: '/app/health', key: 'nav.health', icon: Activity, min: 'viewer', words: 'reliability recovery circuit' },
    ],
  },
  {
    key: 'grp.platform',
    items: [
      { to: '/app/models', key: 'nav.models', icon: Cpu, min: 'analyst', words: 'mlops drift registry' },
      { to: '/app/data', key: 'nav.data', icon: Database, min: 'analyst', words: 'ingestion upload quality' },
      { to: '/app/knowledge', key: 'nav.knowledge', icon: BookOpen, min: 'viewer', words: 'docs rag' },
      { to: '/app/reports', key: 'nav.reports', icon: FileText, min: 'viewer', words: 'digest weekly' },
      { to: '/app/security', key: 'nav.security', icon: ShieldAlert, min: 'admin', words: 'guard rbac' },
      { to: '/app/audit', key: 'nav.audit', icon: History, min: 'admin', words: 'log' },
      { to: '/app/users', key: 'nav.users', icon: KeyRound, min: 'admin', words: 'roles' },
      { to: '/app/settings', key: 'nav.settings', icon: Settings, min: 'viewer', words: 'preferences language' },
    ],
  },
]

export const ALL_ITEMS: NavItem[] = NAV.flatMap((g) => g.items)

