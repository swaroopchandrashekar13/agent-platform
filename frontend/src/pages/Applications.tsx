import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { ApplicationStatus, JobApplication } from "../api/types";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Select, Textarea, when } from "../components/ui";

export const APPLICATION_STATUSES: ApplicationStatus[] = [
  "found",
  "shortlisted",
  "prepared",
  "applied",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
];

function Drafts({ app }: { app: JobApplication }) {
  const qc = useQueryClient();
  const [resume, setResume] = useState(app.resume_draft);
  const [letter, setLetter] = useState(app.cover_letter_draft);
  const save = useMutation({
    mutationFn: () => api.updateApplication(app.id, { resume_draft: resume, cover_letter_draft: letter }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["applications"] }),
  });
  return (
    <div className="mt-3 grid gap-3 md:grid-cols-2">
      <Field label="Tailored resume">
        <Textarea rows={12} value={resume} onChange={(e) => setResume(e.target.value)} />
      </Field>
      <Field label="Cover letter">
        <Textarea rows={12} value={letter} onChange={(e) => setLetter(e.target.value)} />
      </Field>
      <div className="flex items-center gap-2 md:col-span-2">
        <Button variant="ghost" disabled={save.isPending} onClick={() => save.mutate()}>
          Save edits
        </Button>
        <ErrorNote error={save.error} />
      </div>
    </div>
  );
}

function ApplicationRow({ app }: { app: JobApplication }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const update = useMutation({
    mutationFn: (status: ApplicationStatus) => api.updateApplication(app.id, { status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["applications"] }),
  });
  const remove = useMutation({
    mutationFn: () => api.deleteApplication(app.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["applications"] }),
  });
  const hasDrafts = Boolean(app.resume_draft || app.cover_letter_draft);
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <div className="mr-auto min-w-0">
          <div className="font-medium">
            {app.url ? (
              <a className="hover:underline" href={app.url} target="_blank" rel="noreferrer noopener">
                {app.title}
              </a>
            ) : (
              app.title
            )}
          </div>
          <div className="text-xs text-zinc-500">
            {app.company || "Unknown company"} · {app.location || "location not given"} · {app.source}
            {app.applied_at && <> · applied {when(app.applied_at)}</>}
            {app.run_id && (
              <>
                {" · "}
                <Link className="text-indigo-300 hover:underline" to={`/runs/${app.run_id}`}>
                  run
                </Link>
              </>
            )}
          </div>
        </div>
        {app.is_demo && <Badge tone="amber">demo content</Badge>}
        {app.fit_score !== null && <Badge tone={app.fit_score >= 70 ? "green" : "zinc"}>fit {app.fit_score}</Badge>}
        <Select
          aria-label={`Status of ${app.title}`}
          className="w-36"
          value={app.status}
          onChange={(e) => update.mutate(e.target.value as ApplicationStatus)}
        >
          {APPLICATION_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
        {(hasDrafts || app.fit_notes) && (
          <Button variant="ghost" onClick={() => setOpen((o) => !o)}>
            {open ? "Hide" : hasDrafts ? "Drafts" : "Notes"}
          </Button>
        )}
        <Button variant="danger" onClick={() => confirm("Remove this posting?") && remove.mutate()}>
          Remove
        </Button>
      </div>
      {open && (
        <>
          {app.fit_notes && <p className="mt-3 whitespace-pre-wrap text-sm text-zinc-300">{app.fit_notes}</p>}
          {hasDrafts && <Drafts app={app} />}
        </>
      )}
      <ErrorNote error={update.error || remove.error} />
    </Card>
  );
}

export function ApplicationsPage() {
  const qc = useQueryClient();
  const [status, setStatus] = useState("");
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ title: "", company: "", url: "" });
  const apps = useQuery({ queryKey: ["applications", status], queryFn: () => api.applications(status || undefined) });
  const add = useMutation({
    mutationFn: () => api.addApplication({ ...form, url: form.url || undefined }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["applications"] });
      setForm({ title: "", company: "", url: "" });
      setAdding(false);
    },
  });
  return (
    <div className="space-y-4">
      <PageHeader
        title="Applications"
        subtitle="Postings found by the job workflow, with fit scores and approved drafts. TraceForge never submits applications: apply yourself, then mark it applied."
        actions={<Button onClick={() => setAdding((a) => !a)}>{adding ? "Cancel" : "Track a posting"}</Button>}
      />
      {adding && (
        <Card className="grid gap-3 md:grid-cols-4">
          <Input placeholder="Job title" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
          <Input placeholder="Company" value={form.company} onChange={(e) => setForm({ ...form, company: e.target.value })} />
          <Input placeholder="Link" value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} />
          <Button disabled={!form.title.trim() || add.isPending} onClick={() => add.mutate()}>
            Add
          </Button>
          <ErrorNote error={add.error} />
        </Card>
      )}
      <div className="flex items-center gap-2">
        <span className="text-sm text-zinc-400">Show</span>
        <Select className="w-44" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">all statuses</option>
          {APPLICATION_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
      </div>
      <ErrorNote error={apps.error} />
      {apps.data?.length === 0 && (
        <Empty>
          Nothing tracked yet. Install the "Job search and application prep" workflow on the{" "}
          <Link className="text-indigo-300 hover:underline" to="/workflows">
            Workflows
          </Link>{" "}
          page.
        </Empty>
      )}
      <div className="space-y-2">
        {apps.data?.map((a) => (
          <ApplicationRow key={a.id} app={a} />
        ))}
      </div>
    </div>
  );
}
