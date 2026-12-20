import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Clapperboard, LockKeyhole, Pause, Play, Plus, SlidersHorizontal } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import type { StudioDashboard, StudioJob, StudioPackage, StudioProduction, StudioRouting, StudioStatus } from "../api/types";
import { Badge, Button, ErrorNote, Field, Input, Select } from "../components/ui";

type Send = (body: Record<string, unknown>, done?: () => void) => void;
const modelName = (key: string) => key === "codex" ? "Codex" : "Claude";

function routeText(r: StudioRouting) {
  const first = modelName(r.primary);
  const second = first === "Codex" ? "Claude" : "Codex";
  if (r.mode === "single") return first + " only";
  if (r.mode === "fallback") return first + " first · " + second + " fallback";
  return first + " for research and checks · " + second + " for scripts and SEO";
}

function Models({ initial, send, busy }: { initial: StudioRouting; send: Send; busy: boolean }) {
  const [prefs, set] = useState(initial);
  const [saved, setSaved] = useState(false);
  function change(next: Partial<StudioRouting>) {
    set({ ...prefs, ...next });
    setSaved(false);
  }
  return (
    <form className="space-y-4 bg-zinc-950/40 p-5" onSubmit={(e) => {
      e.preventDefault();
      send({ action: "preferences", preferences: prefs }, () => setSaved(true));
    }}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Default assistant">
          <Select value={prefs.primary} onChange={e => change({primary: e.target.value as StudioRouting["primary"]})}>
            <option value="codex">Codex · ChatGPT Plus</option><option value="claude">Claude Code · Pro</option>
          </Select>
        </Field>
        <Field label="How to divide the work">
          <Select value={prefs.mode} onChange={e => change({mode: e.target.value as StudioRouting["mode"]})}>
            <option value="split">Split stages with fallback</option>
            <option value="fallback">Default first with fallback</option>
            <option value="single">Default only</option>
          </Select>
        </Field>
        {(["codex_model", "claude_model"] as const).map(field =>
          <Field key={field} label={field === "codex_model" ? "Codex model ID" : "Claude model ID"}>
            <Input value={prefs[field]} placeholder="Use the CLI default" maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9_.\-]*"
              onChange={e => change({ [field]: e.target.value })} />
          </Field>)}
      </div>
      <p className="text-sm text-indigo-200">{routeText(prefs)}</p>
      <p className="text-xs leading-5 text-zinc-400">Applies to new jobs. Use model IDs available in your signed-in laptop CLIs. Subscription limits apply. Paid API routes and GPU video generation are off.</p>
      <Button disabled={busy}>Save defaults</Button>
      {saved && <span role="status" className="ml-3 text-sm text-emerald-300">Saved for new jobs</span>}
    </form>
  );
}

function Review({ item, job, send, disabled }: { item: StudioPackage; job: StudioJob; send: Send; disabled: boolean }) {
  const [kids, setKids] = useState("");
  const [altered, setAltered] = useState("");
  const [watched, setWatched] = useState(false);
  const grant = job.approvals[item.key];
  const fields = { id: job.id, key: item.key, digest: item.digest };
  const answers = <><option value="">Choose an answer</option><option value="yes">Yes</option><option value="no">No</option></>;
  return <div className="mt-3 rounded-lg border border-zinc-800 bg-zinc-950/60 p-4 text-sm">
    <div className="flex flex-wrap items-center gap-2">
      <Badge tone="indigo">{item.format === "long" ? "Long video" : "Short"}</Badge>
      <span className="min-w-0 flex-1 break-words font-medium">{item.title}</span>
      {item.youtube_id && <a className="flex items-center gap-1 text-emerald-300" href={`https://studio.youtube.com/video/${item.youtube_id}/edit`} target="_blank" rel="noreferrer">Private · Open Studio <ArrowUpRight size={15}/></a>}
    </div>
    {!item.youtube_id && <details className="mt-2">
      <summary className="cursor-pointer text-indigo-300">{grant ? "Approval waiting for laptop" : "Review this file"}</summary>
      <p className="mt-3 break-all text-xs text-zinc-400">Destination · {item.channel_id}</p>
      <p className="my-2 break-all font-mono text-xs text-zinc-400">SHA-256 · {item.digest}</p>
      {grant ? <div className="flex flex-wrap items-center gap-3 text-xs text-amber-200">
        Expires at {new Date(grant.expires * 1000).toLocaleTimeString()}
        <Button variant="ghost" onClick={() => send({action:"revoke", ...fields})}>Revoke pending approval</Button>
      </div> : <>
        <div className="my-3 grid gap-3 sm:grid-cols-2">
          <Field label="Made for kids?"><Select value={kids} onChange={e=>setKids(e.target.value)}>{answers}</Select></Field>
          <Field label="Realistic altered or synthetic content?"><Select value={altered} onChange={e=>setAltered(e.target.value)}>{answers}</Select></Field>
        </div>
        <label className="mb-3 flex items-start gap-2 text-zinc-300">
          <input className="mt-1 accent-indigo-400" type="checkbox" checked={watched} onChange={e=>setWatched(e.target.checked)} />
          I reviewed this video, its metadata, rights and destination on my laptop.
        </label>
        <Button disabled={disabled || !watched || !kids || !altered}
          onClick={() => send({action:"approve", ...fields, made_for_kids:kids==="yes", altered_content:altered==="yes"})}>
          <LockKeyhole size={14}/> Approve one Private upload
        </Button>
        <p className="mt-2 text-xs text-zinc-400">Valid for 15 minutes. Each Short needs separate approval. Release manually in YouTube Studio.</p>
      </>}
    </details>}
  </div>;
}

function Job({ job, dashboard, send, disabled }: { job: StudioJob; dashboard: StudioDashboard; send: Send; disabled: boolean }) {
  const done = job.state === "complete" || job.state === "cancelled";
  const ch = dashboard.channels.find(c => c.slug === job.channel);
  const url = job.channel === "fatal-flaws" ? "http://127.0.0.1:8000/#/publishing" : `http://127.0.0.1:8800/projects/${job.project}`;
  const [confirm, setConfirm] = useState(false);
  return <article className="min-w-0 border-t border-zinc-800 p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-400">
        <span className="h-2 w-2 rounded-full" style={{backgroundColor:ch?.colour[0]}} />{ch?.name ?? job.channel}
        <span>·</span>{new Date(job.created).toLocaleString()}
      </div>
      <Badge tone={job.state === "blocked" ? "amber" : job.state === "complete" ? "green" : "indigo"}>{job.state}</Badge>
    </div>
    <h3 className="mt-2 break-words font-medium">{job.topic}</h3>
    <p className="my-1 text-sm text-zinc-300">{job.stage}</p>
    <p className="break-words text-xs leading-5 text-zinc-400">{routeText(job.routing)}</p>
    <div className="mt-2 flex flex-wrap items-center gap-4 text-xs">
      {job.project && <a className="flex items-center gap-1 text-indigo-300" href={url} target="_blank" rel="noreferrer">Open on laptop <ArrowUpRight size={13}/></a>}
      {!done && job.state !== "uploading" && (!confirm
        ? <button className="text-zinc-400 hover:text-red-300" onClick={()=>setConfirm(true)}>Cancel job</button>
        : <><button className="text-red-300" onClick={()=>send({action:"cancel", id:job.id})}>Stop future stages</button><button onClick={()=>setConfirm(false)}>Keep job</button></>)}
    </div>
    {job.state !== "cancelled" && job.packages.map(item =>
      <Review key={item.key+item.digest} item={item} job={job} send={send} disabled={disabled || job.state !== "review"} />)}
  </article>;
}

export function ProductionDesk({ dashboard, desk }: { dashboard: StudioDashboard; desk: StudioProduction }) {
  const cache = useQueryClient();
  const [models, setModels] = useState(false);
  const [channel, setChannel] = useState("");
  const [topic, setTopic] = useState("");
  const [angle, setAngle] = useState("");
  const [showAll, setShowAll] = useState(false);
  const action = useMutation({
    mutationFn: api.production,
    onSuccess: (production) => {
      cache.setQueryData<StudioStatus>(["studio"], old => old && ({...old, production}));
      void cache.invalidateQueries({queryKey:["studio"]});
    },
  });
  const busy = action.isPending;
  const send: Send = (body, done) => {
    if (!busy) action.mutate(body, {onSuccess: () => done?.()});
  };
  const online = !!desk.seen && Date.now()/1000 - desk.seen < 180;
  const active = desk.jobs.filter(j=>!["complete","cancelled"].includes(j.state));
  const archive = desk.jobs.filter(j=>["complete","cancelled"].includes(j.state));
  const reviewing = active.filter(j=>j.state==="review").length;
  return <section aria-label="Production desk" className="overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900/70 shadow-lg">
    <div className="flex flex-wrap items-center justify-between gap-4 border-b border-zinc-800 bg-gradient-to-r from-indigo-950/70 to-zinc-900 px-5 py-4">
      <div className="flex items-center gap-3">
        <div className="rounded-xl bg-indigo-400/10 p-2.5 text-indigo-300 ring-1 ring-indigo-400/20"><Clapperboard size={21}/></div>
        <div><h2 className="font-semibold tracking-tight">Production desk</h2>
          <p className="mt-0.5 flex items-center gap-1.5 text-xs text-zinc-400">
            <span className={`h-1.5 w-1.5 rounded-full ${online ? "bg-emerald-400" : "bg-amber-400"}`}/>
            {desk.paused ? "Queue paused" : online ? "Laptop connected" : "Waiting for worker"} · {active.length} active · {reviewing} to review
          </p>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="ghost" aria-expanded={models} onClick={()=>setModels(!models)}><SlidersHorizontal size={14}/> Models</Button>
        <Button variant="ghost" disabled={busy} onClick={()=>send({action:desk.paused ? "resume":"pause"})}>
          {desk.paused ? <Play size={14}/> : <Pause size={14}/>} {desk.paused ? "Resume" : "Pause queue"}
        </Button>
      </div>
    </div>
    {models && <Models initial={desk.preferences} send={send} busy={busy}/>}
    <form className="space-y-3 p-5" onSubmit={e=>{
      e.preventDefault();
      if (channel && topic.trim().length >= 3 && !busy && !desk.paused) {
        send({action:"create", id:crypto.randomUUID(), channel, topic:topic.trim(), angle:angle.trim()}, ()=>{
          setTopic(""); setAngle("");
        });
      }
    }}>
      <div className="grid items-end gap-3 md:grid-cols-[minmax(175px,1fr)_2fr_auto]">
        <Field label="Channel">
          <Select required value={channel} onChange={e=>{setChannel(e.target.value);setTopic("");}}>
            <option value="">Select a channel</option>
            {dashboard.channels.map(c=><option key={c.slug} value={c.slug} disabled={c.paused}>{c.name}{c.paused?" (paused)":""}</option>)}
          </Select>
        </Field>
        <Field label="Video topic">
          <Input required minLength={3} maxLength={150} list="topic-pool" value={topic} onChange={e=>setTopic(e.target.value)} placeholder="Choose an idea or enter your own" />
          <datalist id="topic-pool">{dashboard.videos.filter(v=>v.channel===channel && v.state==="queued").map(v=><option key={v.key} value={v.title}/>)}</datalist>
        </Field>
        <Button className="justify-center py-2" disabled={desk.paused || busy || !channel || topic.trim().length < 3}><Plus size={16}/> Queue video</Button>
      </div>
      <details><summary className="w-fit cursor-pointer text-xs text-indigo-300">Add an editorial angle</summary>
        <Input className="mt-2" aria-label="Editorial angle" value={angle} maxLength={300} placeholder="What should the audience learn?" onChange={e=>setAngle(e.target.value)}/>
      </details>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-400">
        <span>{routeText(desk.preferences)}</span>
        <span className="flex items-center gap-1.5 text-emerald-300"><LockKeyhole size={12}/> Approval required · Private only</span>
      </div>
      {(!online || desk.paused) && <p role="status" className="text-xs leading-5 text-amber-200">
        {desk.paused ? "Pending approvals cleared. Work already in progress may finish. The separate laptop schedule is unchanged." : "Start the updated studio and Creator OS on your laptop. Queued work waits here until sync resumes."}
      </p>}
      <ErrorNote error={action.error}/>
    </form>
    {active.map(job=><Job key={job.id} job={job} dashboard={dashboard} send={send} disabled={busy || !online || desk.paused}/>)}
    {!!archive.length && <>
      <button className="w-full border-t border-zinc-800 px-5 py-3 text-left text-sm text-zinc-400 hover:text-zinc-100"
        aria-expanded={showAll} onClick={()=>setShowAll(!showAll)}>{showAll?"Hide":"Show"} recent history ({archive.length})</button>
      {showAll && archive.map(job=><Job key={job.id} job={job} dashboard={dashboard} send={send} disabled/>)}
    </>}
  </section>;
}
