import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { Badge, Card, Empty, ErrorNote, PageHeader, StatusBadge, usd, when } from "../components/ui";

export function ExecutionsPage() {
  const executions = useQuery({ queryKey: ["executions", "all"], queryFn: () => api.executions() });
  const agents = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const names = new Map(agents.data?.map((a) => [a.id, a.name]));
  return (
    <>
      <PageHeader title="Executions" subtitle="Every agent run, with its model, tokens and cost." />
      <ErrorNote error={executions.error} />
      {executions.data?.length === 0 ? (
        <Empty>No executions yet.</Empty>
      ) : (
        <Card className="overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase text-zinc-500">
              <tr className="border-b border-zinc-800">
                <th className="px-5 py-3">When</th>
                <th className="px-5 py-3">Agent</th>
                <th className="px-5 py-3">Status</th>
                <th className="px-5 py-3">Model</th>
                <th className="px-5 py-3">Tokens</th>
                <th className="px-5 py-3">Cost</th>
              </tr>
            </thead>
            <tbody>
              {executions.data?.map((ex) => (
                <tr key={ex.id} className="border-b border-zinc-900">
                  <td className="px-5 py-3 text-zinc-400">{when(ex.created_at)}</td>
                  <td className="px-5 py-3">
                    <Link className="text-indigo-300 hover:underline" to={`/agents/${ex.agent_id}`}>
                      {names.get(ex.agent_id) ?? "agent"}
                    </Link>
                  </td>
                  <td className="px-5 py-3"><StatusBadge status={ex.status} /></td>
                  <td className="px-5 py-3 font-mono text-xs">
                    {ex.model_used ?? "-"} {ex.is_demo_output && <Badge tone="amber">demo</Badge>}
                  </td>
                  <td className="px-5 py-3 tabular-nums">{ex.prompt_tokens + ex.completion_tokens}</td>
                  <td className="px-5 py-3 tabular-nums">{usd(ex.cost_usd, 6)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </>
  );
}
