import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { AgentForm } from "../components/AgentForm";
import { Button, Card, Empty, ErrorNote, PageHeader, StatusBadge, usd } from "../components/ui";

export function AgentsPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const templates = useQuery({ queryKey: ["templates"], queryFn: api.templates });
  const install = useMutation({
    mutationFn: api.installTemplate,
    onSuccess: (agent) => {
      qc.invalidateQueries({ queryKey: ["agents"] });
      navigate(`/agents/${agent.id}`);
    },
  });

  return (
    <>
      <PageHeader
        title="Agents"
        subtitle="Your AI employees. Each has its own instructions, model and budget."
        actions={
          <Button onClick={() => setCreating((c) => !c)}>
            <Plus size={16} /> {creating ? "Cancel" : "New agent"}
          </Button>
        }
      />
      {creating && (
        <Card className="mb-6">
          <AgentForm
            submitLabel="Create agent"
            onSubmit={async (values) => {
              const agent = await api.createAgent(values);
              qc.invalidateQueries({ queryKey: ["agents"] });
              navigate(`/agents/${agent.id}`);
            }}
          />
        </Card>
      )}

      <Card className="mb-6">
        <h2 className="mb-3 text-sm font-semibold">Agent templates</h2>
        <ErrorNote error={install.error} />
        <div className="grid gap-3 md:grid-cols-2">
          {templates.data?.map((t) => (
            <div key={t.key} className="rounded-lg border border-zinc-800 p-4">
              <div className="font-medium">{t.name}</div>
              <div className="text-xs text-zinc-500">{t.department} · {t.role}</div>
              <p className="mt-2 text-sm text-zinc-400">{t.description}</p>
              <Button variant="ghost" className="mt-3" disabled={install.isPending} onClick={() => install.mutate(t.key)}>
                Add to my workforce
              </Button>
            </div>
          ))}
        </div>
      </Card>

      <ErrorNote error={agents.error} />
      {agents.data && agents.data.length === 0 ? (
        <Empty>No agents yet. Add one from a template or create your own.</Empty>
      ) : (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase text-zinc-500">
              <tr className="border-b border-zinc-800">
                <th className="px-5 py-3">Agent</th>
                <th className="px-5 py-3">Department</th>
                <th className="px-5 py-3">Model</th>
                <th className="px-5 py-3">Budget / month</th>
                <th className="px-5 py-3">Status</th>
              </tr>
            </thead>
            <tbody>
              {agents.data?.map((a) => (
                <tr key={a.id} className="border-b border-zinc-900 hover:bg-zinc-900/60">
                  <td className="px-5 py-3">
                    <Link to={`/agents/${a.id}`} className="font-medium text-indigo-300 hover:underline">{a.name}</Link>
                    <div className="text-xs text-zinc-500">{a.role}</div>
                  </td>
                  <td className="px-5 py-3 text-zinc-400">{a.department}</td>
                  <td className="px-5 py-3 font-mono text-xs">{a.model}</td>
                  <td className="px-5 py-3 tabular-nums">{usd(a.budget_limit_usd, 2)}</td>
                  <td className="px-5 py-3"><StatusBadge status={a.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </>
  );
}
