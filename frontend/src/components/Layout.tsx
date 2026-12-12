import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  Activity,
  Bell,
  BookOpen,
  Bot,
  Briefcase,
  CheckSquare,
  Coins,
  GraduationCap,
  LayoutDashboard,
  LogOut,
  Octagon,
  Play,
  Radio,
  Receipt,
  Settings,
  UserRound,
  Workflow,
} from "lucide-react";
import { useState } from "react";
import { Link, NavLink, Outlet } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../auth";
import { Button, when } from "./ui";

const nav = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/live", label: "Live", icon: Radio },
  { to: "/approvals", label: "Approvals", icon: CheckSquare, badge: "approvals" as const },
  { to: "/agents", label: "Agents", icon: Bot },
  { to: "/workflows", label: "Workflows", icon: Workflow },
  { to: "/executions", label: "Executions", icon: Activity },
  { to: "/applications", label: "Applications", icon: Briefcase },
  { to: "/outreach", label: "Research outreach", icon: GraduationCap },
  { to: "/knowledge", label: "Knowledge base", icon: BookOpen },
  { to: "/profile", label: "Profile", icon: UserRound },
  { to: "/costs", label: "Costs", icon: Receipt },
  { to: "/models", label: "Models & Budget", icon: Coins },
  { to: "/settings", label: "Settings", icon: Settings },
];

// Shown so the roadmap is visible; not built yet and not clickable.
const upcoming = ["YouTube pipeline"];

function Notifications({ unread }: { unread: number }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const list = useQuery({ queryKey: ["notifications"], queryFn: () => api.notifications(), enabled: open });
  const readAll = useMutation({
    mutationFn: api.markAllRead,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["notifications"] });
      qc.invalidateQueries({ queryKey: ["control-status"] });
    },
  });
  return (
    <div className="relative">
      <button
        aria-label="Notifications"
        onClick={() => setOpen((o) => !o)}
        className="relative rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
      >
        <Bell size={16} />
        {unread > 0 && (
          <span className="absolute -right-1 -top-1 rounded-full bg-indigo-500 px-1 text-[10px] text-white">{unread}</span>
        )}
      </button>
      {open && (
        <div className="absolute left-0 top-9 z-20 w-80 rounded-xl border border-zinc-800 bg-zinc-950 p-3 shadow-xl">
          <div className="mb-2 flex items-center">
            <span className="mr-auto text-sm font-semibold">Notifications</span>
            <button className="text-xs text-indigo-300 hover:underline" onClick={() => readAll.mutate()}>
              mark all read
            </button>
          </div>
          <ul className="max-h-96 space-y-2 overflow-auto text-sm">
            {list.data?.items.length === 0 && <li className="text-zinc-500">Nothing yet.</li>}
            {list.data?.items.map((n) => (
              <li key={n.id} className={clsx("rounded-lg border p-2", n.read_at ? "border-zinc-900" : "border-zinc-700")}>
                <div
                  className={clsx(
                    "font-medium",
                    n.severity === "critical" ? "text-red-300" : n.severity === "warning" ? "text-amber-300" : "",
                  )}
                >
                  {n.link ? (
                    <Link to={n.link} onClick={() => setOpen(false)} className="hover:underline">
                      {n.title}
                    </Link>
                  ) : (
                    n.title
                  )}
                </div>
                {n.body && <div className="line-clamp-3 text-xs text-zinc-400">{n.body}</div>}
                <div className="mt-1 text-[11px] text-zinc-600">{when(n.created_at)}</div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function Layout() {
  const { user, logout } = useAuth();
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["control-status"], queryFn: api.controlStatus, refetchInterval: 15_000 });
  const refresh = () => qc.invalidateQueries();
  const stop = useMutation({ mutationFn: () => api.stopAll("Stopped from the dashboard"), onSuccess: refresh });
  const resume = useMutation({ mutationFn: api.resumeAll, onSuccess: refresh });
  const s = status.data;
  const halted = s?.agents_halted || s?.global_halt;

  return (
    <div className="flex min-h-screen">
      <aside className="flex w-60 shrink-0 flex-col border-r border-zinc-800 bg-zinc-950 p-4">
        <div className="mb-6 flex items-start justify-between px-2">
          <div>
            <div className="text-base font-semibold tracking-tight">TraceForge AI</div>
            <div className="text-xs text-zinc-500">AI workforce operations</div>
          </div>
          <Notifications unread={s?.unread_notifications ?? 0} />
        </div>
        <nav className="space-y-1">
          {nav.map(({ to, label, icon: Icon, end, badge }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                clsx(
                  "flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm",
                  isActive ? "bg-zinc-800 text-white" : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200",
                )
              }
            >
              <Icon size={16} /> {label}
              {badge === "approvals" && !!s?.pending_approvals && (
                <span className="ml-auto rounded-full bg-amber-500/20 px-1.5 text-xs text-amber-300">
                  {s.pending_approvals}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="mt-6 px-2">
          {s?.agents_halted ? (
            <Button variant="ghost" className="w-full justify-center" onClick={() => resume.mutate()}>
              <Play size={14} /> Resume agents
            </Button>
          ) : (
            <Button
              variant="danger"
              className="w-full justify-center"
              onClick={() =>
                confirm(
                  "Stop all agents? Open runs and pending approvals are cancelled, and new calls are blocked until you resume.",
                ) && stop.mutate()
              }
            >
              <Octagon size={14} /> Stop all agents
            </Button>
          )}
        </div>
        <div className="mt-8 px-2 text-xs uppercase tracking-wide text-zinc-600">Coming next</div>
        <ul className="mt-2 space-y-1 px-2 text-sm text-zinc-600">
          {upcoming.map((u) => (
            <li key={u}>{u}</li>
          ))}
        </ul>
        <div className="mt-auto border-t border-zinc-800 pt-4 text-sm">
          <div className="truncate px-2 text-zinc-300">{user?.email}</div>
          <div className="px-2 text-xs text-zinc-500">{user?.role}</div>
          <button onClick={logout} className="mt-2 flex items-center gap-2 px-2 text-zinc-400 hover:text-zinc-200">
            <LogOut size={14} /> Sign out
          </button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-8">
        {halted && (
          <div role="alert" className="mb-6 rounded-lg border border-red-900 bg-red-950/50 px-4 py-3 text-sm text-red-200">
            {s?.global_halt
              ? `An administrator halted all agents${s.global_halt_reason ? `: ${s.global_halt_reason}` : "."}`
              : `Your agents are stopped${s?.halt_reason ? `: ${s.halt_reason}` : "."} No model or tool calls run until you resume.`}
          </div>
        )}
        {(stop.error || resume.error) && (
          <div role="alert" className="mb-6 text-sm text-red-300">
            {String((stop.error || resume.error) as Error)}
          </div>
        )}
        <Outlet />
      </main>
    </div>
  );
}
