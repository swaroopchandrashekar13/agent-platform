import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import { Layout } from "./components/Layout";
import { AgentDetailPage } from "./pages/AgentDetail";
import { AgentsPage } from "./pages/Agents";
import { ApplicationsPage } from "./pages/Applications";
import { ApprovalsPage } from "./pages/Approvals";
import { ChannelsPage } from "./pages/Channels";
import { CostsPage } from "./pages/Costs";
import { ExecutionsPage } from "./pages/Executions";
import { KnowledgePage } from "./pages/Knowledge";
import { LivePage } from "./pages/Live";
import { LoginPage } from "./pages/Login";
import { ModelsPage } from "./pages/Models";
import { OutreachPage } from "./pages/Outreach";
import { OverviewPage } from "./pages/Overview";
import { ProfilePage } from "./pages/Profile";
import { SettingsPage } from "./pages/Settings";
import { VideosPage } from "./pages/Videos";
import { WorkflowDetailPage } from "./pages/WorkflowDetail";
import { WorkflowRunPage } from "./pages/WorkflowRun";
import { WorkflowsPage } from "./pages/Workflows";

export function App() {
  const { user, loading } = useAuth();
  if (loading) return <div className="p-8 text-sm text-zinc-500">Loading...</div>;
  return (
    <BrowserRouter>
      {user ? (
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<OverviewPage />} />
            <Route path="agents" element={<AgentsPage />} />
            <Route path="agents/:id" element={<AgentDetailPage />} />
            <Route path="workflows" element={<WorkflowsPage />} />
            <Route path="workflows/:id" element={<WorkflowDetailPage />} />
            <Route path="runs/:id" element={<WorkflowRunPage />} />
            <Route path="executions" element={<ExecutionsPage />} />
            <Route path="models" element={<ModelsPage />} />
            <Route path="live" element={<LivePage />} />
            <Route path="approvals" element={<ApprovalsPage />} />
            <Route path="costs" element={<CostsPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="profile" element={<ProfilePage />} />
            <Route path="knowledge" element={<KnowledgePage />} />
            <Route path="applications" element={<ApplicationsPage />} />
            <Route path="outreach" element={<OutreachPage />} />
            <Route path="videos" element={<VideosPage />} />
            <Route path="videos/:id" element={<VideosPage />} />
            <Route path="channels" element={<ChannelsPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      ) : (
        <Routes>
          <Route path="*" element={<LoginPage />} />
        </Routes>
      )}
    </BrowserRouter>
  );
}
