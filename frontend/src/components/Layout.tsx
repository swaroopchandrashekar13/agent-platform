import clsx from "clsx";
import { Activity, Bot, Coins, LayoutDashboard, LogOut, Workflow } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth";

const nav = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/agents", label: "Agents", icon: Bot },
  { to: "/workflows", label: "Workflows", icon: Workflow },
  { to: "/executions", label: "Executions", icon: Activity },
  { to: "/models", label: "Models & Budget", icon: Coins },
];

// Shown so the roadmap is visible; these sections are not built yet and are not clickable.
const upcoming = ["Live streaming", "Knowledge base", "Approvals"];

export function Layout() {
  const { user, logout } = useAuth();
  return (
    <div className="flex min-h-screen">
      <aside className="flex w-60 shrink-0 flex-col border-r border-zinc-800 bg-zinc-950 p-4">
        <div className="mb-8 px-2">
          <div className="text-base font-semibold tracking-tight">TraceForge AI</div>
          <div className="text-xs text-zinc-500">AI workforce operations</div>
        </div>
        <nav className="space-y-1">
          {nav.map(({ to, label, icon: Icon, end }) => (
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
            </NavLink>
          ))}
        </nav>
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
        <Outlet />
      </main>
    </div>
  );
}
