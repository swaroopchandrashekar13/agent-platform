import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, RotateCcw, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { RunEvent } from "../api/types";
import { StepGraph } from "../components/StepGraph";
import { Badge, Button, Card, ErrorNote, PageHeader, StatusBadge, usd, when } from "../components/ui";

const ACTIVE = new Set(["queued", "running", "awaiting_approval", "paused"]);
const CANCELLABLE = new Set(["queued", "running", "awaiting_approval", "paused", "paused_budget"]);
const PAUSABLE = new Set(["queued", "running"]);
const RESUMABLE = new Set(["failed", "paused_budget", "cancelled", "paused"]);

/** Polls the run and appends new log events using the `after` cursor. */
export function useRunEvents(runId: string, active: boolean) {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const cursor = useRef(0);
  useEffect(() => {
    cursor.current = 0;
    setEvents([]);
  }, [runId]);
  useQuery({
    queryKey: ["run-events", runId],
    queryFn: async () => {
      const fresh = await api.runEvents(runId, cursor.current);
      if (fresh.length) {
        cursor.current = fresh[fresh.length - 1].id;
        setEvents((prev) => [...prev, ...fresh]);
      }
      return fresh.length;
    },
    refetchInterval: active ? 1500 : false,
  });
  return events;
}

export function WorkflowRunPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const run = useQuery({
    queryKey: ["run", id],
    queryFn: () => api.run(id),
    refetchInterval: (q) => (q.state.data && !ACTIVE.has(q.state.data.status) ? false : 1500),
  });
  const active = !run.data || ACTIVE.has(run.data.status);
  const events = useRunEvents(id, active);
  const messages = useQuery({
    queryKey: ["run-messages", id],
    queryFn: () => api.runMessages(id),
    refetchInterval: active ? 3000 : false,
  });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const refresh = () => qc.invalidateQueries({ queryKey: ["run", id] });
  const cancel = useMutation({ mutationFn: () => api.cancelRun(id), onSuccess: refresh });
  const resume = useMutation({ mutationFn: () => api.resumeRun(id), onSuccess: refresh });
  const pause = useMutation({ mutationFn: () => api.pauseRun(id), onSuccess: refresh });

  if (run.isLoading) return <p className="text-sm text-zinc-500">Loading...</p>;
  if (run.error || !run.data) return <ErrorNote error={run.error} />;
  const r = run.data;
  const names = Object.fromEntries((agents.data ?? []).map((a) => [a.id, a.name]));
  const stepRun = r.steps.find((s) => s.step_key === selected);

  return (
    <>
      <PageHeader
        title={r.workflow_name}
        subtitle={r.objective}
        actions={
          <div className="flex gap-2">
            {PAUSABLE.has(r.status) && (
              <Button variant="ghost" onClick={() => pause.mutate()} disabled={r.pause_requested}>
                <Pause size={14} /> {r.pause_requested ? "Pausing..." : "Pause"}
              </Button>
            )}
            {CANCELLABLE.has(r.status) && (
              <Button variant="danger" onClick={() => cancel.mutate()} disabled={r.cancel_requested}>
                <Square size={14} /> {r.cancel_requested ? "Stopping..." : "Cancel"}
              </Button>
            )}
            {RESUMABLE.has(r.status) && (
              <Button variant="ghost" onClick={() => resume.mutate()}>
                <RotateCcw size={14} /> Resume
              </Button>
            )}
          </div>
        }
      />
      <ErrorNote error={cancel.error || resume.error || pause.error} />
      {r.status === "awaiting_approval" && (
        <div className="mb-4 rounded-lg border border-amber-900 bg-amber-950/40 px-3 py-2 text-sm text-amber-200">
          This run is waiting for your decision.{" "}
          <Link to="/approvals" className="underline">
            Review it on the Approvals page
          </Link>
          .
        </div>
      )}
      <div className="mb-4 flex flex-wrap items-center gap-3 text-sm text-zinc-400">
        <StatusBadge status={r.status} />
        {r.is_demo_output && <Badge tone="amber">contains demo output</Badge>}
        <span>
          spent {usd(r.spent_so_far_usd)} of {usd(r.budget_limit_usd, 2)}
        </span>
        <span>
          {r.prompt_tokens + r.completion_tokens} tokens
        </span>
        <span>started {when(r.started_at)}</span>
        {r.claims > 1 && <Badge tone="amber">recovered by another worker</Badge>}
        <Link to={`/workflows/${r.workflow_id}`} className="text-indigo-300 hover:underline">
          workflow
        </Link>
      </div>
      {r.error && (
        <div className="mb-4">
          <ErrorNote error={r.error} />
        </div>
      )}

      <Card className="mb-6">
        <h2 className="mb-3 text-sm font-semibold">Steps</h2>
        <StepGraph
          definition={r.definition}
          steps={r.steps}
          agentNames={names}
          selected={selected}
          onSelect={setSelected}
        />
        {stepRun && (
          <div className="mt-4 space-y-2 rounded-lg border border-zinc-800 p-3 text-sm">
            <div className="flex items-center gap-2">
              <span className="font-mono text-xs text-zinc-400">{stepRun.step_key}</span>
              <StatusBadge status={stepRun.status} />
              <span className="text-xs text-zinc-500">
                {stepRun.attempts} attempt(s) · {usd(stepRun.cost_usd)}
              </span>
            </div>
            {stepRun.error && <ErrorNote error={stepRun.error} />}
            {stepRun.verification.checks && (
              <ul className="text-xs text-zinc-400">
                {stepRun.verification.checks.map((c) => (
                  <li key={c.check}>
                    {c.passed ? "✓" : "✗"} {c.check} {c.note ? `(${c.note})` : ""}
                  </li>
                ))}
              </ul>
            )}
            {stepRun.output && (
              <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded bg-zinc-950 p-3 text-xs text-zinc-200">
                {stepRun.output}
              </pre>
            )}
          </div>
        )}
      </Card>

      {r.output && (
        <Card className="mb-6">
          <h2 className="mb-3 text-sm font-semibold">Final output</h2>
          <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap text-sm text-zinc-200">{r.output}</pre>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="mb-3 text-sm font-semibold">Execution log</h2>
          <ol className="max-h-[28rem] space-y-1 overflow-auto font-mono text-xs" aria-label="Execution log">
            {events.map((e) => (
              <li
                key={e.id}
                className={e.level === "error" ? "text-red-300" : e.level === "warning" ? "text-amber-300" : "text-zinc-300"}
              >
                <span className="text-zinc-600">{new Date(e.created_at).toLocaleTimeString()}</span> {e.event}
                {e.step_key ? ` [${e.step_key}]` : ""} {e.message}
              </li>
            ))}
          </ol>
        </Card>
        <Card>
          <h2 className="mb-3 text-sm font-semibold">Agent messages</h2>
          <ul className="max-h-[28rem] space-y-2 overflow-auto text-xs">
            {messages.data?.map((m) => (
              <li key={m.id} className="rounded border border-zinc-800 p-2">
                <div className="mb-1 text-zinc-500">
                  {m.kind}: {m.from_step ?? "orchestrator"} → {m.to_step ?? "all"}
                </div>
                <div className="line-clamp-4 whitespace-pre-wrap text-zinc-300">{m.content}</div>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}
