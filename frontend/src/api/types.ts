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
  spend_today_usd: string;
  spend_month_usd: string;
  providers: ProviderHealth[];
}
