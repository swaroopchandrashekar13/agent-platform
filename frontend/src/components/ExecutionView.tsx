import type { Execution } from "../api/types";
import { Badge, StatusBadge, usd, when } from "./ui";

export function ExecutionView({ execution: ex }: { execution: Execution }) {
  return (
    <div className="space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={ex.status} />
        {ex.is_demo_output && <Badge tone="amber">Demo output, not from an AI model</Badge>}
        {ex.model_used && <span className="font-mono text-xs text-zinc-400">{ex.model_used}</span>}
        <span className="text-xs text-zinc-500">
          {ex.prompt_tokens} in / {ex.completion_tokens} out tokens · {usd(ex.cost_usd, 6)} · {when(ex.completed_at)}
        </span>
      </div>
      {ex.output && (
        <pre className="whitespace-pre-wrap rounded-lg border border-zinc-800 bg-zinc-950 p-4 font-sans text-zinc-200">
          {ex.output}
        </pre>
      )}
      {ex.error && (
        <div role="alert" className="rounded-lg border border-red-900 bg-red-950/40 p-3 text-red-300">
          {ex.error}
        </div>
      )}
      {ex.gateway_trace.length > 0 && (
        <details className="text-xs text-zinc-400">
          <summary className="cursor-pointer select-none">Model gateway trace ({ex.gateway_trace.length} attempts)</summary>
          <ul className="mt-2 space-y-1 font-mono">
            {ex.gateway_trace.map((a, i) => (
              <li key={i}>
                {a.model} → {a.outcome}
                {a.latency_ms != null && ` (${a.latency_ms} ms)`}
                {a.detail && <span className="text-zinc-500"> · {a.detail}</span>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
