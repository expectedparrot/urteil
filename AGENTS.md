# Agent Instructions

Urteil is an agent-first CLI for reproducible LLM-as-rater workflows. Its
bundled documentation and project status are the source of truth:

```bash
urteil docs show getting-started
urteil next
```

Use `urteil docs list` to discover the available guidance and `urteil docs
search <query>` for a specific topic. Run `urteil next` after each completed
stage and follow the returned structured `next` actions.

Urteil owns the editable `urteil.yaml` specification and the append-only
`.urteil/` audit store. It builds portable `Jobs.ep` artifacts but never runs
them; execution belongs exclusively to `ep`. Inspect generated jobs, start with
a small sample, and obtain user approval before a full run that can incur model
cost.

`urteil record run` normalizes `Results.ep` into a first-class label source.
Use that returned source directly for metrics and export. Urteil supplies
bounded report context and templates; the calling report agent owns final prose,
branding, and canonical report paths.

Do not edit `.urteil/` records by hand or overwrite generated artifacts
without explicit approval. Use the CLI so changes remain auditable.

Rudin functionality now lives in `urteil scoring` and `urteil.scoring`.
For item evaluation, read `urteil docs show scoring`. `scoring configure`
embeds codebook criteria and anchors in the spec; `scoring apply` scores a saved
label source locally and preserves the rule, ratings, and contributions under
`.urteil/scores/`. Keep criterion definitions separate from arithmetic weights:
reweight saved ratings without inference, but collect new ratings when verified
criterion meanings change. Standalone scoring does not require a labeling project.

Existing `labeling.yaml` / `.labeling/` projects remain supported in place. Do not
rename their audit paths manually. See `urteil docs show rename` for the package
transition and legacy command/import aliases.
