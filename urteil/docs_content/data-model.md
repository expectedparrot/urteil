# Data Model

Independent validation artifacts live in `.urteil/validation/sample_*/`;
corrected estimates in `.urteil/estimates/estimate_*/`; prompt sensitivity
comparisons in `.urteil/comparisons/stability_*/`. Validation imports remain
ordinary first-class sources under `.urteil/labels/import_*/`, with additional
`annotation_mode` and `validation_sample` fields. `unspecified` provenance in the
source catalog means the original import did not declare it. See
`urteil docs show validation` for sampling contracts and inference limits.

Reference for `urteil.yaml` structure, `.urteil/` directory layout, and key file formats.

---

## `urteil.yaml`

The primary task spec. Edited by the user or agent; validated and snapshotted by the CLI.

```yaml
version: 1

dataset:
  path: data/uploaded/articles.csv     # relative to project root
  id_column: article_id                # unique row identifier
  columns_used:                        # columns included in generated prompts
    - title
    - body
  gold_columns:                        # map CSV column → question name (excluded from prompts)
    true_label: topic

task:
  name: topic_classification
  description: "Classify articles by topic."
  use_external_knowledge: false
  ambiguous_policy: mark_unclear       # or: skip, require_confidence

model:
  service: openai
  name: null                           # null = use EDSL default
  temperature: 0

# Or multiple models:
models:
  - service: openai
    name: gpt-4o-mini
    temperature: 0
  - service: anthropic
    name: claude-haiku-4-5-20251001
    temperature: 0

questions:
  - name: topic                        # must be a valid Python identifier
    type: multiple_choice              # yes_no | multiple_choice | list | free_text | number | linear_scale | checkbox
    prompt: >
      What is the primary topic of this article?
    fields:                            # columns referenced in the prompt
      - title
      - body
    options:
      - World
      - Sports
      - Business
      - Science & Technology

  - name: mentions_ai
    type: yes_no
    prompt: Does this article mention AI?
    fields: [title, body]

  - name: ai_tools
    type: list
    prompt: List the AI tools mentioned.
    fields: [title, body]
    skip_if: "{{ mentions_ai.answer }} == 'No'"

quality:
  sample_size: 20
  require_user_approval_before_full_run: true
```

### Question types

| Type | EDSL class | Output |
|------|-----------|--------|
| `yes_no` | `QuestionYesNo` | `"Yes"` or `"No"` |
| `multiple_choice` | `QuestionMultipleChoice` | one option string |
| `list` | `QuestionList` | JSON-serialized list |
| `free_text` | `QuestionFreeText` | string |
| `number` | `QuestionNumerical` | numeric string |
| `linear_scale` | `QuestionLinearScale` | integer rating from `options`; optional `option_labels` |
| `checkbox` | `QuestionCheckBox` | JSON-serialized list of selected `options` |

---

## `.urteil/` Directory Layout

```
.urteil/
  events/
    20260421T153000Z_init.jsonl        # one file per command, append-only
  datasets/
    dataset_20260421T153000Z.json      # profile from init
    profile_20260421T153122Z.json      # profile from inspect
  specs/
    spec_20260421T153245Z.yaml         # snapshots on validate/generate
  generated/
    gen_20260421T153300Z/
      manifest.json
      jobs.ep
  samples/
    sample_20260421T153500Z_random_n20.csv
    sample_20260421T153500Z_random_n20.json
    sample_20260421T153500Z_random_n20_jobs.ep
  plans/
    plan_20260421T153600Z_sample.json
  runs/
    run_20260421T160000Z_sample/
      manifest.json
      results.ep                      # copy of the Results.ep file (or reference)
      normalized.csv                  # first-class label source from Results.ep
  approvals/
    approval_20260421T161000Z_sample.json
  report_contexts/
    context_20260421T180000Z.json     # bounded report-agent evidence
  labels/
    import_20260421T163000Z_model_v1/
      manifest.json
      original.csv                     # source file as imported
      normalized.csv                   # converted to long format
  gold/
    gold_20260421T164500Z_gold/
      manifest.json
      original.csv
      normalized.csv
  rules/
    rule_20260421T171300Z_keywords/
      manifest.json
      labels.csv
  aggregations/
    aggregation_20260421T170200Z_majority_vote/
      manifest.json
      aggregated_labels.csv
      disagreements.csv
      ties.csv
  metrics/
    classification_20260421T170500Z/
      manifest.json
      summary.json
      confusion.csv
      disagreements.csv
  exports/
    export_20260421T171500Z/
      manifest.json
      labeled_results.csv              # copy of the final output
  scores/
    score_20260421T180000Z/
      scorecard.json                   # complete scoring rule and embedded rubric
      labels.json                      # selected source's normalized ratings
      details.json                     # answers and per-criterion contributions
      scores.csv                       # row_id, source, score, classification
      manifest.json                    # source ID, hashes, warnings, artifact paths
  manifests/
    latest.json                        # mutable pointer to latest artifacts
```

---

## Normalized Label Format

All label sources (model runs, human imports, rules, aggregations) are normalized into the same long format:

```
row_id          unique row identifier
rater_id        who/what produced this label (e.g. "model_v1", "alice", "majority_vote")
question_name   which question this label answers (e.g. "topic")
label_value     the label (e.g. "Sports")
label_raw       raw value before any normalization
confidence      optional confidence score
rationale       optional free-text explanation
labeled_at      timestamp
source_file     path to the source file
```

This format enables mixing labels from different sources in metrics and aggregation without schema changes.

### Example normalized label row

```csv
row_id,rater_id,question_name,label_value,label_raw,confidence,rationale,labeled_at,source_file
article_001,model_v1,topic,Sports,Sports,,,,.urteil/runs/run_.../results.ep
```

---

## `latest.json` — Mutable Pointer

`.urteil/manifests/latest.json` is the only mutable file. It points to the most recent artifact of each type:

```json
{
  "spec": ".urteil/specs/spec_20260421T153245Z.yaml",
  "spec_sha256": "abc123...",
  "dataset": ".urteil/datasets/dataset_20260421T153000Z.json",
  "dataset_path": "data/uploaded/articles.csv",
  "sample": ".urteil/samples/sample_20260421T153500Z_random_n20.csv",
  "plan": ".urteil/plans/plan_20260421T153600Z_sample.json",
  "run": ".urteil/runs/run_20260421T160000Z_sample",
  "labels_import": ".urteil/labels/import_20260421T163000Z_model_v1",
  "export": ".urteil/exports/export_20260421T171500Z"
}
```

Use `urteil next` to see indexed artifacts, label-source coverage, readiness,
blockers, and exact actions. Pass `latest` as a target argument where supported:
```bash
urteil preview latest
urteil gold validate latest
urteil gold show latest
```

---

## Aggregated Label Format

Aggregation output (`aggregated_labels.csv`) has additional columns:

```
row_id
question_name
aggregate_id          name of this aggregation artifact
aggregate_method      "majority-vote", etc.
label_value           the aggregated label
label_raw             JSON dict of vote counts, e.g. {"Sports": 2, "World": 1}
support_count         votes for the winning label
source_count          total votes cast
source_raters         comma-separated rater IDs that contributed
tie_status            "tie" or "none"
missing_count         raters that had no label for this row
aggregation_status    "ok" or "tie"
```

---

## Next Steps

- `urteil docs show troubleshooting` — error codes and fixes
- `urteil docs show workflow` — phase guide

## Immutable execution provenance

Every new generated job and sample manifest includes `jobs`, `jobs_sha256`,
`spec_snapshot`, `spec_sha256`, `dataset_path`, and `dataset_sha256`. Plans retain
that contract and use an individual results path. `record_after.argv` includes
the exact `--plan` path. A run records the contract, plan hash, normalized-label
hash, and whether its Results were verified against the plan.

Recorded multi-rater results include `rater_key` and `iteration` in normalized
labels. The rater key fingerprints the model configuration, agent, and iteration.
`label_sources` lists individually usable sources; `label_source` is null for
multi-rater runs. Sample reuse maps each approved rater into its corresponding
full-run source while preserving the original run ID on every label.

Imports require distinct source IDs for revisions. Long-form multi-rater CSVs
use `<import_name>__<original_rater>` source IDs. Duplicate identical labels have
one vote; conflicting labels for the same source/row/question are rejected.

Report-context JSON is limited to 64 KiB. Its `bounds` object records collection
and string limits and whether evidence was truncated. Consult the preserved
source artifacts for full detail.

## Codebook and scoring records

`scoring configure` writes a `scoring_codebook` object into `urteil.yaml`:

```yaml
scoring_codebook:
  rubric: {domain: "investment ideas", outcome: prioritize, questions: [], thresholds: []}
  sha256: "<canonical rubric fingerprint>"
  source: "/absolute/path/to/rubric.json"
```

The empty question list above illustrates the shape only; a configured codebook
requires criteria. Each criterion contains its name, question text, kind, permitted
answers or scale, and optional answer/score/rationale examples. Generated questions
include those definitions and anchors. Yes/no codebook criteria become
`multiple_choice` questions with numeric options `[0, 1]`, while ordinary
`yes_no` labeling questions continue to return `Yes` or `No`.

The source path records origin; jobs use the embedded snapshot, not a live file.
Editing the source rubric alone does not change a study. `configure` snapshots the
old and new specs. Existing job contracts detect the spec change.

`scoring apply` creates a new score directory for each application. The manifest
records canonical `scorecard_sha256` and `labels_sha256` fingerprints, the source ID,
row count, warnings, and artifact paths. These fingerprint decoded content, not
raw file bytes. `latest.json` gains `scores`, pointing to the latest directory.
`status` and report context expose `scoring_runs`.

Scoring uses one selected source; it does not automatically combine raters or join
scores to the original dataset. `scores.csv` retains `row_id` for an explicit join.
See `urteil docs show scoring` for the standalone scoring formats and command map.

New project paths above use Urteil names. Existing `labeling.yaml` and `.labeling/`
projects retain their original paths; see `urteil docs show rename`.
