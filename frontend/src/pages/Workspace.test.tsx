import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { JobApplication, OutboxList } from "../api/types";
import { ApplicationsPage } from "./Applications";
import { OutreachPage } from "./Outreach";

function wrap(node: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const app: JobApplication = {
  id: "j1",
  title: "Backend Engineer",
  company: "Acme",
  location: "Europe",
  url: "https://jobs.example/1",
  source: "remotive",
  status: "prepared",
  fit_score: 88,
  fit_notes: "FastAPI in profile",
  resume_draft: "## Tailored resume\nMine",
  cover_letter_draft: "## Cover letter\nHello",
  notes: "",
  is_demo: true,
  run_id: null,
  applied_at: null,
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
};

afterEach(() => vi.restoreAllMocks());

describe("ApplicationsPage", () => {
  it("shows fit, demo label and lets the user mark a job applied", async () => {
    vi.spyOn(api, "applications").mockResolvedValue([app]);
    const update = vi.spyOn(api, "updateApplication").mockResolvedValue({ ...app, status: "applied" });
    wrap(<ApplicationsPage />);
    expect(await screen.findByText("Backend Engineer")).toBeInTheDocument();
    expect(screen.getByText("fit 88")).toBeInTheDocument();
    expect(screen.getByText("demo content")).toBeInTheDocument();
    expect(screen.getByText(/never submits applications/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Status of Backend Engineer"), "applied");
    expect(update).toHaveBeenCalledWith("j1", { status: "applied" });
  });
});

describe("OutreachPage", () => {
  it("shows drafts without addresses and explains that sending is off", async () => {
    const outbox: OutboxList = {
      sending_enabled: false,
      sending_note: "Email sending is switched off on this deployment.",
      items: [
        {
          id: "m1",
          purpose: "professor_outreach",
          to_address: "",
          to_name: "Dr. Ada Graph",
          subject: "PhD enquiry",
          body: "Dear Dr. Graph",
          status: "draft",
          is_demo: false,
          contact_id: null,
          application_id: null,
          run_id: null,
          sent_at: null,
          error: null,
          created_at: "2026-12-12T00:00:00Z",
          updated_at: "2026-12-12T00:00:00Z",
        },
      ],
    };
    vi.spyOn(api, "contacts").mockResolvedValue([]);
    vi.spyOn(api, "outbox").mockResolvedValue(outbox);
    const discard = vi.spyOn(api, "discardMessage").mockResolvedValue({ ...outbox.items[0], status: "discarded" });
    wrap(<OutreachPage />);
    expect(await screen.findByText("To Dr. Ada Graph")).toBeInTheDocument();
    expect(screen.getByDisplayValue("PhD enquiry")).toBeInTheDocument();
    expect(screen.getAllByText(/switched off/).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: /^send$/i })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(discard).toHaveBeenCalledWith("m1");
  });
});
