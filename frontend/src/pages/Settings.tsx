import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { KeyRound, LogOut, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { ControlSettings } from "../api/types";
import { useAuth } from "../auth";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Select, when } from "../components/ui";

const TASK_TYPES = ["general", "classification", "summarization", "research", "reasoning", "code", "writing"];
const TABS = ["Routing & alerts", "Sign-in sessions", "Secrets", "Tools", "Audit log", "Emergency stop"] as const;
type Tab = (typeof TABS)[number];

function RoutingSettings() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["control-settings"], queryFn: api.controlSettings });
  const models = useQuery({ queryKey: ["models"], queryFn: api.models });
  const [draft, setDraft] = useState<ControlSettings | null>(null);
  const [thresholds, setThresholds] = useState("");
  const [previewType, setPreviewType] = useState("general");
  const preview = useQuery({
    queryKey: ["routing-preview", previewType, settings.data],
    queryFn: () => api.routingPreview(previewType),
  });
  useEffect(() => {
    if (settings.data) {
      setDraft(settings.data);
      setThresholds(settings.data.alert_thresholds.join(", "));
    }
  }, [settings.data]);
  const save = useMutation({
    mutationFn: (body: ControlSettings) => api.updateControlSettings(body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["control-settings"] });
      qc.invalidateQueries({ queryKey: ["routing-preview"] });
    },
  });
  if (!draft) return <ErrorNote error={settings.error} />;
  const providers = [...new Set((models.data ?? []).map((m) => m.provider))].sort();
  const toggle = (list: string[], item: string, on: boolean) =>
    on ? [...new Set([...list, item])].sort() : list.filter((x) => x !== item);

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            const alert_thresholds = thresholds
              .split(",")
              .map((t) => Number(t.trim()))
              .filter((t) => Number.isFinite(t) && t > 0);
            save.mutate({ ...draft, alert_thresholds });
          }}
        >
          <h2 className="text-sm font-semibold">Model routing</h2>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              className="mt-1"
              checked={draft.local_only}
              onChange={(e) => setDraft({ ...draft, local_only: e.target.checked })}
            />
            <span>
              Local models only
              <span className="block text-xs text-zinc-500">
                Never send prompts to a hosted provider. Calls use Ollama, or labelled demo output if it is down.
              </span>
            </span>
          </label>
          <fieldset>
            <legend className="mb-1 text-sm font-medium text-zinc-300">Blocked providers</legend>
            <div className="flex flex-wrap gap-3">
              {providers.map((p) => (
                <label key={p} className="flex items-center gap-1 text-sm">
                  <input
                    type="checkbox"
                    checked={draft.blocked_providers.includes(p)}
                    onChange={(e) =>
                      setDraft({ ...draft, blocked_providers: toggle(draft.blocked_providers, p, e.target.checked) })
                    }
                  />
                  {p}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset className="space-y-2">
            <legend className="mb-1 text-sm font-medium text-zinc-300">Preferred model per task type</legend>
            {TASK_TYPES.map((t) => (
              <div key={t} className="flex items-center gap-2 text-sm">
                <span className="w-28 text-zinc-400">{t}</span>
                <Select
                  aria-label={`Preferred model for ${t}`}
                  value={draft.preferred_models[t] ?? ""}
                  onChange={(e) => {
                    const next = { ...draft.preferred_models };
                    if (e.target.value) next[t] = e.target.value;
                    else delete next[t];
                    setDraft({ ...draft, preferred_models: next });
                  }}
                >
                  <option value="">Automatic (cheapest suitable first)</option>
                  {models.data
                    ?.filter((m) => m.provider !== "demo")
                    .map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.display_name} {m.is_paid ? "(paid)" : "(free)"}
                      </option>
                    ))}
                </Select>
              </div>
            ))}
          </fieldset>
          <Field label="Budget alert thresholds (% of limit)" hint="A notification is sent once per period at each.">
            <Input value={thresholds} onChange={(e) => setThresholds(e.target.value)} />
          </Field>
          <ErrorNote error={save.error} />
          <Button type="submit" disabled={save.isPending}>
            Save
          </Button>
          {save.isSuccess && <span className="ml-2 text-xs text-emerald-300">Saved</span>}
        </form>
      </Card>
      <Card>
        <div className="mb-3 flex items-center gap-2">
          <h2 className="mr-auto text-sm font-semibold">Where a call would go</h2>
          <Select aria-label="Task type" className="w-40" value={previewType} onChange={(e) => setPreviewType(e.target.value)}>
            {TASK_TYPES.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </Select>
        </div>
        <ol className="space-y-1 text-sm">
          {preview.data?.candidates.map((c, i) => (
            <li key={c.model} className="flex items-center gap-2">
              <span className="w-5 text-zinc-500">{i + 1}.</span>
              <span className={clsx(!c.usable_now && "text-zinc-500")}>{c.model}</span>
              {c.is_paid && <Badge tone="amber">paid</Badge>}
              {c.note && <span className="text-xs text-zinc-500">{c.note}</span>}
            </li>
          ))}
        </ol>
        {!!preview.data?.excluded.length && (
          <>
            <h3 className="mb-1 mt-4 text-xs uppercase tracking-wide text-zinc-500">Excluded</h3>
            <ul className="space-y-1 text-xs text-zinc-500">
              {preview.data.excluded.map((e) => (
                <li key={e.model}>
                  {e.model}: {e.reason}
                </li>
              ))}
            </ul>
          </>
        )}
      </Card>
    </div>
  );
}

function SessionsSettings() {
  const qc = useQueryClient();
  const { logout } = useAuth();
  const sessions = useQuery({ queryKey: ["sessions"], queryFn: api.sessions });
  const end = useMutation({
    mutationFn: api.endSession,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["sessions"] }),
  });
  const endAll = useMutation({ mutationFn: api.logoutAll, onSuccess: logout });
  return (
    <Card>
      <div className="mb-3 flex items-center">
        <h2 className="mr-auto text-sm font-semibold">Where you're signed in</h2>
        <Button variant="danger" onClick={() => confirm("Sign out everywhere, including here?") && endAll.mutate()}>
          <LogOut size={14} /> Sign out everywhere
        </Button>
      </div>
      <ErrorNote error={sessions.error || end.error || endAll.error} />
      <ul className="divide-y divide-zinc-800 text-sm">
        {sessions.data?.map((s) => (
          <li key={s.family_id} className="flex items-center gap-3 py-2">
            <div className="min-w-0 flex-1">
              <div className="truncate">
                {s.user_agent ?? "Unknown browser"} {s.current && <Badge tone="green">this browser</Badge>}
              </div>
              <div className="text-xs text-zinc-500">
                {s.ip ?? "unknown address"} · signed in {when(s.started_at)} · last active {when(s.last_used_at)}
              </div>
            </div>
            {!s.current && (
              <Button variant="ghost" onClick={() => end.mutate(s.family_id)}>
                End
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function SecretsSettings() {
  const qc = useQueryClient();
  const secrets = useQuery({ queryKey: ["secrets"], queryFn: api.secrets, retry: false });
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [kind, setKind] = useState("api_key");
  const refresh = () => qc.invalidateQueries({ queryKey: ["secrets"] });
  const create = useMutation({
    mutationFn: () => api.createSecret({ name, value, kind }),
    onSuccess: () => {
      setName("");
      setValue("");
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: api.deleteSecret, onSuccess: refresh });
  const rotate = useMutation({
    mutationFn: ({ id, v }: { id: string; v: string }) => api.rotateSecret(id, v),
    onSuccess: refresh,
  });
  return (
    <Card>
      <h2 className="mb-1 text-sm font-semibold">Encrypted secrets</h2>
      <p className="mb-4 text-xs text-zinc-500">
        Stored encrypted with the server's vault key. Values are write-only: they are never shown again, never sent
        to the browser and never put in an agent's prompt. Tools read them on the server when they run.
      </p>
      <ErrorNote error={secrets.error} />
      <form
        className="mb-4 grid gap-2 md:grid-cols-4"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <Input aria-label="Secret name" placeholder="name, e.g. gmail.oauth" value={name} onChange={(e) => setName(e.target.value)} />
        <Input
          aria-label="Secret value"
          type="password"
          autoComplete="off"
          placeholder="value"
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <Select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="api_key">API key</option>
          <option value="oauth_token">OAuth token</option>
          <option value="password">Password</option>
          <option value="other">Other</option>
        </Select>
        <Button type="submit" disabled={!name || !value || create.isPending}>
          <KeyRound size={14} /> Save secret
        </Button>
      </form>
      <ErrorNote error={create.error || remove.error || rotate.error} />
      {secrets.data?.length === 0 && <Empty>No secrets stored.</Empty>}
      <ul className="divide-y divide-zinc-800 text-sm">
        {secrets.data?.map((s) => (
          <li key={s.id} className="flex items-center gap-3 py-2">
            <div className="flex-1">
              <span className="font-mono">{s.name}</span> <Badge>{s.kind}</Badge>
              <div className="text-xs text-zinc-500">
                updated {when(s.updated_at)} · last used {when(s.last_used_at)}
              </div>
            </div>
            <Button
              variant="ghost"
              onClick={() => {
                const v = prompt(`New value for ${s.name}`);
                if (v) rotate.mutate({ id: s.id, v });
              }}
            >
              Replace
            </Button>
            <Button variant="danger" onClick={() => confirm(`Delete ${s.name}?`) && remove.mutate(s.id)}>
              <Trash2 size={14} />
            </Button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function ToolsSettings() {
  const tools = useQuery({ queryKey: ["tools"], queryFn: api.tools });
  const calls = useQuery({ queryKey: ["tool-calls"], queryFn: () => api.toolCalls() });
  return (
    <div className="space-y-6">
      <Card>
        <h2 className="mb-3 text-sm font-semibold">Tool registry</h2>
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-zinc-500">
            <tr>
              <th className="py-1">Tool</th>
              <th>Permission</th>
              <th>Approval</th>
              <th className="text-right">Limit / min</th>
            </tr>
          </thead>
          <tbody>
            {tools.data?.map((t) => (
              <tr key={t.name} className="border-t border-zinc-800 align-top">
                <td className="py-2 pr-2">
                  <div className="font-mono text-xs">{t.name}</div>
                  <div className="text-xs text-zinc-400">{t.description}</div>
                </td>
                <td>
                  <Badge tone={t.permission === "external" ? "red" : t.permission === "write" ? "amber" : "green"}>
                    {t.permission}
                  </Badge>
                </td>
                <td className="text-xs text-zinc-400">
                  {t.always_needs_approval ? "always" : t.permission === "write" ? "if the agent requires it" : "no"}
                </td>
                <td className="text-right tabular-nums">{t.rate_limit_per_minute}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card>
        <h2 className="mb-3 text-sm font-semibold">Recent tool calls</h2>
        {calls.data?.length === 0 && <p className="text-sm text-zinc-500">No tool calls yet.</p>}
        <ul className="space-y-1 font-mono text-xs">
          {calls.data?.map((c) => (
            <li key={c.id} className={c.status === "denied" || c.status === "failed" ? "text-red-300" : "text-zinc-300"}>
              <span className="text-zinc-600">{new Date(c.created_at).toLocaleString()}</span> {c.tool} {c.status}
              {c.duration_ms != null && ` ${c.duration_ms}ms`} {c.error ?? ""}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

function AuditSettings() {
  const { user } = useAuth();
  const [all, setAll] = useState(false);
  const audit = useQuery({ queryKey: ["audit", all], queryFn: () => api.audit(all) });
  return (
    <Card>
      <div className="mb-3 flex items-center">
        <h2 className="mr-auto text-sm font-semibold">Audit log</h2>
        {user?.role === "admin" && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> All users
          </label>
        )}
      </div>
      <ErrorNote error={audit.error} />
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-zinc-500">
          <tr>
            <th className="py-1">When</th>
            <th>Action</th>
            <th>Outcome</th>
            <th>Target</th>
            <th>Address</th>
          </tr>
        </thead>
        <tbody>
          {audit.data?.map((a) => (
            <tr key={a.id} className="border-t border-zinc-800">
              <td className="py-1.5 text-xs text-zinc-500">{when(a.created_at)}</td>
              <td className="font-mono text-xs">{a.action}</td>
              <td>
                <Badge tone={a.outcome === "success" ? "green" : a.outcome === "denied" ? "red" : "zinc"}>{a.outcome}</Badge>
              </td>
              <td className="text-xs text-zinc-400">{a.target_type ? `${a.target_type} ${a.target_id ?? ""}` : ""}</td>
              <td className="text-xs text-zinc-500">{a.ip ?? ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function EmergencySettings() {
  const qc = useQueryClient();
  const { user } = useAuth();
  const status = useQuery({ queryKey: ["control-status"], queryFn: api.controlStatus });
  const [reason, setReason] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: ["control-status"] });
  const halt = useMutation({ mutationFn: (on: boolean) => api.globalHalt(on, reason || undefined), onSuccess: refresh });
  const s = status.data;
  return (
    <Card>
      <h2 className="mb-2 text-sm font-semibold">Emergency stop</h2>
      <p className="mb-4 text-sm text-zinc-400">
        "Stop all agents" in the sidebar cancels your open runs and pending approvals and blocks new model and tool
        calls until you resume.
        {user?.role === "admin" && " As an admin you can also halt every user's agents on this installation."}
      </p>
      {s && (
        <div className="mb-4 space-y-1 text-sm">
          <div>
            Your agents: {s.agents_halted ? <Badge tone="red">stopped</Badge> : <Badge tone="green">running</Badge>}
            {s.halt_reason && <span className="ml-2 text-zinc-400">{s.halt_reason}</span>}
          </div>
          <div>
            Installation:{" "}
            {s.global_halt ? <Badge tone="red">halted for everyone</Badge> : <Badge tone="green">normal</Badge>}
            {s.global_halt_reason && <span className="ml-2 text-zinc-400">{s.global_halt_reason}</span>}
          </div>
        </div>
      )}
      {user?.role === "admin" && (
        <div className="flex flex-wrap items-center gap-2">
          <Input aria-label="Reason" className="max-w-sm" placeholder="Reason (shown to users)" value={reason} onChange={(e) => setReason(e.target.value)} />
          {s?.global_halt ? (
            <Button variant="ghost" onClick={() => halt.mutate(false)}>
              Lift the halt
            </Button>
          ) : (
            <Button
              variant="danger"
              onClick={() => confirm("Halt every user's agents and cancel all open runs?") && halt.mutate(true)}
            >
              Halt all users
            </Button>
          )}
        </div>
      )}
      <ErrorNote error={halt.error} />
    </Card>
  );
}

export function SettingsPage() {
  const [tab, setTab] = useState<Tab>("Routing & alerts");
  return (
    <>
      <PageHeader title="Settings" subtitle="Routing, security and the controls that keep agents in check." />
      <div className="mb-6 flex flex-wrap gap-1" role="tablist">
        {TABS.map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={clsx(
              "rounded-lg px-3 py-1.5 text-sm",
              tab === t ? "bg-zinc-800 text-white" : "text-zinc-400 hover:bg-zinc-900",
            )}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "Routing & alerts" && <RoutingSettings />}
      {tab === "Sign-in sessions" && <SessionsSettings />}
      {tab === "Secrets" && <SecretsSettings />}
      {tab === "Tools" && <ToolsSettings />}
      {tab === "Audit log" && <AuditSettings />}
      {tab === "Emergency stop" && <EmergencySettings />}
    </>
  );
}
