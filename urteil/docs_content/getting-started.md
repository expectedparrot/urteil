# Getting Started

Complete walkthrough from a raw CSV to a labeled dataset and report.

---

## Prerequisites

- Python 3.11–3.13 and Git. Installation selects a pinned EDSL revision with `.ep` support.
- `urteil` installed: `pip install -e .` (from the `urteil/` package directory)
- A CSV file with your data
- Credentials for the chosen execution backend when running model inference; local preparation and scoring need no model call

---

## Step 1: Initialize the Project

```bash
urteil init my-project --csv ~/data/articles.csv --id-column article_id
```

This creates:
- `my-project/` with a starter directory layout
- `my-project/urteil.yaml` — the task spec to edit
- `my-project/.urteil/` — the append-only audit log

If your CSV has no unique row ID, add a synthetic one:
```bash
urteil init my-project --csv ~/data/articles.csv --add-row-id
```

If your CSV is already in the project directory:
```bash
cd my-project
urteil init . --csv data/uploaded/articles.csv --id-column article_id
```

**Output:** JSON with `project_root`, `created` files, `warnings` about likely label columns.

---

## Step 2: Inspect the Dataset

```bash
cd my-project
urteil inspect
```

This profiles your CSV: row count, columns, missingness, text lengths, likely label columns. Useful before writing questions to understand what fields are available.

---

## Optional: evaluate items with a codebook

If you want criterion ratings and an aggregate score, read `urteil docs show
scoring`. After initialization, `urteil scoring configure rubric.json --fields
title,body` replaces the question list with codebook prompts and embeds a snapshot.
Use fields already included in `dataset.columns_used`. Continue with the ordinary
sampling and recording steps, then use `urteil scoring apply scorecard.json
--source SOURCE --output scores.csv` to score saved ratings locally.

## Step 3: Edit `urteil.yaml`

Open `urteil.yaml` and define your questions. The init command creates a starter that you'll edit:

```yaml
version: 1

dataset:
  path: data/uploaded/articles.csv
  id_column: article_id
  columns_used:
    - title
    - body

task:
  name: topic_classification
  description: "Classify each article by its primary topic."
  use_external_knowledge: false
  ambiguous_policy: mark_unclear

model:
  service: openai
  name: null        # null means use the default model
  temperature: 0

questions:
  - name: topic
    type: multiple_choice
    prompt: >
      What is the primary topic of this article?
    fields:
      - title
      - body
    options:
      - World
      - Sports
      - Business
      - Science & Technology

quality:
  sample_size: 20
  require_user_approval_before_full_run: true
```

**Key rules:**
- Every field listed under `fields` must exist as a column in your CSV
- `columns_used` controls which columns appear in generated scenario code
- `id_column` must match a column name in your CSV and contain unique, nonblank values
- Every question field must also appear in `columns_used` (or be the ID column)

---

## Step 4: Validate the Spec

```bash
urteil validate
```

Checks that all columns referenced in questions exist, question names are unique, and types are supported. On success it snapshots the spec to `.urteil/specs/`.

Fix any errors reported before proceeding.

---

## Step 5: Generate Jobs

```bash
urteil generate
```

Creates a portable `edsl_jobs/job_a/jobs.ep` EDSL Jobs artifact from
`urteil.yaml`. Urteil constructs and records the job but never executes it.

---

## Step 6: Sample and Preview

Create a sample before running the full dataset:

```bash
urteil sample --n 20
urteil plan sample --latest
```

The plan returns `commands[0].argv` for execution and `record_after.argv` for
recording. Inspect the job and obtain approval before running any command that
incurs model cost. Execute the exact returned `ep` command, then the exact
`record_after` command. It includes `--plan` with the originating audit plan.
Each plan uses its own results path; keep both commands together.

```bash
urteil preview latest --human
urteil approve sample
```

Review the preview before approving it. If labels need revision, edit
`urteil.yaml`, validate, and generate to a new job directory (for example,
`urteil generate --job revision_2`). Then sample and plan again. Use
`--replace-generated` only after explicitly choosing to replace an existing
convenience copy; archived jobs remain intact.

---

## Step 7: Run the Full Dataset

After the user approves the sample labels:

```bash
urteil plan full --reuse-approved-sample
```

This returns `requires_user_approval: true`. **Do not proceed without explicit
user consent** — running the full dataset incurs model API costs.

Run `commands[0].argv` from this full plan, then its `record_after.argv`.
The job contains only remaining rows. Using the original full-dataset job
would rerun approved rows and fail validation when recording against this plan.
If the approved sample already covers every row, export its sources directly;
there is no remaining execution to perform.

Plans bind the job, rubric snapshot, and dataset fingerprint. Results must match
the planned scenarios, models, and question coverage. Changed data or a changed
rubric requires a new reviewed sample. Recording without `--plan` is supported
for analysis, but cannot authorize sample reuse.

---

## Step 8: Use the Recorded Label Source and Export

```bash
urteil preview latest --human
urteil export --final-label-source full_run
```

The export writes `data/cooked/labeled_results.csv`, retaining all original rows
and columns and appending fields like `label_<question_name>`. Unlabeled rows stay
in the output. The response links to per-row and per-column coverage artifacts.
Use `--labels-only` when a separate label table is wanted. See
`urteil docs show exports` for joins, collisions, and historical labels, and
`urteil docs show metrics` for per-class scores and undefined-score policies.

---

Use the source returned by `record run`; `full_run` above is the first
single-rater example. Multiple models or iterations produce a `label_sources`
list, with a distinct source for each model/agent/iteration combination. Export
or aggregate those explicit sources. Recorded answers need no re-import.

Exports refuse to overwrite an existing file. Choose a new `--output`, or use
`--replace-output` after reviewing the old file. Source data and audit records
cannot be export destinations.

## Step 9: Report Handoff

```bash
urteil report context
urteil report template
```

These produce evidence capped at 64 KiB, with explicit truncation metadata, and a noncanonical Markdown scaffold. The calling
report agent owns the final prose, branding, and canonical report paths. Use
`urteil report package` only when a standalone package analytical report is
explicitly wanted.

---

## Quick Reference

| Goal | Command |
|------|---------|
| Start a new project | `urteil init <dir> --csv data.csv` |
| Check current state | `urteil next` |
| Validate spec | `urteil validate` |
| Generate EDSL code | `urteil generate` |
| Create a sample | `urteil sample --n 20` |
| Plan a sample run | `urteil plan sample --latest` |
| Record run results | Execute the plan’s `record_after.argv`, including `--plan` |
| Preview results | `urteil preview latest --human` |
| Approve sample reuse | `urteil approve sample` |
| Import labels | `urteil labels import <rater_id> <file.csv>` |
| Export labeled CSV | `urteil export` |
| Create report context | `urteil report context` |

---

## Next Steps

- `urteil docs show validation` — blinded human samples, prompt sensitivity, and corrected estimates
- `urteil docs show literature` — research informing the workflow

- `urteil docs show workflow` — detailed phase guide
- `urteil docs show data-model` — urteil.yaml reference and file formats
- `urteil docs show troubleshooting` — error codes and fixes
