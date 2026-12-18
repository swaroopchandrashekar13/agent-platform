import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { Layout } from "./Layout";

vi.mock("../auth", () => ({
  useAuth: () => ({ user: { email: "owner@example.com", role: "owner" }, logout: vi.fn() }),
}));

function wrap(path = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<p>Overview page</p>} />
            <Route path="/channels" element={<p>Channels page</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(api, "controlStatus").mockResolvedValue({
    agents_halted: false,
    halted_at: null,
    halt_reason: null,
    global_halt: false,
    global_halt_reason: null,
    pending_approvals: 2,
    open_runs: 0,
    unread_notifications: 0,
  });
});

describe("Layout on a phone", () => {
  it("names the page in the top bar and keeps the menu closed", async () => {
    wrap("/channels");
    const open = screen.getByRole("button", { name: "Open menu" });
    expect(open).toHaveAttribute("aria-expanded", "false");
    expect(open.parentElement).toHaveTextContent("YouTube channels");
    expect(await screen.findByRole("link", { name: "2 to approve" })).toHaveAttribute("href", "/approvals");
    expect(screen.getByRole("complementary", { name: "Main menu", hidden: true })).toHaveClass("-translate-x-full");
  });

  it("opens the menu, and closes it when a page is picked", async () => {
    wrap("/");
    await userEvent.click(screen.getByRole("button", { name: "Open menu" }));
    const menu = screen.getByRole("complementary", { name: "Main menu" });
    expect(menu).toHaveClass("translate-x-0");
    expect(screen.getByRole("button", { name: "Open menu" })).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(within(menu).getByRole("link", { name: /YouTube channels/ }));
    expect(screen.getByText("Channels page")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open menu" })).toHaveAttribute("aria-expanded", "false");
  });

  it("closes the menu with Escape or a tap outside it", async () => {
    wrap("/");
    await userEvent.click(screen.getByRole("button", { name: "Open menu" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Open menu" })).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(screen.getByRole("button", { name: "Open menu" }));
    const closers = screen.getAllByRole("button", { name: "Close menu" });
    await userEvent.click(closers[0]);
    expect(screen.getByRole("button", { name: "Open menu" })).toHaveAttribute("aria-expanded", "false");
  });
});
