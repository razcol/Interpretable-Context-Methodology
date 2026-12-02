# Harness: Kiro

Tool: `invoke_sub_agent`. Arguments: `name` (the agent), `prompt`, `explanation`, plus optional `contextFiles` (`path`, `startLine`, `endLine`). Several calls in one turn run in parallel.

## Call shape

```text
name: <subagent_type from models.py>   # a custom agent in ~/.kiro/agents or .kiro/agents
prompt: <filled brief>
explanation: <unit, one sentence>
```

The call has no `model` or `effort` field. The named agent's config sets both: `model` (a model id) and `effortLevel` (`low`, `medium`, `high`, `xhigh`, `max`). An agent without `effortLevel` runs at the model's default in `chat.modelDefaults` (`~/.kiro/settings/cli.json`). So each `tiers.json` entry is one agent: `subagent_type` is its name, `model` its `model`, and `effort` its `effortLevel` when it sets one.

## Tiers and fallbacks

[tiers.json](tiers.json) is the single source of truth. A slot lists only agents that exist, so it may hold fewer than 3. Resolve all four slots once at run start:

```bash
python3 scripts/models.py table --harness kiro
```

Walk a slot's list in order only for **availability fallback** (unknown agent or model rejected). Use `--retry` for **quality escalation** (`light -> mid -> strong -> strong/hardest`). If no entry in a slot is accepted, stop and report the unit; do not name an agent outside the slot. A call naming an unknown agent fails; Kiro does not fall back to the default agent.

`strong/default` and `strong/hardest` use the same model and differ by effort. Keep the `claude-opus-5.5` default in `chat.modelDefaults` below `high`, or give `worker-deep` an explicit `effortLevel: medium`, so the two slots stay different.

## Never

`auto` or any `auto-*` model, `modelCategory` on the call (it lets Kiro pick the model), an agent without `model`, `inherit`, any `*-fast` model, and any agent not in the slot's list.

## Read-only work

There is no read-only agent type: in Kiro the agent name fixes the model, so `--readonly` changes nothing. Read-only access comes from an agent's `tools` list.

## Checking the models

`scripts/models.py check --harness kiro` validates every entry against the ban rules, verifies that every escalation step changes the primary, and checks each model against `kiro-cli chat --list-models --format json`. When that command fails or lists nothing (offline, not logged in), it prints `SKIP: kiro models not listable (<reason>)` and exits 0 (not verified, not failed). It does not check the agents themselves; `kiro-cli agent list` shows each agent's name, and its config file shows `model` and `effortLevel`.
