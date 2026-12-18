import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api/client";
import type { CostBucket } from "../api/types";
import { Badge, Card, Empty, ErrorNote, PageHeader, Select, Stat, usd } from "../components/ui";

const forecastTone = { on_track: "green", at_risk: "amber", over_limit: "red", no_spend: "zinc" } as const;

function BucketTable({ title, rows, empty }: { title: string; rows: CostBucket[]; empty: string }) {
  return (
    <Card>
      <h2 className="mb-3 text-sm font-semibold">{title}</h2>
      {rows.length === 0 ? (
        <p className="text-sm text-zinc-500">{empty}</p>
      ) : (
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-zinc-500">
            <tr>
              <th className="py-1">Name</th>
              <th className="text-right">Calls</th>
              <th className="text-right">Tokens</th>
              <th className="text-right">Cost</th>
            </tr>
          </thead>
          <tbody className="tabular-nums">
            {rows.map((r) => (
              <tr key={r.key} className="border-t border-zinc-800">
                <td className="max-w-[14rem] truncate py-1.5 pr-2">{r.label ?? r.key}</td>
                <td className="text-right">{r.calls}</td>
                <td className="text-right">{(r.prompt_tokens + r.completion_tokens).toLocaleString()}</td>
                <td className="text-right">{usd(r.cost_usd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}

export function CostsPage() {
  const [days, setDays] = useState(30);
  const costs = useQuery({ queryKey: ["costs", days], queryFn: () => api.costs(days), refetchInterval: 30_000 });
  const stats = useQuery({ queryKey: ["model-stats"], queryFn: () => api.modelStats(30) });

  if (costs.isLoading) return <p className="text-sm text-zinc-500">Loading...</p>;
  if (costs.error || !costs.data) return <ErrorNote error={costs.error} />;
  const c = costs.data;
  const f = c.forecast;
  const chart = c.by_day.map((d) => ({ day: d.key.slice(5), cost: Number(d.cost_usd), calls: d.calls }));

  return (
    <>
      <PageHeader
        title="Costs"
        subtitle="Every model call is recorded by the gateway. Limits are set on the Models & Budget page."
        actions={
          <Select aria-label="Period" className="w-36" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option>
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
          </Select>
        }
      />
      <div className="mb-6 grid gap-4 md:grid-cols-4">
        <Stat label="Spent today" value={usd(f.spent_today_usd)} hint={`daily limit ${usd(f.daily_limit_usd, 2)}`} />
        <Stat
          label="Spent this month"
          value={usd(f.spent_this_month_usd)}
          hint={`monthly limit ${usd(f.monthly_limit_usd, 2)}`}
        />
        <Stat label="Projected month end" value={usd(f.projected_month_usd, 2)} hint="at the last 7 days' pace" />
        <Stat
          label={`Calls, last ${c.days} days`}
          value={c.total_calls}
          hint={`${c.free_calls} free · ${c.paid_calls} paid · ${c.demo_calls} demo · ${c.failed_calls} failed`}
        />
      </div>
      <Card className="mb-6">
        <div className="flex items-center gap-2 text-sm">
          <Badge tone={forecastTone[f.status]}>{f.status.replaceAll("_", " ")}</Badge>
          <span className="text-zinc-300">{f.note}</span>
          <Link to="/models" className="ml-auto text-xs text-indigo-300 hover:underline">
            change limits
          </Link>
        </div>
      </Card>
      <Card className="mb-6">
        <h2 className="mb-3 text-sm font-semibold">Spend per day (USD)</h2>
        {c.total_calls === 0 ? (
          <Empty>No model calls in this period.</Empty>
        ) : (
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chart}>
                <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                <XAxis dataKey="day" stroke="#71717a" fontSize={11} />
                <YAxis stroke="#71717a" fontSize={11} />
                <Tooltip
                  contentStyle={{ background: "#18181b", border: "1px solid #3f3f46" }}
                  formatter={(v) => `$${Number(v).toFixed(4)}`}
                />
                <Bar dataKey="cost" fill="#818cf8" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </Card>
      <div className="mb-6 grid gap-6 lg:grid-cols-2">
        <BucketTable title="By model" rows={c.by_model} empty="No calls yet." />
        <BucketTable title="By provider" rows={c.by_provider} empty="No calls yet." />
        <BucketTable title="By agent" rows={c.by_agent} empty="No agent calls yet." />
        <BucketTable title="By workflow" rows={c.by_workflow} empty="No workflow runs yet." />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="mb-3 text-sm font-semibold">Agent budgets this month</h2>
          {c.agent_budgets.length === 0 ? (
            <p className="text-sm text-zinc-500">No agents yet.</p>
          ) : (
            <ul className="space-y-3 text-sm">
              {c.agent_budgets.map((a) => (
                <li key={a.agent_id}>
                  <div className="flex justify-between">
                    <span>{a.name}</span>
                    <span className="tabular-nums text-zinc-400">
                      {usd(a.spent_this_month_usd)} / {usd(a.limit_usd, 2)}
                    </span>
                  </div>
                  <div className="mt-1 h-1.5 rounded bg-zinc-800">
                    <div
                      className={a.used_pct >= 80 ? "h-1.5 rounded bg-amber-400" : "h-1.5 rounded bg-indigo-400"}
                      style={{ width: `${Math.min(100, a.used_pct)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card>
          <h2 className="mb-3 text-sm font-semibold">Model health, last 30 days</h2>
          {!stats.data?.length ? (
            <p className="text-sm text-zinc-500">No calls yet.</p>
          ) : (
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-zinc-500">
                <tr>
                  <th className="py-1">Model</th>
                  <th className="text-right">Calls</th>
                  <th className="text-right">Errors</th>
                  <th className="text-right">p50 / p95 ms</th>
                </tr>
              </thead>
              <tbody className="tabular-nums">
                {stats.data.map((s) => (
                  <tr key={s.model} className="border-t border-zinc-800">
                    <td className="py-1.5">
                      {s.model} {s.circuit_open && <Badge tone="red">paused after errors</Badge>}
                    </td>
                    <td className="text-right">{s.calls}</td>
                    <td className="text-right">{(s.error_rate * 100).toFixed(0)}%</td>
                    <td className="text-right">
                      {s.p50_latency_ms ?? "-"} / {s.p95_latency_ms ?? "-"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </>
  );
}
