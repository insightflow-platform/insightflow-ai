// Types mirror the real JSON returned by the InsightFlow AI FastAPI backend.

export interface User { username: string; display_name: string; role: string }
export interface LoginResponse { access_token: string; token_type: string; user: User }

// ---------- chat ----------
export type ChatStatus = 'ok' | 'blocked' | 'llm_unavailable' | 'error' | string
export interface ChartSeries { key: string; label: string; color: string }
export interface ChartSpec {
  type: 'line' | 'bar' | 'pie'
  x_key: string
  series: ChartSeries[]
  data: Record<string, string | number | null>[]
  title?: string
}
export interface DataPeriod { start: string; end: string }
export interface ChatResponse {
  request_id: string
  status: ChatStatus
  engine: string
  question: string
  answer: string
  sql: string | null
  executed_sql: string | null
  data_period: DataPeriod | null
  dataset_coverage: DataPeriod | null
  columns: string[]
  rows: (string | number | null)[][]
  row_count: number
  chart: ChartSpec | null
  chart_url: string | null
  tools_used: string[]
  sql_attempts: { total: number; failed: number; blocked: boolean }
  latency_ms: number
}
export interface HistoryItem {
  history_id: number
  created_at: string
  request_id: string
  user_id: string
  session_id: string
  channel: string
  question: string
  answer: string
  sql_text: string | null
  data_period: DataPeriod | null
  row_count: number
  result: { rows: (string | number | null)[][]; columns: string[] } | null
  chart: ChartSpec | null
  status: ChatStatus
  engine: string
  latency_ms: number
}
export interface HistoryResponse { items: HistoryItem[] }
export interface AuditItem {
  audit_id: number
  created_at: string
  request_id: string
  user_id: string
  channel: string
  question: string | null
  sql_text: string | null
  status: string
  block_reason: string | null
  error_message: string | null
  row_count: number | null
  duration_ms: number | null
}
export interface AuditResponse { items: AuditItem[]; stats: Record<string, number> }

// ---------- dashboard ----------
export interface Kpi {
  key: string
  label: string
  unit: 'GBP' | 'count' | 'pct' | string
  estimated: boolean
  value: number
  previous: number | null
  change_pct: number | null
}
export interface NameValue { name: string; value: number }
export interface DashboardSummary {
  period: { start: string; end: string; label: string; grain: string }
  previous_period: { start: string; end: string }
  kpis: Kpi[]
  revenue_trend: { period: string; revenue: number; est_profit: number; orders: number }[]
  revenue_by_market: NameValue[]
  revenue_by_family: NameValue[]
  funnel: { stage: string; value: number }[]
  top_products: { stock_code: string; description: string; product_family: string; revenue: number; units: number; orders: number }[]
  top_customers: { customer_id: string; country: string; revenue: number; orders: number; risk_level: RiskLevel | null }[]
  top_countries: { country: string; revenue: number; orders: number; customers: number }[]
  forecast: { total: number; lower: number; upper: number; version: string; start: string; end: string } | null
  data_note: string
}

// ---------- anomalies ----------
export type Severity = 'low' | 'medium' | 'high' | 'critical'
export interface DriverRow { segment: string; actual: number; expected: number; change: number; share_of_change_pct: number }
export interface Anomaly {
  alert_id: number
  alert_key: string
  created_at: string
  alert_date: string
  metric: string
  scope: string
  direction: 'drop' | 'spike' | string
  observed: number
  expected: number
  deviation_pct: number
  robust_z: number
  anomaly_score: number
  severity: Severity
  known_event: string | null
  drivers: Record<string, DriverRow[] | string> | null
  facts: string | null
  explanation: string | null
  source: string
  notified_at: string | null
  status: string
}
export interface AnomalyList { as_of: string; items: Anomaly[] }
export interface DetectorMetrics {
  recall: number
  precision: number
  recall_by_factor: Record<string, number>
  false_alerts_per_100_trading_days: number
  threshold_pct?: number
}
export interface AnomalySummary {
  by_type: { metric: string; direction: string; n: number }[]
  by_severity: Partial<Record<Severity, number>>
  timeline: { month: string; n: number; high?: number }[]
  detector_benchmark: {
    ours: DetectorMetrics
    plan_rule_7day_avg_20pct: DetectorMetrics
    plan_rule_at_equal_false_alert_budget: DetectorMetrics
    runs: number
    injected_anomalies: number
    factors: number[]
  } | null
}
export interface AnomalyRunResult {
  date: string
  status: string
  test_data?: boolean
  detected?: number
  inserted?: number
  alerts: Anomaly[]
}
export interface ExplainResponse { alert_id: number; explanation: string; cached?: boolean }

// ---------- ML ----------
export interface ShapImportance { feature: string; label: string; mean_abs_shap: number }
export interface ForecastEvaluation {
  target: string
  wape_pct: Record<string, number>
  total_30d_abs_pct_error: Record<string, number>
  test_pairs: number
  mae: Record<string, number>
  backtest_series: { date: string; actual: number; predicted: number }[]
  shap_importance: ShapImportance[]
}
export interface ForecastModelInfo {
  version: string
  trained_through: string
  train_rows: number
  evaluation: ForecastEvaluation
}
export interface ChurnMetrics { roc_auc: number; pr_auc: number; brier?: number; f1_at_threshold: number; precision_top_decile: number; lift_top_decile: number }
export interface ChurnModelInfo {
  version: string
  trained_snapshots: string[]
  train_rows: number
  evaluation: {
    definition: string
    test_churn_rate: number
    validation_auc: number
    test: Record<string, ChurnMetrics>
    shap_importance: ShapImportance[]
    calibration: { bin: number; mean_predicted: number; observed_rate: number }[]
  }
}
export interface ModelsResponse {
  forecast_revenue: ForecastModelInfo
  forecast_units: ForecastModelInfo
  churn: ChurnModelInfo
  anomaly_detector: { version: string; trained_at: string }
}
export interface ForecastResponse {
  target: string
  unit: string
  origin: string
  horizon_days: number
  total_predicted: number
  total_lower: number
  total_upper: number
  daily: { date: string; trading_day: boolean; predicted: number; lower: number; upper: number }[]
  model_version: string
  evaluation: { wape_pct: Record<string, number>; total_30d_abs_pct_error: Record<string, number>; test_pairs: number }
  note: string
}
export interface ExplainModelResponse { model: string; global_importance: ShapImportance[]; note?: string }
export interface RetrainStatus {
  running: boolean
  last: null | { status: string; finished?: string; duration_s?: number; churn_auc?: number; error?: string }
}

// ---------- customers ----------
export type RiskLevel = 'healthy' | 'amber' | 'risk'
export interface CustomerDriver { feature: string; label: string; shap: number; value: string; effect: string }
export interface CustomerRow {
  customer_id: string
  country: string
  market: string
  churn_probability: number
  risk_level: RiskLevel
  snapshot_date: string
  revenue: number
  orders: number
  last_order: string | null
  first_order: string | null
  top_drivers: CustomerDriver[]
  risk_trend: { date: string; p: number }[]
}
export interface CustomerList {
  total: number
  items: CustomerRow[]
  summary: {
    levels: Record<RiskLevel, number>
    customers: number
    lifetime_revenue_of_risk_customers: number
    snapshot_date: string
    portfolio_trend: { date: string; avg_p: number; customers: number; healthy: number; amber: number; risk: number }[]
  }
  countries: string[]
}
export interface CustomerDetail {
  customer_id: string
  found: boolean
  snapshot_date: string
  churn_probability: number
  risk_level: RiskLevel
  drivers: CustomerDriver[]
  risk_trend: { date: string; p: number }[]
  model: string
  feature_meanings: Record<string, string>
}

// ---------- automation ----------
export interface Workflow {
  id: string
  name: string
  trigger: string
  runs: number
  success: number
  errors: number
  success_rate: number | null
  last_run: string | null
  avg_ms: number | null
  /** Optional catalogue fields (workflow dependencies). */
  dependencies?: string[]
  category?: string
}
export interface N8nApi {
  error?: string
  workflows?: { id: string; name: string; active: boolean | null; updated_at: string | null }[]
  executions?: { id: string | number; workflow: string; status: string; mode: string | null; started_at: string | null; stopped_at: string | null }[]
}
export interface AutomationOverview {
  workflows: Workflow[]
  recent_runs: { run_id: number; created_at: string; workflow: string; status: string; trigger: string; duration_ms: number | null; details: Record<string, unknown> }[]
  runs_by_day: { day: string; success: number; error: number }[]
  channels: { channel: string; engine: string; n: number; last: string }[]
  totals: { runs: number; success: number; errors: number; success_rate: number | null }
  n8n_api: N8nApi | null
  agent_engine: string
}
export interface WeeklyMetric { key: string; label: string; unit: string; estimated: boolean; current: number; previous: number | null; change_pct: number | null }
export interface WeeklyKpis {
  report_type: string
  period_start: string
  period_end: string
  previous_start: string
  previous_end: string
  metrics: WeeklyMetric[]
  top_products: { description: string; revenue: number; units: number }[]
  top_countries: { country: string; revenue: number }[]
  revenue_by_market: NameValue[]
  daily: { labels: string[]; current: number[]; previous: number[] }
  chart_urls: Record<string, string>
  deterministic_summary: string
  data_note: string
}
export interface ReportItem {
  report_id: number
  created_at: string
  report_type: string
  period_start: string
  period_end: string
  summary: string | null
  chart_urls: Record<string, string> | null
  delivery: Record<string, unknown> | null
}
