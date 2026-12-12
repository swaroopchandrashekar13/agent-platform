import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import { StepGraph } from "../components/StepGraph";
import { Button, Card, Empty, ErrorNote, Input, PageHeader, StatusBadge, Textarea, usd, when } from "../components/ui";

export function WorkflowDetailPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [objective, setObjective] = useState("");
  const [budget, setBudget] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const wf = useQuery({ queryKey: ["workflow", id], queryFn: () => api.workflow(id) });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const runs = useQuery({ queryKey: ["runs", id], queryFn: () => api.runs(id), refetchInterval: 3000 });
  const start = useMutation({
    mutationFn: () => api.startRun(id, objective, budget || undefined),
    onSuccess: (run) => navigate(`/runs/${run.id}`),
  });
  const remove = useMutation({
    mutationFn: () => api.deleteWorkflow(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["workflows"] });
      navigate("/workflows");
    },
  });

  if (wf.isLoading) return <p className="text-sm text-zinc-500">Loading...</p>;
  if (wf.error || !wf.data) return <ErrorNote error={wf.error} />;
  const w = wf.data;
  const names = Object.fromEntries((agents.data ?? []).map((a) => [a.id, a.name]));
  const step = w.definition.steps.find((s) => s.key === selected);

  return (
    <>
      <PageHeader
        title={w.name}
        subtitle={w.description}
        actions={
          <Button
            variant="danger"
            onClick={() => {
              if (confirm(`Delete ${w.name} and all its runs?`)) remove.mutate();
            }}
          >
            <Trash2 size={14} /> Delete
          </Button>
        }
      />
      <ErrorNote error={remove.error} />
      <Card className="mb-6">
        <h2 className="mb-3 text-sm font-semibold">Steps</h2>
        <StepGraph definition={w.definition} agentNames={names} selected={selected} onSelect={setSelected} />
        {step && (
          <div className="mt-4 rounded-lg border border-zinc-800 p-3 text-sm">
            <div className="font-medium">{step.title}</div>
            <p className="mt-1 whitespace-pre-wrap text-zinc-400">{step.instructions || "No extra instructions."}</p>
            <div className="mt-2 text-xs text-zinc-500">
              retries {step.max_retries}
              {step.required_sections.length > 0 && ` · must include ${step.required_sections.join(", ")}`}
            </div>
          </div>
        )}
      </Card>

      <Card className="mb-6">
        <h2 className="mb-3 text-sm font-semibold">Run this workflow</h2>
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            start.mutate();
          }}
        >
          <Textarea
            aria-label="Run objective"
            rows={3}
            value={objective}
            onChange={(e) => setObjective(e.target.value)}
            placeholder={w.objective ?? "What should the agents work on?"}
          />
          <div className="flex items-end gap-3">
            <label className="text-sm">
              <span className="mb-1 block text-xs text-zinc-400">Budget (default {usd(w.budget_limit_usd, 2)})</span>
              <Input className="w-28" value={budget} onChange={(e) => setBudget(e.target.value)} inputMode="decimal" />
            </label>
            <Button type="submit" disabled={!objective.trim() || start.isPending}>
              <Play size={14} /> Queue run
            </Button>
          </div>
          <ErrorNote error={start.error} />
        </form>
      </Card>

      <Card>
        <h2 className="mb-3 text-sm font-semibold">Runs</h2>
        {runs.data?.length === 0 && <Empty>No runs yet.</Empty>}
        <ul className="divide-y divide-zinc-800">
          {runs.data?.map((r) => (
            <li key={r.id} className="flex items-center gap-3 py-2 text-sm">
              <StatusBadge status={r.status} />
              <Link to={`/runs/${r.id}`} className="truncate hover:text-indigo-300">
                {r.objective.slice(0, 100)}
              </Link>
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
