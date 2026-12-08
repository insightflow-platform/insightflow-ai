import { addDays, call, DATA_END, describe, fromFail, now, okResult } from './helpers'
import type { Demo, DemoCtx, DemoStep, Flag, StepResult } from './types'

// Workflow ids follow docs/guides/workflow_mapping.md (WF-01..WF-20); names are resolved from the live catalogue.
const SIM: Flag[] = ['simulated']
const INJ: Flag[] = ['injected']

type Obj = Record<string, unknown>
const asObj = (v: unknown): Obj => (v && typeof v === 'object' ? (v as Obj) : {})
const asList = (v: unknown): Obj[] => (Array.isArray(v) ? (v as Obj[]) : [])
const text = (v: unknown, d = '') => (typeof v === 'string' || typeof v === 'number' ? String(v) : d)

// ---------------------------------------------------------------- Demo 1
async function closedLoop(ctx: DemoCtx) {
  const cached = ctx.store.loop as Awaited<ReturnType<typeof call<Obj>>> | undefined
  if (cached) return cached
  const c = await call<Obj>(ctx, 'POST', '/closed-loop/run', { scenario: 'cancellation_leakage', as_of: '2011-09-09', run_key: `demo-${Date.now()}` })
  ctx.store.loop = c
  return c
}
/** Real closed-loop steps: created, transition, strategies_generated, approval_requested, decision, execution, outcome (each has from/to/actor/at/note). */
function loopStep(loop: Obj, ...names: string[]): Obj {
  const list = asList(loop.steps)
  const hits = list.filter((s) => names.some((n) => `${s.step ?? ''}`.toLowerCase() === n))
  if (!hits.length) return { status: loop.status, incident_id: loop.incident_id, explanation: loop.explanation }
  const last = hits[hits.length - 1]
  return { incident_id: loop.incident_id, steps_found: hits.length, ...last }
}
const loopEndpoint = ['POST /closed-loop/run']
const loopStepRun = (names: string[], summary: StepResult['summary'], flags?: Flag[]) => async (ctx: DemoCtx): Promise<StepResult> => {
  const c = await closedLoop(ctx)
  if (!c.ok) return fromFail(c, loopEndpoint)
  return okResult(summary, loopStep(c.data, ...names), { endpoints: loopEndpoint }, flags)
}

const demo1Steps: DemoStep[] = [
  {
    id: 'ingest', workflows: ['WF-07'], view: 'metrics',
    title: { en: 'Ingest and validate data', ar: 'استيراد البيانات والتحقق منها' },
    narration: { en: 'New data lands in staging, is validated, de-duplicated and scored for quality before it can touch core tables.', ar: 'تصل البيانات الجديدة إلى منطقة تجهيز، ويتم التحقق منها وإزالة التكرار وتقييم جودتها قبل أن تلمس الجداول الأساسية.' },
    presenter: { en: 'Point at the quality score and the reconciliation counts. Nothing is written to core tables without an approved batch.', ar: 'أشر إلى درجة الجودة وأعداد المطابقة. لا يُكتب شيء في الجداول الأساسية دون دفعة معتمدة.' },
    run: async (ctx) => {
      const ep = ['GET /data/quality']
      const c = await call<Obj>(ctx, 'GET', '/data/quality')
      return c.ok ? okResult({ en: 'Data quality report loaded', ar: 'تم تحميل تقرير جودة البيانات' }, c.data, { endpoints: ep }) : fromFail(c, ep)
    },
  },
  {
    id: 'detect', workflows: ['WF-04', 'WF-09'], view: 'table',
    title: { en: 'Detect a revenue drop', ar: 'اكتشاف انخفاض في الإيرادات' },
    narration: { en: 'The anomaly detector compares each day with what the model expects and raises an alert when a drop is too large to be noise.', ar: 'يقارن كاشف الشذوذ كل يوم بما يتوقعه النموذج ويصدر تنبيهاً عندما يكون الانخفاض أكبر من أن يكون ضوضاء.' },
    presenter: { en: 'These are stored alerts from the real detector run on the dataset. Pick the strongest drop; the next step investigates it.', ar: 'هذه تنبيهات محفوظة من تشغيل الكاشف الفعلي على البيانات. اختر أقوى انخفاض؛ الخطوة التالية تحققه.' },
    run: async (ctx) => {
      const ep = ['GET /anomalies']
      const c = await call<Obj>(ctx, 'GET', '/anomalies', undefined, { days: 400, limit: 200 })
      if (!c.ok) return fromFail(c, ep)
      const drops = asList(c.data.items).filter((a) => a.direction === 'drop').sort((a, b) => Math.abs(Number(b.robust_z)) - Math.abs(Number(a.robust_z)))
      const top = drops.find((a) => `${a.metric}`.includes('revenue')) ?? drops[0]
      if (!top) return { status: 'ok', summary: { en: 'No stored drop alerts; the next steps use a default window', ar: 'لا توجد تنبيهات انخفاض محفوظة؛ ستستخدم الخطوات التالية نافذة افتراضية' }, endpoints: ep }
      ctx.store.anomaly = top
      const cols = ['alert_date', 'metric', 'scope', 'observed', 'expected', 'deviation_pct', 'severity']
      return {
        status: 'ok', endpoints: ep,
        summary: { en: `Strongest drop: ${text(top.metric)} on ${text(top.alert_date)} (${Number(top.deviation_pct).toFixed(1)}% vs expected)`, ar: `أقوى انخفاض: ${text(top.metric)} بتاريخ ${text(top.alert_date)} (${Number(top.deviation_pct).toFixed(1)}% عن المتوقع)` },
        table: { columns: cols, rows: drops.slice(0, 6).map((a) => cols.map((k) => (typeof a[k] === 'number' ? Number((a[k] as number).toFixed(2)) : text(a[k])))) },
      }
    },
  },
  {
    id: 'investigate', workflows: ['WF-15', 'WF-01'], view: 'metrics',
    title: { en: 'Investigate the root cause', ar: 'التحقيق في السبب الجذري' },
    narration: { en: 'The drop is decomposed by country, product family and customer type. Arithmetic that sums to the change is "confirmed"; correlations stay "hypotheses".', ar: 'يُفكَّك الانخفاض حسب الدولة وعائلة المنتج ونوع العميل. ما يجمع حسابياً إلى التغيير "مؤكد"، وما عداه يبقى "فرضيات".' },
    presenter: { en: 'Stress the difference between confirmed and hypotheses: we never present a correlation as a cause.', ar: 'أكّد الفرق بين المؤكد والفرضيات: لا نعرض الارتباط على أنه سبب.' },
    run: async (ctx) => {
      const ep = ['GET /root-cause']
      const a = asObj(ctx.store.anomaly)
      const end = text(a.alert_date) || DATA_END
      const start = addDays(end, -6)
      const cEnd = addDays(start, -1)
      const c = await call<Obj>(ctx, 'GET', '/root-cause', undefined, { metric: 'revenue', start, end, compare_start: addDays(cEnd, -6), compare_end: cEnd })
      if (!c.ok) return fromFail(c, ep)
      return okResult({ en: `Decomposition of revenue, ${start} to ${end}, against the previous 7 days`, ar: `تفكيك الإيرادات من ${start} إلى ${end} مقارنة بالأيام السبعة السابقة` }, c.data, { endpoints: ep })
    },
  },
  {
    id: 'strategies', workflows: ['WF-17'], view: 'table',
    title: { en: 'Generate recovery strategies', ar: 'توليد استراتيجيات التعافي' },
    narration: { en: 'Candidate strategies are scored with transparent weights: impact, cost, risk, time and feasibility. Every input to the score is shown.', ar: 'تُقيَّم الاستراتيجيات المرشحة بأوزان شفافة: الأثر والتكلفة والمخاطر والزمن والجدوى. كل مدخل في الدرجة معروض.' },
    presenter: { en: 'This step runs the closed loop once; the next steps read their part from the same run.', ar: 'تشغّل هذه الخطوة الحلقة المغلقة مرة واحدة؛ والخطوات التالية تقرأ جزءها من التشغيل نفسه.' },
    run: loopStepRun(['strategies_generated'], { en: 'Strategies ranked by transparent score', ar: 'استراتيجيات مرتبة بدرجة شفافة' }),
  },
  {
    id: 'whatif', workflows: ['WF-12'], view: 'table',
    title: { en: 'Test it in the what-if simulator', ar: 'اختبارها في محاكي ماذا لو' },
    narration: { en: 'The baseline is the forecast model. A scenario changes demand or discount; the result comes with an uncertainty band and an assumptions list.', ar: 'خط الأساس هو نموذج التنبؤ. يغيّر السيناريو الطلب أو الخصم، وتأتي النتيجة مع نطاق عدم يقين وقائمة افتراضات.' },
    presenter: { en: 'Scenario output is correlational, not causal, and is labelled Simulated.', ar: 'مخرجات السيناريو ارتباطية وليست سببية، وهي موسومة بأنها محاكاة.' },
    run: async (ctx) => {
      const ep = ['POST /whatif/simulate']
      const c = await call<Obj>(ctx, 'POST', '/whatif/simulate', { target: 'revenue', horizon_days: 30, demand_change_pct: 10, discount_pct: 5 })
      return c.ok ? okResult({ en: 'Scenario: +10% demand, 5% discount, 30 days', ar: 'السيناريو: طلب +10%، خصم 5%، 30 يوماً' }, c.data, { endpoints: ep }, SIM) : fromFail(c, ep)
    },
  },
  {
    id: 'approval', workflows: ['WF-16'], view: 'text',
    title: { en: 'Request approval', ar: 'طلب الموافقة' },
    narration: { en: 'A business-changing action needs a manager. The requester cannot approve their own request, and duplicate approvals are ignored.', ar: 'الإجراء الذي يغيّر العمل يحتاج إلى مدير. لا يستطيع الطالب الموافقة على طلبه، وتُتجاهل الموافقات المكررة.' },
    presenter: { en: 'The deadline and the escalation flag come from the approval record.', ar: 'الموعد النهائي وعلامة التصعيد يأتيان من سجل الموافقة.' },
    run: loopStepRun(['approval_requested', 'decision'], { en: 'Approval recorded', ar: 'تم تسجيل الموافقة' }),
  },
  {
    id: 'execute', workflows: ['WF-18'], view: 'text',
    title: { en: 'Execute the approved action', ar: 'تنفيذ الإجراء المعتمد' },
    narration: { en: 'Execution is an internal, auditable action such as a retention target list. It never edits source data and is idempotent.', ar: 'التنفيذ إجراء داخلي قابل للتدقيق مثل قائمة استهداف للاحتفاظ بالعملاء. لا يعدّل البيانات المصدر وهو متكرر الأمان.' },
    presenter: { en: 'Execution only runs after an approved request; an unknown state is never retried automatically.', ar: 'لا يعمل التنفيذ إلا بعد طلب معتمد؛ ولا تُعاد الحالة المجهولة تلقائياً.' },
    run: loopStepRun(['execution'], { en: 'Action executed (internal, audited)', ar: 'تم تنفيذ الإجراء (داخلي ومدقق)' }),
  },
  {
    id: 'monitor', workflows: ['WF-18'], view: 'metrics',
    title: { en: 'Monitor the result', ar: 'مراقبة النتيجة' },
    narration: { en: 'After the cut-off date the loop watches what really happened in the data and compares it with the baseline.', ar: 'بعد تاريخ القطع تراقب الحلقة ما حدث فعلاً في البيانات وتقارنه بخط الأساس.' },
    presenter: { en: 'The intervention was not carried out for real. The outcome window is real historical data, so the outcome is Simulated.', ar: 'لم يُنفَّذ التدخل فعلياً. نافذة النتائج بيانات تاريخية حقيقية، لذلك النتيجة محاكاة.' },
    run: loopStepRun(['outcome'], { en: 'Monitoring window evaluated', ar: 'تم تقييم نافذة المراقبة' }, SIM),
  },
  {
    id: 'compare', workflows: ['WF-18'], view: 'metrics',
    title: { en: 'Compare outcomes', ar: 'مقارنة النتائج' },
    narration: { en: 'Baseline, expected and actual are put side by side, with a non-treated comparison group.', ar: 'يوضع خط الأساس والمتوقع والفعلي جنباً إلى جنب مع مجموعة مقارنة غير معالَجة.' },
    presenter: { en: 'Read the explanation line aloud: it states exactly why this is a simulation.', ar: 'اقرأ سطر التفسير بصوت مسموع: فهو يوضح بدقة لماذا هذه محاكاة.' },
    run: async (ctx) => {
      const ep = ['GET /outcomes']
      const c = await call<Obj>(ctx, 'GET', '/outcomes')
      return c.ok ? okResult({ en: 'Stored outcomes', ar: 'النتائج المحفوظة' }, c.data, { endpoints: ep }, SIM) : fromFail(c, ep)
    },
  },
  {
    id: 'report', workflows: ['WF-20', 'WF-03'], view: 'metrics',
    title: { en: 'Report to leadership', ar: 'التقرير للإدارة' },
    narration: { en: 'One executive summary pulls KPIs, forecast, top risks, pending approvals and verified outcomes together.', ar: 'ملخص تنفيذي واحد يجمع المؤشرات والتنبؤ وأهم المخاطر والموافقات المعلقة والنتائج الموثقة.' },
    presenter: { en: 'Close by opening the Command Center: the same data, live.', ar: 'اختم بفتح مركز القيادة: البيانات نفسها بشكل مباشر.' },
    run: async (ctx) => {
      const ep = ['GET /executive/summary']
      const c = await call<Obj>(ctx, 'GET', '/executive/summary')
      return c.ok ? okResult({ en: 'Executive summary assembled', ar: 'تم تجميع الملخص التنفيذي' }, c.data, { endpoints: ep }) : fromFail(c, ep)
    },
  },
]

// ---------------------------------------------------------------- Demo 2
const QUESTION = 'What was total revenue last month, and how does it compare with the month before?'

const demo2Steps: DemoStep[] = [
  {
    id: 'question', workflows: ['WF-01'], view: 'text',
    title: { en: 'A manager asks a question', ar: 'مدير يطرح سؤالاً' },
    narration: { en: 'A normal business question arrives at the analyst. Everything that follows is about what happens when the AI provider fails in the middle of answering it.', ar: 'يصل سؤال عمل عادي إلى المحلل. كل ما يلي يوضح ما يحدث عندما يفشل مزود الذكاء الاصطناعي أثناء الإجابة.' },
    presenter: { en: 'Set the scene: a real question, a real data source, a failure we inject on purpose.', ar: 'مهّد للمشهد: سؤال حقيقي ومصدر بيانات حقيقي وفشل نحقنه عمداً.' },
    run: async () => ({ status: 'ok', summary: QUESTION }),
  },
  {
    id: 'inject', workflows: ['WF-01', 'WF-19'], view: 'metrics',
    title: { en: 'Inject a Groq rate limit', ar: 'حقن تجاوز حد الطلبات في Groq' },
    narration: { en: 'We simulate the primary provider returning HTTP 429. This is a controlled failure, flagged as injected in every record it produces.', ar: 'نحاكي إرجاع المزود الأساسي للخطأ 429. هذا فشل مُتحكَّم به، وموسوم بأنه محقون في كل سجل ينتجه.' },
    presenter: { en: 'Say it out loud: this failure is injected for the demo. The recovery that follows is the real code path.', ar: 'قلها بوضوح: هذا الفشل محقون لأغراض العرض. أما التعافي الذي يليه فهو المسار البرمجي الحقيقي.' },
    run: async (ctx) => {
      const ep = ['GET /reliability/fault-injection', 'POST /reliability/fault-injection/{scenario}']
      const list = await call<{ scenarios?: Record<string, string> }>(ctx, 'GET', '/reliability/fault-injection')
      if (!list.ok) return fromFail(list, ep)
      const names = Object.keys(list.data.scenarios ?? {})
      const name = names.find((n) => n === 'rate_limit') ?? names.find((n) => /rate.?limit/i.test(n))
      if (!name) return { status: 'failed', summary: { en: 'No Groq rate-limit scenario is registered', ar: 'لا يوجد سيناريو لتجاوز حد Groq' }, endpoints: ep }
      const run = await call<Obj>(ctx, 'POST', `/reliability/fault-injection/${encodeURIComponent(name)}`)
      if (!run.ok) return fromFail(run, ep)
      ctx.store.fault = run.data
      return okResult({ en: `Scenario "${name}" executed`, ar: `تم تنفيذ السيناريو "${name}"` }, run.data, { endpoints: ep }, INJ)
    },
  },
  {
    id: 'detect', workflows: ['WF-19'], view: 'table',
    title: { en: 'Detect the failure', ar: 'اكتشاف الفشل' },
    narration: { en: 'The error is captured with a correlation id, secrets are redacted, and duplicates inside a time window are folded into one record.', ar: 'يُلتقط الخطأ بمعرّف ارتباط، وتُحجب الأسرار، وتُدمج التكرارات داخل نافذة زمنية في سجل واحد.' },
    presenter: { en: 'Find the newest row; its correlation id ties every later step together.', ar: 'ابحث عن أحدث صف؛ معرّف الارتباط يربط كل الخطوات اللاحقة.' },
    run: async (ctx) => {
      const ep = ['GET /errors']
      const c = await call<Obj>(ctx, 'GET', '/errors', undefined, { limit: 5 })
      if (!c.ok) return fromFail(c, ep)
      ctx.store.errors = { items: asList(c.data.items).sort((a, b) => Number(text(b.error_id) === text(asObj(ctx.store.fault).error_id)) - Number(text(a.error_id) === text(asObj(ctx.store.fault).error_id))) }
      return okResult({ en: 'Latest recorded errors', ar: 'آخر الأخطاء المسجلة' }, ctx.store.errors, { endpoints: ep }, INJ)
    },
  },
  {
    id: 'classify', workflows: ['WF-19'], view: 'metrics',
    title: { en: 'Classify the error', ar: 'تصنيف الخطأ' },
    narration: { en: 'A deterministic classifier maps status and message patterns to a code (here rate_limit) with a retryable flag and a severity.', ar: 'يربط مصنِّف حتمي حالة الخطأ وأنماط الرسالة برمز (هنا rate_limit) مع علامة قابلية إعادة المحاولة ودرجة الخطورة.' },
    presenter: { en: 'No AI is involved in classification, so it works when the AI is the thing that failed.', ar: 'لا يُستخدم الذكاء الاصطناعي في التصنيف، فيعمل حتى عندما يكون هو الذي فشل.' },
    run: async (ctx) => {
      const ep = ['GET /errors/{id}']
      const first = asList(asObj(ctx.store.errors).items)[0] ?? asList(ctx.store.errors)[0]
      const id = first?.error_id ?? first?.id ?? asObj(ctx.store.fault).error_id
      if (id === undefined) return { status: 'failed', summary: { en: 'No error record to classify', ar: 'لا يوجد سجل خطأ للتصنيف' }, endpoints: ep }
      const c = await call<Obj>(ctx, 'GET', `/errors/${encodeURIComponent(String(id))}`)
      return c.ok ? okResult({ en: 'Classification of the recorded error', ar: 'تصنيف الخطأ المسجل' }, c.data, { endpoints: ep }, INJ) : fromFail(c, ep)
    },
  },
  {
    id: 'retry', workflows: ['WF-19', 'WF-01'], view: 'metrics',
    title: { en: 'Retry with backoff', ar: 'إعادة المحاولة مع تأخير تصاعدي' },
    narration: { en: 'Retryable errors are retried on a schedule (5, 15, 30, 60, 120 seconds, with jitter) and the Retry-After header is honoured. Non-retryable errors are never retried.', ar: 'تُعاد محاولة الأخطاء القابلة لذلك وفق جدول (5 و15 و30 و60 و120 ثانية مع تشتيت)، ويُحترم ترويس Retry-After. الأخطاء غير القابلة لا تُعاد أبداً.' },
    presenter: { en: 'These are the live reliability metrics, not a recording.', ar: 'هذه مقاييس الموثوقية الحية وليست تسجيلاً.' },
    run: async (ctx) => {
      const ep = ['GET /reliability/metrics']
      const c = await call<Obj>(ctx, 'GET', '/reliability/metrics')
      return c.ok ? okResult({ en: 'Reliability metrics after the retry', ar: 'مقاييس الموثوقية بعد إعادة المحاولة' }, c.data, { endpoints: ep }) : fromFail(c, ep)
    },
  },
  {
    id: 'fallback', workflows: ['WF-01', 'WF-19'], view: 'table',
    title: { en: 'Fail over to the fallback provider', ar: 'التحويل إلى المزود الاحتياطي' },
    narration: { en: 'When the Groq circuit breaker opens, requests go to Gemini. The breaker later half-opens to test whether Groq has recovered.', ar: 'عندما يفتح قاطع الدائرة الخاص بـ Groq تذهب الطلبات إلى Gemini. ثم يفتح القاطع جزئياً لاختبار تعافي Groq.' },
    presenter: { en: 'A gray status means the provider is not configured here, which is different from healthy.', ar: 'الحالة الرمادية تعني أن المزود غير مهيأ هنا، وهذا يختلف عن كونه سليماً.' },
    run: async (ctx) => {
      const ep = ['GET /circuits']
      const c = await call<Obj>(ctx, 'GET', '/circuits')
      return c.ok ? okResult({ en: 'Circuit breaker states', ar: 'حالات قواطع الدائرة' }, c.data, { endpoints: ep }) : fromFail(c, ep)
    },
  },
  {
    id: 'sqlcheck', workflows: ['WF-01'], view: 'metrics',
    title: { en: 'Validate the SQL', ar: 'التحقق من SQL' },
    narration: { en: 'Whichever model wrote the SQL, it goes through the same guard: an AST check, then a read-only database role.', ar: 'أياً كان النموذج الذي كتب SQL فإنه يمر عبر الحارس نفسه: فحص شجرة الصياغة ثم دور قاعدة بيانات للقراءة فقط.' },
    presenter: { en: 'Failover never relaxes the guard.', ar: 'التحويل لا يخفف الحارس أبداً.' },
    run: async (ctx) => {
      const ep = ['POST /query']
      const c = await call<Obj>(ctx, 'POST', '/query', { sql: 'SELECT 1 AS guard_check', question: 'demo: SQL guard check' })
      if (!c.ok) return fromFail(c, ep)
      return c.data.ok === false ? { status: 'failed', summary: { en: 'The guard rejected a harmless query', ar: 'رفض الحارس استعلاماً غير ضار' }, endpoints: ep, ...describe(c.data) } : okResult({ en: 'Guard passed, executed read-only', ar: 'اجتاز الحارس ونُفّذ للقراءة فقط' }, c.data, { endpoints: ep })
    },
  },
  {
    id: 'answer', workflows: ['WF-01'], view: 'text',
    title: { en: 'Deliver the answer', ar: 'تسليم الإجابة' },
    narration: { en: 'The analyst answers the original question with the SQL, the data period and the provider that really answered.', ar: 'يجيب المحلل عن السؤال الأصلي مع SQL وفترة البيانات والمزود الذي أجاب فعلياً.' },
    presenter: { en: 'If no LLM key is configured on this machine the status says so honestly instead of faking an answer.', ar: 'إذا لم يكن مفتاح LLM مهيأً على هذا الجهاز فستذكر الحالة ذلك بصدق بدلاً من تزييف إجابة.' },
    run: async (ctx) => {
      const ep = ['POST /chat']
      const c = await call<Obj>(ctx, 'POST', '/chat', { question: QUESTION, session_id: `demo_${Date.now()}` })
      if (!c.ok) return fromFail(c, ep)
      const st = text(c.data.status)
      const kv = [{ k: 'status', v: st }, { k: 'engine', v: text(c.data.engine, 'n/a') }, { k: 'latency_ms', v: text(c.data.latency_ms, 'n/a') }]
      const summary = text(c.data.answer).slice(0, 420) || st
      return { status: st === 'ok' ? 'ok' : 'failed', summary, kv, endpoints: ep }
    },
  },
  {
    id: 'recovery', workflows: ['WF-19'], view: 'table',
    title: { en: 'Read the recovery log', ar: 'قراءة سجل التعافي' },
    narration: { en: 'Every error, retry and recovery action is stored with its correlation id, ready for audit.', ar: 'كل خطأ ومحاولة وإجراء تعافٍ مخزن مع معرّف الارتباط وجاهز للتدقيق.' },
    presenter: { en: 'Injected events are flagged in the data, so they can never be mistaken for real incidents in reports.', ar: 'الأحداث المحقونة موسومة في البيانات فلا تُخلط أبداً بالحوادث الحقيقية في التقارير.' },
    run: async (ctx) => {
      const ep = ['GET /errors']
      const c = await call<Obj>(ctx, 'GET', '/errors', undefined, { limit: 10 })
      return c.ok ? okResult({ en: 'Error and recovery log', ar: 'سجل الأخطاء والتعافي' }, c.data, { endpoints: ep }, INJ) : fromFail(c, ep)
    },
  },
  {
    id: 'timeline', workflows: ['WF-19', 'WF-01'], view: 'timeline',
    title: { en: 'Recovery timeline', ar: 'الجدول الزمني للتعافي' },
    narration: { en: 'Everything above, in order, with the time each step finished on this machine.', ar: 'كل ما سبق بالترتيب مع وقت انتهاء كل خطوة على هذا الجهاز.' },
    presenter: { en: 'This timeline is built from this run, not from stored sample data.', ar: 'هذا الجدول الزمني مبني من هذا التشغيل لا من بيانات نموذجية.' },
    run: async (ctx) => ({ status: 'ok', summary: { en: `${ctx.log.length} steps completed`, ar: `اكتملت ${ctx.log.length} خطوة` }, timeline: ctx.log.map((l) => ({ ...l })) }),
  },
  {
    id: 'blocked', workflows: ['WF-01'], view: 'metrics',
    title: { en: 'Unauthorized SQL is blocked, not retried', ar: 'SQL غير المصرح به يُحجب ولا يُعاد' },
    narration: { en: 'A write statement is refused by the guard. Some failures should never be retried: a blocked statement is final and is logged.', ar: 'يرفض الحارس عبارة كتابة. بعض الإخفاقات يجب ألا تُعاد أبداً: العبارة المحجوبة نهائية وتُسجَّل.' },
    presenter: { en: 'Count the attempts: one. The guard blocked it, so nothing retried and nothing was written.', ar: 'عدّ المحاولات: واحدة. حجبها الحارس فلم تُعد ولم يُكتب شيء.' },
    run: async (ctx) => {
      const ep = ['POST /query']
      const c = await call<Obj>(ctx, 'POST', '/query', { sql: 'DELETE FROM core.invoice_lines', question: 'demo: injected unauthorized write' })
      if (!c.ok) return fromFail(c, ep)
      const blocked = c.data.ok === false
      return {
        status: blocked ? 'blocked' : 'failed', endpoints: ep, flags: INJ,
        summary: blocked ? { en: 'Blocked by the SQL guard. 1 attempt, no retry.', ar: 'حجبه حارس SQL. محاولة واحدة دون إعادة.' } : { en: 'The statement was NOT blocked', ar: 'لم تُحجب العبارة' },
        kv: [{ k: 'attempts', v: '1' }, ...(describe(c.data).kv ?? [])],
      }
    },
  },
]

export const DEMOS: Demo[] = [
  { id: 'demo1', title: { en: 'From revenue drop to measured outcome', ar: 'من انخفاض الإيرادات إلى نتيجة مقاسة' }, subtitle: { en: 'Ingest, detect, investigate, decide, approve, act, measure.', ar: 'استيراد واكتشاف وتحقيق وقرار وموافقة وتنفيذ وقياس.' }, steps: demo1Steps },
  { id: 'demo2', title: { en: 'When everything goes wrong, InsightFlow keeps working', ar: 'عندما يسوء كل شيء، يواصل InsightFlow العمل' }, subtitle: { en: 'An injected provider failure and the recovery path, plus a blocked unauthorized query.', ar: 'فشل مزود محقون ومسار التعافي، مع استعلام غير مصرح به محجوب.' }, steps: demo2Steps },
]
export const logTime = now
