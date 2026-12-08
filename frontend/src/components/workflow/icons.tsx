import {
  Bot, Braces, Clock, Code, CornerDownRight, Cpu, Database, GitBranch, Globe, Hand, Hourglass, ListTree, Mail, Merge,
  MessageSquare, PenLine, Repeat, Reply, Route, Sparkles, TriangleAlert, Webhook, Workflow, Wrench, type LucideIcon,
} from 'lucide-react'
import type { Kind } from './model'

const BY_TYPE: Record<string, LucideIcon> = {
  webhook: Webhook, scheduleTrigger: Clock, manualTrigger: Hand, errorTrigger: TriangleAlert,
  executeWorkflowTrigger: CornerDownRight, slackTrigger: MessageSquare, httpRequest: Globe, httpRequestTool: Wrench,
  code: Code, if: GitBranch, switch: Route, merge: Merge, wait: Hourglass, set: PenLine, splitInBatches: Repeat,
  splitOut: ListTree, agent: Bot, chainLlm: Sparkles, lmChatGroq: Cpu, lmChatGoogleGemini: Cpu,
  memoryPostgresChat: Database, outputParserStructured: Braces, gmail: Mail, slack: MessageSquare,
  executeWorkflow: Workflow, respondToWebhook: Reply,
}
export const iconFor = (type: string): LucideIcon => BY_TYPE[type] ?? Code

/** Token colour per node kind: tile background and icon colour. */
export const KIND_TONE: Record<Kind | 'error', { tile: string; text: string; ring: string }> = {
  trigger: { tile: 'bg-primary/12', text: 'text-primary', ring: 'ring-primary' },
  ai: { tile: 'bg-purple/14', text: 'text-purple', ring: 'ring-purple' },
  data: { tile: 'bg-cyan/14', text: 'text-cyan', ring: 'ring-cyan' },
  logic: { tile: 'bg-fg/[0.07]', text: 'text-fg/80', ring: 'ring-fg' },
  action: { tile: 'bg-ok/14', text: 'text-ok', ring: 'ring-ok' },
  output: { tile: 'bg-warn/14', text: 'text-warn', ring: 'ring-warn' },
  error: { tile: 'bg-crit/12', text: 'text-crit', ring: 'ring-crit' },
}
