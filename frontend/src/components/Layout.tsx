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
  Menu,
  Octagon,
  Play,
  Radio,
  Receipt,
  Settings,
  Tv,
  UserRound,
  Video,
  Workflow,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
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
  { to: "/videos", label: "Videos", icon: Video },
  { to: "/channels", label: "YouTube channels", icon: Tv },
  { to: "/knowledge", label: "Knowledge base", icon: BookOpen },
  { to: "/profile", label: "Profile", icon: UserRound },
  { to: "/costs", label: "Costs", icon: Receipt },
  { to: "/models", label: "Models & Budget", icon: Coins },
  { to: "/settings", label: "Settings", icon: Settings },
];


function Notifications({ unread, align = "left" }: { unread: number; align?: "left" | "right" }) {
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
        className="relative inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200 md:min-h-0 md:min-w-0 md:p-1.5"
      >
        <Bell size={16} />
        {unread > 0 && (
          <span className="absolute -right-1 -top-1 rounded-full bg-indigo-500 px-1 text-[10px] text-white">{unread}</span>
        )}
      </button>
      {open && (
        <div
          className={clsx(
            "absolute top-full z-50 mt-1 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-zinc-800 bg-zinc-950 p-3 shadow-xl",
            align === "right" ? "right-0" : "left-0",
          )}
        >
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
  // On a phone the menu is a drawer that opens from the top bar, so pages get the whole width.
  const [menu, setMenu] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setMenu(false), [pathname]);
  useEffect(() => {
    if (!menu) return;
    const close = (e: KeyboardEvent) => e.key === "Escape" && setMenu(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [menu]);
  const page = nav.find((n) => (n.end ? pathname === n.to : pathname.startsWith(n.to)))?.label ?? "TraceForge AI";

  return (
    <div className="min-h-screen md:flex">
      <header className="sticky top-0 z-30 flex items-center gap-2 border-b border-zinc-800 bg-zinc-950/95 px-2 py-1 backdrop-blur md:hidden">
        <button
          type="button"
          aria-label="Open menu"
          aria-expanded={menu}
          aria-controls="main-menu"
          onClick={() => setMenu(true)}
          className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg text-zinc-300 hover:bg-zinc-900"
        >
          <Menu size={20} />
        </button>
        <span className="mr-auto truncate text-sm font-semibold">{page}</span>
        {!!s?.pending_approvals && (
          <Link to="/approvals" className="rounded-full bg-amber-500/20 px-2 py-0.5 text-xs text-amber-300">
            {s.pending_approvals} to approve
          </Link>
        )}
        <Notifications unread={s?.unread_notifications ?? 0} align="right" />
      </header>
      {menu && (
        <button
          type="button"
          aria-label="Close menu"
          tabIndex={-1}
          onClick={() => setMenu(false)}
          className="fixed inset-0 z-40 bg-black/60 md:hidden"
        />
      )}
      <aside
        id="main-menu"
        aria-label="Main menu"
        className={clsx(
          "flex flex-col border-zinc-800 bg-zinc-950 p-4",
          "fixed inset-y-0 left-0 z-50 w-72 max-w-[85vw] overflow-y-auto border-r transition-transform md:static md:z-auto md:w-60 md:max-w-none md:shrink-0 md:translate-x-0 md:overflow-visible",
          menu ? "translate-x-0" : "-translate-x-full",
          !menu && "max-md:invisible",
        )}
      >
        <div className="mb-6 flex items-start justify-between px-2">
          <div>
            <div className="text-base font-semibold tracking-tight">TraceForge AI</div>
            <div className="text-xs text-zinc-500">AI workforce operations</div>
          </div>
          <div className="hidden md:block">
            <Notifications unread={s?.unread_notifications ?? 0} />
          </div>
          <button
            type="button"
            aria-label="Close menu"
            onClick={() => setMenu(false)}
            className="-mr-2 -mt-2 inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg text-zinc-400 hover:bg-zinc-900 md:hidden"
          >
            <X size={18} />
          </button>
        </div>
        <nav className="space-y-1">
          {nav.map(({ to, label, icon: Icon, end, badge }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                clsx(
                  "flex min-h-11 items-center gap-2 rounded-lg px-2 py-1.5 text-sm md:min-h-0",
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
        <div className="mt-auto border-t border-zinc-800 pt-4 text-sm">
          <div className="truncate px-2 text-zinc-300">{user?.email}</div>
          <div className="px-2 text-xs text-zinc-500">{user?.role}</div>
          <button onClick={logout} className="mt-2 flex min-h-11 items-center gap-2 px-2 text-zinc-400 hover:text-zinc-200 md:min-h-0">
            <LogOut size={14} /> Sign out
          </button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-4 md:p-8">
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
