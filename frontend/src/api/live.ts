import { useEffect, useRef, useState } from "react";
import { refreshAccessToken, tokenStore } from "./client";
import type { LiveCounts, LiveEvent, LiveRun } from "./types";

const MAX_EVENTS = 500;

export type LiveMessage =
  | { type: "ready"; cursor: number }
  | { type: "events"; events: LiveEvent[] }
  | { type: "runs"; runs: LiveRun[] }
  | ({ type: "counts" } & LiveCounts)
  | { type: "ping" };

export interface LiveState {
  connected: boolean;
  events: LiveEvent[];
  runs: LiveRun[];
  counts: LiveCounts | null;
}

/** Fold one server message into the feed state (pure, so it can be tested). */
export function applyLiveMessage(state: LiveState, msg: LiveMessage): LiveState {
  switch (msg.type) {
    case "ready":
      return { ...state, connected: true, events: [] };
    case "events": {
      const seen = new Set(state.events.map((e) => e.id));
      const merged = [...state.events, ...msg.events.filter((e) => !seen.has(e.id))];
      return { ...state, events: merged.slice(-MAX_EVENTS) };
    }
    case "runs":
      return { ...state, runs: msg.runs };
    case "counts":
      return {
        ...state,
        counts: { pending_approvals: msg.pending_approvals, unread_notifications: msg.unread_notifications },
      };
    default:
      return state;
  }
}

function liveUrl(): string {
  const base = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api";
  const url = new URL(`${base}/live`, window.location.href);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}

/**
 * Live execution feed over a WebSocket. The access token goes in the first message, not the
 * URL. When the server closes with 4401 (token expired) the hook refreshes and reconnects;
 * other drops reconnect with backoff.
 */
export function useLiveFeed(runId?: string | null): LiveState {
  const [state, setState] = useState<LiveState>({ connected: false, events: [], runs: [], counts: null });
  const socket = useRef<WebSocket | null>(null);
  const runRef = useRef(runId ?? null);

  useEffect(() => {
    let stopped = false;
    let retry = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const connect = () => {
      if (stopped) return;
      const ws = new WebSocket(liveUrl());
      socket.current = ws;
      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "auth", token: tokenStore.get() ?? "" }));
        if (runRef.current) ws.send(JSON.stringify({ type: "subscribe", run_id: runRef.current }));
      };
      ws.onmessage = (e) => {
        retry = 0;
        setState((s) => applyLiveMessage(s, JSON.parse(e.data as string) as LiveMessage));
      };
      ws.onclose = async (e) => {
        setState((s) => ({ ...s, connected: false }));
        if (stopped) return;
        if (e.code === 4401 && !(await refreshAccessToken())) return; // signed out
        retry = Math.min(retry + 1, 6);
        timer = setTimeout(connect, 500 * 2 ** (retry - 1));
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      socket.current?.close();
    };
  }, []);

  useEffect(() => {
    runRef.current = runId ?? null;
    const ws = socket.current;
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "subscribe", run_id: runId ?? null }));
    }
  }, [runId]);

  return state;
}
