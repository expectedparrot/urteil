# Agent Instructions

Labeling is an agent-first CLI for reproducible LLM-as-rater workflows. Its
bundled documentation and project status are the source of truth:

```bash
labeling docs show getting-started
labeling next
```

Use `labeling docs list` to discover the available guidance and `labeling docs
search <query>` for a specific topic. Run `labeling next` after each completed
stage and follow the returned structured `next` actions.

Labeling owns the editable `labeling.yaml` specification and the append-only
`.labeling/` audit store. It builds portable `Jobs.ep` artifacts but never runs
them; execution belongs exclusively to `ep`. Inspect generated jobs, start with
a small sample, and obtain user approval before a full run that can incur model
cost.

`labeling record run` normalizes `Results.ep` into a first-class label source.
Use that returned source directly for metrics and export. Labeling supplies
bounded report context and templates; the calling report agent owns final prose,
branding, and canonical report paths.

Do not edit `.labeling/` records by hand or overwrite generated artifacts
without explicit approval. Use the CLI so changes remain auditable.
