import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { Profile } from "../api/types";
import { Badge, Button, Card, ErrorNote, Field, Input, PageHeader, Textarea, when } from "../components/ui";

const EMPTY: Profile = {
  full_name: "",
  headline: "",
  summary: "",
  skills: [],
  experience: "",
  education: "",
  publications: "",
  resume_text: "",
  research_interests: [],
  job_preferences: { target_roles: [], locations: [], remote_only: false, notes: "" },
};

const list = (v: string) =>
  v
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

export function ProfilePage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["profile"], queryFn: api.profile });
  const [form, setForm] = useState<Profile>(EMPTY);
  useEffect(() => {
    if (q.data) setForm({ ...EMPTY, ...q.data });
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => api.saveProfile(form),
    onSuccess: (p) => qc.setQueryData(["profile"], p),
  });
  const set = <K extends keyof Profile>(k: K, v: Profile[K]) => setForm((f) => ({ ...f, [k]: v }));
  const prefs = form.job_preferences;
  const ready = q.data?.complete_for ?? {};

  return (
    <div className="space-y-4">
      <PageHeader
        title="Profile"
        subtitle="Agents use only what you write here for facts about you. They may reorder and rephrase it, never add to it."
        actions={
          <Button onClick={() => save.mutate()} disabled={save.isPending}>
            {save.isPending ? "Saving…" : "Save profile"}
          </Button>
        }
      />
      <div className="flex flex-wrap gap-2 text-xs">
        <Badge tone={ready["job-application-prep"] ? "green" : "amber"}>
          Job workflow: {ready["job-application-prep"] ? "ready" : "needs resume or experience"}
        </Badge>
        <Badge tone={ready["phd-professor-discovery"] ? "green" : "amber"}>
          PhD workflow: {ready["phd-professor-discovery"] ? "ready" : "needs research interests, education or summary"}
        </Badge>
        {q.data?.updated_at && <span className="text-zinc-500">Saved {when(q.data.updated_at)}</span>}
      </div>
      <ErrorNote error={q.error || save.error} />
      <Card className="grid gap-4 md:grid-cols-2">
        <Field label="Full name">
          <Input value={form.full_name} onChange={(e) => set("full_name", e.target.value)} />
        </Field>
        <Field label="Headline">
          <Input value={form.headline} onChange={(e) => set("headline", e.target.value)} />
        </Field>
        <Field label="Skills" hint="Comma separated">
          <Input value={form.skills.join(", ")} onChange={(e) => set("skills", list(e.target.value))} />
        </Field>
        <Field label="Research interests" hint="Comma separated, used by the PhD workflow">
          <Input
            value={form.research_interests.join(", ")}
            onChange={(e) => set("research_interests", list(e.target.value))}
          />
        </Field>
        <div className="md:col-span-2">
          <Field label="Summary">
            <Textarea rows={3} value={form.summary} onChange={(e) => set("summary", e.target.value)} />
          </Field>
        </div>
        <Field label="Experience">
          <Textarea rows={8} value={form.experience} onChange={(e) => set("experience", e.target.value)} />
        </Field>
        <Field label="Education">
          <Textarea rows={8} value={form.education} onChange={(e) => set("education", e.target.value)} />
        </Field>
        <Field label="Publications">
          <Textarea rows={5} value={form.publications} onChange={(e) => set("publications", e.target.value)} />
        </Field>
        <Field label="Resume" hint="Paste your current resume as plain text">
          <Textarea rows={5} value={form.resume_text} onChange={(e) => set("resume_text", e.target.value)} />
        </Field>
      </Card>
      <Card className="grid gap-4 md:grid-cols-3">
        <Field label="Target roles" hint="Comma separated">
          <Input
            value={prefs.target_roles.join(", ")}
            onChange={(e) => set("job_preferences", { ...prefs, target_roles: list(e.target.value) })}
          />
        </Field>
        <Field label="Locations" hint="The first one filters on-site jobs">
          <Input
            value={prefs.locations.join(", ")}
            onChange={(e) => set("job_preferences", { ...prefs, locations: list(e.target.value) })}
          />
        </Field>
        <label className="flex items-center gap-2 self-end pb-2 text-sm">
          <input
            type="checkbox"
            checked={prefs.remote_only}
            onChange={(e) => set("job_preferences", { ...prefs, remote_only: e.target.checked })}
          />
          Remote roles only
        </label>
      </Card>
    </div>
  );
}
