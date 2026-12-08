// Plain-language documentation for the 20 n8n workflows, in English and Arabic.
// `steps[].nodes` are exact node names from n8n/workflows/*.json (see workflows.gen.json).
// Every non-sticky node belongs to exactly one step so the explorer can light them up stage by stage.

export type Bi = { en: string; ar: string }
export type WfCategory = 'agents' | 'monitoring' | 'ml' | 'decisions' | 'operations'
export interface WfDoc {
  id: string
  category: WfCategory
  title: Bi
  summary: Bi
  why: Bi
  trigger: Bi
  steps: { nodes: string[]; title: Bi; detail: Bi }[]
  outputs: Bi[]
  connects: string[]
  sample?: string
}

export const WF_CATEGORY_LABEL: Record<WfCategory, Bi> = {
  agents: { en: 'AI agents', ar: 'وكلاء الذكاء الاصطناعي' },
  monitoring: { en: 'Monitoring and reports', ar: 'المراقبة والتقارير' },
  ml: { en: 'Machine learning', ar: 'تعلم الآلة' },
  decisions: { en: 'Decisions and approvals', ar: 'القرارات والموافقات' },
  operations: { en: 'Operations and reliability', ar: 'التشغيل والاعتمادية' },
}

// The three error-handling nodes exist in every workflow except WF-19 itself.
const errStep = (extra: string[] = []): WfDoc['steps'][number] => ({
  nodes: ['Prepare Error', 'Report Error', 'Log Failed Run', ...extra],
  title: { en: 'If something fails', ar: 'عند حدوث خطأ' },
  detail: {
    en:
      'A failed step is sent to the InsightFlow API, which classifies the error and hides secrets and personal data, and the failed run is written to the automation log. WF-19 can then try to recover it.' +
      (extra.length ? ' A webhook caller gets a 502 reply with a correlation id.' : ''),
    ar:
      'أي خطوة تفشل تُرسل إلى InsightFlow API، فيصنف الخطأ ويُخفي الأسرار والبيانات الشخصية، ثم تُسجل المحاولة الفاشلة في سجل الأتمتة. بعدها يستطيع WF-19 محاولة إصلاحها.' +
      (extra.length ? ' ويحصل من استدعى الـ webhook على رد 502 مع معرّف تتبع.' : ''),
  },
})

export const WF_DOCS: WfDoc[] = [
  // ---------------------------------------------------------------- WF-01
  {
    id: 'WF-01',
    category: 'agents',
    title: { en: 'Analyst agent', ar: 'وكيل المحلل' },
    summary: {
      en: 'Answers a manager\'s business question in English or Arabic with verified numbers from the company database.',
      ar: 'يجيب عن سؤال المدير بالعربية أو الإنجليزية بأرقام موثقة من قاعدة بيانات الشركة.',
    },
    why: {
      en: 'Managers should not need SQL or a data team to ask "what were our sales last month?". The agent writes the query, runs it safely, and explains the result.',
      ar: 'لا ينبغي أن يحتاج المدير إلى SQL أو فريق بيانات ليسأل "كم كانت مبيعاتنا الشهر الماضي؟". الوكيل يكتب الاستعلام وينفذه بأمان ويشرح النتيجة.',
    },
    trigger: {
      en: 'When something sends a POST request to the chat webhook (insightflow-chat) with a question.',
      ar: 'عند وصول طلب POST إلى webhook الدردشة (insightflow-chat) ومعه سؤال.',
    },
    steps: [
      {
        nodes: ['Chat Webhook', 'Context'],
        title: { en: 'Receive the question', ar: 'استلام السؤال' },
        detail: {
          en: 'The webhook receives the question. A small code step cleans it (max 2,000 characters) and fills in the user, session and request ids.',
          ar: 'يستلم الـ webhook السؤال، ثم تنظفه خطوة برمجية صغيرة (بحد أقصى 2000 حرف) وتضيف معرفات المستخدم والجلسة والطلب.',
        },
      },
      {
        nodes: ['Safety Precheck', 'Allowed?', 'Finalize Blocked'],
        title: { en: 'Safety check', ar: 'فحص الأمان' },
        detail: {
          en: 'The API checks the question first. If it is not allowed, the workflow records it as blocked and replies with a refusal instead of calling the AI.',
          ar: 'يفحص الـ API السؤال أولا. إذا لم يكن مسموحا، يسجله المسار كطلب محظور ويرد باعتذار دون استدعاء الذكاء الاصطناعي.',
        },
      },
      {
        nodes: ['Analyst Agent', 'Groq Chat Model', 'Postgres Chat Memory'],
        title: { en: 'The agent thinks', ar: 'الوكيل يفكر' },
        detail: {
          en: 'The Analyst Agent runs on a Groq language model with chat memory stored in Postgres, so follow-up questions in the same session make sense.',
          ar: 'يعمل Analyst Agent على نموذج لغوي من Groq مع ذاكرة محادثة محفوظة في Postgres، فتكون الأسئلة التالية في الجلسة نفسها مفهومة.',
        },
      },
      {
        nodes: [
          'get_schema', 'run_sql', 'search_docs', 'forecast', 'churn_risk', 'anomalies',
          'explain_customer', 'what_if', 'revenue_leakage', 'root_cause', 'business_risks',
        ],
        title: { en: 'The agent uses its tools', ar: 'الوكيل يستخدم أدواته' },
        detail: {
          en: 'The agent can call 11 tools: read the data schema, run one read-only SQL SELECT, search the business docs, forecast with XGBoost, find churn-risk customers, list anomalies, explain a customer, simulate what-if scenarios, check revenue leakage, find root causes and list open risks.',
          ar: 'يستطيع الوكيل استدعاء 11 أداة: قراءة هيكل البيانات، وتنفيذ استعلام SQL واحد للقراءة فقط، والبحث في وثائق العمل، والتنبؤ بـ XGBoost، وإيجاد العملاء المعرضين للمغادرة، وعرض الحالات الشاذة، وشرح عميل محدد، ومحاكاة السيناريوهات، وفحص تسرب الإيرادات، وإيجاد الأسباب الجذرية، وعرض المخاطر المفتوحة.',
        },
      },
      {
        nodes: ['Analyst Agent (Gemini fallback)', 'Gemini Chat Model'],
        title: { en: 'Backup model', ar: 'نموذج احتياطي' },
        detail: {
          en: 'If the Groq agent fails, the same agent with the same tools runs again on Google Gemini, so a single AI provider outage does not stop answers.',
          ar: 'إذا فشل وكيل Groq، يعمل الوكيل نفسه بالأدوات نفسها على Google Gemini، فلا يوقف تعطل مزود واحد الإجابات.',
        },
      },
      {
        nodes: ['Finalize Answer', 'Respond'],
        title: { en: 'Save and reply', ar: 'الحفظ والرد' },
        detail: {
          en: 'The answer, the tools used and the time taken are saved through the API, then the webhook returns the result to the caller.',
          ar: 'تُحفظ الإجابة والأدوات المستخدمة والزمن المستغرق عبر الـ API، ثم يعيد الـ webhook النتيجة للمُرسل.',
        },
      },
      errStep(['Respond Failure']),
    ],
    outputs: [
      { en: 'A written answer with numbers, in the language of the question', ar: 'إجابة مكتوبة بالأرقام وبلغة السؤال' },
      { en: 'The conversation saved with its tools and timing', ar: 'المحادثة محفوظة مع الأدوات المستخدمة والزمن' },
      { en: 'A 502 reply with a correlation id if the run fails', ar: 'رد 502 مع معرّف تتبع إذا فشل التشغيل' },
    ],
    connects: [],
    sample: JSON.stringify(
      { question: 'What was total revenue last month and which country grew the most?', user_id: 'demo-visitor', session_id: 'demo-1' },
      null, 2,
    ),
  },

  // ---------------------------------------------------------------- WF-02
  {
    id: 'WF-02',
    category: 'agents',
    title: { en: 'Slack analyst bot', ar: 'بوت المحلل على Slack' },
    summary: {
      en: 'Lets people ask InsightFlow a question by mentioning the bot in Slack and replies in the same thread.',
      ar: 'يتيح للجميع سؤال InsightFlow بذكر البوت في Slack، ويرد في الخيط نفسه.',
    },
    why: {
      en: 'Teams already live in Slack. Putting the analyst there removes the need to open another tool for a quick number.',
      ar: 'الفرق تعمل أصلا داخل Slack. وجود المحلل هناك يغني عن فتح أداة أخرى لمعرفة رقم سريع.',
    },
    trigger: {
      en: 'When someone mentions the bot in a Slack channel.',
      ar: 'عندما يذكر أحدهم البوت في قناة على Slack.',
    },
    steps: [
      {
        nodes: ['Slack Mention', 'Parse Message', 'Has Question?'],
        title: { en: 'Read the mention', ar: 'قراءة الرسالة' },
        detail: {
          en: 'The Slack mention is turned into a plain question (the @bot tag is removed). One Slack thread is one conversation. Empty messages stop here.',
          ar: 'تتحول رسالة Slack إلى سؤال نصي (يُحذف وسم البوت). كل خيط في Slack يمثل محادثة واحدة، والرسائل الفارغة تتوقف هنا.',
        },
      },
      {
        nodes: ['Ask InsightFlow'],
        title: { en: 'Ask the analyst', ar: 'سؤال المحلل' },
        detail: {
          en: 'The question is sent to the InsightFlow /chat endpoint, which runs the analyst and returns the answer, a chart and the data period.',
          ar: 'يُرسل السؤال إلى نقطة /chat في InsightFlow التي تشغل المحلل وتعيد الإجابة والرسم البياني وفترة البيانات.',
        },
      },
      {
        nodes: ['Format Reply'],
        title: { en: 'Build the Slack message', ar: 'تجهيز رسالة Slack' },
        detail: {
          en: 'The answer is laid out as a Slack message with the chart image, the data period and a request id. If the service is down, a polite apology is used instead.',
          ar: 'تُنسق الإجابة كرسالة Slack مع صورة الرسم البياني وفترة البيانات ومعرّف الطلب. وإذا كانت الخدمة متوقفة تُستخدم رسالة اعتذار مهذبة.',
        },
      },
      {
        nodes: ['Reply in Thread'],
        title: { en: 'Reply in the thread', ar: 'الرد في الخيط' },
        detail: {
          en: 'The message is posted back in the same Slack thread through the Slack API.',
          ar: 'تُنشر الرسالة في خيط Slack نفسه عبر Slack API.',
        },
      },
      {
        nodes: ['Log Run'],
        title: { en: 'Record the run', ar: 'تسجيل التشغيل' },
        detail: {
          en: 'The run (success or error, and how long it took) is written to the automation log.',
          ar: 'يُسجل التشغيل (نجاح أو خطأ والزمن المستغرق) في سجل الأتمتة.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Threaded Slack reply with the answer and a chart', ar: 'رد في خيط Slack بالإجابة ورسم بياني' },
      { en: 'Row in automation.runs for every request', ar: 'صف في automation.runs لكل طلب' },
    ],
    connects: [],
  },

  // ---------------------------------------------------------------- WF-03
  {
    id: 'WF-03',
    category: 'monitoring',
    title: { en: 'Weekly KPI digest', ar: 'الملخص الأسبوعي للمؤشرات' },
    summary: {
      en: 'Every Monday morning it writes a short KPI summary and sends it to Slack and email.',
      ar: 'كل صباح اثنين يكتب ملخصا قصيرا للمؤشرات ويرسله إلى Slack والبريد الإلكتروني.',
    },
    why: {
      en: 'Leadership gets the week in four bullet points without opening a dashboard, and the report is also saved for later.',
      ar: 'تحصل الإدارة على الأسبوع في أربع نقاط دون فتح لوحة معلومات، ويُحفظ التقرير للرجوع إليه.',
    },
    trigger: {
      en: 'Every Monday at 09:00, or by pressing Run Now.',
      ar: 'كل اثنين الساعة 09:00، أو بالضغط على Run Now.',
    },
    steps: [
      {
        nodes: ['Every Monday 09:00', 'Run Now', 'Start'],
        title: { en: 'Start', ar: 'البداية' },
        detail: {
          en: 'The weekly schedule or the manual button starts the run and notes the start time.',
          ar: 'يبدأ التشغيل بالجدول الأسبوعي أو بالزر اليدوي، ويُسجل وقت البدء.',
        },
      },
      {
        nodes: ['Get Weekly KPIs', 'Get Anomalies', 'Get Forecast', 'Get Recommended Actions', 'Merge Context'],
        title: { en: 'Gather the numbers', ar: 'جمع الأرقام' },
        detail: {
          en: 'It fetches the weekly KPIs, recent anomalies, a 30-day revenue forecast and the executive recommendations. If an optional call fails it is simply left out.',
          ar: 'يجلب مؤشرات الأسبوع والحالات الشاذة الأخيرة وتوقع إيرادات 30 يوما وتوصيات الإدارة. وإذا فشل طلب اختياري يُستبعد ببساطة.',
        },
      },
      {
        nodes: ['Write Summary', 'Groq Chat Model', 'Write Summary (Gemini fallback)', 'Write Summary Gemini'],
        title: { en: 'AI writes the summary', ar: 'الذكاء الاصطناعي يكتب الملخص' },
        detail: {
          en: 'A Groq model writes four short bullets using only the numbers provided. If Groq fails, Google Gemini does the same job.',
          ar: 'يكتب نموذج Groq أربع نقاط قصيرة باستخدام الأرقام المقدمة فقط. وإذا فشل يقوم Google Gemini بالمهمة نفسها.',
        },
      },
      {
        nodes: ['Compose Digest', 'Save Report'],
        title: { en: 'Assemble and save', ar: 'التجميع والحفظ' },
        detail: {
          en: 'The summary is combined with the KPI blocks and charts. If the AI is unavailable, the API\'s ready-made summary is used, so the digest is never blocked. The report is stored through the API.',
          ar: 'يُدمج الملخص مع كتل المؤشرات والرسوم. وإذا تعطل الذكاء الاصطناعي يُستخدم الملخص الجاهز من الـ API فلا يتوقف التقرير أبدا. ثم يُحفظ التقرير عبر الـ API.',
        },
      },
      {
        nodes: ['Post to Slack', 'Send Email', 'Merge Deliveries'],
        title: { en: 'Deliver', ar: 'الإرسال' },
        detail: {
          en: 'The digest is posted to Slack and sent by Gmail at the same time, then both results are merged.',
          ar: 'يُنشر الملخص على Slack ويُرسل عبر Gmail في الوقت نفسه، ثم تُدمج النتيجتان.',
        },
      },
      {
        nodes: ['Record Delivery', 'Log Run'],
        title: { en: 'Record what was sent', ar: 'تسجيل ما أُرسل' },
        detail: {
          en: 'The report is updated with whether Slack and email were sent, and the run is logged.',
          ar: 'يُحدّث التقرير بحالة إرسال Slack والبريد، ويُسجل التشغيل.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Slack message with the weekly KPI summary and charts', ar: 'رسالة Slack بملخص المؤشرات الأسبوعي والرسوم' },
      { en: 'Email with the same digest', ar: 'بريد إلكتروني بالملخص نفسه' },
      { en: 'Saved report with delivery status', ar: 'تقرير محفوظ مع حالة الإرسال' },
    ],
    connects: [],
  },

  // ---------------------------------------------------------------- WF-04
  {
    id: 'WF-04',
    category: 'monitoring',
    title: { en: 'Daily anomaly alerts', ar: 'تنبيهات الشذوذ اليومية' },
    summary: {
      en: 'Checks every day for unusual drops or spikes in revenue and orders and alerts the team in Slack with a plain explanation.',
      ar: 'يفحص يوميا أي هبوط أو ارتفاع غير معتاد في الإيرادات والطلبات وينبه الفريق على Slack مع شرح مبسط.',
    },
    why: {
      en: 'A sudden fall in sales is only useful to know about on the same day. The alert says what happened and what to check first.',
      ar: 'معرفة هبوط المبيعات المفاجئ مفيدة فقط إذا وصلت في اليوم نفسه. التنبيه يوضح ما حدث وما الذي يجب فحصه أولا.',
    },
    trigger: {
      en: 'Every day at 08:00. A second button (Simulate Anomaly) runs a clearly labelled test alert.',
      ar: 'كل يوم الساعة 08:00. وهناك زر ثان (Simulate Anomaly) يشغل تنبيها تجريبيا واضح التسمية.',
    },
    steps: [
      {
        nodes: ['Daily 08:00', 'Simulate Anomaly (test)', 'Real Run', 'Test Run'],
        title: { en: 'Choose real or test run', ar: 'تشغيل حقيقي أو تجريبي' },
        detail: {
          en: 'The schedule starts a real run. The test button instead shrinks the last day\'s numbers to 25% inside the API only, and the alert is labelled [TEST DATA].',
          ar: 'يبدأ الجدول تشغيلا حقيقيا. أما زر الاختبار فيقلص أرقام آخر يوم إلى 25% داخل الـ API فقط، ويُوسَم التنبيه بعبارة [TEST DATA].',
        },
      },
      {
        nodes: ['Detect Anomalies', 'New Alerts?', 'Log No Alerts'],
        title: { en: 'Look for anomalies', ar: 'البحث عن الحالات الشاذة' },
        detail: {
          en: 'The API scans revenue, orders and other metrics. If there is nothing new to report, the run is logged and ends.',
          ar: 'يفحص الـ API الإيرادات والطلبات ومؤشرات أخرى. وإذا لم يوجد جديد يُسجل التشغيل وينتهي.',
        },
      },
      {
        nodes: ['One Item per Alert', 'Explain Alert', 'Groq Chat Model', 'Explain Alert (Gemini fallback)', 'Explain Alert Gemini'],
        title: { en: 'Explain each alert', ar: 'شرح كل تنبيه' },
        detail: {
          en: 'Each alert is handled separately. An AI model explains it in 2 to 3 sentences using only the facts given: what happened, likely drivers and one check to do. Gemini is the backup.',
          ar: 'يُعالج كل تنبيه على حدة. ويشرحه نموذج ذكاء اصطناعي في جملتين إلى ثلاث بالاعتماد على الحقائق المقدمة فقط: ما حدث والأسباب المحتملة وفحص واحد مقترح. وGemini هو الاحتياطي.',
        },
      },
      {
        nodes: ['Format Alert', 'Post Alert'],
        title: { en: 'Post to Slack', ar: 'النشر على Slack' },
        detail: {
          en: 'The alert becomes a Slack message with a severity icon and is posted to the channel.',
          ar: 'يتحول التنبيه إلى رسالة Slack بأيقونة تدل على الخطورة وتُنشر في القناة.',
        },
      },
      {
        nodes: ['Mark Notified', 'Log Run'],
        title: { en: 'Mark as notified', ar: 'تعليم التنبيه كمُرسَل' },
        detail: {
          en: 'The alert is marked as notified, with its explanation, so it is not sent twice. The run is logged.',
          ar: 'يُعلَّم التنبيه كمُرسَل مع شرحه كي لا يُرسل مرتين، ويُسجل التشغيل.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Slack alert with severity and a short explanation', ar: 'تنبيه على Slack بالخطورة وشرح قصير' },
      { en: 'Alert marked as notified in the database', ar: 'التنبيه معلّم كمُرسَل في قاعدة البيانات' },
      { en: 'Row in automation.runs (detected and sent counts)', ar: 'صف في automation.runs (عدد المكتشف والمُرسَل)' },
    ],
    connects: [],
  },

  // ---------------------------------------------------------------- WF-05
  {
    id: 'WF-05',
    category: 'ml',
    title: { en: 'ML tools and model operations', ar: 'أدوات تعلم الآلة وإدارة النماذج' },
    summary: {
      en: 'One endpoint for forecasts, churn scores, explanations and model health, plus a weekly automatic retraining of the models.',
      ar: 'نقطة واحدة للتنبؤات ودرجات مغادرة العملاء والتفسيرات وصحة النماذج، مع إعادة تدريب أسبوعية تلقائية للنماذج.',
    },
    why: {
      en: 'Models get stale. This workflow lets other tools use them safely and keeps them fresh, while changing the live model always needs a named human approver.',
      ar: 'النماذج تتقادم مع الوقت. يتيح هذا المسار استخدامها بأمان وإبقاءها محدثة، وتغيير النموذج الفعّال يتطلب دائما موافقة شخص معروف بالاسم.',
    },
    trigger: {
      en: 'Webhook insightflow-ml (POST with an action), and every Sunday at 02:00 for retraining.',
      ar: 'webhook بمسار insightflow-ml (طلب POST مع action)، وكل أحد الساعة 02:00 لإعادة التدريب.',
    },
    steps: [
      {
        nodes: ['ML Webhook', 'Route Action'],
        title: { en: 'Receive and route the action', ar: 'استلام الطلب وتوجيهه' },
        detail: {
          en: 'The request names an action (forecast, churn, explain, anomalies, versions, drift, health, promote or rollback). A switch sends it down the matching branch.',
          ar: 'يحدد الطلب إجراء (forecast أو churn أو explain أو anomalies أو versions أو drift أو health أو promote أو rollback). ويوجهه switch إلى الفرع المناسب.',
        },
      },
      {
        nodes: ['Forecast', 'Churn', 'Explain', 'Anomalies', 'Model Versions', 'Model Drift', 'Model Health', 'Unknown Action'],
        title: { en: 'Run the ML action', ar: 'تنفيذ إجراء تعلم الآلة' },
        detail: {
          en: 'Each branch calls one InsightFlow API endpoint: forecast, churn prediction, SHAP explanation, anomalies, model versions, drift or health. Unknown actions return a list of the allowed ones.',
          ar: 'كل فرع يستدعي نقطة واحدة في InsightFlow API: التنبؤ أو توقع مغادرة العملاء أو تفسير SHAP أو الحالات الشاذة أو إصدارات النموذج أو الانحراف أو الصحة. والإجراء غير المعروف يعيد قائمة بالإجراءات المسموحة.',
        },
      },
      {
        nodes: ['Promotion Gate', 'Gate Passed?', 'Promote or Rollback', 'Gate Refused'],
        title: { en: 'Promotion gate', ar: 'بوابة الترقية' },
        detail: {
          en: 'Promoting or rolling back a model needs confirm=true, an approver name and, for promote, a version number. Without them the request is refused.',
          ar: 'ترقية النموذج أو التراجع عنه يتطلب confirm=true واسم المُوافق، ورقم الإصدار عند الترقية. وبدونها يُرفض الطلب.',
        },
      },
      {
        nodes: ['Respond'],
        title: { en: 'Reply', ar: 'الرد' },
        detail: {
          en: 'Whatever branch ran, the result goes back to the caller as JSON.',
          ar: 'مهما كان الفرع الذي نُفذ، تعود النتيجة إلى المُرسل بصيغة JSON.',
        },
      },
      {
        nodes: ['Sunday 02:00', 'List Models', 'Retrainable Models', 'Start Retrain', 'Wait 5 min', 'Retrain Status', 'Still Running?'],
        title: { en: 'Weekly retraining', ar: 'إعادة التدريب الأسبوعية' },
        detail: {
          en: 'Every Sunday at 02:00 it lists the models, keeps the retrainable ones, starts a retrain job, and checks every 5 minutes until the job is no longer queued or running.',
          ar: 'كل أحد الساعة 02:00 يعرض النماذج ويختار القابلة لإعادة التدريب ويبدأ مهمة التدريب ويفحص حالتها كل 5 دقائق حتى تنتهي.',
        },
      },
      {
        nodes: ['Drift After Retrain', 'Retrain Report', 'Notify Team', 'Log Retrain'],
        title: { en: 'Check drift and report', ar: 'فحص الانحراف والتقرير' },
        detail: {
          en: 'After retraining it checks model drift, builds a short report per model, posts it to Slack and logs the run. The new version is only a candidate; promoting it still needs approval.',
          ar: 'بعد التدريب يفحص انحراف النموذج ويُعد تقريرا قصيرا لكل نموذج وينشره على Slack ويسجل التشغيل. الإصدار الجديد مجرد مرشح، وترقيته تحتاج موافقة.',
        },
      },
      errStep(['Respond Failure']),
    ],
    outputs: [
      { en: 'JSON result of the requested ML action', ar: 'نتيجة JSON للإجراء المطلوب' },
      { en: 'Slack report after the weekly retrain', ar: 'تقرير على Slack بعد إعادة التدريب الأسبوعية' },
      { en: 'A refused request listing what is missing, when approval is incomplete', ar: 'رفض الطلب مع بيان الناقص إذا كانت الموافقة غير مكتملة' },
    ],
    connects: [],
    sample: JSON.stringify({ action: 'forecast', target: 'revenue', horizon_days: 30 }, null, 2),
  },

  // ---------------------------------------------------------------- WF-06
  {
    id: 'WF-06',
    category: 'operations',
    title: { en: 'Agent accuracy test suite', ar: 'اختبار دقة الوكيل' },
    summary: {
      en: 'Asks the analyst a fixed list of test questions one by one, scores each answer and posts the pass count.',
      ar: 'يطرح على المحلل قائمة ثابتة من أسئلة الاختبار واحدا تلو الآخر، ويقيّم كل إجابة وينشر عدد الناجح منها.',
    },
    why: {
      en: 'An AI that is not tested drifts. This gives a measurable score (pass mark 17 out of 20) every time the agent or its prompts change.',
      ar: 'الذكاء الاصطناعي دون اختبار قد ينحرف. يعطي هذا المسار درجة قابلة للقياس (حد النجاح 17 من 20) كلما تغير الوكيل أو تعليماته.',
    },
    trigger: {
      en: 'Manually, by pressing Run Test Suite.',
      ar: 'يدويا بالضغط على Run Test Suite.',
    },
    steps: [
      {
        nodes: ['Run Test Suite', 'Get Test Cases', 'Prepare Cases'],
        title: { en: 'Load the test cases', ar: 'تحميل حالات الاختبار' },
        detail: {
          en: 'The API provides the list of evaluation cases. They are turned into one item per case, and follow-up questions share a session with the question they follow.',
          ar: 'يوفر الـ API قائمة حالات التقييم، وتتحول إلى عنصر لكل حالة. وتشترك أسئلة المتابعة في جلسة واحدة مع السؤال الذي تتبعه.',
        },
      },
      {
        nodes: ['One at a Time', 'Ask Agent'],
        title: { en: 'Ask one question at a time', ar: 'سؤال واحد في كل مرة' },
        detail: {
          en: 'A loop sends each question to the analyst (the /chat endpoint) and waits for its answer before moving on.',
          ar: 'تُرسل حلقة كل سؤال إلى المحلل (نقطة /chat) وتنتظر إجابته قبل الانتقال للسؤال التالي.',
        },
      },
      {
        nodes: ['Score Answer'],
        title: { en: 'Score the answer', ar: 'تقييم الإجابة' },
        detail: {
          en: 'The API scores the stored answer against the expected result for that case.',
          ar: 'يقيّم الـ API الإجابة المحفوظة بمقارنتها بالنتيجة المتوقعة لتلك الحالة.',
        },
      },
      {
        nodes: ['Summarise'],
        title: { en: 'Add up the results', ar: 'جمع النتائج' },
        detail: {
          en: 'When the loop is done, totals are calculated per category and overall. The run passes if at least 17 cases pass.',
          ar: 'عند انتهاء الحلقة تُحسب المجاميع لكل فئة وبشكل عام. ينجح التشغيل إذا نجحت 17 حالة على الأقل.',
        },
      },
      {
        nodes: ['Post Result', 'Log Run'],
        title: { en: 'Report', ar: 'التقرير' },
        detail: {
          en: 'The result is posted to Slack and the run is logged as success or error.',
          ar: 'تُنشر النتيجة على Slack ويُسجل التشغيل كنجاح أو خطأ.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Slack message with passed/total per category', ar: 'رسالة على Slack بعدد الناجح من الإجمالي لكل فئة' },
      { en: 'Row in automation.runs with the run id and score', ar: 'صف في automation.runs مع معرّف التشغيل والدرجة' },
    ],
    connects: [],
  },

  // ---------------------------------------------------------------- WF-07
  {
    id: 'WF-07',
    category: 'operations',
    title: { en: 'Smart data pipeline', ar: 'مسار البيانات الذكي' },
    summary: {
      en: 'Takes a CSV or Excel file from a link, checks its quality, and lets a human approve it before it reaches the main data.',
      ar: 'يأخذ ملف CSV أو Excel من رابط، ويفحص جودته، ويترك لإنسان الموافقة عليه قبل أن يدخل البيانات الرئيسية.',
    },
    why: {
      en: 'Bad data silently corrupts every report. A clean, balanced batch goes in automatically; anything doubtful waits for a person.',
      ar: 'البيانات الخاطئة تفسد كل التقارير بصمت. الدفعة النظيفة والمتوازنة تدخل تلقائيا، وأي دفعة مشكوك فيها تنتظر قرار شخص.',
    },
    trigger: {
      en: 'Webhook insightflow-ingest (POST with a file link), plus a check every 6 hours for batches waiting too long.',
      ar: 'webhook بمسار insightflow-ingest (طلب POST مع رابط الملف)، وفحص كل 6 ساعات للدفعات التي طال انتظارها.',
    },
    steps: [
      {
        nodes: ['Ingest Webhook', 'Context', 'Download File', 'Upload to Staging'],
        title: { en: 'Fetch and stage the file', ar: 'جلب الملف وتجهيزه' },
        detail: {
          en: 'The file link must be http or https. The file is downloaded and uploaded to a staging area where the API validates, reconciles and scores it.',
          ar: 'يجب أن يكون رابط الملف http أو https. يُنزَّل الملف ويُرفع إلى منطقة تجهيز مؤقتة يتحقق فيها الـ API من البيانات ويوفّقها ويقيّمها.',
        },
      },
      {
        nodes: ['Assess Batch', 'Respond Intake', 'Awaiting Approval?', 'Log Skipped'],
        title: { en: 'Assess the batch', ar: 'تقييم الدفعة' },
        detail: {
          en: 'The caller gets an immediate answer with the quality score. If the batch is not waiting for approval (for example a repeated upload), the run is logged as skipped.',
          ar: 'يحصل المُرسل على رد فوري بدرجة الجودة. وإذا لم تكن الدفعة بانتظار موافقة (مثل رفع مكرر) يُسجل التشغيل كمتجاوَز.',
        },
      },
      {
        nodes: ['Auto Approve?'],
        title: { en: 'Auto-approve if clean', ar: 'موافقة تلقائية إذا كانت نظيفة' },
        detail: {
          en: 'A batch is approved automatically only if its quality score is 98 or more, it is balanced and nothing was rejected. Otherwise a human decides.',
          ar: 'تُعتمد الدفعة تلقائيا فقط إذا كانت درجة جودتها 98 أو أكثر، ومتوازنة، ولم يُرفض منها شيء. وإلا يقرر إنسان.',
        },
      },
      {
        nodes: ['Ask Reviewer', 'Wait for Reviewer', 'Read Decision', 'Decision?'],
        title: { en: 'Ask a reviewer', ar: 'سؤال المراجع' },
        detail: {
          en: 'A Slack message summarises the batch (quality, quarantined rows, duplicates). The workflow then pauses until a reviewer replies approve or reject. No reply counts as a timeout.',
          ar: 'ترسل رسالة Slack ملخص الدفعة (الجودة والصفوف المعزولة والمكررة). ثم يتوقف المسار مؤقتا حتى يرد المراجع بالموافقة أو الرفض، وعدم الرد يُعد انتهاء مهلة.',
        },
      },
      {
        nodes: ['Approve Batch', 'Reject Batch', 'Summarise', 'Notify Result', 'Log Run'],
        title: { en: 'Apply the decision', ar: 'تنفيذ القرار' },
        detail: {
          en: 'The batch is approved into the main data, or rejected (also on timeout). The result is posted to Slack and the run is logged.',
          ar: 'تُعتمد الدفعة وتدخل البيانات الرئيسية، أو تُرفض (وكذلك عند انتهاء المهلة). تُنشر النتيجة على Slack ويُسجل التشغيل.',
        },
      },
      {
        nodes: ['Every 6 hours', 'List Awaiting Batches', 'Find Stale Batches', 'Any Stale?', 'Remind Reviewers', 'Log Reminder'],
        title: { en: 'Remind about stale batches', ar: 'تذكير بالدفعات المتأخرة' },
        detail: {
          en: 'Every 6 hours it looks for batches that have waited more than 6 hours for a reviewer and posts a reminder to Slack.',
          ar: 'كل 6 ساعات يبحث عن دفعات انتظرت مراجعا أكثر من 6 ساعات وينشر تذكيرا على Slack.',
        },
      },
      errStep(['Respond Failure']),
    ],
    outputs: [
      { en: 'Quality report returned to the uploader', ar: 'تقرير جودة يُعاد لمن رفع الملف' },
      { en: 'Approved or rejected data batch', ar: 'دفعة بيانات معتمدة أو مرفوضة' },
      { en: 'Slack review request, result message and reminders', ar: 'طلب مراجعة ورسالة نتيجة وتذكيرات على Slack' },
    ],
    connects: [],
    sample: JSON.stringify(
      { file_url: 'https://example.com/exports/online_retail_batch.csv', source_name: 'demo upload', filename: 'online_retail_batch.csv' },
      null, 2,
    ),
  },

  // ---------------------------------------------------------------- WF-08
  {
    id: 'WF-08',
    category: 'agents',
    title: { en: 'Multi-agent decision engine', ar: 'محرك القرار متعدد الوكلاء' },
    summary: {
      en: 'Five AI roles work in turn on a business question: a router, a SQL writer, an analyst, a critic and an advisor.',
      ar: 'خمسة أدوار من الذكاء الاصطناعي تعمل بالتتابع على سؤال العمل: موجّه وكاتب SQL ومحلل وناقد ومستشار.',
    },
    why: {
      en: 'A single AI can sound sure and be wrong. Here one agent checks another against the evidence, so the recommendation is safer for decisions that cost money.',
      ar: 'قد يبدو ذكاء اصطناعي واحد واثقا وهو مخطئ. هنا يراجع وكيل عمل وكيل آخر على الأدلة، فتصبح التوصية أكثر أمانا للقرارات التي تكلف مالا.',
    },
    trigger: {
      en: 'Webhook insightflow-decision (POST with a question).',
      ar: 'webhook بمسار insightflow-decision (طلب POST مع سؤال).',
    },
    steps: [
      {
        nodes: ['Decision Webhook', 'Context', 'Safety Precheck', 'Allowed?', 'Finalize Blocked', 'Respond Blocked'],
        title: { en: 'Receive and check the question', ar: 'استلام السؤال وفحصه' },
        detail: {
          en: 'The question is cleaned and checked by the API safety guard. A blocked question is recorded and answered with a refusal.',
          ar: 'يُنظف السؤال ويفحصه حارس الأمان في الـ API. والسؤال المحظور يُسجل ويُرد عليه باعتذار.',
        },
      },
      {
        nodes: [
          'Groq Chat Model', 'Gemini Chat Model', 'Intent Router', 'Intent Router (Gemini fallback)',
          'Intent Router Parser', 'Plan', 'Route Question',
        ],
        title: { en: 'Router: what kind of question?', ar: 'الموجّه: ما نوع السؤال؟' },
        detail: {
          en: 'The Intent Router picks one route: past numbers (SQL), ML, business docs, what-if, combined, or out of scope. A parser forces a strict JSON answer. Groq is the main model and Gemini the backup for every agent here.',
          ar: 'يختار Intent Router مسارا واحدا: أرقام سابقة (SQL) أو تعلم آلة أو وثائق العمل أو ماذا لو أو مركّب أو خارج النطاق. ويفرض parser إجابة JSON صارمة. Groq هو النموذج الأساسي وGemini احتياطي لكل وكيل هنا.',
        },
      },
      {
        nodes: [
          'Get Schema', 'Prepare SQL Request', 'SQL Writer', 'SQL Writer (Gemini fallback)', 'SQL Writer Parser',
          'Carry SQL', 'SQL Security Validator (API guard)', 'SQL Result', 'SQL OK?', 'Attempts Left?',
          'Prepare SQL Retry', 'SQL Evidence', 'Also Needs Forecast?', 'Combined Forecast', 'Add Forecast',
        ],
        title: { en: 'Evidence from SQL', ar: 'أدلة من SQL' },
        detail: {
          en: 'The SQL Writer agent writes one SELECT. The API guard validates it and runs it read-only. If it fails, the error goes back to the writer, up to 3 attempts. Combined questions also get a 30-day forecast.',
          ar: 'يكتب وكيل SQL Writer استعلام SELECT واحدا، ويتحقق منه حارس الـ API وينفذه للقراءة فقط. وإذا فشل يعود الخطأ إلى الكاتب بحد أقصى 3 محاولات. والأسئلة المركّبة تحصل أيضا على توقع 30 يوما.',
        },
      },
      {
        nodes: [
          'ML Tool?', 'ML Forecast', 'ML Churn', 'ML Anomalies', 'Search Docs', 'What-If Simulation',
          'Out of Scope', 'Tool Evidence',
        ],
        title: { en: 'Evidence from other tools', ar: 'أدلة من أدوات أخرى' },
        detail: {
          en: 'Depending on the route it calls the forecast, churn or anomaly API, searches the business documents or runs a what-if simulation. Out-of-scope questions get a note that they are not about this data.',
          ar: 'بحسب المسار يستدعي API التنبؤ أو المغادرة أو الشذوذ، أو يبحث في وثائق العمل، أو يشغل محاكاة ماذا لو. والأسئلة خارج النطاق تحصل على ملاحظة أنها لا تخص هذه البيانات.',
        },
      },
      {
        nodes: [
          'Analyst Input', 'Data Analyst', 'Data Analyst (Gemini fallback)', 'Data Analyst Parser', 'Analysis',
          'Business Critic', 'Business Critic (Gemini fallback)', 'Business Critic Parser', 'Critic Verdict',
          'Needs Revision?',
        ],
        title: { en: 'Analyse, then critique', ar: 'التحليل ثم النقد' },
        detail: {
          en: 'The Data Analyst writes findings that cite the evidence. The Business Critic checks them and flags unsupported claims or causal wording on correlational data. If it asks for a revision, the analyst tries again (at most 2 rounds).',
          ar: 'يكتب Data Analyst نتائج تشير إلى الأدلة. ويراجعها Business Critic ويعلّم الادعاءات غير المدعومة أو الصياغة السببية على بيانات ارتباطية. وإذا طلب التعديل يعيد المحلل المحاولة (بحد أقصى جولتين).',
        },
      },
      {
        nodes: [
          'Decision Advisor', 'Decision Advisor (Gemini fallback)', 'Decision Advisor Parser', 'Compose Answer',
          'Finalize Answer', 'Build Response', 'Respond', 'Log Run',
        ],
        title: { en: 'Advise and reply', ar: 'الاستشارة والرد' },
        detail: {
          en: 'The Decision Advisor turns the verified findings into a short answer and a recommendation with a confidence level. Anything that changes prices, customers or money is marked as needing approval. The answer is saved, returned and logged.',
          ar: 'يحول Decision Advisor النتائج الموثقة إلى إجابة قصيرة وتوصية مع مستوى ثقة. وأي إجراء يغيّر الأسعار أو العملاء أو الأموال يُعلَّم بأنه يحتاج موافقة. تُحفظ الإجابة وتُعاد ويُسجل التشغيل.',
        },
      },
      errStep(['Respond Failure']),
    ],
    outputs: [
      { en: 'Answer plus a recommendation with confidence level', ar: 'إجابة مع توصية ومستوى ثقة' },
      { en: 'Decision details: route taken, critic verdict, number of rounds', ar: 'تفاصيل القرار: المسار والحكم النقدي وعدد الجولات' },
      { en: 'Row in automation.runs', ar: 'صف في automation.runs' },
    ],
    connects: [],
    sample: JSON.stringify(
      { question: 'Should we run a 10% discount next month, and what would it do to revenue?', user_id: 'demo-visitor' },
      null, 2,
    ),
  },

  // ---------------------------------------------------------------- WF-09
  {
    id: 'WF-09',
    category: 'monitoring',
    title: { en: 'Revenue leakage detection', ar: 'كشف تسرب الإيرادات' },
    summary: {
      en: 'Every morning it measures money lost to cancellations, discounts and bad debt, and opens an incident with a recovery plan when the loss is material.',
      ar: 'كل صباح يقيس المال المفقود بسبب الإلغاءات والخصومات والديون المعدومة، ويفتح بلاغا بخطة تعافٍ عندما يكون الفقد جوهريا.',
    },
    why: {
      en: 'Leaks are easy to miss because each one is small. Adding them up over 90 days shows where money quietly goes, without counting a normal sales dip as a loss.',
      ar: 'من السهل تفويت التسرب لأن كل حالة صغيرة. جمعها على 90 يوما يُظهر أين يذهب المال بهدوء، دون اعتبار هبوط المبيعات العادي خسارة.',
    },
    trigger: {
      en: 'Every day at 07:30, or by pressing Run Now.',
      ar: 'كل يوم الساعة 07:30، أو بالضغط على Run Now.',
    },
    steps: [
      {
        nodes: ['Daily 07:30', 'Run Now', 'Start'],
        title: { en: 'Start', ar: 'البداية' },
        detail: {
          en: 'The daily schedule or the manual button starts the run.',
          ar: 'يبدأ التشغيل بالجدول اليومي أو الزر اليدوي.',
        },
      },
      {
        nodes: ['Get Leakage', 'Evaluate Leakage', 'Material Leakage?', 'Log No Leakage'],
        title: { en: 'Measure the leakage', ar: 'قياس التسرب' },
        detail: {
          en: 'The API returns gross leakage for the last 90 days (cancelled value, discount lines, bad debt) and cancellation spikes. It counts as material if at least GBP 1,000 is identified and there are spikes, excess cancellations or bad debt. Otherwise the run is logged as skipped.',
          ar: 'يعيد الـ API التسرب الإجمالي لآخر 90 يوما (قيمة الإلغاءات وبنود الخصم والديون المعدومة) وقفزات الإلغاء. ويُعد جوهريا إذا حُدد 1,000 جنيه إسترليني على الأقل مع وجود قفزات أو إلغاءات زائدة أو ديون معدومة. وإلا يُسجل التشغيل كمتجاوَز.',
        },
      },
      {
        nodes: ['Create Incident', 'Incident Ref', 'Still Open?'],
        title: { en: 'Open an incident', ar: 'فتح بلاغ' },
        detail: {
          en: 'An incident is created with the amount and evidence. A repeated run finds the same incident, and only one still open for analysis moves on.',
          ar: 'يُنشأ بلاغ بالمبلغ والأدلة. والتشغيل المتكرر يجد البلاغ نفسه، ولا يستمر إلا البلاغ المفتوح للتحليل.',
        },
      },
      {
        nodes: ['Optimise Strategy (WF-17)'],
        title: { en: 'Find the best recovery strategy', ar: 'إيجاد أفضل استراتيجية تعافٍ' },
        detail: {
          en: 'It calls WF-17, which generates and ranks recovery strategies for this incident.',
          ar: 'يستدعي WF-17 الذي يولّد استراتيجيات التعافي لهذا البلاغ ويرتبها.',
        },
      },
      {
        nodes: ['Request Approval (WF-16)'],
        title: { en: 'Ask for approval', ar: 'طلب الموافقة' },
        detail: {
          en: 'It calls WF-16 so a manager can approve or reject the plan. Nothing is executed without that approval.',
          ar: 'يستدعي WF-16 ليوافق المدير على الخطة أو يرفضها. ولا يُنفذ شيء دون هذه الموافقة.',
        },
      },
      {
        nodes: ['Alert Leakage', 'Log Run'],
        title: { en: 'Alert and log', ar: 'التنبيه والتسجيل' },
        detail: {
          en: 'A Slack message states the gross amount, the number of cancellation spikes and the top products. The run is logged.',
          ar: 'ترسل رسالة Slack بالمبلغ الإجمالي وعدد قفزات الإلغاء وأبرز المنتجات، ويُسجل التشغيل.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Incident with amount, severity and evidence', ar: 'بلاغ بالمبلغ والخطورة والأدلة' },
      { en: 'Ranked recovery strategies and an approval request', ar: 'استراتيجيات تعافٍ مرتبة وطلب موافقة' },
      { en: 'Slack alert with the leakage summary', ar: 'تنبيه على Slack بملخص التسرب' },
    ],
    connects: ['WF-16', 'WF-17'],
  },

  // ---------------------------------------------------------------- WF-10
  {
    id: 'WF-10',
    category: 'decisions',
    title: { en: 'Customer churn prevention', ar: 'منع مغادرة العملاء' },
    summary: {
      en: 'Every Monday it finds the customers most likely to stop buying, groups them by risk and proposes retention actions for approval.',
      ar: 'كل اثنين يجد العملاء الأكثر احتمالا للتوقف عن الشراء، ويجمعهم حسب الخطورة، ويقترح إجراءات احتفاظ للموافقة عليها.',
    },
    why: {
      en: 'Keeping a customer is cheaper than winning a new one. Showing the expected loss per risk group helps the team spend effort where it matters.',
      ar: 'الاحتفاظ بعميل أرخص من كسب عميل جديد. وعرض الخسارة المتوقعة لكل مجموعة خطورة يساعد الفريق على توجيه جهده إلى حيث يهم.',
    },
    trigger: {
      en: 'Every Monday at 08:00, or by pressing Run Now.',
      ar: 'كل اثنين الساعة 08:00، أو بالضغط على Run Now.',
    },
    steps: [
      {
        nodes: ['Every Monday 08:00', 'Run Now', 'Start'],
        title: { en: 'Start', ar: 'البداية' },
        detail: {
          en: 'A weekly key is created so a retry or a double trigger returns the same incident instead of creating a second one.',
          ar: 'يُنشأ مفتاح أسبوعي كي يعيد التكرار أو الضغط المزدوج البلاغ نفسه بدل إنشاء بلاغ ثانٍ.',
        },
      },
      {
        nodes: ['Run Churn Prevention'],
        title: { en: 'Run churn prevention', ar: 'تشغيل منع المغادرة' },
        detail: {
          en: 'The API scores customers with the XGBoost churn model, takes the top 10 at risk, groups them into high, mid and low risk and prepares a recommended action for each group.',
          ar: 'يقيّم الـ API العملاء بنموذج XGBoost لمغادرة العملاء، ويأخذ أعلى 10 خطرا، ويقسمهم إلى خطورة عالية ومتوسطة ومنخفضة، ويجهز إجراء موصى به لكل مجموعة.',
        },
      },
      {
        nodes: ['Summarise Segments', 'Post Summary'],
        title: { en: 'Summarise and post', ar: 'التلخيص والنشر' },
        detail: {
          en: 'Each group is described with its customer count and expected loss over 90 days, and the summary is posted to Slack.',
          ar: 'تُوصف كل مجموعة بعدد عملائها والخسارة المتوقعة خلال 90 يوما، ويُنشر الملخص على Slack.',
        },
      },
      {
        nodes: ['Approval Pending?', 'Start Approval (WF-16)'],
        title: { en: 'Ask for approval', ar: 'طلب الموافقة' },
        detail: {
          en: 'If an approval request was created, WF-16 is called so a manager can approve or reject the retention plan.',
          ar: 'إذا أُنشئ طلب موافقة يُستدعى WF-16 ليوافق المدير على خطة الاحتفاظ أو يرفضها.',
        },
      },
      {
        nodes: ['Log Run'],
        title: { en: 'Record the run', ar: 'تسجيل التشغيل' },
        detail: {
          en: 'The run is logged with the incident id, the number of customers at risk and the approval id.',
          ar: 'يُسجل التشغيل مع معرّف البلاغ وعدد العملاء المعرضين للمغادرة ومعرّف الموافقة.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Slack summary of churn risk by group', ar: 'ملخص على Slack لخطر المغادرة حسب المجموعة' },
      { en: 'Incident and approval request for retention actions', ar: 'بلاغ وطلب موافقة لإجراءات الاحتفاظ' },
      { en: 'Row in automation.runs', ar: 'صف في automation.runs' },
    ],
    connects: ['WF-16'],
  },

  // ---------------------------------------------------------------- WF-11
  {
    id: 'WF-11',
    category: 'ml',
    title: { en: 'Demand forecasting', ar: 'التنبؤ بالطلب' },
    summary: {
      en: 'Every morning it forecasts revenue for the next 7, 30 and 90 days, compares it with last year and raises an incident if a big decline is expected.',
      ar: 'كل صباح يتنبأ بالإيرادات لـ 7 و30 و90 يوما قادمة، ويقارنها بالعام الماضي، ويفتح بلاغا إذا توقع انخفاضا كبيرا.',
    },
    why: {
      en: 'Planning stock and staff needs a forward view. A forecast is only trusted if it is compared with real history and the model is healthy.',
      ar: 'تخطيط المخزون والعاملين يحتاج رؤية مستقبلية. ولا يُوثق بالتنبؤ إلا إذا قورن بالتاريخ الفعلي وكان النموذج سليما.',
    },
    trigger: {
      en: 'Every day at 06:00, or by pressing Run Now.',
      ar: 'كل يوم الساعة 06:00، أو بالضغط على Run Now.',
    },
    steps: [
      {
        nodes: ['Daily 06:00', 'Run Now', 'Horizons'],
        title: { en: 'Pick the horizons', ar: 'اختيار الآفاق الزمنية' },
        detail: {
          en: 'The run creates three jobs: 7, 30 and 90 days ahead.',
          ar: 'ينشئ التشغيل ثلاث مهام: 7 و30 و90 يوما قادمة.',
        },
      },
      {
        nodes: ['Forecast'],
        title: { en: 'Forecast revenue', ar: 'التنبؤ بالإيرادات' },
        detail: {
          en: 'The XGBoost forecast model predicts revenue for each horizon with an 80% range.',
          ar: 'يتنبأ نموذج XGBoost بالإيرادات لكل أفق مع نطاق ثقة 80%.',
        },
      },
      {
        nodes: ['Actuals SQL', 'Actuals'],
        title: { en: 'Fetch real history', ar: 'جلب التاريخ الفعلي' },
        detail: {
          en: 'For each horizon it queries the trailing actual revenue and the same window a year earlier from the analytics view, through the guarded query endpoint.',
          ar: 'لكل أفق يستعلم عن الإيرادات الفعلية السابقة ونافذة الفترة نفسها قبل عام من عرض التحليلات، عبر نقطة الاستعلام المحمية.',
        },
      },
      {
        nodes: ['Model Health', 'Compare'],
        title: { en: 'Compare and check the model', ar: 'المقارنة وفحص النموذج' },
        detail: {
          en: 'Predictions are compared with last year and with the trailing period, and model health is checked so any unhealthy model is flagged in the message.',
          ar: 'تُقارن التوقعات بالعام الماضي وبالفترة السابقة، ويُفحص سلامة النموذج لتعليم أي نموذج غير سليم في الرسالة.',
        },
      },
      {
        nodes: ['Post Forecast'],
        title: { en: 'Post the forecast', ar: 'نشر التنبؤ' },
        detail: {
          en: 'A Slack message lists the three horizons with their ranges and the change versus last year.',
          ar: 'ترسل رسالة Slack بالآفاق الثلاثة ونطاقاتها والتغير مقارنة بالعام الماضي.',
        },
      },
      {
        nodes: ['Decline Detected?', 'Create Incident', 'Log Run'],
        title: { en: 'Raise an incident on a big decline', ar: 'فتح بلاغ عند انخفاض كبير' },
        detail: {
          en: 'If the 30-day forecast is at least 15% below the same window last year, an incident is created. The run is then logged.',
          ar: 'إذا كان توقع 30 يوما أقل بـ 15% على الأقل من الفترة نفسها في العام الماضي يُنشأ بلاغ. ثم يُسجل التشغيل.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Slack message with 7, 30 and 90 day forecasts', ar: 'رسالة Slack بتنبؤات 7 و30 و90 يوما' },
      { en: 'Incident when a decline of 15% or more is expected', ar: 'بلاغ عند توقع انخفاض 15% أو أكثر' },
      { en: 'Model health warning when a model is not OK', ar: 'تحذير صحة النموذج عند وجود نموذج غير سليم' },
    ],
    connects: [],
  },

  // ---------------------------------------------------------------- WF-12
  {
    id: 'WF-12',
    category: 'ml',
    title: { en: 'What-if business simulator', ar: 'محاكي ماذا لو للأعمال' },
    summary: {
      en: 'Tests a scenario such as "demand falls 10% and we give a 5% discount" on the forecast model and explains the simulated result.',
      ar: 'يختبر سيناريو مثل "الطلب ينخفض 10% ونعطي خصم 5%" على نموذج التنبؤ ويشرح النتيجة المحاكاة.',
    },
    why: {
      en: 'Managers can see a range of outcomes before acting. The result is always labelled simulated and correlational, never a promise.',
      ar: 'يرى المديرون نطاقا من النتائج قبل التصرف. وتُوسم النتيجة دائما بأنها محاكاة وارتباطية، لا وعد.',
    },
    trigger: {
      en: 'Webhook insightflow-whatif (POST with scenario values), or the Example Scenario button (demand -10%, discount 5%, 28 days).',
      ar: 'webhook بمسار insightflow-whatif (طلب POST بقيم السيناريو)، أو زر Example Scenario (الطلب -10% وخصم 5% ولمدة 28 يوما).',
    },
    steps: [
      {
        nodes: ['What-If Webhook', 'Example Scenario (-10% demand)', 'Normalise Inputs'],
        title: { en: 'Take the scenario', ar: 'استلام السيناريو' },
        detail: {
          en: 'Inputs are clamped to safe ranges: demand change -90% to +200%, discount 0 to 60%, horizon 1 to 56 days.',
          ar: 'تُقيَّد المدخلات بنطاقات آمنة: تغير الطلب من -90% إلى +200%، والخصم من 0 إلى 60%، والأفق من 1 إلى 56 يوما.',
        },
      },
      {
        nodes: ['Simulate'],
        title: { en: 'Run the simulation', ar: 'تشغيل المحاكاة' },
        detail: {
          en: 'The API applies the scenario to the forecast and returns the baseline, the scenario, and optimistic and pessimistic cases.',
          ar: 'يطبق الـ API السيناريو على التنبؤ ويعيد الحالة الأساسية والسيناريو والحالتين المتفائلة والمتشائمة.',
        },
      },
      {
        nodes: ['Summarise Scenario'],
        title: { en: 'Prepare the facts', ar: 'تجهيز الحقائق' },
        detail: {
          en: 'The numbers are collected into a facts block, with a ready-made plain-text description as a fallback.',
          ar: 'تُجمع الأرقام في كتلة حقائق، مع وصف نصي جاهز كخيار احتياطي.',
        },
      },
      {
        nodes: ['Explain Scenario', 'Explain Scenario Groq', 'Explain Scenario (Gemini fallback)', 'Explain Scenario Gemini'],
        title: { en: 'AI explains it', ar: 'الذكاء الاصطناعي يشرحها' },
        detail: {
          en: 'A Groq model explains the result in three short sentences using only those facts, says it is simulated, and mentions the uncertainty. Gemini is the backup.',
          ar: 'يشرح نموذج Groq النتيجة في ثلاث جمل قصيرة بالاعتماد على الحقائق فقط، ويذكر أنها محاكاة، ويشير إلى عدم اليقين. وGemini هو الاحتياطي.',
        },
      },
      {
        nodes: ['Compose Result', 'Via Webhook?', 'Respond', 'Post Scenario (manual)', 'Log Run'],
        title: { en: 'Return the result', ar: 'إعادة النتيجة' },
        detail: {
          en: 'A webhook caller gets the JSON result. The manual run posts the explanation to Slack instead. Either way the run is logged.',
          ar: 'من استدعى الـ webhook يحصل على النتيجة بصيغة JSON، أما التشغيل اليدوي فينشر الشرح على Slack. وفي الحالتين يُسجل التشغيل.',
        },
      },
      errStep(['Respond Failure']),
    ],
    outputs: [
      { en: 'Baseline and scenario totals with an uncertainty range', ar: 'إجمالي الحالة الأساسية والسيناريو مع نطاق عدم اليقين' },
      { en: 'Plain explanation marked as simulated', ar: 'شرح مبسط موسوم بأنه محاكاة' },
    ],
    connects: [],
    sample: JSON.stringify({ demand_change_pct: -10, discount_pct: 5, horizon_days: 28, target: 'revenue' }, null, 2),
  },

  // ---------------------------------------------------------------- WF-13
  {
    id: 'WF-13',
    category: 'ml',
    title: { en: 'Dynamic pricing advisor', ar: 'مستشار التسعير الديناميكي' },
    summary: {
      en: 'Every Tuesday it picks the strongest price-change ideas and asks for approval. It never changes a price by itself.',
      ar: 'كل ثلاثاء يختار أقوى أفكار تغيير الأسعار ويطلب الموافقة عليها. ولا يغير أي سعر من تلقاء نفسه.',
    },
    why: {
      en: 'Pricing mistakes cost money fast. The advisor only suggests changes whose worst case is still positive, and a human decides.',
      ar: 'أخطاء التسعير تكلف مالا بسرعة. يقترح المستشار فقط التغييرات التي تبقى أسوأ حالاتها إيجابية، والقرار لإنسان.',
    },
    trigger: {
      en: 'Every Tuesday at 08:00, or by pressing Run Now.',
      ar: 'كل ثلاثاء الساعة 08:00، أو بالضغط على Run Now.',
    },
    steps: [
      {
        nodes: ['Every Tuesday 08:00', 'Run Now', 'Start'],
        title: { en: 'Start', ar: 'البداية' },
        detail: {
          en: 'The weekly schedule or the manual button starts the run and sets a week label used to avoid duplicate requests.',
          ar: 'يبدأ التشغيل بالجدول الأسبوعي أو الزر اليدوي، ويُحدد وسم الأسبوع لمنع الطلبات المكررة.',
        },
      },
      {
        nodes: ['Get Recommendations'],
        title: { en: 'Get price recommendations', ar: 'جلب توصيات الأسعار' },
        detail: {
          en: 'The API returns price-change recommendations with their expected and worst-case revenue effect.',
          ar: 'يعيد الـ API توصيات تغيير الأسعار مع الأثر المتوقع على الإيرادات وأسوأ حالاتها.',
        },
      },
      {
        nodes: ['Select Candidates', 'Post Advice', 'Has Candidates?'],
        title: { en: 'Select the safest ideas', ar: 'اختيار أأمن الأفكار' },
        detail: {
          en: 'A candidate must need approval, not yet be applied, and have a worst-case revenue change above zero. The top 3 are posted to Slack as advice.',
          ar: 'يجب أن يحتاج المرشح إلى موافقة، وألا يكون مطبقا بعد، وأن يكون أثره في أسوأ حالاته على الإيرادات أكبر من صفر. وتُنشر أفضل 3 على Slack كنصيحة.',
        },
      },
      {
        nodes: ['One Item per Candidate', 'Request Approval', 'Approval Refs'],
        title: { en: 'Request approval for each', ar: 'طلب موافقة لكل منها' },
        detail: {
          en: 'For each candidate, an approval request is created with a 72-hour deadline. A unique key per product and week prevents duplicates.',
          ar: 'لكل مرشح يُنشأ طلب موافقة بمهلة 72 ساعة. ويمنع مفتاح فريد لكل منتج وأسبوع التكرار.',
        },
      },
      {
        nodes: ['Any Approval?', 'Notify Reviewers (WF-16)', 'Log Run'],
        title: { en: 'Notify reviewers and log', ar: 'إشعار المراجعين والتسجيل' },
        detail: {
          en: 'If any request was created, WF-16 is called to notify reviewers and handle the decision. The run is logged either way.',
          ar: 'إذا أُنشئ أي طلب يُستدعى WF-16 لإشعار المراجعين ومتابعة القرار. ويُسجل التشغيل في كل الأحوال.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Slack advice with the top price-change ideas', ar: 'نصيحة على Slack بأفضل أفكار تغيير الأسعار' },
      { en: 'Up to 3 approval requests (nothing is applied automatically)', ar: 'حتى 3 طلبات موافقة (ولا يُطبق شيء تلقائيا)' },
    ],
    connects: ['WF-16'],
  },

  // ---------------------------------------------------------------- WF-14
  {
    id: 'WF-14',
    category: 'monitoring',
    title: { en: 'Business risk radar', ar: 'رادار مخاطر الأعمال' },
    summary: {
      en: 'Every 6 hours it refreshes the risk register and alerts the team when critical or high risks exist; critical ones also go by email.',
      ar: 'كل 6 ساعات يحدّث سجل المخاطر وينبه الفريق عند وجود مخاطر حرجة أو عالية، والحرجة ترسل أيضا بالبريد.',
    },
    why: {
      en: 'Risks such as leakage, churn, data quality and forecast problems are easier to handle early. One place and one schedule keep them visible.',
      ar: 'مخاطر مثل التسرب والمغادرة وجودة البيانات ومشكلات التنبؤ أسهل في المعالجة مبكرا. ومكان واحد وجدول واحد يبقيانها ظاهرة.',
    },
    trigger: {
      en: 'Every 6 hours, or by pressing Run Now.',
      ar: 'كل 6 ساعات، أو بالضغط على Run Now.',
    },
    steps: [
      {
        nodes: ['Every 6 hours', 'Run Now', 'Start'],
        title: { en: 'Start', ar: 'البداية' },
        detail: {
          en: 'The 6-hour schedule or the manual button starts the run.',
          ar: 'يبدأ التشغيل بجدول الست ساعات أو الزر اليدوي.',
        },
      },
      {
        nodes: ['Refresh Risks'],
        title: { en: 'Refresh the risks', ar: 'تحديث المخاطر' },
        detail: {
          en: 'The API recomputes the risk register from current data (leakage, churn, forecast, anomalies, data quality, operations).',
          ar: 'يعيد الـ API حساب سجل المخاطر من البيانات الحالية (التسرب والمغادرة والتنبؤ والشذوذ وجودة البيانات والعمليات).',
        },
      },
      {
        nodes: ['Open Risks', 'Heatmap'],
        title: { en: 'Read the register', ar: 'قراءة السجل' },
        detail: {
          en: 'It reads the open risks and the risk heatmap.',
          ar: 'يقرأ المخاطر المفتوحة وخريطة المخاطر الحرارية.',
        },
      },
      {
        nodes: ['Assess Radar', 'Critical or High?'],
        title: { en: 'Assess severity', ar: 'تقييم الخطورة' },
        detail: {
          en: 'Risks are counted by severity and listed in a short message. Only critical or high risks continue to alerting.',
          ar: 'تُحصى المخاطر حسب الخطورة وتُدرج في رسالة قصيرة. ولا ينتقل إلى التنبيه إلا الحرجة أو العالية.',
        },
      },
      {
        nodes: ['Post Radar', 'Critical?', 'Email Managers', 'Log Run'],
        title: { en: 'Alert and log', ar: 'التنبيه والتسجيل' },
        detail: {
          en: 'The radar message goes to Slack. If at least one risk is critical, managers are also emailed. The run is logged.',
          ar: 'تُنشر رسالة الرادار على Slack. وإذا وُجد خطر حرج واحد على الأقل يُرسل بريد إلى المديرين. ويُسجل التشغيل.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Slack message listing critical and high risks', ar: 'رسالة Slack بالمخاطر الحرجة والعالية' },
      { en: 'Email to managers when a risk is critical', ar: 'بريد إلى المديرين عند وجود خطر حرج' },
      { en: 'Row in automation.runs with risk counts', ar: 'صف في automation.runs بأعداد المخاطر' },
    ],
    connects: [],
  },

  // ---------------------------------------------------------------- WF-15
  {
    id: 'WF-15',
    category: 'decisions',
    title: { en: 'Automated root cause investigation', ar: 'التحقيق التلقائي في السبب الجذري' },
    summary: {
      en: 'When a metric moves, it breaks the change down by country, product, customers and orders, and explains what is confirmed and what is only a guess.',
      ar: 'عندما يتحرك مؤشر ما، يفكك التغير حسب الدولة والمنتج والعملاء والطلبات، ويشرح ما هو مؤكد وما هو مجرد تخمين.',
    },
    why: {
      en: 'Knowing that revenue fell is not enough. The workflow separates arithmetic that adds up from correlations, so nobody blames the wrong cause.',
      ar: 'معرفة أن الإيراد انخفض لا تكفي. يفصل هذا المسار الحساب الذي يتطابق عن الارتباطات، فلا يُلام سبب خاطئ.',
    },
    trigger: {
      en: 'Webhook insightflow-rootcause, a call from another workflow, or every day at 08:15 to follow up the strongest recent revenue anomaly.',
      ar: 'webhook بمسار insightflow-rootcause، أو استدعاء من مسار آخر، أو كل يوم الساعة 08:15 لمتابعة أقوى حالة شذوذ حديثة في الإيرادات.',
    },
    steps: [
      {
        nodes: [
          'Called by Another Workflow', 'Root Cause Webhook', 'Daily 08:15 anomaly follow-up',
          'Recent Anomalies', 'Pick Anomaly', 'Normalise',
        ],
        title: { en: 'Three ways in, one request', ar: 'ثلاث بوابات وطلب واحد' },
        detail: {
          en: 'The request can come from a webhook, another workflow or the daily schedule. The schedule picks the strongest revenue anomaly of the last 2 days and compares that day with the 28 days before it. Everything is normalised into one query.',
          ar: 'قد يأتي الطلب من webhook أو مسار آخر أو الجدول اليومي. يختار الجدول أقوى شذوذ في الإيرادات خلال آخر يومين ويقارن ذلك اليوم بالأيام الـ 28 السابقة له. ويُوحَّد كل ذلك في استعلام واحد.',
        },
      },
      {
        nodes: ['Get Root Cause', 'Evaluate Findings'],
        title: { en: 'Break down the change', ar: 'تفكيك التغير' },
        detail: {
          en: 'The API decomposes the metric change between the two windows. Confirmed items (the arithmetic adds up) are separated from unverified hypotheses.',
          ar: 'يفكك الـ API تغير المؤشر بين الفترتين. وتُفصل البنود المؤكدة (الحساب يتطابق) عن الفرضيات غير الموثقة.',
        },
      },
      {
        nodes: ['Explain Findings', 'Explain Findings Groq', 'Explain Findings (Gemini fallback)', 'Explain Findings Gemini'],
        title: { en: 'AI explains', ar: 'الذكاء الاصطناعي يشرح' },
        detail: {
          en: 'An AI model writes at most 4 sentences. Only the confirmed breakdown is stated as fact; hypotheses are introduced with "possibly". Gemini is the backup.',
          ar: 'يكتب نموذج ذكاء اصطناعي أربع جمل على الأكثر. ولا يُذكر كحقيقة إلا التفكيك المؤكد، وتُقدَّم الفرضيات بكلمة "ربما". وGemini هو الاحتياطي.',
        },
      },
      {
        nodes: ['Compose', 'Linked Incident?', 'Get Incident', 'Can Start Investigation?', 'Mark Investigating'],
        title: { en: 'Update the linked incident', ar: 'تحديث البلاغ المرتبط' },
        detail: {
          en: 'If the request belongs to an incident, and it is in a state that allows it, the incident is moved to "investigating" with a note of the finding.',
          ar: 'إذا كان الطلب مرتبطا ببلاغ وكانت حالته تسمح بذلك، ينتقل البلاغ إلى "قيد التحقيق" مع ملاحظة بالنتيجة.',
        },
      },
      {
        nodes: ['Build Result', 'Log Run', 'Via Webhook?', 'Respond', 'Return Result'],
        title: { en: 'Return and log', ar: 'الإرجاع والتسجيل' },
        detail: {
          en: 'The run is logged. A webhook caller gets the result as the HTTP reply; a calling workflow receives it as data.',
          ar: 'يُسجل التشغيل. ومن استدعى الـ webhook يحصل على النتيجة كرد HTTP، أما المسار المستدعي فيستلمها كبيانات.',
        },
      },
      errStep(['Respond Failure']),
    ],
    outputs: [
      { en: 'Top confirmed drivers of the change, with numbers', ar: 'أهم الأسباب المؤكدة للتغير بالأرقام' },
      { en: 'Separate list of unverified hypotheses', ar: 'قائمة منفصلة بالفرضيات غير الموثقة' },
      { en: 'Incident moved to investigating', ar: 'البلاغ منقول إلى قيد التحقيق' },
    ],
    connects: ['WF-18'],
    sample: JSON.stringify(
      { metric: 'revenue', start: '2011-11-01', end: '2011-11-30', compare_start: '2011-10-01', compare_end: '2011-10-31' },
      null, 2,
    ),
  },

  // ---------------------------------------------------------------- WF-16
  {
    id: 'WF-16',
    category: 'decisions',
    title: { en: 'Decision approval engine', ar: 'محرك الموافقة على القرارات' },
    summary: {
      en: 'Pauses a proposed action until a manager or admin approves it, then executes it, or escalates if nobody decides in time.',
      ar: 'يوقف الإجراء المقترح مؤقتا حتى يوافق عليه مدير أو مسؤول، ثم ينفذه، أو يصعّد الأمر إذا لم يقرر أحد في الوقت المحدد.',
    },
    why: {
      en: 'Actions that touch prices, customers or money need a human in the loop. This is the one place where that rule is enforced for the other workflows.',
      ar: 'الإجراءات التي تمس الأسعار أو العملاء أو الأموال تحتاج إنسانا في الحلقة. وهذا هو المكان الوحيد الذي تُطبق فيه القاعدة على بقية المسارات.',
    },
    trigger: {
      en: 'Webhook insightflow-approval, or a call from WF-09, WF-10, WF-13 or WF-18.',
      ar: 'webhook بمسار insightflow-approval، أو استدعاء من WF-09 أو WF-10 أو WF-13 أو WF-18.',
    },
    steps: [
      {
        nodes: ['Called by Another Workflow', 'Approval Request Webhook', 'Normalise', 'Via Webhook?', 'Respond Accepted'],
        title: { en: 'Receive the request', ar: 'استلام الطلب' },
        detail: {
          en: 'Input is either an existing approval id, or an incident and strategy to create one. A webhook caller gets an immediate "accepted" reply, because the workflow will wait for a human.',
          ar: 'المدخل إما معرّف موافقة موجودة، أو بلاغ واستراتيجية لإنشاء موافقة. ومن استدعى الـ webhook يحصل على رد "تم القبول" فورا لأن المسار سينتظر إنسانا.',
        },
      },
      {
        nodes: ['Create Request?', 'Create Approval', 'List Approvals', 'Approval State', 'Waiting for Decision?'],
        title: { en: 'Create or load the approval', ar: 'إنشاء الموافقة أو تحميلها' },
        detail: {
          en: 'A new approval request is created, or the existing one is looked up. Its current status decides whether anyone still needs to be asked.',
          ar: 'يُنشأ طلب موافقة جديد أو يُبحث عن الطلب الموجود. وتحدد حالته الحالية هل لا يزال يلزم سؤال أحد.',
        },
      },
      {
        nodes: ['Ask Reviewers', 'Email Reviewers', 'Wait for Decision', 'Read Decision'],
        title: { en: 'Ask the humans and wait', ar: 'سؤال البشر والانتظار' },
        detail: {
          en: 'Reviewers (a manager or admin, not the requester) are told by Slack and email. The workflow then pauses until a decision arrives. No decision counts as a timeout.',
          ar: 'يُبلَّغ المراجعون (مدير أو مسؤول، وليس صاحب الطلب) عبر Slack والبريد. ثم يتوقف المسار مؤقتا حتى يصل القرار، وعدم وصوله يُعد انتهاء مهلة.',
        },
      },
      {
        nodes: ['Decision?', 'Record Decision', 'Verify Status', 'Outcome'],
        title: { en: 'Record and verify', ar: 'التسجيل والتحقق' },
        detail: {
          en: 'The decision is recorded in the API, which judges it by the approver\'s real role. The workflow then re-reads the stored status, because the API is the source of truth and the webhook body is never trusted alone.',
          ar: 'يُسجل القرار في الـ API الذي يحكم عليه بحسب الدور الحقيقي للمُوافق. ثم يعيد المسار قراءة الحالة المخزنة، لأن الـ API هو مصدر الحقيقة ولا يُوثق بمحتوى الـ webhook وحده.',
        },
      },
      {
        nodes: ['Approved?', 'Execute Action', 'Escalate Incident', 'Notify Escalation'],
        title: { en: 'Act on the outcome', ar: 'التصرف بحسب النتيجة' },
        detail: {
          en: 'Approved: the action is executed. Rejected: nothing is executed. Still open after the deadline: the incident is escalated and Slack is told.',
          ar: 'عند الموافقة: يُنفذ الإجراء. عند الرفض: لا يُنفذ شيء. وإذا بقي مفتوحا بعد المهلة: يُصعَّد البلاغ ويُبلَّغ Slack.',
        },
      },
      {
        nodes: ['Summarise Outcome', 'Notify Result', 'Log Run', 'Return Result'],
        title: { en: 'Report the result', ar: 'إعلان النتيجة' },
        detail: {
          en: 'A summary (executed, rejected, or still open) is posted to Slack, the run is logged and the result is returned to the calling workflow.',
          ar: 'يُنشر ملخص (نُفذ أو رُفض أو لا يزال مفتوحا) على Slack، ويُسجل التشغيل وتعاد النتيجة إلى المسار المستدعي.',
        },
      },
      errStep(['Respond Failure']),
    ],
    outputs: [
      { en: 'Approval decision recorded with approver and comment', ar: 'قرار الموافقة مسجل مع اسم المُوافق وتعليقه' },
      { en: 'Executed action, or an escalated incident after the deadline', ar: 'إجراء منفذ، أو بلاغ مُصعَّد بعد انتهاء المهلة' },
      { en: 'Slack message with the final status', ar: 'رسالة على Slack بالحالة النهائية' },
    ],
    connects: ['WF-09', 'WF-10', 'WF-13', 'WF-18'],
    sample: JSON.stringify({ approval_id: 12 }, null, 2),
  },

  // ---------------------------------------------------------------- WF-17
  {
    id: 'WF-17',
    category: 'decisions',
    title: { en: 'Recovery strategy optimizer', ar: 'مُحسّن استراتيجيات التعافي' },
    summary: {
      en: 'For an incident, it generates possible recovery strategies and ranks them with a transparent score.',
      ar: 'لبلاغ ما، يولّد استراتيجيات تعافٍ ممكنة ويرتبها بدرجة شفافة.',
    },
    why: {
      en: 'After a problem is found, teams argue about what to do. A ranked list with the impact, cost, risk, time and feasibility behind each score makes the choice easier to defend.',
      ar: 'بعد اكتشاف المشكلة يختلف الفريق حول ما يجب فعله. وقائمة مرتبة مع الأثر والتكلفة والمخاطر والزمن وإمكانية التنفيذ خلف كل درجة تجعل الاختيار أسهل في تبريره.',
    },
    trigger: {
      en: 'Webhook insightflow-strategies (POST with an incident_id), or called by WF-09 or WF-18.',
      ar: 'webhook بمسار insightflow-strategies (طلب POST مع incident_id)، أو استدعاء من WF-09 أو WF-18.',
    },
    steps: [
      {
        nodes: ['Called by Another Workflow', 'Strategy Webhook', 'Normalise'],
        title: { en: 'Receive the incident id', ar: 'استلام معرّف البلاغ' },
        detail: {
          en: 'The request must contain a valid incident id; otherwise the run stops with an error.',
          ar: 'يجب أن يحتوي الطلب على معرّف بلاغ صالح، وإلا يتوقف التشغيل بخطأ.',
        },
      },
      {
        nodes: ['Get Incident'],
        title: { en: 'Read the incident', ar: 'قراءة البلاغ' },
        detail: {
          en: 'The incident details (type, amount, evidence) are fetched from the API.',
          ar: 'تُجلب تفاصيل البلاغ (النوع والمبلغ والأدلة) من الـ API.',
        },
      },
      {
        nodes: ['Generate Strategies'],
        title: { en: 'Generate strategies', ar: 'توليد الاستراتيجيات' },
        detail: {
          en: 'The API produces candidate recovery strategies for this type of incident.',
          ar: 'ينتج الـ API استراتيجيات تعافٍ مرشحة لهذا النوع من البلاغات.',
        },
      },
      {
        nodes: ['Rank and Explain'],
        title: { en: 'Rank and explain', ar: 'الترتيب والشرح' },
        detail: {
          en: 'Strategies are sorted by a transparent weighted score of expected impact, cost, risk, time and feasibility, and the best one is explained in words.',
          ar: 'تُرتب الاستراتيجيات بدرجة موزونة شفافة تجمع الأثر المتوقع والتكلفة والمخاطر والزمن وإمكانية التنفيذ، ويُشرح الأفضل بالكلمات.',
        },
      },
      {
        nodes: ['Post Ranking', 'Log Run', 'Via Webhook?', 'Respond', 'Return Result'],
        title: { en: 'Share and return', ar: 'النشر والإرجاع' },
        detail: {
          en: 'The ranking is posted to Slack and the run is logged. A webhook caller gets it as the HTTP reply; a calling workflow receives it as data.',
          ar: 'يُنشر الترتيب على Slack ويُسجل التشغيل. ومن استدعى الـ webhook يحصل عليه كرد HTTP، أما المسار المستدعي فيستلمه كبيانات.',
        },
      },
      errStep(['Respond Failure']),
    ],
    outputs: [
      { en: 'Ranked strategies with a score for each', ar: 'استراتيجيات مرتبة بدرجة لكل منها' },
      { en: 'Slack message with the ranking and the top choice', ar: 'رسالة Slack بالترتيب والاختيار الأول' },
    ],
    connects: ['WF-09', 'WF-18'],
    sample: JSON.stringify({ incident_id: 1 }, null, 2),
  },

  // ---------------------------------------------------------------- WF-18
  {
    id: 'WF-18',
    category: 'decisions',
    title: { en: 'Closed-loop automation', ar: 'الأتمتة ذات الحلقة المغلقة' },
    summary: {
      en: 'Takes one incident from investigation to strategy, approval, execution and a check of the outcome, or replays this on history as a safe demo.',
      ar: 'يأخذ بلاغا واحدا من التحقيق إلى الاستراتيجية فالموافقة فالتنفيذ ثم فحص النتيجة، أو يعيد ذلك على التاريخ كعرض آمن.',
    },
    why: {
      en: 'Most automation stops at an alert. This one closes the loop: it checks whether the action actually helped.',
      ar: 'أغلب الأتمتة تتوقف عند التنبيه. أما هذا المسار فيغلق الحلقة: يتحقق هل أفاد الإجراء فعلا.',
    },
    trigger: {
      en: 'Every Wednesday at 09:00, the Replay Simulation button, or the webhook insightflow-closedloop.',
      ar: 'كل أربعاء الساعة 09:00، أو زر Replay Simulation، أو webhook بمسار insightflow-closedloop.',
    },
    steps: [
      {
        nodes: [
          'Every Wednesday 09:00', 'Replay Simulation (manual)', 'Closed Loop Webhook', 'Config',
          'Normalise', 'Replay Mode?',
        ],
        title: { en: 'Choose live or replay', ar: 'اختيار الحي أو الإعادة' },
        detail: {
          en: 'Live mode takes a real detected incident through the loop. Replay mode runs the API\'s historical replay with a simulated outcome. The manual button defaults to replay; the schedule and the webhook default to live.',
          ar: 'الوضع الحي يمرر بلاغا حقيقيا مكتشفا عبر الحلقة. ووضع الإعادة يشغل إعادة تاريخية من الـ API بنتيجة محاكاة. الزر اليدوي يستخدم الإعادة افتراضيا، والجدول والـ webhook يستخدمان الوضع الحي.',
        },
      },
      {
        nodes: ['Run Closed Loop (replay)', 'Summarise Replay'],
        title: { en: 'Replay on history', ar: 'إعادة على التاريخ' },
        detail: {
          en: 'The API replays the whole loop as of a past date for a scenario (churn retention or cancellation leakage), with a comparison group and a simulated effect. The steps and their statuses are summarised.',
          ar: 'يعيد الـ API الحلقة كاملة بتاريخ سابق لسيناريو (الاحتفاظ بالعملاء أو تسرب الإلغاءات) مع مجموعة مقارنة وأثر محاكى. ثم تُلخص الخطوات وحالاتها.',
        },
      },
      {
        nodes: [
          'Incident Given?', 'Get Given Incident', 'Get Detected Incidents', 'Select Incident',
          'Incident Found?', 'Nothing To Do',
        ],
        title: { en: 'Pick the incident', ar: 'اختيار البلاغ' },
        detail: {
          en: 'It uses the incident id from the request, or takes the first detected incident. If none is waiting, it reports that there is nothing to do.',
          ar: 'يستخدم معرّف البلاغ الوارد في الطلب أو يأخذ أول بلاغ مكتشف. وإذا لم يوجد بلاغ ينتظر يعلن أنه لا يوجد ما يُنفذ.',
        },
      },
      {
        nodes: ['Investigate (WF-15)', 'Optimise Strategy (WF-17)'],
        title: { en: 'Investigate and plan', ar: 'التحقيق والتخطيط' },
        detail: {
          en: 'WF-15 finds the root cause, then WF-17 ranks recovery strategies.',
          ar: 'يجد WF-15 السبب الجذري، ثم يرتب WF-17 استراتيجيات التعافي.',
        },
      },
      {
        nodes: ['Approve and Execute (WF-16)', 'Check Outcomes', 'Summarise Live'],
        title: { en: 'Approve, execute, check', ar: 'الموافقة والتنفيذ والفحص' },
        detail: {
          en: 'WF-16 asks a human to approve and executes the action. Then the recorded outcomes for the incident are read to see what happened.',
          ar: 'يطلب WF-16 موافقة إنسان وينفذ الإجراء. بعدها تُقرأ النتائج المسجلة للبلاغ لمعرفة ما حدث.',
        },
      },
      {
        nodes: ['Result', 'Post Summary', 'Log Run'],
        title: { en: 'Report', ar: 'التقرير' },
        detail: {
          en: 'Every path ends in one result, which is posted to Slack and logged as success, skipped or error.',
          ar: 'ينتهي كل مسار بنتيجة واحدة تُنشر على Slack وتُسجل كنجاح أو تجاوز أو خطأ.',
        },
      },
      errStep(),
    ],
    outputs: [
      { en: 'Slack summary of the loop (live or replay)', ar: 'ملخص الحلقة على Slack (حي أو إعادة)' },
      { en: 'Incident investigated, strategy chosen, action approved and executed', ar: 'بلاغ تم التحقيق فيه واستراتيجية مختارة وإجراء معتمد ومنفذ' },
      { en: 'Outcome check for the incident', ar: 'فحص نتيجة البلاغ' },
    ],
    connects: ['WF-15', 'WF-16', 'WF-17'],
    sample: JSON.stringify(
      { mode: 'replay', scenario: 'churn_retention', as_of: '2011-09-30', assumed_effect_pct: 10 },
      null, 2,
    ),
  },

  // ---------------------------------------------------------------- WF-19
  {
    id: 'WF-19',
    category: 'operations',
    title: { en: 'Self-healing data and ML pipeline', ar: 'مسار البيانات وتعلم الآلة ذاتي الإصلاح' },
    summary: {
      en: 'When any other workflow fails, it classifies the error, retries when it is safe, and escalates to people when it cannot recover.',
      ar: 'عندما يفشل أي مسار آخر، يصنف الخطأ، ويعيد المحاولة عندما يكون ذلك آمنا، ويصعّد إلى البشر عندما لا يستطيع التعافي.',
    },
    why: {
      en: 'Many failures are temporary, like a busy server. Retrying them automatically saves a human call. Failures that cannot be fixed are parked in a dead-letter queue so none is lost.',
      ar: 'كثير من الأعطال مؤقتة مثل ازدحام الخادم. وإعادة المحاولة تلقائيا توفر تدخلا بشريا. أما ما لا يمكن إصلاحه فيوضع في طابور الرسائل الميتة كي لا يضيع أي شيء.',
    },
    trigger: {
      en: 'Automatically, when another n8n workflow fails (it is used as their error workflow).',
      ar: 'تلقائيا عند فشل أي مسار n8n آخر (يُستخدم كمسار الأخطاء لها).',
    },
    steps: [
      {
        nodes: ['Error Trigger', 'Extract Context'],
        title: { en: 'Catch the failure', ar: 'التقاط الفشل' },
        detail: {
          en: 'n8n hands over the failed execution. The workflow name, failing node and message are extracted. The stack trace is not forwarded.',
          ar: 'يسلّم n8n التنفيذ الفاشل. تُستخرج منه اسم المسار والعقدة الفاشلة والرسالة، ولا يُمرَّر تتبع الأخطاء الكامل.',
        },
      },
      {
        nodes: ['Classify (API)', 'Local Classification'],
        title: { en: 'Classify the error', ar: 'تصنيف الخطأ' },
        detail: {
          en: 'The API classifies the error (for example rate limit or database connection) and says if it is retryable. If the API itself is unreachable, a cautious local classification is used instead.',
          ar: 'يصنف الـ API الخطأ (مثل حد الطلبات أو اتصال قاعدة البيانات) ويحدد إن كان قابلا لإعادة المحاولة. وإذا تعذر الوصول إلى الـ API نفسه يُستخدم تصنيف محلي حذر.',
        },
      },
      {
        nodes: ['Retry Eligibility', 'Eligible for Retry?'],
        title: { en: 'Decide whether to retry', ar: 'قرار إعادة المحاولة' },
        detail: {
          en: 'It retries only if the error is retryable, the attempts are within the limit for its category, and the workflow has no business side effects. WF-16 approvals and WF-18 executions are never retried automatically.',
          ar: 'يعيد المحاولة فقط إذا كان الخطأ قابلا لها، وضمن حد المحاولات لفئته، وكان المسار بلا آثار عملية جانبية. وموافقات WF-16 وتنفيذ WF-18 لا تُعاد تلقائيا أبدا.',
        },
      },
      {
        nodes: ['Backoff', 'Retry Execution', 'Settle', 'Check Retry', 'Validate Recovery', 'Recovered?'],
        title: { en: 'Wait, retry, verify', ar: 'الانتظار والإعادة والتحقق' },
        detail: {
          en: 'It waits with growing delays (5, 15, 30, 60 or 120 seconds, with some random jitter), asks n8n to retry the failed execution, waits 30 seconds, and checks whether it finished successfully.',
          ar: 'ينتظر بمهل متزايدة (5 أو 15 أو 30 أو 60 أو 120 ثانية مع تفاوت عشوائي بسيط)، ويطلب من n8n إعادة تشغيل التنفيذ الفاشل، ثم ينتظر 30 ثانية ويفحص هل اكتمل بنجاح.',
        },
      },
      {
        nodes: ['Resolve Notice', 'Notify Recovery', 'Record Recovery', 'Audit Recovered'],
        title: { en: 'It worked: tell and record', ar: 'نجحت المحاولة: إبلاغ وتسجيل' },
        detail: {
          en: 'Slack is told that the workflow recovered, and the recovery is recorded in the API and the automation log.',
          ar: 'يُبلَّغ Slack بأن المسار تعافى، ويُسجل التعافي في الـ API وفي سجل الأتمتة.',
        },
      },
      {
        nodes: [
          'Dead Letter', 'Enqueue DLQ', 'Read DLQ', 'Escalation Message', 'Escalate to Slack',
          'Escalate by Gmail', 'Record Escalation', 'Audit Escalated',
        ],
        title: { en: 'It did not work: park and escalate', ar: 'لم تنجح: إيداع وتصعيد' },
        detail: {
          en: 'The failure is parked in the dead-letter queue with the reason. A Slack message tells people which workflow and node failed and how many items are pending. If Slack fails, Gmail is the fallback. The escalation is recorded.',
          ar: 'يوضع الفشل في طابور الرسائل الميتة مع السبب. وتخبر رسالة Slack الفريق بالمسار والعقدة الفاشلين وعدد العناصر المعلقة. وإذا فشل Slack يكون Gmail البديل. ويُسجل التصعيد.',
        },
      },
    ],
    outputs: [
      { en: 'Automatic retry of the failed run', ar: 'إعادة تلقائية للتشغيل الفاشل' },
      { en: 'Slack notice of recovery or escalation', ar: 'إشعار على Slack بالتعافي أو بالتصعيد' },
      { en: 'Dead-letter queue entry and recovery record', ar: 'عنصر في طابور الرسائل الميتة وسجل تعافٍ' },
    ],
    connects: [],
  },

  // ---------------------------------------------------------------- WF-20
  {
    id: 'WF-20',
    category: 'agents',
    title: { en: 'Executive intelligence agent', ar: 'وكيل الذكاء التنفيذي' },
    summary: {
      en: 'Every weekday morning it writes a short briefing for the CEO covering performance, forecast, risks, pending approvals and system health.',
      ar: 'كل صباح عمل يكتب إحاطة قصيرة للرئيس التنفيذي عن الأداء والتنبؤ والمخاطر والموافقات المعلقة وصحة النظام.',
    },
    why: {
      en: 'A busy executive needs one page that says what happened and what decision is needed, not twenty dashboards. Facts come only from the API, never from the AI\'s imagination.',
      ar: 'المسؤول المشغول يحتاج صفحة واحدة تقول ما حدث وما القرار المطلوب، لا عشرين لوحة معلومات. والحقائق تأتي من الـ API فقط، لا من خيال الذكاء الاصطناعي.',
    },
    trigger: {
      en: 'Monday to Friday at 07:30, by pressing Run Now, or through the webhook insightflow-executive.',
      ar: 'من الاثنين إلى الجمعة الساعة 07:30، أو بالضغط على Run Now، أو عبر webhook بمسار insightflow-executive.',
    },
    steps: [
      {
        nodes: ['Weekdays 07:30', 'Run Now', 'Executive Webhook', 'Start'],
        title: { en: 'Start', ar: 'البداية' },
        detail: {
          en: 'The weekday schedule, the manual button or a webhook call starts the run. The webhook version returns the briefing as its reply.',
          ar: 'يبدأ التشغيل بجدول أيام العمل أو الزر اليدوي أو استدعاء webhook. ونسخة الـ webhook تعيد الإحاطة كرد.',
        },
      },
      {
        nodes: ['Executive Summary', 'Model Health', 'Service Health', 'Reliability Metrics', 'Compile Facts'],
        title: { en: 'Collect the facts', ar: 'جمع الحقائق' },
        detail: {
          en: 'It reads the executive summary, ML model health, service health and reliability metrics from the API. A failed optional call shows as "unavailable", never as a made-up number.',
          ar: 'يقرأ من الـ API الملخص التنفيذي وصحة نماذج تعلم الآلة وصحة الخدمات ومقاييس الاعتمادية. وإذا فشل طلب اختياري يظهر "غير متاح" ولا يُختلق رقم.',
        },
      },
      {
        nodes: ['Write Briefing', 'Write Briefing Groq', 'Write Briefing (Gemini fallback)', 'Write Briefing Gemini'],
        title: { en: 'AI writes the briefing', ar: 'الذكاء الاصطناعي يكتب الإحاطة' },
        detail: {
          en: 'A Groq model writes 5 bullets (performance, forecast, risks and leakage, decisions waiting, system health) and one "Decision needed" line, in at most 150 words. Profit is called estimated and forecasts simulated. Gemini is the backup.',
          ar: 'يكتب نموذج Groq خمس نقاط (الأداء والتنبؤ والمخاطر والتسرب والقرارات المنتظرة وصحة النظام) وسطر "القرار المطلوب"، في 150 كلمة على الأكثر. ويُوصف الربح بأنه تقديري والتنبؤات بأنها محاكاة. وGemini هو الاحتياطي.',
        },
      },
      {
        nodes: ['Compose Briefing', 'Via Webhook?', 'Respond'],
        title: { en: 'Assemble the briefing', ar: 'تجميع الإحاطة' },
        detail: {
          en: 'If the AI is unavailable, plain headline bullets from the facts are used. A webhook caller gets the briefing and the facts as JSON.',
          ar: 'إذا تعذر الذكاء الاصطناعي تُستخدم نقاط عناوين بسيطة من الحقائق. ومن استدعى الـ webhook يحصل على الإحاطة والحقائق بصيغة JSON.',
        },
      },
      {
        nodes: ['Post Briefing', 'Email Briefing', 'Log Run'],
        title: { en: 'Send and log', ar: 'الإرسال والتسجيل' },
        detail: {
          en: 'For scheduled or manual runs the briefing is posted to Slack and emailed. The run is logged.',
          ar: 'في التشغيل المجدول أو اليدوي تُنشر الإحاطة على Slack وتُرسل بالبريد. ويُسجل التشغيل.',
        },
      },
      errStep(['Respond Failure']),
    ],
    outputs: [
      { en: 'Executive briefing on Slack', ar: 'إحاطة تنفيذية على Slack' },
      { en: 'Same briefing by email', ar: 'الإحاطة نفسها بالبريد الإلكتروني' },
      { en: 'JSON with the briefing and its source facts (webhook)', ar: 'JSON بالإحاطة والحقائق المصدرية (عبر webhook)' },
    ],
    connects: [],
    sample: JSON.stringify({}, null, 2),
  },
]
