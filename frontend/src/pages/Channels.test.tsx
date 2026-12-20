import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { StudioChannel, StudioCounts, StudioStatus, StudioTick, StudioVideo } from "../api/types";
import { ChannelsPage } from "./Channels";

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ChannelsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const zero: StudioCounts = {
  in_production: 0,
  upload: 0,
  review: 0,
  failed: 0,
  out: 0,
  idle: 0,
  queued: 0,
  on_youtube: 0,
  public: 0,
};

const channel = (slug: string, name: string, colour: [string, string], counts: Partial<StudioCounts> = {}): StudioChannel => ({
  slug,
  name,
  handle: `@${slug}`,
  made_in: slug === "fatal-flaws" ? "Creator OS" : "Studio",
  external: slug === "fatal-flaws",
  colour,
  per_week: 2,
  paused: false,
  reason: "On schedule",
  next_due: null,
  offline: false,
  counts: { ...zero, ...counts },
  stages: [],
  synced: null,
});

const video = (over: Partial<StudioVideo>): StudioVideo => ({
  key: "q7",
  channel: "the-unseen-years",
  title: "Dyson's 5,127 prototypes",
  state: "upload",
  state_name: "To upload",
  where: "Finished, ready for you to upload",
  stage: "upload",
  stage_name: "Upload",
  stage_index: 7,
  made_in: "Studio",
  external: false,
  ticked: false,
  found_on_youtube: false,
  uploaded_at: null,
  started_at: null,
  note: null,
  error: null,
  attempts: 0,
  links: [],
  suggest: [],
  meta: { title: "Dyson's 5,127 prototypes", description: "Sources: ...", tags: "dyson" },
  ...over,
});

const connected = (over: Partial<StudioStatus> = {}, ticks: StudioTick[] = []): StudioStatus => ({
  connected: true,
  key_hint: "Ab3x",
  last_sync_at: "2026-12-18T10:59:00Z",
  snapshot_at: "2026-12-18T10:59:00Z",
  stale: false,
  stale_after_minutes: 15,
  ticks,
  dashboard: {
    on: true,
    creator_os: "online",
    looking: false,
    by_hand: true,
    stages: [],
    states: [],
    total: { ...zero, upload: 1, out: 2, on_youtube: 2, public: 1 },
    problem: null,
    channels: [
      channel("the-unseen-years", "The Unseen Years", ["#f2a600", "#c99400"], { upload: 1, on_youtube: 1 }),
      channel("hard-light", "Hard Light", ["#ec4647", "#ef5a5b"]),
      channel("fortune-and-folly", "Fortune and Folly", ["#00967a", "#00a888"]),
      channel("fatal-flaws", "Fatal Flaws", ["#257de0", "#4a8fec"], { on_youtube: 1, public: 1 }),
    ],
    videos: [
      video({}),
      video({
        key: "q3",
        title: "Infosys: the offer",
        state: "out",
        state_name: "On YouTube",
        where: "Uploaded by you",
        ticked: true,
        meta: null,
        links: [
          {
            kind: "Video",
            id: "abcdefghijk",
            privacy: "unlisted",
            watch: "https://www.youtube.com/watch?v=abcdefghijk",
            studio: "https://studio.youtube.com/video/abcdefghijk/edit",
          },
        ],
      }),
      video({
        key: "ff-run1",
        channel: "fatal-flaws",
        title: "Mars Climate Orbiter",
        state: "out",
        state_name: "On YouTube",
        where: "Uploaded by Creator OS",
        meta: null,
      }),
    ],
  },
  ...over,
});

afterEach(() => vi.restoreAllMocks());

describe("ChannelsPage", () => {
  it("requires review and two explicit answers for one exact upload", async () => {
    const user = userEvent.setup();
    const prefs = { primary: "codex", mode: "split", codex_model: "", claude_model: "" } as const;
    const production = {
      seen: Date.now() / 1000, paused: false, preferences: prefs,
      jobs: [{
        id: "pilot", channel: "hard-light", topic: "First film", angle: "", created: new Date().toISOString(),
        stage: "Ready", state: "review" as const, routing: prefs, approvals: {},
        packages: [{ key: "main", title: "Pilot", format: "long" as const, digest: "a".repeat(64),
          channel_id: "UC" + "b".repeat(22), youtube_id: null }],
      }],
    };
    vi.spyOn(api, "studio").mockResolvedValue(connected({ production }));
    const post = vi.spyOn(api, "production").mockResolvedValue(production);
    wrap();
    await user.click(await screen.findByText("Review this file"));
    const approve = screen.getByRole("button", { name: /Approve one Private upload/ });
    expect(approve).toBeDisabled();
    await user.selectOptions(screen.getByLabelText(/Made for kids/), "no");
    await user.selectOptions(screen.getByLabelText(/Realistic altered/), "yes");
    expect(approve).toBeDisabled();
    await user.click(screen.getByLabelText(/I reviewed this video/));
    await user.click(approve);
    expect(post.mock.calls[0][0]).toEqual({ action: "approve", id: "pilot", key: "main", digest: "a".repeat(64),
      made_for_kids: false, altered_content: true });
  });
  it("offers to connect the studio when none is connected, and shows the key once", async () => {
    vi.spyOn(api, "studio").mockResolvedValue({
      connected: false,
      key_hint: null,
      last_sync_at: null,
      snapshot_at: null,
      stale: false,
      stale_after_minutes: 15,
      dashboard: null,
      ticks: [],
    });
    const make = vi
      .spyOn(api, "makeStudioKey")
      .mockResolvedValue({ key: "tfs_secret-key", key_hint: "-key", portal_url: "https://portal.swaroopchand.in" });
    wrap();
    await userEvent.click(await screen.findByRole("button", { name: "Make a sync key" }));
    expect(make).toHaveBeenCalled();
    expect(await screen.findByText(/shown once/)).toBeInTheDocument();
    expect(screen.getByText(/PORTAL_SYNC_KEY=tfs_secret-key/)).toBeInTheDocument();
    expect(screen.getByText(/PORTAL_URL=https:\/\/portal.swaroopchand.in/)).toBeInTheDocument();
  });

  it("keeps the new key on screen when the page learns it's connected", async () => {
    const studio = vi.spyOn(api, "studio").mockResolvedValueOnce({
      connected: false,
      key_hint: null,
      last_sync_at: null,
      snapshot_at: null,
      stale: false,
      stale_after_minutes: 15,
      dashboard: null,
      ticks: [],
    });
    studio.mockResolvedValue(connected({ last_sync_at: null, snapshot_at: null, dashboard: null }));
    vi.spyOn(api, "makeStudioKey").mockResolvedValue({ key: "tfs_secret-key", key_hint: "-key", portal_url: "https://portal.swaroopchand.in" });
    wrap();
    await userEvent.click(await screen.findByRole("button", { name: "Make a sync key" }));
    expect(await screen.findByText(/Waiting for your studio's first update/)).toBeInTheDocument();
    expect(screen.getByText(/PORTAL_SYNC_KEY=tfs_secret-key/)).toBeInTheDocument();
  });

  it("leads with what's ready to upload and one card per channel", async () => {
    vi.spyOn(api, "studio").mockResolvedValue(connected());
    wrap();
    const upload = await screen.findByRole("region", { name: "1 video ready to upload" });
    expect(within(upload).getByText("Dyson's 5,127 prototypes")).toBeInTheDocument();
    expect(within(upload).getByRole("button", { name: "Mark as uploaded" })).toBeInTheDocument();
    const channels = screen.getByRole("group", { name: "Channels" });
    for (const name of ["The Unseen Years", "Hard Light", "Fortune and Folly", "Fatal Flaws"]) {
      expect(within(channels).getByText(name)).toBeInTheDocument();
    }
    // The full list waits behind a tap, so the first look stays short.
    expect(screen.queryByText("Infosys: the offer")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /All videos/ })).toHaveAttribute("aria-expanded", "false");
  });

  it("shows every video with its channel, state and links when the list is opened", async () => {
    vi.spyOn(api, "studio").mockResolvedValue(connected());
    wrap();
    await userEvent.click(await screen.findByRole("button", { name: /All videos/ }));
    const list = screen.getByRole("region", { name: /All videos/ });
    expect(within(list).getByText("Infosys: the offer")).toBeInTheDocument();
    expect(within(list).getByText("Mars Climate Orbiter")).toBeInTheDocument();
    const watch = within(list).getByRole("link", { name: "Watch on YouTube" });
    expect(watch).toHaveAttribute("href", "https://www.youtube.com/watch?v=abcdefghijk");
    expect(watch).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("says which channel to switch to before opening a video in YouTube Studio", async () => {
    vi.spyOn(api, "studio").mockResolvedValue(connected());
    wrap();
    await userEvent.click(await screen.findByRole("button", { name: /All videos/ }));
    const list = screen.getByRole("region", { name: /All videos/ });
    const studio = within(list).getByRole("link", { name: "Open in YouTube Studio" });
    expect(studio).toHaveAttribute("href", "https://studio.youtube.com/video/abcdefghijk/edit");
    expect(within(list).getByText("To open it in YouTube Studio, switch to The Unseen Years first.")).toBeInTheDocument();
  });

  it("opens one channel's videos when its card is picked", async () => {
    vi.spyOn(api, "studio").mockResolvedValue(connected());
    wrap();
    await userEvent.click(await screen.findByRole("button", { name: /^Fatal Flaws:/ }));
    const list = screen.getByRole("region", { name: /Fatal Flaws videos/ });
    expect(within(list).getByText("Mars Climate Orbiter")).toBeInTheDocument();
    expect(within(list).queryByText("Infosys: the offer")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Fatal Flaws:/ }));
    expect(screen.queryByText("Mars Climate Orbiter")).not.toBeInTheDocument();
  });

  it("copies the title, description and tags to paste", async () => {
    vi.spyOn(api, "studio").mockResolvedValue(connected());
    const write = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText: write }, configurable: true });
    wrap();
    await userEvent.click(await screen.findByRole("button", { name: "What to paste" }));
    await userEvent.click(screen.getByRole("button", { name: "Copy description" }));
    expect(write).toHaveBeenCalledWith("Sources: ...");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("sends Mark as uploaded with the pasted links", async () => {
    vi.spyOn(api, "studio").mockResolvedValue(connected());
    const mark = vi.spyOn(api, "markUploaded").mockResolvedValue({} as StudioTick);
    wrap();
    await userEvent.click(await screen.findByRole("button", { name: "Mark as uploaded" }));
    const box = screen.getByLabelText("Video link for Dyson's 5,127 prototypes");
    await userEvent.type(box, "https://youtu.be/abcdefghijk");
    await userEvent.selectOptions(screen.getByLabelText("Visibility for Dyson's 5,127 prototypes"), "unlisted");
    await userEvent.click(screen.getByRole("button", { name: "Mark as uploaded" }));
    expect(mark).toHaveBeenCalledWith({ key: "q7", video: "https://youtu.be/abcdefghijk", short: undefined, privacy: "unlisted" });
  });

  it("shows a waiting tick and lets it be taken back", async () => {
    const tick: StudioTick = {
      id: "t1",
      action: "mark",
      key: "q7",
      channel: "the-unseen-years",
      title: "Dyson's 5,127 prototypes",
      video_id: null,
      short_id: null,
      privacy: "public",
      status: "pending",
      error: null,
      requested_at: "2026-12-18T11:00:00Z",
      done_at: null,
    };
    vi.spyOn(api, "studio").mockResolvedValue(connected({}, [tick]));
    const cancel = vi.spyOn(api, "cancelTick").mockResolvedValue(undefined);
    wrap();
    expect(await screen.findByText("Waiting for your laptop to pick this up.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark as uploaded" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Take it back" }));
    expect(cancel).toHaveBeenCalledWith("t1");
  });

  it("warns when the laptop hasn't been in touch, and shows refused ticks", async () => {
    const failed: StudioTick = {
      id: "t2",
      action: "undo",
      key: "q3",
      channel: "the-unseen-years",
      title: "Infosys: the offer",
      video_id: null,
      short_id: null,
      privacy: "public",
      status: "failed",
      error: "That video wasn't marked as uploaded.",
      requested_at: "2026-12-18T09:00:00Z",
      done_at: "2026-12-18T09:01:00Z",
    };
    vi.spyOn(api, "studio").mockResolvedValue(connected({ stale: true }, [failed]));
    wrap();
    expect(await screen.findByRole("status")).toHaveTextContent(/may be out of date/);
    expect(screen.getByText("That video wasn't marked as uploaded.")).toBeInTheDocument();
  });

  it("names what needs a look and opens those videos", async () => {
    const d = connected().dashboard!;
    const broken = { ...d, total: { ...d.total, failed: 1 }, videos: [...d.videos, video({ key: "q9", title: "Broken one", state: "failed", state_name: "Failed", error: "Render crashed" })] };
    vi.spyOn(api, "studio").mockResolvedValue(connected({ dashboard: broken }));
    wrap();
    const look = await screen.findByRole("region", { name: "Needs a look" });
    expect(look).toHaveTextContent("1 video failed and needs a look on your laptop.");
    await userEvent.click(within(look).getByRole("button", { name: "Show them" }));
    const list = screen.getByRole("region", { name: /All videos/ });
    expect(within(list).getByText("Render crashed")).toBeInTheDocument();
    expect(within(list).queryByText("Infosys: the offer")).not.toBeInTheDocument();
  });

  it("folds the studio connection away once it works", async () => {
    vi.spyOn(api, "studio").mockResolvedValue(connected());
    wrap();
    const conn = await screen.findByRole("region", { name: "Studio connection" });
    expect(conn).toHaveTextContent(/key ending in Ab3x/);
    expect(within(conn).getByRole("button", { name: "Disconnect" })).not.toBeVisible();
  });

  it("asks before undoing a tick", async () => {
    vi.spyOn(api, "studio").mockResolvedValue(connected());
    const undo = vi.spyOn(api, "undoUploaded").mockResolvedValue({} as StudioTick);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    wrap();
    await userEvent.click(await screen.findByRole("button", { name: /All videos/ }));
    await userEvent.click(screen.getByRole("button", { name: "It isn't uploaded after all" }));
    expect(confirm).toHaveBeenCalled();
    expect(undo).toHaveBeenCalledWith("q3");
  });
});
