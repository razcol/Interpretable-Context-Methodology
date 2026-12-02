# Harness: Kiro

Kiro has two ways to start a subagent, and they take the model and effort from different places:

| Tool | Model | Effort |
|------|-------|--------|
| `run_workflow` (every workflow step) | the step's `modelId`, else the run's `modelId`, else **this session's model**. The agent's config `model` is never read. | the step's `effortLevel`, else the run's, else **this session's effort** |
| `invoke_sub_agent` (in `kiro-cli` one tool per agent, `subagent_<agent>`) | the named agent's config `model` | the agent's `effortLevel`, else the model's default in `chat.modelDefaults` (`~/.kiro/settings/cli.json`); never set by the call |

So a step or run without `modelId` and `effortLevel` runs as the orchestrator's own model and effort, whatever its agent is called.

## Call shape

Spawn each unit with `run_workflow` in the one-agent form, the only form where the call sets both values:

```text
workflowPath: agent://<subagent_type from models.py>
inputs: {"prompt": "<filled brief>"}
modelId: <model from models.py>
effortLevel: <effort from models.py>
runLabel: <unit>
```

`run_workflow` returns at once and the run sends a notice when it ends. Independent units: make the calls in one turn (they run in parallel) and wait for every notice before checking returns. Units that run in order (a workspace's stages): make one call, wait for its end notice and check its output, then make the next call; never start a later unit in the same turn. A multi-step workflow (a `workflowPrompt` or a `.workflow.json`) gives every step its own `modelId` and `effortLevel`: write both for each step in the brief, since the workflow creator copies what the brief names and otherwise leaves the step to inherit.

`invoke_sub_agent` (fields `name`, `prompt`, `explanation`, optional `contextFiles`) has no `model` or `effort` field. Use it only when the named agent's config sets `model` and `effortLevel` equal to the entry; otherwise its effort is the model default, not the tier's.

## Check what ran

Do not trust the return text for the model. After each spawn, read the run's node with `inspect_workflow` (`modelId`, `effortLevel`, `agentName` per step). For `invoke_sub_agent`, the engine log line `invoke_subagent.starting` names `modelId` and `effortLevel`. A unit that ran on a model or effort other than its entry did not run at its tier: report it.

## Tiers and fallbacks

[tiers.json](tiers.json) is the single source of truth. Each entry is one agent name (`subagent_type`), a model id (`model`) and an effort (`effort`, one of `low`, `medium`, `high`, `xhigh`, `max`). Resolve all four slots once at run start:

```bash
python3 scripts/models.py table --harness kiro
```

Walk a slot's list in order only for **availability fallback** (unknown agent or model rejected). Use `--retry` for **quality escalation** (`light -> mid -> strong -> strong/hardest`). If no entry in a slot is accepted, stop and report the unit; do not name an agent outside the slot. A call naming an unknown agent fails; Kiro does not fall back to the default agent.

`strong/default` and `strong/hardest` use the same agent and model and differ by effort (`medium`, `high`), which `run_workflow` sets per call.

## Never

`auto` or any `auto-*` model, `modelCategory` on the call (it lets Kiro pick the model), a `run_workflow` step or run without `modelId` and `effortLevel`, `inherit`, any `*-fast` model, and any agent not in the slot's list.

## Read-only work

There is no read-only agent type: `--readonly` changes nothing. Read-only access comes from an agent's `tools` list.

## Checking the models

`scripts/models.py check --harness kiro` validates every entry against the ban rules (an entry without `effort` fails), verifies that every escalation step changes the primary, and checks each model against `kiro-cli chat --list-models --format json`. When that command fails or lists nothing (offline, not logged in), it prints `SKIP: kiro models not listable (<reason>)` and exits 0 (not verified, not failed). It does not check the agents themselves; `kiro-cli agent list` shows each agent's name.
