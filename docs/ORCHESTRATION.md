# Multi-agent orchestration (Phase 2)

## Concepts

| Thing | Where | What it is |
| --- | --- | --- |
| Agent registry | `app/orchestrator/registry.py`, `GET /api/registry/agents` | The user's active agents. New agents are available immediately, no deploy. |
| Workflow | `workflows` table, `app/orchestrator/definition.py` | A validated DAG of steps. Each step names one agent, instructions, dependencies, retries, output checks and an optional condition. |
| Run | `workflow_runs` table | One execution of a workflow. It is also the task-queue entry. The definition is snapshotted when the run is queued. |
| Step run | `workflow_step_runs` table | Status, attempts, output, verification and cost of one step in one run. |
| Agent message | `agent_messages` table | Hand-offs between agents (a step's output to each dependent step) and orchestrator feedback. |
| Execution log | `workflow_events` table | Append-only log of everything that happened in a run. The `id` is a cursor for polling. |
| Checkpoints | LangGraph's `checkpoints*` tables | Graph state after every superstep, kept by `AsyncPostgresSaver`. |

## Definition format

```json
{
  "final_output": "report",
  "steps": [
    {"key": "pros", "title": "Benefits", "agent_id": "...", "instructions": "..."},
    {"key": "cons", "title": "Risks", "agent_id": "...", "instructions": "..."},
    {"key": "review", "title": "Review", "agent_id": "...", "depends_on": ["pros", "cons"],
     "required_sections": ["VERDICT:"], "max_retries": 1},
    {"key": "fix", "title": "Fix", "agent_id": "...", "depends_on": ["review"],
     "run_if": {"step": "review", "output_contains": "NEEDS WORK"}},
    {"key": "report", "title": "Report", "agent_id": "...", "depends_on": ["review"]}
  ]
}
```

Validation rejects unknown or duplicate keys, cycles, self-dependencies, conditions on steps
that aren't dependencies, and agents the user doesn't own. `final_output` is `join` (every
final step's output under its title) or one step's key.

## How a run executes

1. `POST /api/workflows/{id}/runs` (or `POST /api/orchestrator/run`) inserts a `queued` run and
   one `pending` row per step.
2. A worker claims it with `SELECT ... FOR UPDATE SKIP LOCKED`, sets a lease and renews it every
   third of the lease. Workers run inside the API by default; `python -m app.worker` starts more.
3. The engine compiles the definition into a LangGraph `StateGraph`: one node per step, edges
   from dependencies (a node with several dependencies waits for all), and a final
   `consolidate` node. Steps in the same superstep run concurrently.
4. Each step node:
   - returns at once if its row already `succeeded` (no model call);
   - is `skipped` if a dependency didn't succeed, or if its `run_if` condition is false
     (a step skipped by its condition still counts as satisfied for later steps);
   - builds the input from the objective, its instructions and the hand-off messages addressed
     to it, labelled as data, not instructions;
   - runs the agent through `AgentRuntime`, so every model call goes through the gateway and the
     budget guard (user, provider, model, agent and **per-run** limits);
   - verifies the output (length, required sections). A failed check is sent back to the agent
     as feedback with its previous answer, up to `max_retries`;
   - retries provider failures with exponential backoff;
   - stops on a budget block without retrying (`paused_budget`);
   - posts its output to each dependent step as a `handoff` message.
5. `consolidate` sets the run's final status, output, totals and demo flag.

## Recovery

- **Worker dies mid-run**: the lease expires and another worker claims the run (event
  `run.recovered`). Steps left `running` go back to `pending`, their orphaned executions are
  marked failed, and the graph resumes from the last checkpoint (`run.resumed`). Steps that
  finished are not re-run. Tested in `test_interrupted_workflow_recovers_without_repeating_work`.
- **Run ended failed, paused or cancelled**: `POST /api/workflow-runs/{id}/resume` (optionally
  with a higher `budget_limit_usd`) re-queues it on a fresh graph thread. Succeeded steps keep
  their output and return it without a model call (`step.reused`).
- A run that has interrupted five workers is marked failed instead of looping.

## The orchestrator's planner

`POST /api/orchestrator/plan` previews and `POST /api/orchestrator/run` plans, saves and queues.
The planner asks a model (task type `reasoning`, free models first, through the gateway) for a
JSON plan that uses only the user's agents by name, then validates it. If no model can plan
(offline, only the demo provider, or invalid JSON), it falls back to a rule-based planner that
matches the objective against agents' names, roles and descriptions and orders them into stages
(gather, analyse, produce, review); agents in the same stage run in parallel. The response says
which planner was used and why.

## API summary

| Method and path | Purpose |
| --- | --- |
| `GET /api/registry/agents` | Agents the orchestrator can use |
| `GET /api/workflow-templates`, `POST /api/workflow-templates/{key}/install` | Built-in workflows (installs missing agents too) |
| `GET/POST /api/workflows`, `GET/PATCH/DELETE /api/workflows/{id}` | Manage workflows |
| `POST /api/workflows/{id}/runs` | Queue a run |
| `POST /api/orchestrator/plan`, `POST /api/orchestrator/run` | Plan from an objective |
| `GET /api/workflow-runs`, `GET /api/workflow-runs/{id}` | Runs and run detail with steps |
| `GET /api/workflow-runs/{id}/events?after=N` | Execution log since cursor N |
| `GET /api/workflow-runs/{id}/messages` | Agent-to-agent messages |
| `GET /api/workflow-runs/{id}/executions` | Every agent execution in the run |
| `POST /api/workflow-runs/{id}/cancel`, `.../resume` | Control a run |

## Limits and what's next

- Live updates in the dashboard poll every 1.5 seconds; WebSocket streaming comes in Phase 3.
- Agents still have no tools, so workflows produce text only. Tools and the approval engine
  come in Phase 3 and 4.
- Cancelling a running run stops new steps and new attempts; a model call already in flight
  finishes first.
