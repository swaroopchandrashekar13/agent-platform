export type AgentStatus = "active" | "inactive";
export type ExecutionStatus = "pending" | "running" | "succeeded" | "failed" | "paused_budget";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: "admin" | "member";
  is_active: boolean;
  created_at: string;
}

export interface Agent {
  id: string;
  name: string;
  role: string;
  description: string;
  department: string;
  model: string;
  task_type: string;
  system_prompt: string;
  tools: string[];
  memory_enabled: boolean;
  max_iterations: number;
  budget_limit_usd: string;
  approval_required: boolean;
  status: AgentStatus;
  template_key: string | null;
  created_at: string;
  updated_at: string;
}

export type AgentInput = Omit<Agent, "id" | "template_key" | "created_at" | "updated_at">;

export interface AgentTemplate {
  key: string;
  name: string;
  role: string;
  department: string;
  description: string;
  task_type: string;
}

export interface GatewayAttempt {
  model: string;
  provider: string;
  outcome: string;
  detail?: string;
  latency_ms?: number;
}

export interface Execution {
  id: string;
  agent_id: string;
  status: ExecutionStatus;
  input: { text?: string };
  output: string | null;
  error: string | null;
  iterations: number;
  model_used: string | null;
  provider: string | null;
  is_demo_output: boolean;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: string;
  gateway_trace: GatewayAttempt[];
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface ModelInfo {
  id: string;
  provider: string;
  display_name: string;
  tier: string;
  is_paid: boolean;
  input_per_mtok: string;
  output_per_mtok: string;
  strengths: string[];
  context_window: number;
  provider_configured: boolean;
  usable_now: boolean;
  blocked_reason: string | null;
}

export interface BudgetPolicy {
  monthly_limit_usd: string;
  daily_limit_usd: string;
  paid_calls_enabled: boolean;
  max_tokens_per_request: number;
  provider_monthly_limits: Record<string, string>;
  model_monthly_limits: Record<string, string>;
}

export interface BudgetStatus {
  policy: BudgetPolicy;
  paid_calls_enabled_globally: boolean;
  spent_today_usd: string;
  spent_this_month_usd: string;
  remaining_today_usd: string;
  remaining_this_month_usd: string;
  projected_month_usd: string;
}

export interface UsageBucket {
  key: string;
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: string;
}

export interface UsageSummary {
  days: number;
  by_day: UsageBucket[];
  by_model: UsageBucket[];
  by_agent: UsageBucket[];
  total_cost_usd: string;
  total_calls: number;
  failed_calls: number;
}

export interface ProviderHealth {
  provider: string;
  configured: boolean;
  reachable?: boolean;
  models?: string[];
  error?: string;
}

export interface Overview {
  agents_total: number;
  agents_active: number;
  executions: Record<ExecutionStatus, number>;
  workflow_runs?: Record<string, number>;
  spend_today_usd: string;
  spend_month_usd: string;
  providers: ProviderHealth[];
}

// ---------- workflows (Phase 2) ----------

export interface StepCondition {
  step: string;
  output_contains?: string | null;
  output_not_contains?: string | null;
}

export interface WorkflowStep {
  key: string;
  title: string;
  agent_id: string;
  instructions: string;
  depends_on: string[];
  task_type?: string | null;
  max_retries: number;
  required_sections: string[];
  min_output_chars: number;
  run_if?: StepCondition | null;
  kind?: "agent" | "tool";
  tool?: string | null;
  tool_args?: Record<string, unknown>;
  requires_approval?: boolean;
}

export interface WorkflowDefinition {
  version: 1;
  steps: WorkflowStep[];
  final_output: string;
}

export interface Workflow {
  id: string;
  name: string;
  description: string;
  definition: WorkflowDefinition;
  budget_limit_usd: string;
  source: string;
  objective: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowTemplate {
  key: string;
  name: string;
  description: string;
  step_count: number;
  agent_templates: string[];
  example_objective: string;
}

export type RunStatus =
  | "queued"
  | "running"
  | "awaiting_approval"
  | "paused"
  | "succeeded"
  | "failed"
  | "paused_budget"
  | "cancelled";

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  status: RunStatus;
  objective: string;
  output: string | null;
  error: string | null;
  budget_limit_usd: string;
  cost_usd: string;
  prompt_tokens: number;
  completion_tokens: number;
  is_demo_output: boolean;
  claims: number;
  worker_id: string | null;
  graph_epoch: number;
  cancel_requested: boolean;
  pause_requested?: boolean;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface StepRun {
  step_key: string;
  agent_id: string | null;
  status: string;
  attempts: number;
  execution_ids: string[];
  output: string | null;
  error: string | null;
  verification: { ok?: boolean; checks?: { check: string; passed: boolean; note?: string }[] };
  is_demo_output: boolean;
  cost_usd: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface WorkflowRunDetail extends WorkflowRun {
  workflow_name: string;
  definition: WorkflowDefinition;
  steps: StepRun[];
  spent_so_far_usd: string;
}

export interface RunEvent {
  id: number;
  step_key: string | null;
  level: "info" | "warning" | "error";
  event: string;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface AgentMessage {
  id: string;
  from_step: string | null;
  from_agent_id: string | null;
  to_step: string | null;
  kind: string;
  content: string;
  created_at: string;
}

export interface PlanPreview {
  name: string;
  definition: WorkflowDefinition;
  source: string;
  notes: string[];
}

export interface OrchestrateResult {
  workflow: Workflow;
  run: WorkflowRun;
  plan_source: string;
  plan_notes: string[];
}

// ---------- Phase 3: control, security, costs ----------

export interface Approval {
  id: string;
  run_id: string | null;
  step_key: string | null;
  agent_id: string | null;
  kind: "step_output" | "tool_call";
  status: "pending" | "approved" | "rejected" | "revision_requested" | "cancelled";
  risk: string;
  title: string;
  summary: string;
  tool_name: string | null;
  payload: { output?: string; is_demo_output?: boolean; args?: Record<string, unknown>; [k: string]: unknown };
  edited_payload: Record<string, unknown> | null;
  response_note: string | null;
  decided_at: string | null;
  created_at: string;
  agent_name: string | null;
  workflow_name: string | null;
}

export interface Notification {
  id: string;
  kind: string;
  severity: "info" | "warning" | "critical";
  title: string;
  body: string;
  link: string | null;
  read_at: string | null;
  created_at: string;
}

export interface NotificationList {
  unread: number;
  items: Notification[];
}

export interface ControlStatus {
  agents_halted: boolean;
  halted_at: string | null;
  halt_reason: string | null;
  global_halt: boolean;
  global_halt_reason: string | null;
  pending_approvals: number;
  open_runs: number;
  unread_notifications: number;
}

export interface ControlSettings {
  local_only: boolean;
  blocked_providers: string[];
  blocked_models: string[];
  preferred_models: Record<string, string>;
  alert_thresholds: number[];
}

export interface RoutePreview {
  task_type: string;
  preferred: string | null;
  candidates: { model: string; provider: string; is_paid: boolean; usable_now: boolean; note: string | null }[];
  excluded: { model: string; reason: string }[];
}

export interface ModelStat {
  model: string;
  provider: string;
  calls: number;
  failures: number;
  error_rate: number;
  avg_latency_ms: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: string;
  circuit_open: boolean;
}

export interface AuditEntry {
  id: number;
  user_id: string | null;
  action: string;
  outcome: string;
  target_type: string | null;
  target_id: string | null;
  detail: Record<string, unknown>;
  ip: string | null;
  created_at: string;
}

export interface SignInSession {
  family_id: string;
  started_at: string;
  last_used_at: string | null;
  expires_at: string;
  ip: string | null;
  user_agent: string | null;
  current: boolean;
}

export interface SecretInfo {
  id: string;
  name: string;
  kind: string;
  description: string;
  created_at: string;
  updated_at: string;
  last_used_at: string | null;
}

export interface ToolInfo {
  name: string;
  description: string;
  permission: "read" | "write" | "external";
  input_schema: Record<string, unknown>;
  output: string;
  auth: string;
  rate_limit_per_minute: number;
  timeout_seconds: number;
  always_needs_approval: boolean;
  enabled: boolean;
  disabled_reason: string | null;
}

export interface ToolCallInfo {
  id: string;
  agent_id: string | null;
  run_id: string | null;
  step_key: string | null;
  tool: string;
  status: string;
  args: Record<string, unknown>;
  output: string | null;
  error: string | null;
  approval_id: string | null;
  duration_ms: number | null;
  created_at: string;
  completed_at: string | null;
}

export interface CostBucket {
  key: string;
  label: string | null;
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: string;
}

export interface CostForecast {
  spent_today_usd: string;
  spent_this_month_usd: string;
  daily_limit_usd: string;
  monthly_limit_usd: string;
  avg_daily_last_7_usd: string;
  projected_month_usd: string;
  status: "on_track" | "at_risk" | "over_limit" | "no_spend";
  days_until_monthly_limit: number | null;
  note: string;
}

export interface CostOverview {
  days: number;
  total_cost_usd: string;
  total_calls: number;
  failed_calls: number;
  demo_calls: number;
  free_calls: number;
  paid_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  forecast: CostForecast;
  by_day: CostBucket[];
  by_model: CostBucket[];
  by_provider: CostBucket[];
  by_agent: CostBucket[];
  by_workflow: CostBucket[];
  agent_budgets: { agent_id: string; name: string; spent_this_month_usd: string; limit_usd: string; used_pct: number }[];
}

export interface LiveRun {
  id: string;
  workflow: string | null;
  status: RunStatus;
  objective: string;
  cost_usd: string;
  started_at: string | null;
  worker_id: string | null;
}

export interface LiveEvent {
  id: number;
  run_id: string;
  workflow: string | null;
  step_key: string | null;
  level: string;
  event: string;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface LiveCounts {
  pending_approvals: number;
  unread_notifications: number;
}

// ---------- Phase 4 workspace ----------

export interface JobPreferences {
  target_roles: string[];
  locations: string[];
  remote_only: boolean;
  notes: string;
}

export interface Profile {
  full_name: string;
  headline: string;
  summary: string;
  skills: string[];
  experience: string;
  education: string;
  publications: string;
  resume_text: string;
  research_interests: string[];
  job_preferences: JobPreferences;
  updated_at?: string | null;
  complete_for?: Record<string, boolean>;
}

export interface KnowledgeSummary {
  id: string;
  title: string;
  source_kind: string;
  tags: string[];
  is_demo: boolean;
  created_at: string;
  snippet: string;
  rank: number | null;
}

export interface KnowledgeDocument {
  id: string;
  title: string;
  source_kind: string;
  source_url: string | null;
  content: string;
  tags: string[];
  run_id: string | null;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
}

export type ApplicationStatus =
  | "found"
  | "shortlisted"
  | "prepared"
  | "applied"
  | "interview"
  | "offer"
  | "rejected"
  | "withdrawn";

export interface JobApplication {
  id: string;
  title: string;
  company: string;
  location: string;
  url: string | null;
  source: string;
  status: ApplicationStatus;
  fit_score: number | null;
  fit_notes: string;
  resume_draft: string;
  cover_letter_draft: string;
  notes: string;
  is_demo: boolean;
  run_id: string | null;
  applied_at: string | null;
  created_at: string;
  updated_at: string;
}

export type ContactStatus = "found" | "shortlisted" | "contacted" | "replied" | "declined" | "not_a_fit";

export interface ResearchContact {
  id: string;
  name: string;
  institution: string;
  openalex_id: string | null;
  profile_url: string | null;
  topics: string[];
  evidence: string;
  fit_score: number | null;
  status: ContactStatus;
  notes: string;
  is_demo: boolean;
  run_id: string | null;
  created_at: string;
}

export interface OutboxMessage {
  id: string;
  purpose: string;
  to_address: string;
  to_name: string;
  subject: string;
  body: string;
  status: "draft" | "queued" | "sent" | "failed" | "discarded";
  is_demo: boolean;
  contact_id: string | null;
  application_id: string | null;
  run_id: string | null;
  sent_at: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface OutboxList {
  items: OutboxMessage[];
  sending_enabled: boolean;
  sending_note: string;
}

export type VideoStatus =
  | "draft"
  | "scripted"
  | "voiced"
  | "rendered"
  | "ready"
  | "publish_requested"
  | "published"
  | "failed";

export interface VideoStats {
  captured_at: string;
  views: number;
  likes: number;
  comments: number;
  watch_minutes: number | null;
  average_view_seconds: number | null;
  subscribers_gained: number | null;
  source: string;
}

export interface MediaAsset {
  id: string;
  kind: "voiceover" | "video" | "thumbnail" | "subtitles" | "scene_image";
  mime_type: string;
  size_bytes: number;
  duration_seconds: number | null;
  width: number | null;
  height: number | null;
  is_demo: boolean;
  created_at: string;
  url: string;
}

export interface VideoScene {
  heading: string;
  narration: string;
  on_screen: string;
  seconds: number;
}

export interface VideoSummary {
  id: string;
  topic: string;
  title: string;
  status: VideoStatus;
  privacy: "private" | "unlisted" | "public";
  is_demo: boolean;
  duration_seconds: number | null;
  youtube_video_id: string | null;
  youtube_url: string | null;
  thumbnail_url: string;
  latest_stats: VideoStats | null;
  run_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface Video extends VideoSummary {
  description: string;
  tags: string[];
  category_id: string;
  made_for_kids: boolean;
  script: string;
  scenes: VideoScene[];
  voice: string;
  published_at: string | null;
  error: string | null;
  publish_run_id: string | null;
  assets: MediaAsset[];
  stats: VideoStats[];
}

export interface YouTubeStatus {
  oauth_configured: boolean;
  publishing_enabled: boolean;
  publishing_note: string | null;
  connected: boolean;
  channel_id: string | null;
  channel_title: string | null;
  connected_at: string | null;
  last_error: string | null;
  api_key_saved: boolean;
  voice_engines: Record<string, boolean>;
  voices: Record<string, string>;
}

// ---- The YouTube studio's four-channel dashboard (sent by the studio on the owner's laptop)

export interface StudioLinkOut {
  kind: "Video" | "Short";
  id: string;
  privacy: "public" | "unlisted" | "private";
  watch: string;
  studio: string;
}

export type StudioState = "in_production" | "upload" | "review" | "failed" | "out" | "idle" | "queued";

export interface StudioCounts {
  in_production: number;
  upload: number;
  review: number;
  failed: number;
  out: number;
  idle: number;
  queued: number;
  on_youtube: number;
  public: number;
}

export interface StudioChannel {
  slug: string;
  name: string;
  handle: string;
  made_in: string;
  external: boolean;
  colour: [string, string];
  per_week: number;
  paused: boolean;
  reason: string | null;
  next_due: string | null;
  offline: boolean;
  counts: StudioCounts;
  stages: { key: string; name: string; count: number }[];
  synced: { source: "api" | "feed"; fetched_at: string | null; error: string | null } | null;
}

export interface StudioVideo {
  key: string;
  channel: string;
  title: string;
  state: StudioState;
  state_name: string;
  where: string;
  stage: string | null;
  stage_name: string;
  stage_index: number;
  made_in: string | null;
  external: boolean;
  ticked: boolean;
  found_on_youtube: boolean;
  uploaded_at: string | null;
  started_at: string | null;
  note: string | null;
  error: string | null;
  attempts: number;
  links: StudioLinkOut[];
  suggest: StudioLinkOut[];
  meta: { title: string; description: string; tags: string } | null;
}

export interface StudioDashboard {
  on: boolean;
  creator_os: "online" | "offline";
  looking: boolean;
  by_hand: boolean;
  stages: { key: string; name: string }[];
  states: { key: StudioState; name: string }[];
  total: StudioCounts;
  channels: StudioChannel[];
  videos: StudioVideo[];
  problem: string | null;
}

export interface StudioTick {
  id: string;
  action: "mark" | "undo";
  key: string;
  channel: string;
  title: string;
  video_id: string | null;
  short_id: string | null;
  privacy: string;
  status: "pending" | "applied" | "failed" | "cancelled";
  error: string | null;
  requested_at: string;
  done_at: string | null;
}

export type StudioRouting = {
  primary: "codex" | "claude";
  mode: "split" | "fallback" | "single";
  codex_model: string;
  claude_model: string;
};

export interface StudioPackage {
  key: string;
  title: string;
  format: "long" | "short";
  channel_id: string;
  digest: string;
  youtube_id: string | null;
}

export interface StudioJob {
  id: string;
  topic: string;
  angle: string;
  channel: string;
  created: string;
  stage: string;
  state: "queued" | "writing" | "rendering" | "review" | "blocked" | "uploading" | "cancelled" | "complete";
  project?: string | null;
  routing: StudioRouting;
  packages: StudioPackage[];
  approvals: Record<string, { expires: number }>;
}

export interface StudioProduction {
  seen?: number;
  paused: boolean;
  preferences: StudioRouting;
  jobs: StudioJob[];
}

export interface StudioStatus {
  production?: StudioProduction | null;
  connected: boolean;
  key_hint: string | null;
  last_sync_at: string | null;
  snapshot_at: string | null;
  stale: boolean;
  stale_after_minutes: number;
  dashboard: StudioDashboard | null;
  ticks: StudioTick[];
}

export interface StudioKey {
  key: string;
  key_hint: string;
  portal_url: string;
}
