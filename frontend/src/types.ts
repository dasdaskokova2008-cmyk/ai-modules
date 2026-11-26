// Contracts of the backend API (see backend/app/api/*). Kept in one place on purpose.

export type NodeKind = "start" | "end" | "process" | "input" | "output" | "decision" | "switch" | "loop" | "loop_start" | "loop_end";
export type Branch = "true" | "false" | "case" | "default" | "body" | "exit";

export interface FcjNode {
  id: string;
  type: NodeKind;
  label: string;
  x: number;
  y: number;
  w?: number | null;
  h?: number | null;
}

export interface FcjEdge {
  id: string;
  source: string;
  target: string;
  sourceHandle?: string | null;
  branch?: Branch | null;
  label?: string;
}

export interface FcjDocument {
  format: "fcj";
  version: 1;
  meta: { task_id?: number | null; title?: string | null; updated_at?: string | null; editor?: string };
  nodes: FcjNode[];
  edges: FcjEdge[];
}

export type TestsStatus = "none" | "generating" | "ready" | "failed" | "outdated";

export interface TaskSummary {
  id: number;
  number: number;
  title: string;
  reference_language: string;
  tests_status: TestsStatus;
  tests_count: number;
  created_at: string;
  updated_at: string;
}

export interface Task extends TaskSummary {
  statement: string;
  reference_code: string;
  input_spec: string | null;
  input_spec_source: string | null;
  time_limit_ms: number;
  memory_limit_mb: number;
  tests_meta: {
    engine?: string;
    provider?: string | null;
    spec_engine?: string;
    stats?: Record<string, unknown> & { by_category?: Record<string, number> };
    warnings?: string[];
    job_id?: string;
  } | null;
}

export interface TestRow {
  id: number;
  idx: number;
  category: string;
  description: string;
  source: string;
  input: string;
  expected: string;
  input_size: number;
}

export interface JobStage {
  id: string;
  title: string;
  status: "pending" | "running" | "done" | "failed" | "skipped";
  detail: string;
  elapsed_ms: number | null;
}

export interface JobLog {
  t: number;
  level: string;
  message: string;
}

export interface Job<R = unknown> {
  id: string;
  kind: string;
  title: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  progress: number;
  message: string;
  stages: JobStage[];
  logs: JobLog[];
  log_count: number;
  result: R | null;
  error: string | null;
  error_details: Record<string, unknown>;
  elapsed_ms: number;
}

export interface Issue {
  rule_id: string;
  severity: "error" | "warning" | "info";
  title: string;
  message: string;
  hint: string;
  node_ids: string[];
  edge_ids: string[];
  source: string;
}

export interface CheckResult {
  rule_id: string;
  title: string;
  category: string;
  status: "passed" | "failed" | "warning" | "skipped";
  elapsed_ms: number;
  issues: number;
  note?: string | null;
}

export interface ValidationReport {
  ok: boolean;
  errors: number;
  warnings: number;
  issues: Issue[];
  checks: CheckResult[];
  notes: string[];
  stats: Record<string, unknown>;
  elapsed_ms: number;
  engine: string;
}

export interface PseudoLine {
  no: number;
  text: string;
  node_ids: string[];
}

export interface PseudocodeMeta {
  engine: string;
  text: string;
  lines: PseudoLine[];
  statements: number;
  warnings: string[];
}

export interface TranslationMeta {
  language: string;
  engine: string;
  code: string;
  compiled: boolean;
  compile_output: string;
  compile_ms: number;
  lines: number;
  types: Record<string, string>;
  notes: string[];
}

export interface TestOutcome {
  idx: number;
  verdict: string;
  verdict_title: string;
  time_ms: number;
  wall_ms: number;
  memory_kb: number;
  message: string;
  category: string;
  input_preview?: string | null;
  expected_preview?: string | null;
  actual_preview?: string | null;
}

export interface RunReport {
  language: string;
  engine: string;
  compiled: boolean;
  compile_ms: number;
  compile_output: string;
  verdict: string;
  passed: number;
  total: number;
  percent: number;
  max_time_ms: number;
  max_memory_kb: number;
  total_time_ms: number;
  elapsed_ms: number;
  results: TestOutcome[];
}

export type AttemptStatus = "created" | "checked_failed" | "checked" | "pseudocode" | "translated" | "tested";

export interface Attempt {
  id: number;
  task_id: number;
  status: AttemptStatus;
  validation: ValidationReport | null;
  pseudocode: string | null;
  pseudocode_meta: PseudocodeMeta | null;
  language: string | null;
  code: string | null;
  translation_meta: TranslationMeta | null;
  test_report: RunReport | null;
}

export interface EngineInfo {
  id: string;
  kind: "algorithm" | "library" | "ai" | "tool";
  title: string;
  description: string;
  libraries: string[];
  pros: string[];
  cons: string[];
  available: boolean;
  unavailable_reason: string | null;
  default: boolean;
}

export interface JsonSchema {
  properties?: Record<string, { description?: string; type?: string; title?: string; anyOf?: unknown[]; $ref?: string; items?: unknown }>;
  required?: string[];
  $defs?: Record<string, JsonSchema>;
  title?: string;
}

export interface ModuleInfo {
  id: string;
  title: string;
  description: string;
  depends_on: string[];
  used_by: string[];
  input_schema: JsonSchema;
  output_schema: JsonSchema;
  engines: EngineInfo[];
}

export interface EngineRun {
  engine: string;
  kind: string;
  title: string;
  provider: string | null;
  ok: boolean;
  elapsed_ms: number;
  error: string | null;
  output: Record<string, unknown> | null;
  metrics: Record<string, unknown>;
  llm_usage: { provider: string; latency_ms: number; prompt_tokens: number; completion_tokens: number }[];
}

export interface Comparison {
  module: string;
  runs: EngineRun[];
  summary: Record<string, unknown>;
}

export interface Provider {
  id: number;
  preset: string;
  preset_title: string;
  name: string;
  base_url: string;
  model: string;
  extra: Record<string, string>;
  enabled: boolean;
  is_default: boolean;
  has_key: boolean;
  key_preview: string | null;
  requires_key: boolean;
  free_quota: string;
  geo: string;
  usage_today: { requests: number; errors: number; prompt_tokens: number; completion_tokens: number } | null;
}

export interface Preset {
  id: string;
  title: string;
  kind: string;
  base_url: string;
  default_model: string;
  models: string[];
  requires_key: boolean;
  free_quota: string;
  geo: string;
  signup_url: string;
  docs_url: string;
  key_hint: string;
  extra_fields: { key: string; title: string; default: string | null; required: boolean }[];
  notes: string;
}

export interface Language {
  id: string;
  title: string;
  available: boolean;
  version: string;
  codemirror: string;
}

export interface Rule {
  id: string;
  check: string;
  category: string;
  severity: "error" | "warning";
  title: string;
  description: string;
  hint: string;
  examples: { bad?: string; good?: string };
}
