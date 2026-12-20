import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ChevronDown, ChevronRight, Copy } from "lucide-react";
import { useState } from "react";
import { ProductionDesk } from "./ProductionDesk";
import { api } from "../api/client";
import type { StudioChannel, StudioDashboard, StudioKey, StudioState, StudioStatus, StudioTick, StudioVideo } from "../api/types";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Select, when } from "../components/ui";

/**
 * The studio's four-channel dashboard, as the studio on the laptop last sent it. The portal never
 * reaches the laptop: the studio sends a copy about once a minute when it changes, and collects the
 * "Mark as uploaded" ticks made here. So a tick shows as waiting until the laptop is on.
 *
 * Layout, top to bottom, so the page reads at a glance and the rest is a tap away:
 * 1. how fresh the copy is, and one line for anything that needs a look;
 * 2. what is ready for you to upload, with Mark as uploaded as the one main button;
 * 3. one calm card per channel (being made, to upload, on YouTube), which opens that channel;
 * 4. the full list of videos, closed until asked for;
 * 5. the studio connection, folded away once it works.
 */

const STATE_TONE: Record<StudioState, "green" | "red" | "amber" | "zinc" | "indigo"> = {
  in_production: "indigo",
  upload: "amber",
  review: "amber",
  failed: "red",
  out: "green",
  idle: "zinc",
  queued: "zinc",
};

const FILTERS: { key: string; label: string }[] = [
  { key: "", label: "Every state" },
  { key: "in_production", label: "In production" },
  { key: "upload", label: "To upload" },
  { key: "review", label: "Needs you" },
  { key: "youtube", label: "On YouTube" },
  { key: "failed", label: "Failed" },
  { key: "idle", label: "Not in production" },
  { key: "queued", label: "Queued" },
];

/** Big enough to hit with a thumb (44px), on a phone as well as a laptop. */
const TAP = "min-h-11 justify-center";

function ago(iso: string | null): string {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function soon(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
}

function Swatch({ channel }: { channel?: StudioChannel }) {
  return (
    <i
      aria-hidden="true"
      className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
      style={{ background: channel?.colour[1] ?? "#9aabb0" }}
    />
  );
}

// YouTube Studio opens a video only while it's switched to the channel that owns it; otherwise it shows
// "Oops, something went wrong". So the links say which channel to switch to.
function Links({ video, channelName }: { video: StudioVideo; channelName: string }) {
  if (!video.links.length) return null;
  return (
    <ul className="mt-1 space-y-1 text-xs">
      {video.links.map((l) => (
        <li key={l.id} className="flex flex-wrap gap-x-3 gap-y-1">
          <span className="text-zinc-500">
            {l.kind}, {l.privacy}
          </span>
          <a className="text-indigo-300 hover:underline" href={l.watch} target="_blank" rel="noopener noreferrer">
            Watch on YouTube
          </a>
          <a className="text-indigo-300 hover:underline" href={l.studio} target="_blank" rel="noopener noreferrer">
            Open in YouTube Studio
          </a>
        </li>
      ))}
      <li className="text-zinc-500">To open it in YouTube Studio, switch to {channelName} first.</li>
    </ul>
  );
}

function CopyButton({ label, text }: { label: string; text: string }) {
  const [copied, setCopied] = useState(false);
  if (!text) return null;
  return (
    <Button
      type="button"
      variant="ghost"
      className={TAP}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 2000);
        } catch {
          setCopied(false);
        }
      }}
    >
      <Copy className="h-4 w-4" aria-hidden="true" />
      {copied ? "Copied" : label}
    </Button>
  );
}

function ConnectCard({ status }: { status: StudioStatus }) {
  const qc = useQueryClient();
  const [made, setMade] = useState<StudioKey | null>(null);
  const make = useMutation({
    mutationFn: api.makeStudioKey,
    onSuccess: (k) => {
      setMade(k);
      qc.invalidateQueries({ queryKey: ["studio"] });
    },
  });
  const disconnect = useMutation({
    mutationFn: api.disconnectStudio,
    onSuccess: () => {
      setMade(null);
      qc.invalidateQueries({ queryKey: ["studio"] });
    },
  });
  const newKey = (
    <Button
      variant={status.connected ? "ghost" : "primary"}
      className={TAP}
      disabled={make.isPending}
      onClick={() =>
        (!status.connected ||
          window.confirm("Make a new sync key? The studio stops syncing until you put the new key in studio.env.")) &&
        make.mutate()
      }
    >
      {status.connected ? "Make a new key" : "Make a sync key"}
    </Button>
  );
  const shown = made && (
    <div className="mt-4 rounded-lg border border-amber-900 bg-amber-950/30 p-3 text-sm">
      <p className="font-medium text-amber-200">This key is shown once. Copy it now.</p>
      <p className="mt-1 text-zinc-300">Add these two lines to studio.env in the studio's folder, then restart the studio:</p>
      <pre className="mt-2 overflow-x-auto rounded bg-zinc-950 p-2 font-mono text-xs text-zinc-100">
        {`PORTAL_URL=${made.portal_url}\nPORTAL_SYNC_KEY=${made.key}`}
      </pre>
    </div>
  );

  if (!status.connected) {
    return (
      <Card>
        <div className="flex flex-wrap items-center gap-3">
          <div className="mr-auto max-w-2xl">
            <div className="font-medium">Connect your studio</div>
            <p className="text-sm text-zinc-400">
              The studio on your laptop sends its dashboard here. Make a sync key, then put it in the studio's studio.env.
            </p>
          </div>
          {newKey}
        </div>
        {shown}
        <ErrorNote error={make.error} />
      </Card>
    );
  }
  return (
    <section aria-label="Studio connection" className="text-sm text-zinc-500">
      <details>
        <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 hover:text-zinc-300">
          <ChevronRight className="h-4 w-4" aria-hidden="true" />
          Studio connected with the key ending in {status.key_hint}.{" "}
          {status.last_sync_at ? `Last heard from ${ago(status.last_sync_at)}.` : "It hasn't been in touch yet."}
        </summary>
        <div className="mt-2 flex flex-wrap gap-2 pl-6">
          {newKey}
          <Button
            variant="danger"
            className={TAP}
            disabled={disconnect.isPending}
            onClick={() =>
              window.confirm("Disconnect the studio? Its key stops working and this copy of its dashboard is deleted.") &&
              disconnect.mutate()
            }
          >
            Disconnect
          </Button>
        </div>
      </details>
      {shown}
      <ErrorNote error={make.error || disconnect.error} />
    </section>
  );
}

function TickForm({ video, pending, onClose }: { video: StudioVideo; pending?: StudioTick; onClose: () => void }) {
  const qc = useQueryClient();
  const guess = video.suggest[0];
  const [link, setLink] = useState(guess?.watch ?? "");
  const [short, setShort] = useState("");
  const [privacy, setPrivacy] = useState<string>(guess?.privacy ?? "public");
  const done = () => qc.invalidateQueries({ queryKey: ["studio"] });
  const mark = useMutation({
    mutationFn: () => api.markUploaded({ key: video.key, video: link || undefined, short: short || undefined, privacy }),
    onSuccess: () => {
      onClose();
      return done();
    },
  });
  const cancel = useMutation({ mutationFn: (id: string) => api.cancelTick(id), onSuccess: done });
  if (pending) {
    return (
      <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
        <Badge tone="amber">{pending.action === "undo" ? "Undo waiting" : "Marked here"}</Badge>
        <span className="text-zinc-400">Waiting for your laptop to pick this up.</span>
        <Button variant="ghost" className={TAP} disabled={cancel.isPending} onClick={() => cancel.mutate(pending.id)}>
          Take it back
        </Button>
        <ErrorNote error={cancel.error} />
      </div>
    );
  }
  return (
    <form
      className="mt-3 grid gap-3 rounded-lg border border-zinc-800 bg-zinc-950/40 p-3 sm:grid-cols-[1fr_1fr_10rem] sm:items-end"
      onSubmit={(e) => {
        e.preventDefault();
        mark.mutate();
      }}
    >
      <p className="text-xs text-zinc-400 sm:col-span-3">
        {guess
          ? "A video with exactly this title is on the channel, so its link is filled in."
          : "Paste the link if you have it. It's optional."}
      </p>
      <Field label="Video link">
        <Input
          aria-label={`Video link for ${video.title}`}
          value={link}
          onChange={(e) => setLink(e.target.value)}
          placeholder="youtube.com/watch?v=…"
          inputMode="url"
          autoComplete="off"
        />
      </Field>
      <Field label="Short link">
        <Input
          aria-label={`Short link for ${video.title}`}
          value={short}
          onChange={(e) => setShort(e.target.value)}
          placeholder="youtube.com/shorts/…"
          inputMode="url"
          autoComplete="off"
        />
      </Field>
      <Field label="Visibility">
        <Select aria-label={`Visibility for ${video.title}`} value={privacy} onChange={(e) => setPrivacy(e.target.value)}>
          <option value="public">Public</option>
          <option value="unlisted">Unlisted</option>
          <option value="private">Private</option>
        </Select>
      </Field>
      <div className="flex flex-col-reverse gap-2 sm:col-span-3 sm:flex-row sm:justify-end">
        <Button type="button" variant="ghost" className={TAP} onClick={onClose}>
          Not yet
        </Button>
        <Button type="submit" className={TAP} disabled={mark.isPending}>
          {video.ticked ? "Save the link" : "Mark as uploaded"}
        </Button>
      </div>
      <div className="sm:col-span-3">
        <ErrorNote error={mark.error} />
      </div>
    </form>
  );
}

function UploadRow({ v, c, pending }: { v: StudioVideo; c?: StudioChannel; pending?: StudioTick }) {
  const [open, setOpen] = useState(false);
  const [paste, setPaste] = useState(false);
  return (
    <li className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 text-xs text-zinc-400">
            <Swatch channel={c} />
            {c?.name ?? v.channel}
          </div>
          <div className="mt-0.5 font-medium leading-snug">{v.title}</div>
        </div>
        {!pending && !open && (
          <div className="flex gap-2">
            {v.meta && (
              <Button
                variant="ghost"
                className={clsx(TAP, "flex-1 sm:flex-none")}
                aria-expanded={paste}
                onClick={() => setPaste((x) => !x)}
              >
                What to paste
              </Button>
            )}
            <Button className={clsx(TAP, "flex-1 sm:flex-none")} onClick={() => setOpen(true)}>
              Mark as uploaded
            </Button>
          </div>
        )}
      </div>
      {v.meta && paste && !open && (
        <div className="mt-3 space-y-3 rounded-lg border border-zinc-800 bg-zinc-950/40 p-3 text-sm">
          <div className="flex flex-wrap gap-2">
            <CopyButton label="Copy title" text={v.meta.title} />
            <CopyButton label="Copy description" text={v.meta.description} />
            <CopyButton label="Copy tags" text={v.meta.tags} />
          </div>
          <div className="space-y-1 whitespace-pre-wrap text-xs">
            <div className="text-zinc-200">{v.meta.title}</div>
            <div className="text-zinc-400">{v.meta.description}</div>
            <div className="text-zinc-500">{v.meta.tags}</div>
          </div>
        </div>
      )}
      {(pending || open) && <TickForm video={v} pending={pending} onClose={() => setOpen(false)} />}
    </li>
  );
}

function channelLine(c: StudioChannel): { text: string; tone: string } {
  if (c.offline) return { text: "Creator OS is off, so only what's on YouTube shows", tone: "text-amber-300" };
  if (c.counts.failed) return { text: `${c.counts.failed} failed, needs a look`, tone: "text-red-300" };
  if (c.counts.review) return { text: `${c.counts.review} waiting for your review`, tone: "text-amber-300" };
  if (c.paused) return { text: "Paused", tone: "text-zinc-400" };
  if (c.reason === "On schedule" && c.next_due) return { text: `Next one starts ${soon(c.next_due)}`, tone: "text-zinc-400" };
  return { text: c.reason ?? "", tone: "text-zinc-400" };
}

function ChannelCard({ c, picked, onPick }: { c: StudioChannel; picked: boolean; onPick: () => void }) {
  const line = channelLine(c);
  return (
    <button
      type="button"
      onClick={onPick}
      aria-pressed={picked}
      aria-label={`${c.name}: ${c.counts.in_production} in production, ${c.counts.upload} to upload, ${c.counts.on_youtube} on YouTube. ${line.text}. Show ${c.name}`}
      className={clsx(
        "rounded-xl border bg-zinc-900/60 p-4 text-left transition hover:border-zinc-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500",
        picked ? "border-indigo-500" : "border-zinc-800",
      )}
    >
      <div className="flex items-center gap-2">
        <Swatch channel={c} />
        <span className="truncate font-medium">{c.name}</span>
        {c.paused && <Badge>Paused</Badge>}
        <ChevronDown
          aria-hidden="true"
          className={clsx("ml-auto h-4 w-4 shrink-0 text-zinc-500 transition", picked && "rotate-180")}
        />
      </div>
      <dl className="mt-3 grid grid-cols-3 gap-2">
        {(
          [
            ["being made", c.counts.in_production, false],
            ["to upload", c.counts.upload, c.counts.upload > 0],
            ["on YouTube", c.counts.on_youtube, false],
          ] as const
        ).map(([label, n, hot]) => (
          <div key={label}>
            <dd className={clsx("text-2xl font-semibold tabular-nums", hot ? "text-amber-300" : "text-zinc-100")}>{n}</dd>
            <dt className="text-xs text-zinc-500">{label}</dt>
          </div>
        ))}
      </dl>
      <p className={clsx("mt-3 truncate text-xs", line.tone)}>{line.text || "\u00a0"}</p>
    </button>
  );
}

function ChannelDetail({ c }: { c: StudioChannel }) {
  return (
    <Card className="space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Swatch channel={c} />
        <span className="font-medium">{c.name}</span>
        <span className="text-zinc-500">{c.handle}</span>
        <span className="text-zinc-500">
          Made in {c.made_in}
          {c.per_week ? `, ${c.per_week} a week` : ""}
        </span>
      </div>
      {c.stages.length > 0 && (
        <ol aria-label={`${c.name} stages`} className="flex flex-wrap gap-2">
          {c.stages.map((s) => (
            <li
              key={s.key}
              className={clsx(
                "rounded-md border px-2 py-1 text-xs",
                s.count ? "border-indigo-800 text-zinc-100" : "border-zinc-800 text-zinc-500",
              )}
            >
              {s.name} <span className="tabular-nums">{s.count}</span>
            </li>
          ))}
        </ol>
      )}
      <p className="text-xs text-zinc-500">
        {c.counts.queued} topics queued, {c.counts.public} public on YouTube.{" "}
        {c.synced?.error
          ? `Couldn't read its YouTube page: ${c.synced.error}`
          : c.synced?.fetched_at
            ? `YouTube ${c.synced.source === "api" ? "uploads" : "public videos"} read ${ago(c.synced.fetched_at)}.`
            : "YouTube page not read yet."}
      </p>
    </Card>
  );
}

function matches(v: StudioVideo, state: string) {
  if (!state) return true;
  if (state === "youtube") return v.state === "out" || v.links.length > 0;
  return v.state === state;
}

function Board({ d, ticks }: { d: StudioDashboard; ticks: StudioTick[] }) {
  const qc = useQueryClient();
  const [channel, setChannel] = useState("");
  const [state, setState] = useState("");
  const [search, setSearch] = useState("");
  const [listOpen, setListOpen] = useState(false);
  const byChannel = Object.fromEntries(d.channels.map((c) => [c.slug, c]));
  const pending = Object.fromEntries(ticks.filter((t) => t.status === "pending").map((t) => [t.key, t]));
  const undo = useMutation({
    mutationFn: (key: string) => api.undoUploaded(key),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["studio"] }),
  });
  const toUpload = d.videos.filter((v) => v.state === "upload");
  const shown = d.videos.filter(
    (v) =>
      (!channel || v.channel === channel) &&
      matches(v, state) &&
      (!search || v.title.toLowerCase().includes(search.toLowerCase())),
  );
  const t = d.total;
  const failed = ticks.filter((x) => x.status === "failed");
  const picked = channel ? byChannel[channel] : undefined;
  const show = (s: string) => {
    setState(s);
    setChannel("");
    setListOpen(true);
  };

  const attention: { key: string; text: string; tone: string; action?: () => void }[] = [];
  if (d.problem) attention.push({ key: "problem", text: `The queue can't run: ${d.problem}`, tone: "text-red-300" });
  if (t.failed)
    attention.push({
      key: "failed",
      text: `${t.failed} ${t.failed === 1 ? "video" : "videos"} failed and ${t.failed === 1 ? "needs" : "need"} a look on your laptop.`,
      tone: "text-red-300",
      action: () => show("failed"),
    });
  if (t.review)
    attention.push({
      key: "review",
      text: `${t.review} ${t.review === 1 ? "video is" : "videos are"} waiting for your review.`,
      tone: "text-amber-300",
      action: () => show("review"),
    });
  if (d.creator_os === "offline")
    attention.push({
      key: "cos",
      text: "Creator OS isn't running, so Fatal Flaws can't be shown in full.",
      tone: "text-amber-300",
    });

  return (
    <div className="space-y-8">
      {(attention.length > 0 || failed.length > 0) && (
        <section aria-label="Needs a look" className="space-y-1 rounded-xl border border-zinc-800 p-3 text-sm">
          {attention.map((a) => (
            <div key={a.key} className="flex flex-wrap items-center gap-x-3">
              <span className={a.tone}>{a.text}</span>
              {a.action && (
                <button type="button" className="min-h-11 text-indigo-300 hover:underline" onClick={a.action}>
                  Show them
                </button>
              )}
            </div>
          ))}
          {failed.map((x) => (
            <div key={x.id} className="text-red-300">
              Your studio couldn't record the tick for {x.title}: <span className="text-zinc-400">{x.error}</span>
            </div>
          ))}
        </section>
      )}

      <section aria-labelledby="to-upload">
        <h2 id="to-upload" className="text-lg font-semibold">
          {toUpload.length === 0
            ? "Nothing to upload"
            : `${toUpload.length} ${toUpload.length === 1 ? "video" : "videos"} ready to upload`}
        </h2>
        {toUpload.length === 0 ? (
          <p className="mt-1 text-sm text-zinc-400">You're all caught up. New videos show here when they're finished.</p>
        ) : (
          <>
            <p className="mb-3 mt-1 text-sm text-zinc-400">
              Upload each one in YouTube Studio from your laptop, then mark it here.
            </p>
            <ul className="space-y-3">
              {toUpload.map((v) => (
                <UploadRow key={v.key} v={v} c={byChannel[v.channel]} pending={pending[v.key]} />
              ))}
            </ul>
          </>
        )}
      </section>

      <section aria-labelledby="channels-heading" className="space-y-3">
        <h2 id="channels-heading" className="text-lg font-semibold">
          Channels
        </h2>
        <div role="group" aria-label="Channels" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {d.channels.map((c) => (
            <ChannelCard
              key={c.slug}
              c={c}
              picked={channel === c.slug}
              onPick={() => {
                const next = channel === c.slug ? "" : c.slug;
                setChannel(next);
                setState("");
                setListOpen(Boolean(next));
              }}
            />
          ))}
        </div>
        {picked && <ChannelDetail c={picked} />}
      </section>

      <section aria-labelledby="every-video">
        <h2 id="every-video" className="text-lg font-semibold">
          <button
            type="button"
            className="flex min-h-11 items-center gap-2 hover:text-zinc-300"
            aria-expanded={listOpen}
            onClick={() => setListOpen((x) => !x)}
          >
            {listOpen ? (
              <ChevronDown className="h-4 w-4" aria-hidden="true" />
            ) : (
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            )}
            {picked ? `${picked.name} videos` : "All videos"}
            <span className="text-sm font-normal text-zinc-500">({listOpen ? shown.length : d.videos.length})</span>
          </button>
        </h2>
        {listOpen && (
          <div className="mt-2 space-y-3">
            <div className="grid gap-2 sm:grid-cols-3">
              <Select aria-label="Channel" value={channel} onChange={(e) => setChannel(e.target.value)}>
                <option value="">Every channel</option>
                {d.channels.map((c) => (
                  <option key={c.slug} value={c.slug}>
                    {c.name}
                  </option>
                ))}
              </Select>
              <Select aria-label="State" value={state} onChange={(e) => setState(e.target.value)}>
                {FILTERS.map((f) => (
                  <option key={f.key} value={f.key}>
                    {f.label}
                  </option>
                ))}
              </Select>
              <Input
                aria-label="Search titles"
                placeholder="Search titles"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            {shown.length === 0 ? (
              <Empty>No videos match.</Empty>
            ) : (
              <ul className="divide-y divide-zinc-800 rounded-xl border border-zinc-800">
                {shown.map((v) => (
                  <li key={v.key} className="flex flex-col gap-2 p-3 text-sm sm:flex-row sm:items-start sm:gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 text-xs text-zinc-500">
                        <Swatch channel={byChannel[v.channel]} />
                        {byChannel[v.channel]?.name ?? v.channel}
                      </div>
                      <div className="font-medium">{v.title}</div>
                      <div className="text-xs text-zinc-500">
                        {v.where}
                        {v.uploaded_at && `, ${when(v.uploaded_at)}`}
                      </div>
                      {v.state === "failed" && v.error && <div className="text-xs text-red-300">{v.error}</div>}
                      <Links video={v} channelName={byChannel[v.channel]?.name ?? v.channel} />
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={STATE_TONE[v.state]}>{v.state_name || v.state}</Badge>
                      {v.ticked &&
                        (pending[v.key] ? (
                          <Badge tone="amber">{pending[v.key].action === "undo" ? "Undo waiting" : "Tick waiting"}</Badge>
                        ) : (
                          <Button
                            variant="ghost"
                            className={TAP}
                            disabled={undo.isPending}
                            onClick={() =>
                              window.confirm(`Put “${v.title}” back on the To upload list?`) && undo.mutate(v.key)
                            }
                          >
                            It isn't uploaded after all
                          </Button>
                        ))}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            <ErrorNote error={undo.error} />
          </div>
        )}
      </section>
    </div>
  );
}

export function ChannelsPage() {
  const q = useQuery({ queryKey: ["studio"], queryFn: api.studio, refetchInterval: (query) => query.state.data?.production?.jobs.length ? 15_000 : 30_000 });
  const s = q.data;
  const d = s?.dashboard;
  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader
        title="YouTube channels"
        subtitle={
          s?.snapshot_at
            ? `Updated ${ago(s.snapshot_at)}${d ? `. Laptop schedule is ${d.on ? "running" : "stopped"}.` : "."}`
            : "All four channels, sent by the studio on your laptop."
        }
      />
      <ErrorNote error={q.error} />
      {s && (
        <div className="space-y-8">
          {s.connected && s.stale && (
            <div role="status" className="rounded-lg border border-amber-900 bg-amber-950/40 px-3 py-2 text-sm text-amber-200">
              {s.last_sync_at
                ? `Your laptop last sent an update ${ago(s.last_sync_at)}, so this may be out of date.`
                : "Your studio hasn't sent an update yet."}{" "}
              Ticks you make here wait until it's back on.
            </div>
          )}
          {d && s.production && <ProductionDesk dashboard={d} desk={s.production} />}
          {d ? (
            <Board d={d} ticks={s.ticks} />
          ) : s.connected ? (
            <Empty>Waiting for your studio's first update. Start the studio on your laptop with the sync key in studio.env.</Empty>
          ) : null}
          {/* One place only, so the key it has just shown stays on screen when the status changes. */}
          <ConnectCard status={s} />
        </div>
      )}
    </div>
  );
}
