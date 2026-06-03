# Copilot CLI workflows (backup)

This folder is the **source-of-truth backup** for scheduled Copilot CLI workflows
that run on local developer machines.

The Copilot CLI app stores workflow definitions in a local SQLite database
(`~/.copilot/data.db`, table `workflows`). They are **not** automatically
synced to this repo or to GitHub. If the machine is wiped or the app is
reinstalled, the workflows are lost.

To avoid that, every workflow we rely on is mirrored here as a Markdown file
with the prompt, schedule, and runtime settings. To restore one:

1. Open Copilot CLI.
2. Create a new workflow with the name, schedule, and prompt from the file.
3. (Optional) trigger a manual run to verify.

## Conventions

- One file per workflow, named `<slug>.md`.
- Front-matter holds the schedule + runtime metadata.
- The body is the literal prompt sent to the agent.
- Update the file in the same PR whenever the live workflow prompt changes.

## Limitations

- The schedule is enforced by the local Copilot CLI app — runs only fire when
  the machine is on and the app is running.
- For automations that must run unattended, port them to GitHub Actions
  (`.github/workflows/*.yml`) instead.
