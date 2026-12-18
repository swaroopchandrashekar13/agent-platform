import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { WorkflowDefinition } from "../api/types";
import { StepGraph, stagesOf } from "./StepGraph";

const step = (key: string, depends_on: string[] = []) => ({
  key,
  title: `Title ${key}`,
  agent_id: "a1",
  instructions: "",
  depends_on,
  max_retries: 1,
  required_sections: [],
  min_output_chars: 1,
});

const def: WorkflowDefinition = {
  version: 1,
  final_output: "join",
  steps: [step("a"), step("b"), step("review", ["a", "b"]), step("report", ["a", "review"])],
};

describe("StepGraph", () => {
  it("groups independent steps into parallel stages", () => {
    expect(stagesOf(def)).toEqual([["a", "b"], ["review"], ["report"]]);
  });

  it("shows each step's live status", () => {
    render(
      <StepGraph
        definition={def}
        agentNames={{ a1: "Research Brief Agent" }}
        steps={[
          { ...run("a"), status: "succeeded" },
          { ...run("b"), status: "running" },
        ]}
      />,
    );
    expect(screen.getAllByText(/Research Brief Agent/)).toHaveLength(4);
    expect(screen.getByText("succeeded")).toBeInTheDocument();
    expect(screen.getByText("running")).toBeInTheDocument();
    expect(screen.getByText("Stage 1 · parallel")).toBeInTheDocument();
  });
});

function run(step_key: string) {
  return {
    step_key,
    agent_id: "a1",
    status: "pending",
    attempts: 1,
    execution_ids: [],
    output: null,
    error: null,
    verification: {},
    is_demo_output: false,
    cost_usd: "0",
    started_at: null,
    completed_at: null,
  };
}
