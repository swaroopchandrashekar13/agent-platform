import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api/client";
import type { Video, YouTubeStatus } from "../api/types";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Select, Stat, StatusBadge, Textarea, when } from "../components/ui";

const minutes = (s: number | null) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}` : "-");
const mb = (b: number) => `${(b / 1e6).toFixed(1)} MB`;

const CONNECT_RESULT: Record<string, string> = {
  connected: "Your YouTube channel is connected.",
  cancelled: "Connecting YouTube was cancelled.",
  failed: "Connecting YouTube failed. Try again, and check the server log if it keeps failing.",
};

function ChannelCard({ status }: { status: YouTubeStatus }) {
  const qc = useQueryClient();
  const connect = useMutation({
    mutationFn: api.connectYouTube,
    onSuccess: ({ url }) => window.location.assign(url),
  });
  const disconnect = useMutation({
    mutationFn: api.disconnectYouTube,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["youtube-status"] }),
  });
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-3">
        <div className="mr-auto">
          <div className="font-medium">YouTube channel</div>
          <div className="text-sm text-zinc-400">
            {status.connected
              ? `Connected to ${status.channel_title || status.channel_id} since ${when(status.connected_at)}`
              : status.oauth_configured
                ? "Not connected. Connecting lets TraceForge upload videos you approve and read their statistics."
                : "YouTube isn't set up on this server (no Google OAuth client). See docs/YOUTUBE_PIPELINE.md."}
          </div>
          {status.last_error && <div className="mt-1 text-sm text-red-400">{status.last_error}</div>}
        </div>
        {status.connected ? (
          <Button
            variant="ghost"
            disabled={disconnect.isPending}
            onClick={() => window.confirm("Disconnect your channel? TraceForge's access is revoked.") && disconnect.mutate()}
          >
            Disconnect
          </Button>
        ) : (
          <Button disabled={!status.oauth_configured || connect.isPending} onClick={() => connect.mutate()}>
            Connect YouTube
          </Button>
        )}
      </div>
      <div className="mt-3 flex flex-wrap gap-2 text-xs">
        <Badge tone={status.publishing_enabled ? "green" : "zinc"}>
          {status.publishing_enabled ? "publishing on (every upload needs your approval)" : "publishing off"}
        </Badge>
        <Badge tone={status.voice_engines.flite ? "green" : "amber"}>
          {status.voice_engines.flite ? "offline voice ready" : "no offline voice on this server"}
        </Badge>
        <Badge tone={status.api_key_saved ? "green" : "zinc"}>
          {status.api_key_saved ? "YouTube research key saved" : "no YouTube research key"}
        </Badge>
      </div>
      {!status.publishing_enabled && status.publishing_note && (
        <p className="mt-2 text-xs text-zinc-500">{status.publishing_note}</p>
      )}
      {!status.api_key_saved && (
        <p className="mt-2 text-xs text-zinc-500">
          To include similar videos in research, add a YouTube Data API key as the secret{" "}
          <code>youtube_api_key</code> on the <Link className="underline" to="/settings">Settings</Link> page.
        </p>
      )}
      <ErrorNote error={connect.error || disconnect.error} />
    </Card>
  );
}

function Metadata({ video }: { video: Video }) {
  const qc = useQueryClient();
  const [title, setTitle] = useState(video.title);
  const [description, setDescription] = useState(video.description);
  const [tags, setTags] = useState(video.tags.join(", "));
  const [privacy, setPrivacy] = useState(video.privacy);
  const locked = ["publish_requested", "published"].includes(video.status);
  const save = useMutation({
    mutationFn: () =>
      api.updateVideo(video.id, {
        title,
        description,
        privacy,
        tags: tags.split(",").map((t) => t.trim()).filter(Boolean),
      }),
    onSuccess: (v) => qc.setQueryData(["video", video.id], v),
  });
  return (
    <Card>
      <div className="mb-3 font-medium">Title, description and tags</div>
      <div className="grid gap-3">
        <Field label={`Title (${title.length}/100)`}>
          <Input value={title} maxLength={100} disabled={locked} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <Field label="Description">
          <Textarea rows={6} value={description} disabled={locked} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <div className="grid gap-3 md:grid-cols-2">
          <Field label="Tags" hint="Separated by commas">
            <Input value={tags} disabled={locked} onChange={(e) => setTags(e.target.value)} />
          </Field>
          <Field label="Privacy when published">
            <Select value={privacy} disabled={locked} onChange={(e) => setPrivacy(e.target.value as Video["privacy"])}>
              <option value="private">Private</option>
              <option value="unlisted">Unlisted</option>
              <option value="public">Public</option>
            </Select>
          </Field>
        </div>
      </div>
      {!locked && (
        <div className="mt-3">
          <Button variant="ghost" disabled={save.isPending} onClick={() => save.mutate()}>
            Save
          </Button>
        </div>
      )}
      <ErrorNote error={save.error} />
    </Card>
  );
}

function Publish({ video, status }: { video: Video; status: YouTubeStatus }) {
  const qc = useQueryClient();
  const [schedule, setSchedule] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const publish = useMutation({
    mutationFn: () => api.publishVideo(video.id, schedule ? new Date(schedule).toISOString() : null),
    onSuccess: (r) => {
      setMessage(r.message);
      qc.invalidateQueries({ queryKey: ["video", video.id] });
      qc.invalidateQueries({ queryKey: ["videos"] });
    },
  });
  const refresh = useMutation({
    mutationFn: () => api.refreshVideoStats(video.id),
    onSuccess: (v) => qc.setQueryData(["video", video.id], v),
  });

  if (video.status === "published") {
    return (
      <Card>
        <div className="flex flex-wrap items-center gap-3">
          <div className="mr-auto">
            <div className="font-medium">On YouTube</div>
            <a className="text-sm text-indigo-300 hover:underline" href={video.youtube_url ?? "#"} target="_blank" rel="noreferrer noopener">
              {video.youtube_url}
            </a>
            <div className="text-xs text-zinc-500">Uploaded {when(video.published_at)} as {video.privacy}</div>
          </div>
          <Button variant="ghost" disabled={refresh.isPending || !status.connected} onClick={() => refresh.mutate()}>
            Refresh statistics
          </Button>
        </div>
        <ErrorNote error={refresh.error} />
      </Card>
    );
  }
  const blocked = !status.publishing_enabled
    ? status.publishing_note
    : !status.connected
      ? "Connect your YouTube channel first."
      : video.status !== "ready" && video.status !== "failed"
        ? "The video isn't finished yet."
        : null;
  return (
    <Card>
      <div className="font-medium">Publish</div>
      {video.status === "publish_requested" ? (
        <p className="mt-2 text-sm text-amber-300">
          The upload is waiting for your approval on the <Link className="underline" to="/approvals">Approvals</Link> page.
          You can still change the title, description and privacy there before approving.
        </p>
      ) : (
        <>
          <p className="mt-2 text-sm text-zinc-400">
            Publishing queues an upload with the details above. Nothing is sent to YouTube until you approve it on the
            Approvals page.
          </p>
          <div className="mt-3 flex flex-wrap items-end gap-3">
            <Field label="Schedule (optional)" hint="Uploaded as private, made public by YouTube at this time">
              <Input type="datetime-local" value={schedule} onChange={(e) => setSchedule(e.target.value)} />
            </Field>
            <Button disabled={Boolean(blocked) || publish.isPending} onClick={() => publish.mutate()}>
              Publish to YouTube
            </Button>
          </div>
          {blocked && <p className="mt-2 text-xs text-zinc-500">{blocked}</p>}
        </>
      )}
      {message && <p className="mt-2 text-sm text-green-300">{message}</p>}
      <ErrorNote error={publish.error} />
    </Card>
  );
}

function StatsPanel({ video }: { video: Video }) {
  if (!video.youtube_video_id) return null;
  const latest = video.latest_stats;
  if (!latest) {
    return <Empty>No statistics yet. Choose Refresh statistics to read them from YouTube.</Empty>;
  }
  const series = video.stats.map((s) => ({ at: new Date(s.captured_at).toLocaleDateString(), views: s.views }));
  return (
    <div className="space-y-3">
      <div className="grid gap-3 md:grid-cols-4">
        <Stat label="Views" value={latest.views.toLocaleString()} hint={`read ${when(latest.captured_at)}`} />
        <Stat label="Likes" value={latest.likes.toLocaleString()} />
        <Stat label="Comments" value={latest.comments.toLocaleString()} />
        <Stat
          label="Watch time"
          value={latest.watch_minutes !== null ? `${latest.watch_minutes.toFixed(0)} min` : "-"}
          hint={latest.watch_minutes === null ? "YouTube Analytics lags by a few days" : undefined}
        />
      </div>
      {series.length > 1 && (
        <Card>
          <div className="mb-2 text-sm text-zinc-400">Views at each refresh</div>
          <div className="h-48">
            <ResponsiveContainer>
              <LineChart data={series}>
                <CartesianGrid stroke="#27272a" />
                <XAxis dataKey="at" stroke="#71717a" fontSize={12} />
                <YAxis stroke="#71717a" fontSize={12} allowDecimals={false} />
                <Tooltip contentStyle={{ background: "#18181b", border: "1px solid #3f3f46" }} />
                <Line type="monotone" dataKey="views" stroke="#818cf8" dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </Card>
      )}
    </div>
  );
}

function VideoDetail({ id, status }: { id: string; status: YouTubeStatus }) {
  const qc = useQueryClient();
  const video = useQuery({ queryKey: ["video", id], queryFn: () => api.video(id) });
  const remove = useMutation({
    mutationFn: () => api.deleteVideo(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["videos"] });
      window.history.back();
    },
  });
  if (video.isLoading) return <div className="text-sm text-zinc-500">Loading...</div>;
  if (video.error || !video.data) return <ErrorNote error={video.error ?? "Video not found"} />;
  const v = video.data;
  const asset = (kind: string) => v.assets.find((a) => a.kind === kind);
  const file = asset("video");
  const thumb = asset("thumbnail");
  return (
    <div className="space-y-4">
      <PageHeader
        title={v.title || v.topic}
        subtitle={`${minutes(v.duration_seconds)} · ${v.scenes.length} scenes · voice ${v.voice || "-"}`}
        actions={
          <div className="flex items-center gap-2">
            {v.is_demo && <Badge tone="amber">demo content</Badge>}
            <StatusBadge status={v.status} />
            {v.run_id && (
              <Link className="text-sm text-zinc-400 hover:underline" to={`/runs/${v.run_id}`}>
                Pipeline run
              </Link>
            )}
          </div>
        }
      />
      {v.is_demo && (
        <div className="rounded-lg border border-amber-900 bg-amber-950/40 px-4 py-3 text-sm text-amber-200">
          The script was written by the offline demo model, so the narration is placeholder text and every slide is
          marked DEMO CONTENT. Connect a real model and run the pipeline again before publishing.
        </div>
      )}
      {v.error && <ErrorNote error={v.error} />}
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-3 lg:col-span-2">
          {file ? (
            <video className="w-full rounded-lg border border-zinc-800 bg-black" controls preload="metadata" poster={thumb?.url}>
              <source src={file.url} type="video/mp4" />
              {asset("subtitles") && <track kind="captions" label="Captions" src={asset("subtitles")!.url} />}
            </video>
          ) : (
            <Empty>The video hasn't been rendered yet.</Empty>
          )}
          <div className="flex flex-wrap gap-3 text-sm">
            {v.assets.map((a) => (
              <a key={a.id} className="text-indigo-300 hover:underline" href={a.url} download>
                {a.kind} ({mb(a.size_bytes)})
              </a>
            ))}
          </div>
        </div>
        <div className="space-y-3">
          {thumb ? (
            <img className="w-full rounded-lg border border-zinc-800" src={thumb.url} alt={`Thumbnail for ${v.title}`} />
          ) : (
            <Empty>No thumbnail yet.</Empty>
          )}
          <Publish video={v} status={status} />
        </div>
      </div>
      <StatsPanel video={v} />
      <Metadata key={v.updated_at} video={v} />
      <Card>
        <div className="mb-2 font-medium">Script</div>
        <ol className="space-y-3 text-sm">
          {v.scenes.map((s, i) => (
            <li key={i}>
              <div className="text-zinc-300">
                {i + 1}. {s.heading || "Scene"} <span className="text-xs text-zinc-500">({s.seconds.toFixed(1)}s)</span>
              </div>
              <p className="text-zinc-400">{s.narration}</p>
            </li>
          ))}
        </ol>
      </Card>
      <div>
        <Button
          variant="danger"
          disabled={remove.isPending || v.status === "publish_requested"}
          onClick={() => window.confirm("Delete this video and its files from TraceForge?") && remove.mutate()}
        >
          Delete from TraceForge
        </Button>
        <ErrorNote error={remove.error} />
      </div>
    </div>
  );
}

export function VideosPage() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const result = params.get("youtube");
  const status = useQuery({ queryKey: ["youtube-status"], queryFn: api.youtubeStatus });
  const videos = useQuery({ queryKey: ["videos"], queryFn: api.videos, enabled: !id });
  useEffect(() => {
    if (!result) return;
    const t = window.setTimeout(() => setParams({}, { replace: true }), 8000);
    return () => window.clearTimeout(t);
  }, [result, setParams]);

  if (!status.data) return <ErrorNote error={status.error} />;
  if (id) return <VideoDetail id={id} status={status.data} />;
  return (
    <div className="space-y-4">
      <PageHeader
        title="Videos"
        subtitle="Made by the YouTube video pipeline. Install it from Workflows, then start a run with your topic."
      />
      {result && CONNECT_RESULT[result] && (
        <div role="status" className="rounded-lg border border-zinc-800 bg-zinc-900 px-4 py-3 text-sm">
          {CONNECT_RESULT[result]}
        </div>
      )}
      <ChannelCard status={status.data} />
      <ErrorNote error={videos.error} />
      {videos.data?.length === 0 && (
        <Empty>
          No videos yet. Go to <Link className="underline" to="/workflows">Workflows</Link>, install "YouTube video pipeline"
          and run it with a topic.
        </Empty>
      )}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {videos.data?.map((v) => (
          <Link key={v.id} to={`/videos/${v.id}`} className="block">
            <Card className="h-full hover:border-zinc-600">
              {v.thumbnail_url ? (
                <img className="mb-3 aspect-video w-full rounded object-cover" src={v.thumbnail_url} alt="" />
              ) : (
                <div className="mb-3 flex aspect-video items-center justify-center rounded bg-zinc-900 text-xs text-zinc-600">
                  no thumbnail yet
                </div>
              )}
              <div className="font-medium">{v.title || v.topic}</div>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-zinc-500">
                <StatusBadge status={v.status} />
                {v.is_demo && <Badge tone="amber">demo content</Badge>}
                <span>{minutes(v.duration_seconds)}</span>
                {v.latest_stats && <span>{v.latest_stats.views.toLocaleString()} views</span>}
                <span className="ml-auto">{when(v.created_at)}</span>
              </div>
            </Card>
          </Link>
        ))}
      </div>
    </div>
  );
}
