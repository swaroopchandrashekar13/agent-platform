import type {
  AgentMessage,
  OrchestrateResult,
  PlanPreview,
  RunEvent,
  Workflow,
  WorkflowRun,
  WorkflowRunDetail,
  WorkflowTemplate,
  Agent,
  AgentInput,
  AgentTemplate,
  BudgetPolicy,
  BudgetStatus,
  Execution,
  ModelInfo,
  Overview,
  UsageSummary,
  User,
} from "./types";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api";
const TOKEN_KEY = "traceforge.token";

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function describe(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        const loc = Array.isArray(d?.loc) ? d.loc.filter((p: unknown) => p !== "body").join(".") : "";
        return loc ? `${loc}: ${d?.msg}` : String(d?.msg ?? d);
      })
      .join("; ");
  }
  return "Request failed";
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  if (res.status === 401 && token) {
    tokenStore.clear();
    window.dispatchEvent(new Event("traceforge:logout"));
  }
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      message = describe((await res.json()).detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

const json = (body: unknown) => JSON.stringify(body);

export const api = {
  register: (email: string, password: string, full_name: string) =>
    request<User>("/auth/register", { method: "POST", body: json({ email, password, full_name }) }),
  login: (email: string, password: string) =>
    request<{ access_token: string; expires_in: number }>("/auth/login", {
      method: "POST",
      body: json({ email, password }),
    }),
  me: () => request<User>("/auth/me"),
  overview: () => request<Overview>("/overview"),
  agents: () => request<Agent[]>("/agents"),
  agent: (id: string) => request<Agent>(`/agents/${id}`),
  createAgent: (body: Partial<AgentInput>) =>
    request<Agent>("/agents", { method: "POST", body: json(body) }),
  updateAgent: (id: string, body: Partial<AgentInput>) =>
    request<Agent>(`/agents/${id}`, { method: "PATCH", body: json(body) }),
  cloneAgent: (id: string) => request<Agent>(`/agents/${id}/clone`, { method: "POST" }),
  deleteAgent: (id: string) => request<void>(`/agents/${id}`, { method: "DELETE" }),
  runAgent: (id: string, input: string) =>
    request<Execution>(`/agents/${id}/run`, { method: "POST", body: json({ input }) }),
  templates: () => request<AgentTemplate[]>("/agent-templates"),
  installTemplate: (key: string) =>
    request<Agent>(`/agent-templates/${key}/install`, { method: "POST" }),
  executions: (agentId?: string) =>
    request<Execution[]>(`/executions${agentId ? `?agent_id=${agentId}` : ""}`),
  models: () => request<ModelInfo[]>("/models"),
  budget: () => request<BudgetStatus>("/budget"),
  updateBudget: (body: Partial<BudgetPolicy>) =>
    request<BudgetStatus>("/budget", { method: "PUT", body: json(body) }),
  usage: (days = 30) => request<UsageSummary>(`/usage/summary?days=${days}`),

  workflows: () => request<Workflow[]>("/workflows"),
  workflow: (id: string) => request<Workflow>(`/workflows/${id}`),
  deleteWorkflow: (id: string) => request<void>(`/workflows/${id}`, { method: "DELETE" }),
  workflowTemplates: () => request<WorkflowTemplate[]>("/workflow-templates"),
  installWorkflowTemplate: (key: string) =>
    request<Workflow>(`/workflow-templates/${key}/install`, { method: "POST" }),
  startRun: (workflowId: string, objective: string, budget_limit_usd?: string) =>
    request<WorkflowRun>(`/workflows/${workflowId}/runs`, {
      method: "POST",
      body: json({ objective, ...(budget_limit_usd ? { budget_limit_usd } : {}) }),
    }),
  runs: (workflowId?: string) =>
    request<WorkflowRun[]>(`/workflow-runs${workflowId ? `?workflow_id=${workflowId}` : ""}`),
  run: (id: string) => request<WorkflowRunDetail>(`/workflow-runs/${id}`),
  runEvents: (id: string, after = 0) => request<RunEvent[]>(`/workflow-runs/${id}/events?after=${after}`),
  runMessages: (id: string) => request<AgentMessage[]>(`/workflow-runs/${id}/messages`),
  cancelRun: (id: string) => request<WorkflowRun>(`/workflow-runs/${id}/cancel`, { method: "POST" }),
  resumeRun: (id: string, budget_limit_usd?: string) =>
    request<WorkflowRun>(`/workflow-runs/${id}/resume`, {
      method: "POST",
      body: json(budget_limit_usd ? { budget_limit_usd } : {}),
    }),
  planObjective: (objective: string) =>
    request<PlanPreview>("/orchestrator/plan", { method: "POST", body: json({ objective }) }),
  orchestrate: (objective: string, budget_limit_usd?: string) =>
    request<OrchestrateResult>("/orchestrator/run", {
      method: "POST",
      body: json({ objective, ...(budget_limit_usd ? { budget_limit_usd } : {}) }),
    }),
};
