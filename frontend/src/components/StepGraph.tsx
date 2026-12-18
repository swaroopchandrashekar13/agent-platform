import clsx from "clsx";
import type { StepRun, WorkflowDefinition } from "../api/types";
import { StatusBadge } from "./ui";

/** Group steps into stages: a step's stage is one more than its deepest dependency. */
export function stagesOf(definition: WorkflowDefinition): string[][] {
  const level: Record<string, number> = {};
  const byKey = Object.fromEntries(definition.steps.map((s) => [s.key, s]));
  const depth = (key: string, seen = new Set<string>()): number => {
    if (key in level) return level[key];
    if (seen.has(key)) return 0;
    seen.add(key);
    const deps = byKey[key]?.depends_on ?? [];
    level[key] = deps.length ? Math.max(...deps.map((d) => depth(d, seen))) + 1 : 0;
    return level[key];
  };
  definition.steps.forEach((s) => depth(s.key));
  const stages: string[][] = [];
  for (const s of definition.steps) (stages[level[s.key]] ??= []).push(s.key);
  return stages;
}

export function StepGraph({
  definition,
  steps,
  agentNames = {},
  selected,
  onSelect,
}: {
  definition: WorkflowDefinition;
  steps?: StepRun[];
  agentNames?: Record<string, string>;
  selected?: string | null;
  onSelect?: (key: string) => void;
}) {
  const byKey = Object.fromEntries(definition.steps.map((s) => [s.key, s]));
  const runByKey = Object.fromEntries((steps ?? []).map((s) => [s.step_key, s]));
  return (
    <div className="flex gap-4 overflow-x-auto pb-2" aria-label="Workflow steps">
      {stagesOf(definition).map((stage, i) => (
        <div key={i} className="flex min-w-56 flex-col gap-3">
          <div className="text-xs uppercase tracking-wide text-zinc-500">
            Stage {i + 1}
            {stage.length > 1 ? " · parallel" : ""}
          </div>
          {stage.map((key) => {
            const step = byKey[key];
            const run = runByKey[key];
            return (
              <button
                key={key}
                type="button"
                onClick={() => onSelect?.(key)}
                className={clsx(
                  "rounded-lg border bg-zinc-950 p-3 text-left text-sm transition",
                  selected === key ? "border-indigo-500" : "border-zinc-800 hover:border-zinc-600",
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="font-medium text-zinc-100">{step.title}</span>
                  {run && <StatusBadge status={run.status} />}
                </div>
                <div className="mt-1 text-xs text-zinc-500">
                  {agentNames[step.agent_id] ?? "agent"} · <span className="font-mono">{key}</span>
                </div>
                {step.depends_on.length > 0 && (
                  <div className="mt-1 text-xs text-zinc-500">after {step.depends_on.join(", ")}</div>
                )}
                {step.run_if && (
                  <div className="mt-1 text-xs text-amber-300/80">
                    only if {step.run_if.step}{" "}
                    {step.run_if.output_contains
                      ? `contains "${step.run_if.output_contains}"`
                      : `lacks "${step.run_if.output_not_contains}"`}
                  </div>
                )}
                {run && run.attempts > 1 && (
                  <div className="mt-1 text-xs text-amber-300">{run.attempts} attempts</div>
                )}
                {run?.is_demo_output && <div className="mt-1 text-xs text-amber-300">demo output</div>}
              </button>
            );
          })}
        </div>
      ))}
    </div>
  );
}
