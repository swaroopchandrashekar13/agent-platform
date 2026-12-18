import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api/client";
import type { BudgetPolicy } from "../api/types";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Stat, usd } from "../components/ui";

function BudgetForm({ policy, paidGlobal }: { policy: BudgetPolicy; paidGlobal: boolean }) {
  const qc = useQueryClient();
  const [monthly, setMonthly] = useState(policy.monthly_limit_usd);
  const [daily, setDaily] = useState(policy.daily_limit_usd);
  const [maxTokens, setMaxTokens] = useState(policy.max_tokens_per_request);
  const [paid, setPaid] = useState(policy.paid_calls_enabled);
  useEffect(() => {
    setMonthly(policy.monthly_limit_usd);
    setDaily(policy.daily_limit_usd);
    setMaxTokens(policy.max_tokens_per_request);
    setPaid(policy.paid_calls_enabled);
  }, [policy]);

  const save = useMutation({
    mutationFn: () =>
      api.updateBudget({
        monthly_limit_usd: monthly,
        daily_limit_usd: daily,
        max_tokens_per_request: maxTokens,
        paid_calls_enabled: paid,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["budget"] });
      qc.invalidateQueries({ queryKey: ["models"] });
    },
  });

  return (
    <form
      className="grid gap-4 md:grid-cols-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (paid && !policy.paid_calls_enabled &&
            !confirm("Allow paid model calls? Each call is still checked against your daily and monthly limits.")) return;
        save.mutate();
      }}
    >
      <Field label="Monthly limit (USD)" hint="Hard cap. Calls that would cross it are refused.">
        <Input type="number" min="0" step="0.01" value={monthly} onChange={(e) => setMonthly(e.target.value)} />
      </Field>
      <Field label="Daily limit (USD)">
        <Input type="number" min="0" step="0.01" value={daily} onChange={(e) => setDaily(e.target.value)} />
      </Field>
      <Field label="Max output tokens per call">
        <Input type="number" min="1" value={maxTokens} onChange={(e) => setMaxTokens(Number(e.target.value))} />
      </Field>
      <label className="flex items-start gap-3 text-sm md:col-span-3">
        <input type="checkbox" className="mt-1" checked={paid} onChange={(e) => setPaid(e.target.checked)} />
        <span>
          <span className="font-medium">Allow paid model calls</span>
          <span className="block text-xs text-zinc-500">
            Off by default. Paid calls also need the server switch TRACEFORGE_PAID_CALLS_ENABLED, which is
            currently <b>{paidGlobal ? "on" : "off"}</b>.
          </span>
        </span>
      </label>
      <div className="md:col-span-3 flex items-center gap-3">
        <Button type="submit" disabled={save.isPending}>Save budget</Button>
        {save.isSuccess && <span className="text-xs text-emerald-400">Saved</span>}
        <ErrorNote error={save.error} />
      </div>
    </form>
  );
}

export function ModelsPage() {
  const models = useQuery({ queryKey: ["models"], queryFn: api.models });
  const budget = useQuery({ queryKey: ["budget"], queryFn: api.budget });
  const usage = useQuery({ queryKey: ["usage"], queryFn: () => api.usage(30) });
  const b = budget.data;

  return (
    <>
      <PageHeader title="Models & Budget" subtitle="Which models agents may use, and the hard limits on spending." />
      <ErrorNote error={budget.error ?? models.error ?? usage.error} />

      {b && (
        <div className="mb-6 grid gap-4 md:grid-cols-4">
          <Stat label="Spent today" value={usd(b.spent_today_usd)} hint={`${usd(b.remaining_today_usd)} left today`} />
          <Stat label="Spent this month" value={usd(b.spent_this_month_usd)} hint={`${usd(b.remaining_this_month_usd)} left this month`} />
          <Stat label="Month forecast" value={usd(b.projected_month_usd)} hint="Straight-line from spend so far" />
          <Stat label="Paid calls" value={b.policy.paid_calls_enabled && b.paid_calls_enabled_globally ? "Allowed" : "Blocked"} hint="Both switches must be on" />
        </div>
      )}

      {b && (
        <Card className="mb-6">
          <h2 className="mb-4 text-sm font-semibold">Budget policy</h2>
          <BudgetForm policy={b.policy} paidGlobal={b.paid_calls_enabled_globally} />
        </Card>
      )}

      <Card className="mb-6 overflow-x-auto p-0">
        <h2 className="px-5 pt-5 text-sm font-semibold">Model catalog</h2>
        <table className="mt-3 w-full text-sm">
          <thead className="text-left text-xs uppercase text-zinc-500">
            <tr className="border-b border-zinc-800">
              <th className="px-5 py-2">Model</th>
              <th className="px-5 py-2">Tier</th>
              <th className="px-5 py-2">Price in / out per 1M tokens</th>
              <th className="px-5 py-2">Available</th>
            </tr>
          </thead>
          <tbody>
            {models.data?.map((m) => (
              <tr key={m.id} className="border-b border-zinc-900">
                <td className="px-5 py-2">
                  <div className="font-mono text-xs">{m.id}</div>
                  <div className="text-xs text-zinc-500">{m.display_name}</div>
                </td>
                <td className="px-5 py-2 text-zinc-400">{m.tier}</td>
                <td className="px-5 py-2 tabular-nums">
                  {m.is_paid ? `${usd(m.input_per_mtok, 2)} / ${usd(m.output_per_mtok, 2)}` : <Badge tone="green">free</Badge>}
                </td>
                <td className="px-5 py-2">
                  {m.usable_now ? <Badge tone="green">yes</Badge> : <span className="text-xs text-zinc-400">{m.blocked_reason}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card>
        <h2 className="mb-4 text-sm font-semibold">Spend, last 30 days</h2>
        {usage.data && usage.data.total_calls === 0 ? (
          <Empty>No model calls recorded yet.</Empty>
        ) : (
          <>
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={usage.data?.by_day.map((d) => ({ day: d.key, cost: Number(d.cost_usd), calls: d.calls }))}>
                  <CartesianGrid stroke="#27272a" vertical={false} />
                  <XAxis dataKey="day" stroke="#71717a" fontSize={11} />
                  <YAxis stroke="#71717a" fontSize={11} tickFormatter={(v) => `$${v}`} />
                  <Tooltip contentStyle={{ background: "#18181b", border: "1px solid #3f3f46" }} formatter={(v) => usd(Number(v), 6)} />
                  <Bar dataKey="cost" name="Cost" fill="#818cf8" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <table className="mt-4 w-full text-sm">
              <thead className="text-left text-xs uppercase text-zinc-500">
                <tr><th className="py-2">Model</th><th>Calls</th><th>Tokens</th><th>Cost</th></tr>
              </thead>
              <tbody>
                {usage.data?.by_model.map((r) => (
                  <tr key={r.key} className="border-t border-zinc-900">
                    <td className="py-2 font-mono text-xs">{r.key}</td>
                    <td className="tabular-nums">{r.calls}</td>
                    <td className="tabular-nums">{r.prompt_tokens + r.completion_tokens}</td>
                    <td className="tabular-nums">{usd(r.cost_usd, 6)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </Card>
    </>
  );
}
