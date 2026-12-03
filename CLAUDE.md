# Interpreted-Context-Methdology

ICM is a framework for building structured, multi-stage AI workflows out of markdown files and folder conventions. Each workspace gives AI agents the right context at each stage of a task, and gives humans clear edit surfaces between stages.

## Always apply the orchestration skill

For every task opened in this repo, in any workspace or none, read `_core/skills/subagent-orchestration/SKILL.md` first and follow it (Kiro: also `.kiro/steering/subagent-orchestration.md`, which loads it). The skill decides whether to split, the units, and each spawn's tier, model and effort. Do not classify the task yourself before or after reading it. A workspace's stage order, gates and records still hold.

## Folder Map

```
model-workspace-protocol/
├── CLAUDE.md                          (you are here)
├── README.md                          (project overview)
├── LICENSE
├── _core/                             (shared conventions, templates and skills)
│   ├── CONVENTIONS.md                 (source of truth for all patterns)
│   ├── placeholder-syntax.md          (how {{VARIABLES}} work)
│   ├── templates/                     (blank starting points for new workspaces)
│   ├── data-root/                     (data root helper: resolve, setup seed, maintenance worktree pairing)
│   └── skills/                        (shared skills used across workspaces, see Pattern 9 in CONVENTIONS.md)
│       ├── jira-research/             (searching/extracting info from Jira -- experimental)
│       ├── browser-cdp/               (drive Chrome via CDP scripts: screenshots, diffs, overflow at set widths, DOM, console, interaction -- provisional)
│       ├── subagent-orchestration/    (split work into units, brief and spawn subagents with explicit model tiers, check returns)
│       ├── system-flowcharts/         (plan and generate editable Excalidraw flowcharts)
│       └── wp-graphql/                (fixed commands for a project's WordPress GraphQL schema)
└── workspaces/
    ├── course-deck-production/        (unstructured material -> course PowerPoints)
    ├── workspace-builder/             (builds new MWP workspaces)
    ├── skill-factory/                 (create and maintain agent skills, validated via real usage)
    ├── figma-section-fields/          (Figma layer to a Server/Client section in your Next repos: new, sync, resync, element routes, browser-checked)
    └── ticket-execution/              (Jira ticket to planned, implemented, browser-checked work, handed to you running locally; commit and push only after you approve)
```

## Routing

| You want to... | Go to |
|-----------------|-------|
| Build course slide decks from source material | `workspaces/course-deck-production/CLAUDE.md` |
| Build a new workspace for any domain | `workspaces/workspace-builder/CLAUDE.md` |
| Create or maintain an agent skill | `workspaces/skill-factory/CLAUDE.md` |
| Turn a Figma layer into a section of a Next.js repo (new section, sync to an ACF group, resync drift, restyle one control) | `workspaces/figma-section-fields/CLAUDE.md` |
| Work a Jira ticket end to end in its local repo (intake, plan, implement, verify, hand off running, release on approval) | `workspaces/ticket-execution/CLAUDE.md` |
| Search/extract data from Jira | `_core/skills/jira-research/SKILL.md` |
| Drive a browser (screenshots, visual diffs, page data, console errors, interaction) | `_core/skills/browser-cdp/SKILL.md` |
| Split a task across subagents (always applied, see above: when to split, briefs, model and effort per spawn, checking returns) | `_core/skills/subagent-orchestration/SKILL.md` |
| Generate a planned Excalidraw flowchart of an idea or system | `_core/skills/system-flowcharts/SKILL.md` |
| Read a project's live WordPress GraphQL schema for ACF sections, check fragments, or compare a field plan with a group | `_core/skills/wp-graphql/SKILL.md` |
| Review a diff against a repo's rules | `_core/skills/code-review/SKILL.md` |
| Find where your data lives (data root), or pair a maintenance worktree with a data worktree | `_core/CONVENTIONS.md`, "Data root" section |
| Read the full MWP specification | `_core/CONVENTIONS.md` |
| Understand the placeholder system | `_core/placeholder-syntax.md` |
| Use a template for a new workspace | `_core/templates/` |

## Triggers

| Keyword | Action |
|---------|--------|
| `setup` | Create the data root if missing, then run onboarding in whatever workspace you are in |
| `status` | Show pipeline completion for the current workspace |

## How It Works

Each workspace is self-contained with its own CLAUDE.md. Navigate into a workspace folder and that workspace's CLAUDE.md takes over. You do not need to read this root file once you are inside a workspace.

Your own data (repo tables, login steps, skill logs, session briefs, stage outputs and run records) lives outside this repo, in the data root. Docs write those paths as `<data-root>/...`: `<data-root>` is the folder `python3 _core/data-root/data_root.py resolve` prints (see "Data root" in `_core/CONVENTIONS.md`). Never write a log, brief or table into this repo.
