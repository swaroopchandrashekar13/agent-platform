import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { Badge, Card, ErrorNote, PageHeader, Stat, usd } from "../components/ui";

export function OverviewPage() {
  const { data, error, isLoading } = useQuery({ queryKey: ["overview"], queryFn: api.overview });
  if (isLoading) return <p className="text-sm text-zinc-500">Loading...</p>;
  if (error || !data) return <ErrorNote error={error} />;
  const ex = data.executions;
  return (
    <>
      <PageHeader title="Overview" subtitle="Live figures from your workspace." />
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Agents" value={data.agents_total} hint={`${data.agents_active} active`} />
        <Stat label="Completed tasks" value={ex.succeeded} />
        <Stat label="Failed tasks" value={ex.failed} hint={`${ex.paused_budget} paused by budget`} />
        <Stat label="Spend this month" value={usd(data.spend_month_usd)} hint={`${usd(data.spend_today_usd)} today`} />
      </div>
      <Card className="mt-6">
        <h2 className="mb-3 text-sm font-semibold">Model providers</h2>
        <ul className="divide-y divide-zinc-800 text-sm">
          {data.providers.map((p) => (
            <li key={p.provider} className="flex items-center justify-between py-2">
              <span className="font-mono">{p.provider}</span>
              <span className="flex items-center gap-2">
                {p.provider === "demo" && <span className="text-xs text-zinc-500">offline placeholder, not an AI model</span>}
                {!p.configured ? (
                  <Badge>not configured</Badge>
                ) : p.reachable === false ? (
                  <Badge tone="red">unreachable</Badge>
                ) : (
                  <Badge tone="green">{p.reachable ? `reachable · ${p.models?.length ?? 0} models` : "configured"}</Badge>
                )}
              </span>
            </li>
          ))}
        </ul>
      </Card>
    </>
  );
}
