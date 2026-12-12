import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { Agent, AgentInput } from "../api/types";
import { Button, ErrorNote, Field, Input, Select, Textarea } from "./ui";

const TASK_TYPES = ["general", "classification", "summarization", "research", "reasoning", "code"];

const blank: Partial<AgentInput> = {
  name: "",
  role: "",
  description: "",
  department: "General",
  model: "auto",
  task_type: "general",
  system_prompt: "",
  max_iterations: 5,
  budget_limit_usd: "0.50",
  approval_required: true,
  status: "active",
};

export function AgentForm({
  initial,
  submitLabel,
  onSubmit,
}: {
  initial?: Agent;
  submitLabel: string;
  onSubmit: (values: Partial<AgentInput>) => Promise<unknown>;
}) {
  const [values, setValues] = useState<Partial<AgentInput>>(initial ?? blank);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const models = useQuery({ queryKey: ["models"], queryFn: api.models });
  const set = <K extends keyof AgentInput>(k: K, v: AgentInput[K]) => setValues((s) => ({ ...s, [k]: v }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { name, role, description, department, model, task_type, system_prompt, max_iterations,
        budget_limit_usd, approval_required, status } = values;
      await onSubmit({ name, role, description, department, model, task_type, system_prompt,
        max_iterations, budget_limit_usd, approval_required, status });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-4 md:grid-cols-2">
      <Field label="Name">
        <Input required value={values.name} onChange={(e) => set("name", e.target.value)} />
      </Field>
      <Field label="Role">
        <Input required value={values.role} onChange={(e) => set("role", e.target.value)} />
      </Field>
      <Field label="Department">
        <Input value={values.department} onChange={(e) => set("department", e.target.value)} />
      </Field>
      <Field label="Task type" hint="Used by automatic model routing.">
        <Select value={values.task_type} onChange={(e) => set("task_type", e.target.value)}>
          {TASK_TYPES.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </Select>
      </Field>
      <Field label="Model" hint="Auto picks free local models first. Paid models stay blocked until you enable paid calls.">
        <Select value={values.model} onChange={(e) => set("model", e.target.value)}>
          <option value="auto">auto (routed)</option>
          {models.data?.map((m) => (
            <option key={m.id} value={m.id}>
              {m.display_name} {m.is_paid ? "(paid)" : "(free)"}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="Monthly budget (USD)">
        <Input type="number" min={0} step="0.01" value={values.budget_limit_usd}
          onChange={(e) => set("budget_limit_usd", e.target.value)} />
      </Field>
      <Field label="Max iterations">
        <Input type="number" min={1} max={50} value={values.max_iterations}
          onChange={(e) => set("max_iterations", Number(e.target.value))} />
      </Field>
      <Field label="Status">
        <Select value={values.status} onChange={(e) => set("status", e.target.value as AgentInput["status"])}>
          <option value="active">active</option>
          <option value="inactive">inactive</option>
        </Select>
      </Field>
      <div className="md:col-span-2">
        <Field label="Description">
          <Input value={values.description} onChange={(e) => set("description", e.target.value)} />
        </Field>
      </div>
      <div className="md:col-span-2">
        <Field label="System instructions">
          <Textarea required rows={8} value={values.system_prompt} onChange={(e) => set("system_prompt", e.target.value)} />
        </Field>
      </div>
      <label className="flex items-center gap-2 text-sm text-zinc-300 md:col-span-2">
        <input type="checkbox" checked={values.approval_required}
          onChange={(e) => set("approval_required", e.target.checked)} />
        Require my approval before this agent takes external actions
      </label>
      <div className="md:col-span-2 space-y-3">
        <ErrorNote error={error} />
        <Button type="submit" disabled={busy}>{busy ? "Saving..." : submitLabel}</Button>
      </div>
    </form>
  );
}
