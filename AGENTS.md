# Agent Instructions

Labeling is an agent-first CLI for reproducible LLM-as-rater workflows. Its
bundled documentation and project status are the source of truth:

```bash
labeling docs show getting-started
labeling status
```

Use `labeling docs list` to discover the available guidance and `labeling docs
search <query>` for a specific topic. Run `labeling status` after each completed
stage and follow the returned `next` actions.

Labeling owns the editable `labeling.yaml` specification and the append-only
`.labeling/` audit store. It builds portable `Jobs.ep` artifacts but never runs
them; execution belongs exclusively to `ep`. Inspect generated jobs, start with
a small sample, and obtain user approval before a full run that can incur model
cost.

Do not edit `.labeling/` records by hand or overwrite generated artifacts
without explicit approval. Use the CLI so changes remain auditable.
