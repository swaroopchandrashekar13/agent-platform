import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Play, Trash2 } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Execution } from "../api/types";
import { AgentForm } from "../components/AgentForm";
import { ExecutionView } from "../components/ExecutionView";
import { Button, Card, Empty, ErrorNote, PageHeader, StatusBadge, Textarea, usd, when } from "../components/ui";

export function AgentDetailPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [input, setInput] = useState("");
  const [last, setLast] = useState<Execution | null>(null);
  const [editing, setEditing] = useState(false);

  const agent = useQuery({ queryKey: ["agent", id], queryFn: () => api.agent(id) });
  const history = useQuery({ queryKey: ["executions", id], queryFn: () => api.executions(id) });

  const run = useMutation({
    mutationFn: () => api.runAgent(id, input),
    onSuccess: (ex) => {
      setLast(ex);
      qc.invalidateQueries({ queryKey: ["executions"] });
      qc.invalidateQueries({ queryKey: ["overview"] });
    },
  });
  const clone = useMutation({
    mutationFn: () => api.cloneAgent(id),
    onSuccess: (a) => {
      qc.invalidateQueries({ queryKey: ["agents"] });
      navigate(`/agents/${a.id}`);
    },
  });
  const remove = useMutation({
    mutationFn: () => api.deleteAgent(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["agents"] });
      navigate("/agents");
    },
  });

  if (agent.isLoading) return <p className="text-sm text-zinc-500">Loading...</p>;
  if (agent.error || !agent.data) return <ErrorNote error={agent.error} />;
  const a = agent.data;

  return (
    <>
      <PageHeader
        title={a.name}
        subtitle={`${a.role} · ${a.department}`}
        actions={
          <div className="flex gap-2">
            <Button variant="ghost" onClick={() => setEditing((e) => !e)}>{editing ? "Close editor" : "Edit"}</Button>
            <Button variant="ghost" onClick={() => clone.mutate()}><Copy size={14} /> Clone</Button>
            <Button
              variant="danger"
              onClick={() => {
                if (confirm(`Delete ${a.name}? Its execution history is deleted too.`)) remove.mutate();
              }}
            >
              <Trash2 size={14} /> Delete
            </Button>
          </div>
        }
      />
      <div className="mb-4 flex flex-wrap gap-3 text-sm text-zinc-400">
        <StatusBadge status={a.status} />
        <span>model <span className="font-mono text-zinc-200">{a.model}</span></span>
        <span>task <span className="text-zinc-200">{a.task_type}</span></span>
        <span>budget <span className="text-zinc-200">{usd(a.budget_limit_usd, 2)}/month</span></span>
      </div>

      {editing && (
        <Card className="mb-6">
          <AgentForm
            key={a.updated_at}
            initial={a}
            submitLabel="Save changes"
            onSubmit={async (values) => {
              await api.updateAgent(a.id, values);
              qc.invalidateQueries({ queryKey: ["agent", id] });
              qc.invalidateQueries({ queryKey: ["agents"] });
              setEditing(false);
            }}
          />
        </Card>
      )}

      <Card className="mb-6">
        <h2 className="mb-3 text-sm font-semibold">Give this agent a task</h2>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            run.mutate();
          }}
          className="space-y-3"
        >
          <Textarea
            aria-label="Task input"
            rows={5}
            placeholder="Describe the task, or paste material for the agent to work on."
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
          <Button type="submit" disabled={!input.trim() || run.isPending || a.status !== "active"}>
            <Play size={14} /> {run.isPending ? "Running..." : "Run agent"}
          </Button>
          {a.status !== "active" && <p className="text-xs text-zinc-500">Activate the agent to run it.</p>}
        </form>
        <div className="mt-4 space-y-3">
          <ErrorNote error={run.error} />
          {last && <ExecutionView execution={last} />}
        </div>
      </Card>

      <Card>
        <h2 className="mb-3 text-sm font-semibold">Execution history</h2>
        {history.data?.length === 0 && <Empty>No runs yet.</Empty>}
        <ul className="divide-y divide-zinc-800">
          {history.data?.map((ex) => (
            <li key={ex.id} className="py-3">
              <details>
                <summary className="flex cursor-pointer items-center gap-3 text-sm">
                  <StatusBadge status={ex.status} />
                  <span className="truncate text-zinc-300">{ex.input.text?.slice(0, 90)}</span>
                  <span className="ml-auto shrink-0 text-xs text-zinc-500">{when(ex.created_at)}</span>
                </summary>
                <div className="mt-3"><ExecutionView execution={ex} /></div>
              </details>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}
