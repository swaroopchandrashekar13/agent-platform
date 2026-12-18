import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { Approval } from "../api/types";
import { ApprovalsPage } from "./Approvals";

const pending: Approval = {
  id: "ap1",
  run_id: "run1",
  step_key: "a",
  agent_id: "ag1",
  kind: "step_output",
  status: "pending",
  risk: "medium",
  title: "Review 'Draft' by Writer",
  summary: "Draft text",
  tool_name: null,
  payload: { output: "Draft text", is_demo_output: false },
  edited_payload: null,
  response_note: null,
  decided_at: null,
  created_at: "2026-12-12T00:00:00Z",
  agent_name: "Writer",
  workflow_name: "Flow",
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ApprovalsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.restoreAllMocks());

describe("ApprovalsPage", () => {
  it("sends the edited text when the user edits before approving", async () => {
    vi.spyOn(api, "approvals").mockImplementation(async (status?: string) => (status ? [pending] : [pending]));
    const approve = vi.spyOn(api, "approve").mockResolvedValue({ ...pending, status: "approved" });
    renderPage();
    const box = await screen.findByLabelText("Step output");
    await userEvent.clear(box);
    await userEvent.type(box, "Better text");
    await userEvent.click(screen.getByRole("button", { name: /Approve with edits/ }));
    expect(approve).toHaveBeenCalledWith("ap1", { output: "Better text" }, undefined);
  });

  it("offers no revision for tool calls and shows their arguments", async () => {
    const tool: Approval = {
      ...pending,
      kind: "tool_call",
      tool_name: "email.send",
      payload: { args: { to: "team" } },
    };
    vi.spyOn(api, "approvals").mockResolvedValue([tool]);
    renderPage();
    expect(await screen.findByLabelText("Tool arguments")).toHaveValue('{\n  "to": "team"\n}');
    expect(screen.queryByRole("button", { name: /Request changes/ })).not.toBeInTheDocument();
  });
});
