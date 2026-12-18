import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { Button, Card, Empty, ErrorNote, Input, PageHeader, StatusBadge, Textarea, usd, when } from "../components/ui";

export function WorkflowsPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [objective, setObjective] = useState("");
  const [budget, setBudget] = useState("0.50");
  const workflows = useQuery({ queryKey: ["workflows"], queryFn: api.workflows });
  const templates = useQuery({ queryKey: ["workflow-templates"], queryFn: api.workflowTemplates });
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => api.runs(), refetchInterval: 3000 });

  const orchestrate = useMutation({
    mutationFn: () => api.orchestrate(objective, budget),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["workflows"] });
      navigate(`/runs/${res.run.id}`);
    },
  });
  const install = useMutation({
    mutationFn: (key: string) => api.installWorkflowTemplate(key),
    onSuccess: (wf) => {
      qc.invalidateQueries({ queryKey: ["workflows"] });
      qc.invalidateQueries({ queryKey: ["agents"] });
      navigate(`/workflows/${wf.id}`);
    },
  });

  return (
    <>
      <PageHeader title="Workflows" subtitle="Multi-agent workflows run by the orchestrator on the task queue." />

      <Card className="mb-6">
        <h2 className="mb-1 flex items-center gap-2 text-sm font-semibold">
          <Sparkles size={14} /> Give the orchestrator an objective
        </h2>
        <p className="mb-3 text-xs text-zinc-500">
          It plans steps using your active agents, saves the plan as a workflow and queues a run. Plans that
          send, publish or spend are not created.
        </p>
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            orchestrate.mutate();
          }}
        >
          <Textarea
            aria-label="Objective"
            rows={3}
            value={objective}
            onChange={(e) => setObjective(e.target.value)}
            placeholder="e.g. Compare pgvector with a dedicated vector database for 10M embeddings and recommend one."
          />
          <div className="flex items-end gap-3">
            <label className="text-sm">
              <span className="mb-1 block text-xs text-zinc-400">Run budget (USD)</span>
              <Input className="w-28" value={budget} onChange={(e) => setBudget(e.target.value)} inputMode="decimal" />
            </label>
            <Button type="submit" disabled={objective.trim().length < 3 || orchestrate.isPending}>
              {orchestrate.isPending ? "Planning..." : "Plan and run"}
            </Button>
          </div>
          <ErrorNote error={orchestrate.error} />
        </form>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="mb-3 text-sm font-semibold">Your workflows</h2>
          {workflows.data?.length === 0 && <Empty>No workflows yet. Install a template or give an objective.</Empty>}
          <ul className="divide-y divide-zinc-800">
            {workflows.data?.map((w) => (
              <li key={w.id} className="py-2">
                <Link to={`/workflows/${w.id}`} className="text-sm text-zinc-100 hover:text-indigo-300">
                  {w.name}
                </Link>
                <div className="text-xs text-zinc-500">
                  {w.definition.steps.length} steps · budget {usd(w.budget_limit_usd, 2)} per run · {w.source}
                </div>
              </li>
            ))}
          </ul>
        </Card>

        <Card>
          <h2 className="mb-3 text-sm font-semibold">Templates</h2>
          <ul className="space-y-3">
            {templates.data?.map((t) => (
              <li key={t.key} className="rounded-lg border border-zinc-800 p-3">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="text-sm font-medium">{t.name}</div>
                    <p className="mt-1 text-xs text-zinc-400">{t.description}</p>
                  </div>
                  <Button variant="ghost" onClick={() => install.mutate(t.key)} disabled={install.isPending}>
                    Install
                  </Button>
                </div>
              </li>
            ))}
          </ul>
          <ErrorNote error={install.error} />
        </Card>
      </div>

      <Card className="mt-6">
        <h2 className="mb-3 text-sm font-semibold">Recent runs</h2>
        {runs.data?.length === 0 && <Empty>No runs yet.</Empty>}
        <ul className="divide-y divide-zinc-800">
          {runs.data?.map((r) => (
            <li key={r.id} className="flex items-center gap-3 py-2 text-sm">
              <StatusBadge status={r.status} />
              <Link to={`/runs/${r.id}`} className="truncate text-zinc-200 hover:text-indigo-300">
                {r.objective.slice(0, 100)}
              </Link>
              {r.is_demo_output && <span className="text-xs text-amber-300">demo</span>}
              <span className="ml-auto shrink-0 text-xs text-zinc-500">
                {usd(r.cost_usd)} · {when(r.created_at)}
              </span>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}
