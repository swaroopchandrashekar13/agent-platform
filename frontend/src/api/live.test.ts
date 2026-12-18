import { describe, expect, it } from "vitest";
import { applyLiveMessage, type LiveState } from "./live";
import type { LiveEvent } from "./types";

const empty: LiveState = { connected: false, events: [], runs: [], counts: null };
const ev = (id: number): LiveEvent => ({
  id,
  run_id: "r1",
  workflow: "Flow",
  step_key: null,
  level: "info",
  event: "step.started",
  message: "",
  data: {},
  created_at: "2026-12-12T00:00:00Z",
});

describe("applyLiveMessage", () => {
  it("marks the feed connected on ready", () => {
    expect(applyLiveMessage(empty, { type: "ready", cursor: 4 }).connected).toBe(true);
  });

  it("appends events once, even if the server resends them", () => {
    let s = applyLiveMessage(empty, { type: "events", events: [ev(1), ev(2)] });
    s = applyLiveMessage(s, { type: "events", events: [ev(2), ev(3)] });
    expect(s.events.map((e) => e.id)).toEqual([1, 2, 3]);
  });

  it("keeps only the newest 500 events", () => {
    const many = Array.from({ length: 600 }, (_, i) => ev(i + 1));
    const s = applyLiveMessage(empty, { type: "events", events: many });
    expect(s.events).toHaveLength(500);
    expect(s.events[0].id).toBe(101);
  });

  it("replaces runs and counts", () => {
    const s = applyLiveMessage(empty, { type: "counts", pending_approvals: 2, unread_notifications: 5 });
    expect(s.counts).toEqual({ pending_approvals: 2, unread_notifications: 5 });
    expect(applyLiveMessage(s, { type: "ping" })).toBe(s);
  });
});
