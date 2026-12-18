import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { Badge, Button, Card, Empty, ErrorNote, Field, Input, PageHeader, Textarea, when } from "../components/ui";

function DocumentView({ id, onClose }: { id: string; onClose: () => void }) {
  const qc = useQueryClient();
  const doc = useQuery({ queryKey: ["document", id], queryFn: () => api.document(id) });
  const remove = useMutation({
    mutationFn: () => api.deleteDocument(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["knowledge"] });
      onClose();
    },
  });
  if (!doc.data) return <ErrorNote error={doc.error} />;
  const d = doc.data;
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-base font-semibold">{d.title}</h2>
        {d.is_demo && <Badge tone="amber">demo content</Badge>}
        <Badge>{d.source_kind.replace("_", " ")}</Badge>
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
        <Button variant="danger" onClick={() => confirm("Delete this document?") && remove.mutate()}>
          Delete
        </Button>
      </div>
      <div className="mt-1 text-xs text-zinc-500">
        Added {when(d.created_at)}
        {d.run_id && (
          <>
            {" · "}
            <Link className="text-indigo-300 hover:underline" to={`/runs/${d.run_id}`}>
              from a workflow run
            </Link>
          </>
        )}
        {d.source_url && <> · {d.source_url}</>}
      </div>
      <pre className="mt-3 max-h-[60vh] overflow-auto whitespace-pre-wrap text-sm text-zinc-200">{d.content}</pre>
    </Card>
  );
}

export function KnowledgePage() {
  const qc = useQueryClient();
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const docs = useQuery({ queryKey: ["knowledge", search], queryFn: () => api.knowledge(search || undefined) });
  const add = useMutation({
    mutationFn: () => api.createDocument({ title, content }),
    onSuccess: (d) => {
      qc.invalidateQueries({ queryKey: ["knowledge"] });
      setTitle("");
      setContent("");
      setAdding(false);
      setOpen(d.id);
    },
  });

  return (
    <div className="space-y-4">
      <PageHeader
        title="Knowledge base"
        subtitle="Your notes and saved reports. The research assistant searches here first and saves approved reports back."
        actions={<Button onClick={() => setAdding((a) => !a)}>{adding ? "Cancel" : "Add a note"}</Button>}
      />
      {adding && (
        <Card className="space-y-3">
          <Field label="Title">
            <Input value={title} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          <Field label="Content">
            <Textarea rows={8} value={content} onChange={(e) => setContent(e.target.value)} />
          </Field>
          <ErrorNote error={add.error} />
          <Button disabled={!title.trim() || !content.trim() || add.isPending} onClick={() => add.mutate()}>
            Save note
          </Button>
        </Card>
      )}
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setSearch(query.trim());
        }}
      >
        <Input placeholder="Search your knowledge base" value={query} onChange={(e) => setQuery(e.target.value)} />
        <Button type="submit">Search</Button>
        {search && (
          <Button
            type="button"
            variant="ghost"
            onClick={() => {
              setQuery("");
              setSearch("");
            }}
          >
            Clear
          </Button>
        )}
      </form>
      {open && <DocumentView id={open} onClose={() => setOpen(null)} />}
      <ErrorNote error={docs.error} />
      {docs.data?.length === 0 && (
        <Empty>{search ? "Nothing matches that search." : "No documents yet. Add a note or run the research assistant."}</Empty>
      )}
      <div className="space-y-2">
        {docs.data?.map((d) => (
          <button key={d.id} onClick={() => setOpen(d.id)} className="block w-full text-left">
            <Card className="hover:border-zinc-700">
              <div className="flex flex-wrap items-center gap-2">
                <span className="mr-auto font-medium">{d.title}</span>
                {d.is_demo && <Badge tone="amber">demo content</Badge>}
                <Badge>{d.source_kind.replace("_", " ")}</Badge>
                <span className="text-xs text-zinc-500">{when(d.created_at)}</span>
              </div>
              <p className="mt-1 line-clamp-2 text-sm text-zinc-400">{d.snippet}</p>
            </Card>
          </button>
        ))}
      </div>
    </div>
  );
}
