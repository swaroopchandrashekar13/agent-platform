import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Execution } from "../api/types";
import { ExecutionView } from "./ExecutionView";

const base: Execution = {
  id: "e1",
  agent_id: "a1",
  status: "succeeded",
  input: { text: "hi" },
  output: "Brief text",
  error: null,
  iterations: 1,
  model_used: "ollama/llama3.2",
  provider: "ollama",
  is_demo_output: false,
  prompt_tokens: 120,
  completion_tokens: 45,
  cost_usd: "0",
  gateway_trace: [{ model: "ollama/llama3.2", provider: "ollama", outcome: "ok", latency_ms: 12 }],
  started_at: null,
  completed_at: null,
  created_at: "2026-12-12T00:00:00Z",
};

describe("ExecutionView", () => {
  it("labels demo output so it can't be mistaken for a model answer", () => {
    render(<ExecutionView execution={{ ...base, is_demo_output: true, model_used: "demo/offline" }} />);
    expect(screen.getByText(/Demo output, not from an AI model/)).toBeInTheDocument();
  });

  it("shows no demo label for real model output", () => {
    render(<ExecutionView execution={base} />);
    expect(screen.queryByText(/Demo output/)).not.toBeInTheDocument();
    expect(screen.getByText("Brief text")).toBeInTheDocument();
  });

  it("shows the error for a run paused by the budget", () => {
    render(
      <ExecutionView
        execution={{ ...base, status: "paused_budget", output: null, error: "Monthly budget reached" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Monthly budget reached");
    expect(screen.getByText("paused budget")).toBeInTheDocument();
  });
});
