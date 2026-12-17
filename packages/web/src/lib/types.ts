/** Payload shapes returned by the Studio API and the inference gateway. */

export interface StageDefinition {
  id: string;
  label?: string;
  kind?: string;
  enabled?: boolean;
  order?: number;
  optional?: boolean;
}

export interface ModelLineSummary {
  name: string;
  mode: string;
  model_name: string;
  is_default?: boolean;
  defaults?: Record<string, unknown>;
}

export interface TemplateSummary {
  id: string;
  name: string;
  description?: string;
  summary?: Record<string, unknown>;
  default_preset?: string;
  has_seed?: boolean;
  recommended?: boolean;
  available?: boolean;
  path?: string;
}

export interface PresetSummary {
  id: string;
  display_name?: string;
  family?: string;
  params_b?: number | null;
  license?: string | null;
  license_verified?: boolean;
  license_name?: string | null;
  license_display?: string | null;
  recommended_for?: string;
  default_recipe?: Record<string, unknown>;
  present?: boolean;
  present_partial?: boolean;
  target_dir?: string;
  download?: Record<string, string>;
}

export interface DownloadGuide {
  id: string;
  display_name?: string;
  present: boolean;
  partial?: boolean | null;
  target_dir?: string;
  files_expected?: string[];
  disk_free_bytes?: number | null;
  license?: string | null;
  license_verified?: boolean;
  license_name?: string | null;
  license_display?: string | null;
  commands?: Record<string, string>;
}

export interface WizardMeta {
  status: 'not_started' | 'in_progress' | 'done' | string;
  current_step?: number | null;
  completed_steps: number[];
  skipped_steps: number[];
  has_service_config?: boolean;
  has_keys?: boolean;
}

export interface MetaPayload {
  project: { name: string; config_path?: string; version?: string | number };
  version?: string | number;
  stages: StageDefinition[];
  model_lines: ModelLineSummary[];
  wizard: WizardMeta;
  gateway_base?: string;
  api_base?: string;
  templates?: TemplateSummary[];
  presets?: PresetSummary[];
  gates?: Array<{ id: string; metric?: string; op?: string; value?: unknown }>;
  capabilities?: {
    synthesize?: boolean;
    cloud_providers?: boolean;
    embed?: boolean;
    theme?: boolean;
    api_token_required?: boolean;
  };
  commands?: Record<string, string>;
  active_run?: { id: string; status: string; stage?: string | null } | null;
  embed?: { mode?: boolean; domain_label?: string };
  generated_at?: string;
}

export interface DataVersionLite {
  id: string;
  name: string;
  sha: string;
  created_at: string;
  source: { type?: string; [key: string]: unknown };
  counts: Record<string, unknown>;
  train_count?: number;
  heldout_count?: number;
}

export interface DataVersion extends DataVersionLite {
  parent_id?: string | null;
  guards?: GuardItem[];
  frozen?: boolean;
  format?: string;
  path?: string;
}

export interface GuardItem {
  id: string;
  label?: string;
  status?: string;
  value?: unknown;
  threshold?: unknown;
  message?: string;
  details?: unknown;
}

export interface SampleItem {
  row: number;
  raw: Record<string, unknown>;
  meta?: Record<string, unknown>;
  messages?: Array<{ role: string; content: string }>;
}

export interface SamplesPayload {
  total: number;
  offset: number;
  limit: number;
  split: string;
  samples: SampleItem[];
}

export interface VersionDiff {
  base: { id: string; sha: string };
  against: { id: string; sha: string };
  counts: Record<string, { a: number; b: number; delta: number }>;
  guards: {
    added: GuardItem[];
    removed: GuardItem[];
    changed: Array<{ id: string; from: GuardItem; to: GuardItem }>;
  };
  meta: {
    sha_changed: boolean;
    source_changed: boolean;
    time: { a: string; b: string };
  };
  samples: {
    added_count: number;
    removed_count: number;
    changed_count: number;
    added: Array<{ row: number; raw: Record<string, unknown> }>;
    removed: Array<{ row: number; raw: Record<string, unknown> }>;
    changed: Array<{ a: Record<string, unknown>; b: Record<string, unknown> }>;
    truncated: boolean;
  };
}

export interface RunLite {
  id: string;
  status: string;
  verdict: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_s: number | null;
  adapter: string;
  preset: string;
  data_version: string | null;
  current_stage: string | null;
  created_by?: string | null;
  error?: { message?: string; code?: string } | null;
}

export interface StageArtifact {
  name: string;
  path: string;
  sha: string;
  bytes?: number;
  created_at?: string;
  kind?: string;
}

export interface StageRun {
  id: string;
  label?: string;
  status: string;
  started_at?: string | null;
  finished_at?: string | null;
  duration_s?: number | null;
  progress?: { step?: number; total_steps?: number; percent?: number } | null;
  artifacts?: StageArtifact[];
  error?: { message?: string; code?: string } | null;
  logs_path?: string | null;
  logs_tail?: string[];
}

export interface LossPoint {
  step?: number;
  loss: number;
}

export interface TrainMetrics {
  step?: number;
  total_steps?: number;
  loss: LossPoint[];
  downsampled?: boolean;
  eta_s?: number | null;
  lr?: number | null;
  tokens_per_s?: number | null;
  progress?: number | null;
  final_loss?: number | null;
  device?: string | null;
}

export interface RunDetail {
  id: string;
  status: string;
  verdict: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_s: number | null;
  created_by?: string;
  config_sha?: string | null;
  run_sha?: string | null;
  data_version: { id: string; name: string; sha: string } | null;
  training: {
    adapter: string;
    preset: string;
    base_model?: string | null;
    params?: Record<string, unknown>;
  };
  stages: StageRun[];
  train: TrainMetrics | null;
  artifacts: StageArtifact[];
  error: { message?: string; code?: string } | null;
  links?: { eval?: string; report?: string };
}

export interface RunLogLine {
  ts?: string;
  level?: string;
  text: string;
}

export interface RunLogs {
  stage: string | null;
  lines: RunLogLine[];
  truncated: boolean;
  available: boolean;
}

export interface GateResult {
  id: string;
  label?: string;
  metric?: string;
  suite?: string;
  group?: string;
  op?: string;
  value?: number | null;
  passed?: number | null;
  total?: number | null;
  rate?: number | null;
  status?: string;
  delta_pp?: number | null;
  comparable?: boolean;
  measured?: boolean;
  missing?: number | null;
  reason?: string;
  threshold?: { op?: string; value?: number | null } | null;
}

export interface EvalSuite {
  id: string;
  /** Server-side display name; falls back to the id. */
  name?: string;
  label?: string;
  total?: number | null;
  passed?: number | null;
  failed?: number | null;
  rate?: number | null;
  metrics?: Array<{ id: string; label?: string; value?: number | null; unit?: string }>;
}

export interface EvalLite {
  run_id: string;
  status: string;
  verdict: string | null;
  completed_at: string | null;
  suites: string[];
  pass_rate: number | null;
  gates_passed: number;
  gates_total: number;
  comparable: boolean;
  baseline_run_id: string | null;
}

export interface FailureSample {
  id: string;
  suite: string;
  input: Record<string, unknown>;
  predicted?: unknown;
  reference?: unknown;
  reason?: string;
  status: string;
  row?: number;
  score?: unknown;
  meta?: Record<string, unknown>;
}

export interface EvalDetail {
  run_id: string;
  status: string;
  verdict: string | null;
  verdict_reason?: string | null;
  baseline_run_id: string | null;
  comparable: boolean;
  delta_pp: number | null;
  completed_at: string | null;
  suites: EvalSuite[];
  gates: GateResult[];
  failure_summary: { total: number; by_suite?: Array<{ suite: string; failed: number }> };
  failures: { total: number; offset: number; limit: number; items: FailureSample[] };
}

export interface BoardMetric {
  id: string;
  label?: string;
  unit?: string;
  higher_is_better?: boolean;
}

export interface BoardPoint {
  run_id: string;
  value: number | null;
  percent: number | null;
  measured: boolean;
  comparable: boolean;
}

export interface BoardIteration {
  run_id: string;
  label: string;
  index: number;
  created_at?: string | null;
  verdict?: string | null;
  is_current?: boolean;
  comparable?: boolean;
}

export interface BoardPayload {
  metrics: BoardMetric[];
  baseline: { run_id: string; label?: string } | null;
  iterations: BoardIteration[];
  series: Record<string, BoardPoint[]>;
  comparability_note?: string;
}

export interface ReportLite {
  id: string;
  run_id: string;
  title: string;
  verdict: string | null;
  status: string;
  created_at: string;
}

export interface ReportNumber {
  id?: string;
  label?: string;
  value?: unknown;
  unit?: string;
  delta_pp?: number | null;
  note?: string;
}

export interface ReportDetail {
  id: string;
  run_id: string;
  title?: string | null;
  verdict: string | null;
  status: string;
  created_at: string;
  run?: Record<string, unknown>;
  numbers?: ReportNumber[];
  markdown: string;
  links?: Array<{ label: string; href: string }>;
}

export interface DoctorItem {
  id: string;
  status: string;
  detail?: string;
  fix?: string;
  label?: string;
}

export interface DoctorPayload {
  items: DoctorItem[];
  summary: Record<string, number>;
}

export interface ConfigField {
  path: string;
  key: string;
  value: unknown;
  type?: string;
  description?: string;
  source?: string;
  default?: unknown;
  secret?: boolean;
  env_var?: string | null;
  options?: string[];
}

export interface ConfigPayload {
  path: string;
  sha: string;
  exists: boolean;
  valid: boolean;
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
  raw: string;
  parsed: Record<string, unknown>;
  fields: ConfigField[];
}

export interface ValidationIssue {
  code?: string;
  message?: string;
  field_path?: string;
  hint?: string;
  did_you_mean?: string | null;
}

export interface ValidateResult {
  valid: boolean;
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
}

export interface ConfigSaveResult {
  ok: boolean;
  sha: string;
  valid: boolean;
  reload_required: boolean;
  message?: string;
  backup?: string | null;
}

export interface InferenceLine {
  name: string;
  mode: string;
  status: string;
  model_name?: string | null;
  model?: string | null;
  sha?: string | null;
  ckpt_path?: string | null;
  pointer_source?: string | null;
  defaults?: Record<string, unknown>;
  gpu?: string | number | null;
  port?: number | null;
  base_url?: string | null;
  detail?: string | null;
  last_error?: string | null;
  last_switch_at?: string | null;
  auto_update?: boolean;
  candidates_count?: number;
  active?: boolean;
}

export interface InferenceLinesPayload {
  gateway_base?: string;
  reachable: boolean;
  lines: InferenceLine[];
}

export interface CandidateItem {
  name: string;
  path: string;
  sha?: string | null;
  mtime?: string | null;
  created_at?: string | null;
  bytes?: number | null;
  run_id?: string | null;
  current?: boolean;
  is_current?: boolean;
  available?: boolean;
  note?: string | null;
}

export interface CandidatesPayload {
  ckpt_root?: string | null;
  items: CandidateItem[];
}

export interface ProviderSummary {
  name: string;
  base_url?: string;
  model?: string;
  roles?: string[];
  api_key_env?: string;
  key_present?: boolean;
}

export interface WizardPayload {
  status: string;
  current_step: number | null;
  draft: Record<string, unknown>;
  completed_steps: number[];
  skipped_steps: number[];
  generated_files: Array<Record<string, unknown>>;
  keys_generated: boolean;
  has_service_config: boolean;
  has_keys: boolean;
}

export interface DataIssue {
  code?: string;
  message?: string;
  severity?: string;
  row?: number | null;
  field_path?: string | null;
  hint?: string | null;
  [key: string]: unknown;
}

export interface DataValidatePayload {
  valid: boolean;
  summary: Record<string, number>;
  issues: DataIssue[];
  preview: Array<Record<string, unknown>>;
  schema_fields?: unknown[];
  upload_id?: string;
}

export interface DataVersionCreated extends DataVersionLite {
  parent_id?: string | null;
  frozen?: boolean;
  [key: string]: unknown;
}

export interface GenerateFile {
  path: string;
  kind: string;
  exists: boolean;
  conflict: boolean;
  sections?: string[];
  backup_hint?: string;
}

export interface GeneratePreview {
  files: GenerateFile[];
  summary: {
    line_name?: string;
    mode?: string;
    studio_port?: number;
    gateway_port?: number;
  };
}

export interface GeneratedFileResult {
  path: string;
  action: string;
  error?: string;
}

export interface GeneratedKey {
  value?: string;
  fingerprint?: string;
}

export interface GenerateServiceResult {
  files: GeneratedFileResult[];
  keys_shown_once?: boolean;
  keys?: Record<string, GeneratedKey>;
  config_valid?: boolean;
  errors?: ValidationIssue[];
}

export interface ProviderCheckResult {
  name?: string | null;
  key_present?: boolean;
  reachable?: boolean;
  latency_ms?: number;
  model_echo?: string | null;
  model?: string | null;
  error?: { kind?: string; message?: string; hint?: string; detail?: string } | null;
}

export interface CommandCheckResult {
  argv: string[];
  exit_code: number;
  checks: Record<string, string>;
  missing?: string[];
  log_tail?: string;
}

export interface ServiceLogs {
  target: string;
  lines: RunLogLine[];
  truncated: boolean;
  available_targets: string[];
  available: boolean;
}

export interface OverviewPayload {
  project: { name: string; template?: string | null; description?: string | null };
  latest_data_version: DataVersionLite | null;
  data_versions_count: number;
  latest_run:
    | (RunLite & {
        stages?: StageRun[];
        artifacts_tail?: StageArtifact[];
        report_id?: string | null;
      })
    | null;
  next_action: {
    id?: string;
    title: string;
    reason?: string;
    target?: string;
    label?: string;
  } | null;
  recent_runs: RunLite[];
  recent_versions: DataVersionLite[];
  conclusion: {
    headline?: string;
    verdict?: string | null;
    baseline_run_id?: string | null;
    delta_pp?: number | null;
    comparable?: boolean;
    summary?: string | null;
  };
  synthesize?: { enabled?: boolean };
  health?: Record<string, unknown>;
  generated_at?: string;
}

export interface HealthPayload {
  status: string;
  version?: string;
  config_valid?: boolean;
  config_path?: string;
  api_token_required?: boolean;
  work_root?: { path: string; writable: boolean };
  gateway?: { reachable?: boolean; lines_online?: number; lines_total?: number };
}

export interface GatewayChatMessage {
  role: 'user' | 'assistant' | 'system';
  content: string;
}

export interface GatewayMeta {
  ttft_ms?: number | null;
  total_ms?: number | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  finish_reason?: string | null;
  model?: string | null;
  sha?: string | null;
  line?: string | null;
}

export interface GatewayInferResponse {
  /** `/v1/infer` returns whatever the adapter produces: a string or an object. */
  output?: unknown;
  text?: string;
  result?: unknown;
  meta?: GatewayMeta;
  [key: string]: unknown;
}

export interface GatewayChatResponse {
  choices?: Array<{ message?: { role?: string; content?: string }; finish_reason?: string }>;
  output?: string;
  text?: string;
  meta?: GatewayMeta;
  [key: string]: unknown;
}

export interface GatewayHealthLine {
  name: string;
  mode?: string;
  status?: string;
  model?: string | null;
  model_name?: string | null;
  sha?: string | null;
  ckpt_path?: string | null;
  pointer_source?: string | null;
  defaults?: Record<string, unknown>;
  detail?: string | null;
  last_error?: string | null;
}

export interface GatewayHealth {
  status?: string;
  lines?: GatewayHealthLine[];
}
