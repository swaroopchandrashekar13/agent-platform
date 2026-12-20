import type {
  Approval,
  AuditEntry,
  ControlSettings,
  ControlStatus,
  CostOverview,
  ModelStat,
  NotificationList,
  RoutePreview,
  SecretInfo,
  SignInSession,
  ToolCallInfo,
  ToolInfo,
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
  JobApplication,
  KnowledgeDocument,
  KnowledgeSummary,
  OutboxList,
  OutboxMessage,
  Profile,
  ResearchContact,
  Video,
  VideoSummary,
  YouTubeStatus,
  StudioKey,
  StudioStatus,
  StudioTick,
} from "./types";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api";

/**
 * The access token lives only in memory, never in localStorage, so injected script can't lift
 * a long-lived credential. A refresh token in an HttpOnly cookie (path /api/auth) restores the
 * session after a reload and when the 15-minute access token lapses.
 */
let accessToken: string | null = null;

export const tokenStore = {
  get: () => accessToken,
  set: (t: string) => {
    accessToken = t;
  },
  clear: () => {
    accessToken = null;
  },
};

let refreshing: Promise<boolean> | null = null;

/** Trade the refresh cookie for a new access token. Concurrent callers share one request. */
export function refreshAccessToken(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      const res = await fetch(`${BASE}/auth/refresh`, { method: "POST", credentials: "same-origin" });
      if (!res.ok) {
        tokenStore.clear();
        return false;
      }
      tokenStore.set(((await res.json()) as { access_token: string }).access_token);
      return true;
    } catch {
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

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

async function send(path: string, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  return fetch(`${BASE}${path}`, { ...init, headers, credentials: "same-origin" });
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const used = tokenStore.get();
  const hadToken = Boolean(used);
  let res = await send(path, init);
  if (res.status === 401 && hadToken && !path.startsWith("/auth/")) {
    // The access token lapsed: refresh once (unless another request already did) and retry.
    const fresh = tokenStore.get() !== used || (await refreshAccessToken());
    res = fresh ? await send(path, init) : res;
  }
  if (res.status === 401 && hadToken) {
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
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  logoutAll: () => request<void>("/auth/logout-all", { method: "POST" }),
  sessions: () => request<SignInSession[]>("/auth/sessions"),
  endSession: (familyId: string) => request<void>(`/auth/sessions/${familyId}`, { method: "DELETE" }),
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
  pauseRun: (id: string) => request<WorkflowRun>(`/workflow-runs/${id}/pause`, { method: "POST" }),

  approvals: (status?: string, runId?: string) => {
    const q = new URLSearchParams();
    if (status) q.set("status", status);
    if (runId) q.set("run_id", runId);
    return request<Approval[]>(`/approvals${q.size ? `?${q}` : ""}`);
  },
  approve: (id: string, edited_payload?: Record<string, unknown>, note?: string) =>
    request<Approval>(`/approvals/${id}/approve`, {
      method: "POST",
      body: json({ ...(edited_payload ? { edited_payload } : {}), ...(note ? { note } : {}) }),
    }),
  reject: (id: string, note?: string) =>
    request<Approval>(`/approvals/${id}/reject`, { method: "POST", body: json(note ? { note } : {}) }),
  revise: (id: string, feedback: string) =>
    request<Approval>(`/approvals/${id}/revise`, { method: "POST", body: json({ feedback }) }),

  notifications: (unreadOnly = false) =>
    request<NotificationList>(`/notifications${unreadOnly ? "?unread_only=true" : ""}`),
  markRead: (id: string) => request<void>(`/notifications/${id}/read`, { method: "POST" }),
  markAllRead: () => request<void>("/notifications/read-all", { method: "POST" }),

  controlStatus: () => request<ControlStatus>("/control/status"),
  stopAll: (reason?: string) =>
    request<ControlStatus>("/control/stop-all", { method: "POST", body: json({ reason }) }),
  resumeAll: () => request<ControlStatus>("/control/resume", { method: "POST" }),
  globalHalt: (on: boolean, reason?: string) =>
    request<ControlStatus>("/admin/halt", { method: "POST", body: json({ on, reason }) }),

  controlSettings: () => request<ControlSettings>("/settings/controls"),
  updateControlSettings: (body: Partial<ControlSettings>) =>
    request<ControlSettings>("/settings/controls", { method: "PUT", body: json(body) }),
  routingPreview: (taskType: string) =>
    request<RoutePreview>(`/routing/preview?task_type=${encodeURIComponent(taskType)}`),
  modelStats: (days = 30) => request<ModelStat[]>(`/models/stats?days=${days}`),
  costs: (days = 30) => request<CostOverview>(`/costs/overview?days=${days}`),

  audit: (allUsers = false) => request<AuditEntry[]>(`/audit${allUsers ? "?all_users=true" : ""}`),
  secrets: () => request<SecretInfo[]>("/secrets"),
  createSecret: (body: { name: string; value: string; kind: string; description?: string }) =>
    request<SecretInfo>("/secrets", { method: "POST", body: json(body) }),
  rotateSecret: (id: string, value: string) =>
    request<SecretInfo>(`/secrets/${id}`, { method: "PUT", body: json({ value }) }),
  deleteSecret: (id: string) => request<void>(`/secrets/${id}`, { method: "DELETE" }),
  tools: () => request<ToolInfo[]>("/tools"),
  toolCalls: (runId?: string) => request<ToolCallInfo[]>(`/tool-calls${runId ? `?run_id=${runId}` : ""}`),

  profile: () => request<Profile>("/profile"),
  saveProfile: (body: Profile) => request<Profile>("/profile", { method: "PUT", body: json(body) }),

  knowledge: (q?: string) =>
    request<KnowledgeSummary[]>(`/knowledge${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  document: (id: string) => request<KnowledgeDocument>(`/knowledge/${id}`),
  createDocument: (body: { title: string; content: string; source_kind?: string; source_url?: string; tags?: string[] }) =>
    request<KnowledgeDocument>("/knowledge", { method: "POST", body: json(body) }),
  deleteDocument: (id: string) => request<void>(`/knowledge/${id}`, { method: "DELETE" }),

  applications: (status?: string) =>
    request<JobApplication[]>(`/applications${status ? `?status=${status}` : ""}`),
  addApplication: (body: { title: string; company?: string; location?: string; url?: string; notes?: string }) =>
    request<JobApplication>("/applications", { method: "POST", body: json(body) }),
  updateApplication: (id: string, body: Partial<Pick<JobApplication, "status" | "notes" | "resume_draft" | "cover_letter_draft">>) =>
    request<JobApplication>(`/applications/${id}`, { method: "PATCH", body: json(body) }),
  deleteApplication: (id: string) => request<void>(`/applications/${id}`, { method: "DELETE" }),

  contacts: () => request<ResearchContact[]>("/research-contacts"),
  updateContact: (id: string, body: { status?: string; notes?: string }) =>
    request<ResearchContact>(`/research-contacts/${id}`, { method: "PATCH", body: json(body) }),
  deleteContact: (id: string) => request<void>(`/research-contacts/${id}`, { method: "DELETE" }),

  outbox: () => request<OutboxList>("/outbox"),
  updateMessage: (id: string, body: { to_address?: string; to_name?: string; subject?: string; body?: string }) =>
    request<OutboxMessage>(`/outbox/${id}`, { method: "PATCH", body: json(body) }),
  discardMessage: (id: string) => request<OutboxMessage>(`/outbox/${id}/discard`, { method: "POST" }),
  videos: () => request<VideoSummary[]>("/videos"),
  video: (id: string) => request<Video>(`/videos/${id}`),
  updateVideo: (
    id: string,
    body: Partial<Pick<Video, "title" | "description" | "tags" | "privacy" | "category_id" | "made_for_kids">>,
  ) => request<Video>(`/videos/${id}`, { method: "PATCH", body: json(body) }),
  deleteVideo: (id: string) => request<void>(`/videos/${id}`, { method: "DELETE" }),
  publishVideo: (id: string, publish_at: string | null) =>
    request<{ run_id: string; status: string; message: string }>(`/videos/${id}/publish`, {
      method: "POST",
      body: json({ publish_at }),
    }),
  refreshVideoStats: (id: string) => request<Video>(`/videos/${id}/stats/refresh`, { method: "POST" }),
  youtubeStatus: () => request<YouTubeStatus>("/youtube/status"),
  connectYouTube: () => request<{ url: string }>("/youtube/connect", { method: "POST" }),
  disconnectYouTube: () => request<void>("/youtube/disconnect", { method: "POST" }),

  studio: () => request<StudioStatus>("/studio"),
  production: (body: Record<string, unknown>) =>
    request<NonNullable<StudioStatus["production"]>>("/studio/production", { method: "POST", body: json(body) }),
  makeStudioKey: () => request<StudioKey>("/studio/key", { method: "POST" }),
  disconnectStudio: () => request<void>("/studio/key", { method: "DELETE" }),
  markUploaded: (body: { key: string; video?: string; short?: string; privacy: string }) =>
    request<StudioTick>("/studio/ticks", { method: "POST", body: json(body) }),
  undoUploaded: (key: string) => request<StudioTick>("/studio/ticks/undo", { method: "POST", body: json({ key }) }),
  cancelTick: (id: string) => request<void>(`/studio/ticks/${id}`, { method: "DELETE" }),
};
