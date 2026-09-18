---
name: urteil
description: >
  Use Urteil to assign and validate structured labels or criterion ratings for
  tabular items, and define or fit scorecards that combine those ratings into
  scores. Supports LLM jobs, imported human ratings, and local scoring.
---

# Urteil and rubric scoring

Use Urteil's CLI and bundled documentation as the source of truth:

```bash
urteil docs show getting-started
urteil next
```

Read `urteil docs show scoring` for item evaluation, rubric construction,
weighted scores, or migration from Rudin. Standalone `urteil scoring` commands
also work outside a labeling project. All former Rudin commands use that prefix;
Python imports use `urteil.scoring`.

## Prepare and collect labels

Identify the dataset, stable row ID, prompt-visible fields, questions, answer
options, ambiguity policy, and model settings. Initialize with `urteil init`
and edit `urteil.yaml`. Keep reference labels and outcome columns out of model
prompts. Use `urteil inspect` and `urteil validate` before generation.

Urteil builds portable EDSL Jobs; `ep` owns model execution. Start with
`urteil sample`, then `urteil plan sample --latest`. Inspect the job and use
the plan's exact `commands[0].argv` and `record_after.argv`; retain its `--plan`
path when recording Results. Obtain authorization before paid execution unless
already covered by the user's instructions. Review the sample before scaling.

For revisions, choose a fresh `urteil generate --job revision_2` directory.
Changed specs or data invalidate earlier approvals for sample reuse. After review,
`urteil approve sample` and `urteil plan full --reuse-approved-sample` support
running only the remaining items. Follow `urteil next` after material changes.

## Evaluate items with a codebook

Define criteria, permitted ratings, examples, and explicit scoring rules with
`urteil scoring`. Anchors explain how to rate; weights and answer-point maps
define how those ratings contribute to a score.

`urteil scoring configure rubric.json --fields memo` replaces the project's
question list with the codebook's prompts, including anchors, and preserves spec
snapshots. Fields must already be allowed by `dataset.columns_used`. Configure
models in `urteil.yaml`, then use the ordinary sampling and recording workflow.

After recording or importing ratings, apply a scorecard to an exact source ID:

```bash
urteil scoring apply scorecard.json --source SOURCE --output scores.csv
```

This runs locally. Each application archives the scorecard, source ratings,
criterion contributions, scores, and provenance under `.urteil/scores/`.
Missing or invalid required ratings fail. Verified source-codebook mismatches
also fail. Imported and aggregated sources without verified codebooks carry a
warning; check that their ratings use the intended definitions.

Reuse ratings when changing weights or thresholds. When criterion meanings
change, revise the codebook, reconfigure, and obtain new ratings. The standalone
`scoring score` command retains legacy permissive coercion; prefer `scoring apply`
for validated project ratings.

## Validate and deliver

Use source IDs returned by `record run`, `labels import`, or aggregation. Compare
with human or gold labels through `metrics classification`; use `metrics stability`
for saved prompt variants. Read `urteil docs show validation` for blinded human
sampling and corrected estimates. Rater agreement alone does not establish accuracy.

Use `urteil export` to join labels to the source dataset. Scoring CSVs contain
`row_id` for an explicit join; they are separate from label exports. Run
`urteil report context` for bounded evidence, including recorded scoring runs.
The calling agent owns final report prose, branding, and canonical output paths.

Do not edit audit records directly. Use fresh source IDs for corrected imports and
new output paths for generated artifacts. Existing authorization governs any
intentional replacement. Detailed commands and schemas are available through
`urteil docs list`, `urteil docs show TOPIC`, and `urteil docs search QUERY`.

Existing `labeling.yaml` / `.labeling/` projects remain supported in place. Do not
rename their audit paths manually. See `urteil docs show rename` for the package
transition and legacy command/import aliases.
