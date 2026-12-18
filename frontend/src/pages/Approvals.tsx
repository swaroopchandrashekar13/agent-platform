import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, MessageSquare, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Approval } from "../api/types";
import { Badge, Button, Card, Empty, ErrorNote, Input, PageHeader, StatusBadge, Textarea, when } from "../components/ui";

function ApprovalCard({ approval }: { approval: Approval }) {
  const qc = useQueryClient();
  const isTool = approval.kind === "tool_call";
  const original = isTool
    ? JSON.stringify(approval.payload.args ?? {}, null, 2)
    : String(approval.payload.output ?? "");
  const [text, setText] = useState(original);
  const [note, setNote] = useState("");
  const [feedback, setFeedback] = useState("");
  const [mode, setMode] = useState<"view" | "revise">("view");
  const edited = text !== original;
  const done = () => {
    qc.invalidateQueries({ queryKey: ["approvals"] });
    qc.invalidateQueries({ queryKey: ["control-status"] });
  };

  const approve = useMutation({
    mutationFn: () => {
      if (!edited) return api.approve(approval.id, undefined, note || undefined);
      const payload = isTool ? { args: JSON.parse(text) as Record<string, unknown> } : { output: text };
      return api.approve(approval.id, payload, note || undefined);
    },
    onSuccess: done,
  });
  const reject = useMutation({ mutationFn: () => api.reject(approval.id, note || undefined), onSuccess: done });
  const revise = useMutation({ mutationFn: () => api.revise(approval.id, feedback), onSuccess: done });
  const error = approve.error || reject.error || revise.error;

  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-sm font-semibold">{approval.title}</h2>
        <Badge tone={isTool ? "amber" : "indigo"}>{isTool ? `tool: ${approval.tool_name}` : "step output"}</Badge>
        <Badge tone={approval.risk === "high" ? "red" : "amber"}>{approval.risk} risk</Badge>
        {approval.payload.is_demo_output && <Badge tone="amber">demo output</Badge>}
      </div>
      <div className="mt-1 text-xs text-zinc-500">
        {approval.workflow_name ?? "Workflow"} · {approval.agent_name ?? "agent"} · asked {when(approval.created_at)}
        {approval.run_id && (
          <>
            {" · "}
            <Link to={`/runs/${approval.run_id}`} className="text-indigo-300 hover:underline">
              open run
            </Link>
          </>
        )}
      </div>
      <p className="mt-3 text-xs text-zinc-400">
        {isTool
          ? "The agent wants to make this call. Nothing happens until you approve. You can edit the arguments first."
          : "The workflow waits for your review. Approve as is, edit the text and approve, ask for changes, or reject."}
      </p>
      <Textarea
        aria-label={isTool ? "Tool arguments" : "Step output"}
        className="mt-2"
        rows={isTool ? 6 : 12}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      {mode === "revise" ? (
        <div className="mt-3 space-y-2">
          <Textarea
            aria-label="What should change"
            rows={3}
            placeholder="What should the agent change?"
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
          />
          <div className="flex gap-2">
            <Button disabled={feedback.trim().length < 3 || revise.isPending} onClick={() => revise.mutate()}>
              <MessageSquare size={14} /> Send back for changes
            </Button>
            <Button variant="ghost" onClick={() => setMode("view")}>
              Back
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Input
            aria-label="Note"
            className="max-w-xs"
            placeholder="Optional note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <Button disabled={approve.isPending} onClick={() => approve.mutate()}>
            <Check size={14} /> {edited ? "Approve with edits" : "Approve"}
          </Button>
          {!isTool && (
            <Button variant="ghost" onClick={() => setMode("revise")}>
              <MessageSquare size={14} /> Request changes
            </Button>
          )}
          <Button variant="danger" disabled={reject.isPending} onClick={() => reject.mutate()}>
            <X size={14} /> Reject
          </Button>
        </div>
      )}
      <div className="mt-2">
        <ErrorNote error={error instanceof SyntaxError ? new Error("The arguments must be valid JSON.") : error} />
      </div>
    </Card>
  );
}

export function ApprovalsPage() {
  const pending = useQuery({
    queryKey: ["approvals", "pending"],
    queryFn: () => api.approvals("pending"),
    refetchInterval: 5000,
  });
  const history = useQuery({ queryKey: ["approvals", "all"], queryFn: () => api.approvals() });
  const decided = (history.data ?? []).filter((a) => a.status !== "pending");

  return (
    <>
      <PageHeader
        title="Approvals"
        subtitle="Steps marked for review and tool calls that act outside TraceForge wait here for your decision."
      />
      <ErrorNote error={pending.error} />
      <div className="space-y-4">
        {pending.data?.length === 0 && <Empty>Nothing is waiting for you.</Empty>}
        {pending.data?.map((a) => <ApprovalCard key={a.id} approval={a} />)}
      </div>
      <Card className="mt-8">
        <h2 className="mb-3 text-sm font-semibold">Decided</h2>
        {decided.length === 0 ? (
          <p className="text-sm text-zinc-500">No decisions yet.</p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-zinc-500">
              <tr>
                <th className="py-1">Request</th>
                <th>Decision</th>
                <th>Note</th>
                <th>When</th>
              </tr>
            </thead>
            <tbody>
              {decided.map((a) => (
                <tr key={a.id} className="border-t border-zinc-800">
                  <td className="py-2 pr-2">{a.title}</td>
                  <td>
                    <StatusBadge status={a.status} />
                    {a.edited_payload && <span className="ml-1 text-xs text-zinc-500">edited</span>}
                  </td>
                  <td className="text-xs text-zinc-400">{a.response_note ?? ""}</td>
                  <td className="text-xs text-zinc-500">{when(a.decided_at ?? a.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
