import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { ContactStatus, OutboxMessage, ResearchContact } from "../api/types";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Select, StatusBadge, Textarea } from "../components/ui";

const CONTACT_STATUSES: ContactStatus[] = ["found", "shortlisted", "contacted", "replied", "declined", "not_a_fit"];

function ContactRow({ contact }: { contact: ResearchContact }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const update = useMutation({
    mutationFn: (status: string) => api.updateContact(contact.id, { status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["contacts"] }),
  });
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <div className="mr-auto">
          <div className="font-medium">
            {contact.profile_url ? (
              <a className="hover:underline" href={contact.profile_url} target="_blank" rel="noreferrer noopener">
                {contact.name}
              </a>
            ) : (
              contact.name
            )}
          </div>
          <div className="text-xs text-zinc-500">{contact.institution || "Institution unknown"}</div>
        </div>
        {contact.is_demo && <Badge tone="amber">demo content</Badge>}
        {contact.topics.map((t) => (
          <Badge key={t} tone="indigo">
            {t}
          </Badge>
        ))}
        {contact.fit_score !== null && <Badge tone="green">fit {contact.fit_score}</Badge>}
        <Select
          aria-label={`Status of ${contact.name}`}
          className="w-36"
          value={contact.status}
          onChange={(e) => update.mutate(e.target.value)}
        >
          {CONTACT_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s.replace("_", " ")}
            </option>
          ))}
        </Select>
        <Button variant="ghost" onClick={() => setOpen((o) => !o)}>
          {open ? "Hide" : "Evidence"}
        </Button>
      </div>
      {open && (
        <div className="mt-3 space-y-2 text-sm">
          {contact.notes && <p className="whitespace-pre-wrap text-zinc-300">{contact.notes}</p>}
          <div className="text-xs uppercase tracking-wide text-zinc-500">Matching papers</div>
          <pre className="whitespace-pre-wrap text-zinc-400">{contact.evidence || "None recorded."}</pre>
        </div>
      )}
      <ErrorNote error={update.error} />
    </Card>
  );
}

function Draft({ message, sendingNote }: { message: OutboxMessage; sendingNote: string }) {
  const qc = useQueryClient();
  const [to, setTo] = useState(message.to_address);
  const [subject, setSubject] = useState(message.subject);
  const [body, setBody] = useState(message.body);
  const [copied, setCopied] = useState(false);
  const editable = message.status === "draft" || message.status === "failed";
  const refresh = () => qc.invalidateQueries({ queryKey: ["outbox"] });
  const save = useMutation({
    mutationFn: () => api.updateMessage(message.id, { to_address: to, subject, body }),
    onSuccess: refresh,
  });
  const discard = useMutation({ mutationFn: () => api.discardMessage(message.id), onSuccess: refresh });
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <span className="mr-auto font-medium">To {message.to_name || "(no name)"}</span>
        {message.is_demo && <Badge tone="amber">demo content</Badge>}
        <Badge>{message.purpose.replace("_", " ")}</Badge>
        <StatusBadge status={message.status} />
      </div>
      <div className="mt-3 grid gap-3">
        <Field label="Email address" hint="Agents never fill this in. Add the address yourself.">
          <Input value={to} disabled={!editable} onChange={(e) => setTo(e.target.value)} />
        </Field>
        <Field label="Subject">
          <Input value={subject} disabled={!editable} onChange={(e) => setSubject(e.target.value)} />
        </Field>
        <Field label="Body">
          <Textarea rows={8} value={body} disabled={!editable} onChange={(e) => setBody(e.target.value)} />
        </Field>
      </div>
      {editable && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="ghost" disabled={save.isPending} onClick={() => save.mutate()}>
            Save edits
          </Button>
          <Button
            variant="ghost"
            onClick={async () => {
              await navigator.clipboard.writeText(`Subject: ${subject}\n\n${body}`);
              setCopied(true);
            }}
          >
            {copied ? "Copied" : "Copy to send yourself"}
          </Button>
          <Button variant="danger" onClick={() => discard.mutate()}>
            Discard
          </Button>
          <span className="text-xs text-zinc-500">{sendingNote}</span>
        </div>
      )}
      <ErrorNote error={save.error || discard.error} />
    </Card>
  );
}

export function OutreachPage() {
  const contacts = useQuery({ queryKey: ["contacts"], queryFn: api.contacts });
  const outbox = useQuery({ queryKey: ["outbox"], queryFn: api.outbox });
  const drafts = outbox.data?.items.filter((m) => m.status !== "discarded") ?? [];
  return (
    <div className="space-y-6">
      <PageHeader
        title="Research outreach"
        subtitle="Researchers found by the PhD workflow and your email drafts. Nothing is sent automatically."
      />
      <ErrorNote error={contacts.error || outbox.error} />
      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-zinc-300">Researchers</h2>
        {contacts.data?.length === 0 && (
          <Empty>
            No researchers yet. Install "PhD research and professor discovery" on the{" "}
            <Link className="text-indigo-300 hover:underline" to="/workflows">
              Workflows
            </Link>{" "}
            page.
          </Empty>
        )}
        {contacts.data?.map((c) => (
          <ContactRow key={c.id} contact={c} />
        ))}
      </section>
      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-zinc-300">Outbox</h2>
        {outbox.data && (
          <p className="text-xs text-zinc-500">
            {outbox.data.sending_enabled ? "Sending is on, and every send waits for your approval." : outbox.data.sending_note}
          </p>
        )}
        {outbox.data && drafts.length === 0 && <Empty>No drafts.</Empty>}
        {drafts.map((m) => (
          <Draft key={m.id} message={m} sendingNote={outbox.data?.sending_note ?? ""} />
        ))}
      </section>
    </div>
  );
}
