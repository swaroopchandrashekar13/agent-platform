import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useState } from "react";
import { api } from "../api/client";
import type { StudioChannel, StudioDashboard, StudioKey, StudioState, StudioStatus, StudioTick, StudioVideo } from "../api/types";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Select, Stat, when } from "../components/ui";

/**
 * The studio's four-channel dashboard, as the studio on the laptop last sent it. The portal never
 * reaches the laptop: the studio sends a copy about once a minute when it changes, and collects the
 * "Mark as uploaded" ticks made here. So a tick shows as waiting until the laptop is on.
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

function Swatch({ channel }: { channel?: StudioChannel }) {
  return (
    <i
      aria-hidden="true"
      className="inline-block h-2.5 w-2.5 shrink-0 rounded-full"
      style={{ background: channel?.colour[1] ?? "#9aabb0" }}
    />
  );
}

function Links({ video }: { video: StudioVideo }) {
  if (!video.links.length) return null;
  return (
    <details className="mt-1 text-xs">
      <summary className="cursor-pointer text-indigo-300">
        {video.links.length === 1 ? "1 link" : `${video.links.length} links`}
      </summary>
      <ul className="mt-1 space-y-1">
        {video.links.map((l) => (
          <li key={l.id} className="flex flex-wrap gap-2">
            <span className="text-zinc-400">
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
      </ul>
    </details>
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
  return (
    <Card>
      <div className="flex flex-wrap items-start gap-3">
        <div className="mr-auto max-w-2xl">
          <div className="font-medium">Your studio</div>
          <p className="text-sm text-zinc-400">
            {status.connected
              ? `Connected with the sync key ending in ${status.key_hint}. ${
                  status.last_sync_at ? `Last heard from ${when(status.last_sync_at)}.` : "It hasn't been in touch yet."
                }`
              : "The studio on your laptop sends its dashboard here. Make a sync key, then put it in the studio's studio.env."}
          </p>
        </div>
        <Button
          variant={status.connected ? "ghost" : "primary"}
          disabled={make.isPending}
          onClick={() =>
            (!status.connected ||
              window.confirm("Make a new sync key? The studio stops syncing until you put the new key in studio.env.")) &&
            make.mutate()
          }
        >
          {status.connected ? "Make a new key" : "Make a sync key"}
        </Button>
        {status.connected && (
          <Button
            variant="danger"
            disabled={disconnect.isPending}
            onClick={() =>
              window.confirm("Disconnect the studio? Its key stops working and this copy of its dashboard is deleted.") &&
              disconnect.mutate()
            }
          >
            Disconnect
          </Button>
        )}
      </div>
      {made && (
        <div className="mt-4 rounded-lg border border-amber-900 bg-amber-950/30 p-3 text-sm">
          <p className="font-medium text-amber-200">This key is shown once. Copy it now.</p>
          <p className="mt-1 text-zinc-300">Add these two lines to studio.env in the studio's folder, then restart the studio:</p>
          <pre className="mt-2 overflow-x-auto rounded bg-zinc-950 p-2 font-mono text-xs text-zinc-100">
            {`PORTAL_URL=${made.portal_url}\nPORTAL_SYNC_KEY=${made.key}`}
          </pre>
        </div>
      )}
      <ErrorNote error={make.error || disconnect.error} />
    </Card>
  );
}

function TickForm({ video, pending }: { video: StudioVideo; pending?: StudioTick }) {
  const qc = useQueryClient();
  const guess = video.suggest[0];
  const [link, setLink] = useState(guess?.watch ?? "");
  const [short, setShort] = useState("");
  const [privacy, setPrivacy] = useState<string>(guess?.privacy ?? "public");
  const done = () => qc.invalidateQueries({ queryKey: ["studio"] });
  const mark = useMutation({
    mutationFn: () => api.markUploaded({ key: video.key, video: link || undefined, short: short || undefined, privacy }),
    onSuccess: done,
  });
  const cancel = useMutation({ mutationFn: (id: string) => api.cancelTick(id), onSuccess: done });
  if (pending) {
    return (
      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
        <Badge tone="amber">{pending.action === "undo" ? "Undo waiting" : "Marked here"}</Badge>
        <span className="text-zinc-400">Waiting for your laptop to pick this up.</span>
        <Button variant="ghost" disabled={cancel.isPending} onClick={() => cancel.mutate(pending.id)}>
          Take it back
        </Button>
        <ErrorNote error={cancel.error} />
      </div>
    );
  }
  return (
    <form
      className="mt-2 grid gap-2 sm:grid-cols-[1fr_1fr_auto_auto] sm:items-end"
      onSubmit={(e) => {
        e.preventDefault();
        mark.mutate();
      }}
    >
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
      <Button type="submit" disabled={mark.isPending}>
        {video.ticked ? "Save the link" : "Mark as uploaded"}
      </Button>
      <div className="sm:col-span-4">
        <ErrorNote error={mark.error} />
      </div>
    </form>
  );
}

function ChannelCard({
  c,
  picked,
  onPick,
}: {
  c: StudioChannel;
  picked: boolean;
  onPick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onPick}
      aria-pressed={picked}
      aria-label={`${c.name}: ${c.counts.in_production} in production, ${c.counts.upload} to upload, ${c.counts.on_youtube} on YouTube. Show only ${c.name}`}
      className={clsx(
        "rounded-xl border bg-zinc-900/60 p-4 text-left transition hover:border-zinc-600",
        picked ? "border-indigo-500" : "border-zinc-800",
      )}
    >
      <div className="flex items-center gap-2">
        <Swatch channel={c} />
        <span className="font-medium">{c.name}</span>
        <span className="ml-auto text-xs text-zinc-500">{c.made_in}</span>
      </div>
      <div className="text-xs text-zinc-500">
        {c.handle}
        {c.paused && " · paused"}
      </div>
      {c.offline ? (
        <p className="mt-2 text-xs text-amber-300">Creator OS isn't running on your laptop, so only what's on YouTube shows.</p>
      ) : (
        <dl className="mt-3 grid grid-cols-4 gap-2 text-center text-xs text-zinc-400">
          {(
            [
              ["in production", c.counts.in_production],
              ["to upload", c.counts.upload],
              [c.counts.review === 1 ? "needs you" : "need you", c.counts.review],
              ["on YouTube", c.counts.on_youtube],
            ] as const
          ).map(([label, n]) => (
            <div key={label}>
              <dd className="text-lg font-semibold tabular-nums text-zinc-100">{n}</dd>
              <dt>{label}</dt>
            </div>
          ))}
        </dl>
      )}
      <p className="mt-2 text-xs text-zinc-500">
        {c.counts.failed ? (
          <span className="text-red-300">{c.counts.failed} failed</span>
        ) : c.paused ? (
          "Paused in the studio's settings"
        ) : c.reason === "On schedule" && c.next_due ? (
          `Next one starts ${when(c.next_due)}`
        ) : (
          c.reason ?? ""
        )}
      </p>
      <p className="text-xs text-zinc-600">
        {c.synced?.error
          ? `Couldn't read its YouTube page: ${c.synced.error}`
          : c.synced?.fetched_at
            ? `YouTube ${c.synced.source === "api" ? "uploads" : "public videos"} read ${when(c.synced.fetched_at)}`
            : "YouTube page not read yet"}
      </p>
    </button>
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
  const byChannel = Object.fromEntries(d.channels.map((c) => [c.slug, c]));
  const pending = Object.fromEntries(ticks.filter((t) => t.status === "pending").map((t) => [t.key, t]));
  const undo = useMutation({
    mutationFn: (key: string) => api.undoUploaded(key),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["studio"] }),
  });
  const toUpload = d.videos.filter((v) => v.state === "upload" && (!channel || v.channel === channel));
  const shown = d.videos.filter(
    (v) =>
      (!channel || v.channel === channel) &&
      matches(v, state) &&
      (!search || v.title.toLowerCase().includes(search.toLowerCase())),
  );
  const t = d.total;
  const failed = ticks.filter((x) => x.status === "failed");

  return (
    <div className="space-y-6">
      <div className="text-sm text-zinc-400">
        {d.on ? "Production is running" : "Production is stopped"}
        {d.creator_os === "offline" && " · Creator OS isn't running, so Fatal Flaws can't be shown in full"}
        {d.problem && <span className="text-red-300"> · The queue can't run: {d.problem}</span>}
      </div>

      <section aria-label="All channels in numbers" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Stat label="In production" value={t.in_production} hint="being researched, made or uploaded" />
        <Stat label="To upload" value={t.upload} hint={t.upload ? "finished, waiting for you" : "nothing waiting"} />
        <Stat label="Needs you" value={t.review} hint="to review or approve" />
        <Stat
          label="On YouTube"
          value={t.on_youtube}
          hint={`${t.public} public, ${t.on_youtube - t.public} not public or link not added`}
        />
        <Stat label="Queued topics" value={t.queued} hint="waiting their turn" />
        <Stat label="Failed" value={t.failed} hint={t.failed ? "needs a look on your laptop" : "none"} />
      </section>

      <section aria-label="Channels" className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {d.channels.map((c) => (
          <ChannelCard
            key={c.slug}
            c={c}
            picked={channel === c.slug}
            onPick={() => setChannel((now) => (now === c.slug ? "" : c.slug))}
          />
        ))}
      </section>

      {failed.length > 0 && (
        <Card className="border-red-900">
          <div className="mb-2 font-medium text-red-300">Ticks your studio couldn't record</div>
          <ul className="space-y-1 text-sm">
            {failed.map((x) => (
              <li key={x.id}>
                {x.title}: <span className="text-zinc-400">{x.error}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <section aria-labelledby="to-upload">
        <h2 id="to-upload" className="mb-2 text-base font-semibold">
          To upload {toUpload.length > 0 && <span className="text-zinc-500">({toUpload.length})</span>}
        </h2>
        {toUpload.length === 0 ? (
          <Empty>Nothing is waiting for you to upload.</Empty>
        ) : (
          <>
            <p className="mb-2 text-sm text-zinc-400">
              The files are on your laptop. Upload each one in YouTube Studio, then tick it here. The link is optional, and
              your studio records the tick the next time it syncs.
            </p>
            <ul className="space-y-3">
              {toUpload.map((v) => (
                <li key={v.key}>
                  <Card>
                    <div className="flex flex-wrap items-center gap-2">
                      <Swatch channel={byChannel[v.channel]} />
                      <span className="text-xs text-zinc-400">{byChannel[v.channel]?.name}</span>
                      <span className="font-medium">{v.title}</span>
                    </div>
                    {v.suggest[0] && (
                      <p className="mt-1 text-xs text-zinc-400">
                        A video with exactly this title is on the channel; its link is filled in.
                      </p>
                    )}
                    {v.meta && (
                      <details className="mt-1 text-xs">
                        <summary className="cursor-pointer text-indigo-300">Title, description and tags to paste</summary>
                        <div className="mt-1 space-y-1 whitespace-pre-wrap text-zinc-300">
                          <div>{v.meta.title}</div>
                          <div className="text-zinc-400">{v.meta.description}</div>
                          <div className="text-zinc-500">{v.meta.tags}</div>
                        </div>
                      </details>
                    )}
                    <TickForm video={v} pending={pending[v.key]} />
                  </Card>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      <section aria-labelledby="every-video">
        <div className="mb-2 flex flex-wrap items-end gap-3">
          <h2 id="every-video" className="mr-auto text-base font-semibold">
            Every video
          </h2>
          <Select aria-label="Channel" className="w-48" value={channel} onChange={(e) => setChannel(e.target.value)}>
            <option value="">Every channel</option>
            {d.channels.map((c) => (
              <option key={c.slug} value={c.slug}>
                {c.name}
              </option>
            ))}
          </Select>
          <Select aria-label="State" className="w-48" value={state} onChange={(e) => setState(e.target.value)}>
            {FILTERS.map((f) => (
              <option key={f.key} value={f.key}>
                {f.label}
              </option>
            ))}
          </Select>
          <Input
            aria-label="Search titles"
            className="w-56"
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
              <li key={v.key} className="flex flex-wrap items-start gap-3 p-3 text-sm">
                <div className="flex w-40 shrink-0 items-center gap-2 text-xs text-zinc-400">
                  <Swatch channel={byChannel[v.channel]} />
                  {byChannel[v.channel]?.name ?? v.channel}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{v.title}</div>
                  <div className="text-xs text-zinc-500">
                    {v.where}
                    {v.uploaded_at && ` · ${when(v.uploaded_at)}`}
                  </div>
                  {v.state === "failed" && v.error && <div className="text-xs text-red-300">{v.error}</div>}
                  <Links video={v} />
                </div>
                <Badge tone={STATE_TONE[v.state]}>{v.state_name || v.state}</Badge>
                {v.ticked &&
                  (pending[v.key] ? (
                    <Badge tone="amber">{pending[v.key].action === "undo" ? "Undo waiting" : "Tick waiting"}</Badge>
                  ) : (
                    <Button
                      variant="ghost"
                      disabled={undo.isPending}
                      onClick={() =>
                        window.confirm(`Put “${v.title}” back on the To upload list?`) && undo.mutate(v.key)
                      }
                    >
                      It isn't uploaded after all
                    </Button>
                  ))}
              </li>
            ))}
          </ul>
        )}
        <ErrorNote error={undo.error} />
      </section>
    </div>
  );
}

export function ChannelsPage() {
  const q = useQuery({ queryKey: ["studio"], queryFn: api.studio, refetchInterval: 30_000 });
  const s = q.data;
  return (
    <div>
      <PageHeader
        title="YouTube channels"
        subtitle={
          s?.snapshot_at
            ? `All four channels, as your studio last sent them (${when(s.snapshot_at)}).`
            : "All four channels, sent by the studio on your laptop."
        }
      />
      <ErrorNote error={q.error} />
      {s && (
        <div className="space-y-6">
          {s.connected && s.stale && (
            <div role="status" className="rounded-lg border border-amber-900 bg-amber-950/40 px-3 py-2 text-sm text-amber-200">
              {s.last_sync_at
                ? `Your laptop last sent an update ${when(s.last_sync_at)}, so this may be out of date.`
                : "Your studio hasn't sent an update yet."}{" "}
              Ticks you make here wait until it's back on.
            </div>
          )}
          {s.dashboard ? (
            <Board d={s.dashboard} ticks={s.ticks} />
          ) : s.connected ? (
            <Empty>Waiting for your studio's first update. Start the studio on your laptop with the sync key in studio.env.</Empty>
          ) : null}
          <ConnectCard status={s} />
        </div>
      )}
    </div>
  );
}
