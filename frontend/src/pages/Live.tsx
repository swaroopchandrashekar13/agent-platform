import { useMutation } from "@tanstack/react-query";
import { Pause, Square } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { useLiveFeed } from "../api/live";
import { Badge, Button, Card, Empty, ErrorNote, PageHeader, Select, StatusBadge, usd } from "../components/ui";

const OPEN = new Set(["queued", "running", "awaiting_approval", "paused", "paused_budget"]);

export function LivePage() {
  const [runFilter, setRunFilter] = useState<string>("");
  const [level, setLevel] = useState<string>("all");
  const live = useLiveFeed(runFilter || null);
  const pause = useMutation({ mutationFn: api.pauseRun });
  const cancel = useMutation({ mutationFn: api.cancelRun });

  const events = useMemo(() => {
    const list = level === "all" ? live.events : live.events.filter((e) => e.level === level);
    return [...list].reverse();
  }, [live.events, level]);
  const open = live.runs.filter((r) => OPEN.has(r.status));
  const recent = live.runs.filter((r) => !OPEN.has(r.status));

  return (
    <>
      <PageHeader
        title="Live execution"
        subtitle="Runs and their execution log as they happen, streamed from the server."
        actions={
          <Badge tone={live.connected ? "green" : "amber"}>{live.connected ? "connected" : "reconnecting..."}</Badge>
        }
      />
      <ErrorNote error={pause.error || cancel.error} />
      <div className="grid gap-6 xl:grid-cols-5">
        <Card className="xl:col-span-2">
          <h2 className="mb-3 text-sm font-semibold">Open runs ({open.length})</h2>
          {open.length === 0 ? (
            <Empty>Nothing is running. Start a workflow and it shows up here.</Empty>
          ) : (
            <ul className="space-y-2">
              {open.map((r) => (
                <li key={r.id} className="rounded-lg border border-zinc-800 p-3 text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <Link to={`/runs/${r.id}`} className="truncate font-medium text-indigo-300 hover:underline">
                      {r.workflow ?? "Workflow run"}
                    </Link>
                    <StatusBadge status={r.status} />
                  </div>
                  <div className="mt-1 line-clamp-2 text-xs text-zinc-400">{r.objective}</div>
                  <div className="mt-2 flex items-center gap-2 text-xs text-zinc-500">
                    <span>{usd(r.cost_usd)}</span>
                    {r.worker_id && <span className="truncate">worker {r.worker_id}</span>}
                    <span className="ml-auto flex gap-1">
                      {r.status === "awaiting_approval" && (
                        <Link to="/approvals" className="text-amber-300 hover:underline">
                          review
                        </Link>
                      )}
                      {(r.status === "running" || r.status === "queued") && (
                        <Button variant="ghost" className="px-2 py-0.5" onClick={() => pause.mutate(r.id)}>
                          <Pause size={12} /> Pause
                        </Button>
                      )}
                      <Button variant="danger" className="px-2 py-0.5" onClick={() => cancel.mutate(r.id)}>
                        <Square size={12} /> Cancel
                      </Button>
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {recent.length > 0 && (
            <>
              <h3 className="mb-2 mt-5 text-xs uppercase tracking-wide text-zinc-500">Ended in the last 15 minutes</h3>
              <ul className="space-y-1 text-sm">
                {recent.map((r) => (
                  <li key={r.id} className="flex items-center justify-between gap-2">
                    <Link to={`/runs/${r.id}`} className="truncate text-zinc-300 hover:underline">
                      {r.workflow ?? "Workflow run"}
                    </Link>
                    <StatusBadge status={r.status} />
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>
        <Card className="xl:col-span-3">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <h2 className="mr-auto text-sm font-semibold">Execution log</h2>
            <Select aria-label="Filter by run" className="w-56" value={runFilter} onChange={(e) => setRunFilter(e.target.value)}>
              <option value="">All runs</option>
              {live.runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.workflow ?? r.id.slice(0, 8)} ({r.status})
                </option>
              ))}
            </Select>
            <Select aria-label="Filter by level" className="w-32" value={level} onChange={(e) => setLevel(e.target.value)}>
              <option value="all">All levels</option>
              <option value="info">Info</option>
              <option value="warning">Warnings</option>
              <option value="error">Errors</option>
            </Select>
          </div>
          {events.length === 0 ? (
            <Empty>No events yet.</Empty>
          ) : (
            <ol className="max-h-[40rem] space-y-1 overflow-auto font-mono text-xs" aria-label="Live execution log">
              {events.map((e) => (
                <li
                  key={e.id}
                  className={
                    e.level === "error" ? "text-red-300" : e.level === "warning" ? "text-amber-300" : "text-zinc-300"
                  }
                >
                  <span className="text-zinc-600">{new Date(e.created_at).toLocaleTimeString()}</span>{" "}
                  <Link to={`/runs/${e.run_id}`} className="text-zinc-500 hover:underline">
                    {e.workflow ?? "run"}
                  </Link>{" "}
                  {e.event}
                  {e.step_key ? ` [${e.step_key}]` : ""} {e.message}
                </li>
              ))}
            </ol>
          )}
        </Card>
      </div>
    </>
  );
}
