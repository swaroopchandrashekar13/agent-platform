import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { Video, YouTubeStatus } from "../api/types";
import { VideosPage } from "./Videos";

function wrap(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/videos" element={<VideosPage />} />
          <Route path="/videos/:id" element={<VideosPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const status: YouTubeStatus = {
  oauth_configured: true,
  publishing_enabled: false,
  publishing_note: "Publishing to YouTube is switched off on this deployment.",
  connected: false,
  channel_id: null,
  channel_title: null,
  connected_at: null,
  last_error: null,
  api_key_saved: false,
  voice_engines: { flite: true, silent: true },
  voices: { slt: "female, US English" },
};

const video: Video = {
  id: "v1",
  topic: "Transformers",
  title: "How transformers read text",
  status: "ready",
  privacy: "private",
  is_demo: true,
  duration_seconds: 75,
  youtube_video_id: null,
  youtube_url: null,
  thumbnail_url: "/api/media/files/t1?token=x",
  latest_stats: null,
  run_id: "r1",
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
  description: "A short explainer.",
  tags: ["AI"],
  category_id: "27",
  made_for_kids: false,
  script: "",
  scenes: [{ heading: "Hook", narration: "Every chatbot reads text.", on_screen: "", seconds: 4.2 }],
  voice: "flite:slt",
  published_at: null,
  error: null,
  publish_run_id: null,
  assets: [
    {
      id: "a1",
      kind: "video",
      mime_type: "video/mp4",
      size_bytes: 2_500_000,
      duration_seconds: 75,
      width: 1920,
      height: 1080,
      is_demo: true,
      created_at: "2026-12-12T00:00:00Z",
      url: "/api/media/files/a1?token=x",
    },
  ],
  stats: [],
};

afterEach(() => vi.restoreAllMocks());

describe("VideosPage", () => {
  it("lists videos with their demo label and shows the channel state", async () => {
    vi.spyOn(api, "youtubeStatus").mockResolvedValue(status);
    vi.spyOn(api, "videos").mockResolvedValue([video]);
    wrap("/videos");
    expect(await screen.findByText("How transformers read text")).toBeInTheDocument();
    expect(screen.getByText("demo content")).toBeInTheDocument();
    expect(screen.getByText("publishing off")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Connect YouTube" })).toBeEnabled();
  });

  it("keeps Publish disabled while publishing is off and explains why", async () => {
    vi.spyOn(api, "youtubeStatus").mockResolvedValue(status);
    vi.spyOn(api, "video").mockResolvedValue(video);
    const publish = vi.spyOn(api, "publishVideo");
    wrap("/videos/v1");
    expect(await screen.findByRole("heading", { name: "How transformers read text" })).toBeInTheDocument();
    expect(screen.getByText(/written by the offline demo model/)).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Publish to YouTube" });
    expect(button).toBeDisabled();
    expect(screen.getAllByText(/switched off on this deployment/).length).toBeGreaterThan(0);
    await userEvent.click(button);
    expect(publish).not.toHaveBeenCalled();
  });

  it("queues an upload for approval when publishing is on and the channel is connected", async () => {
    vi.spyOn(api, "youtubeStatus").mockResolvedValue({ ...status, publishing_enabled: true, connected: true, channel_title: "Sam" });
    vi.spyOn(api, "video").mockResolvedValue({ ...video, is_demo: false });
    const publish = vi
      .spyOn(api, "publishVideo")
      .mockResolvedValue({ run_id: "r2", status: "queued", message: "The upload will wait for your approval." });
    wrap("/videos/v1");
    await userEvent.click(await screen.findByRole("button", { name: "Publish to YouTube" }));
    expect(publish).toHaveBeenCalledWith("v1", null);
    expect(await screen.findByText("The upload will wait for your approval.")).toBeInTheDocument();
  });
});
