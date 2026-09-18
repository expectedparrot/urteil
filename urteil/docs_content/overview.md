# Package Overview

`urteil` is a JSON-first CLI for evaluating items with explicit codebooks,
LLM or human ratings, quality checks, and transparent scorecards. It includes
the former Labeling and Rudin functionality. For old commands, imports, or
project files, read `urteil docs show rename`.

---

## What It Does

Given a CSV, `urteil` helps you:

1. Define a labeling spec (`urteil.yaml`) with questions, dataset columns, and model config
2. Generate portable EDSL Jobs artifacts from the spec
3. Sample a small subset, run it, and iterate on the prompt design
4. Run the full dataset after user approval
5. Import labels from models, humans, or keyword rules
6. Compare sources using classification metrics and disagreement tables
7. Aggregate multiple label sources into a final label
8. Export a labeled CSV and bounded quality context for the report agent
9. Define or fit a scorecard and score saved criterion ratings without new inference

---

## When to Use It

Use `urteil` when:

- You have a CSV and want to classify each row using an LLM
- You need a repeatable, auditable labeling process
- You want to compare model labels against human annotations or gold standards
- You need to iterate on question wording before committing to a full run

Do not use `urteil` for:

- Real-time labeling pipelines — this is a batch-oriented CLI
- Large-scale production labeling — it is designed for research and analysis workflows

---

## Core Concepts

**`urteil.yaml`** — the human-editable task spec. Defines the dataset path, which columns to use, the questions to ask, and the model to use. The agent can generate a starter spec with `urteil init` and then edit it.

**`.urteil/`** — an append-only directory that tracks every command, sample, spec snapshot, run, label import, and export. Never modified in place; every new operation creates a new timestamped artifact.

**Phases** — the project moves through phases based on what artifacts exist on disk:
- `init` → `spec` → `generated` → `ran` → `done`

Run `urteil next` to see current readiness, source coverage, blockers, and exact next actions.

**Label sources** — any source of labels: a recorded model run, human annotations, a keyword rule, or an aggregate. `record run` normalizes `Results.ep` automatically, and all sources use the same long format.

**Codebooks and scorecards** — `urteil scoring` includes the former Rudin package. A codebook defines criterion meanings and rating anchors; a scorecard maps those ratings to weighted scores and decision bands. Use `scoring configure` to generate rating questions and `scoring apply` to score a saved source. See `urteil docs show scoring`. Standalone rubric construction and local scoring do not require a labeling project or model calls.

**Questions** — define what to label. Supported types: `yes_no`, `multiple_choice`, `list`, `free_text`, `number`, `linear_scale`, `checkbox`.

---

## Output Format

All commands emit JSON by default:

```json
{
  "ok": true,
  "command": "validate",
  "project_root": "/path/to/project",
  "created": [".urteil/specs/spec_20260421T153245Z.yaml"],
  "artifacts": {"spec_snapshot": ".urteil/specs/spec_20260421T153245Z.yaml"},
  "warnings": [],
  "next": [{"command": "urteil generate", "reason": "Generate portable EDSL Jobs."}]
}
```

Errors:

```json
{
  "ok": false,
  "command": "validate",
  "errors": [{"code": "missing_spec", "message": "urteil.yaml does not exist.", "hint": "Run `urteil init <dir> --csv data.csv` first."}],
  "warnings": []
}
```

Pass `--human` for readable terminal output:

```bash
urteil status --human
urteil preview latest --human
urteil docs show workflow --human
```

---

## Project Layout

```
my-project/
  urteil.yaml              # task spec (edit this)
  data/
    uploaded/data.csv        # source dataset
    cooked/labeled_results.csv
  edsl_jobs/job_a/
    jobs.ep                  # full portable EDSL Jobs artifact
    sample_jobs.ep           # sample portable EDSL Jobs artifact
  analysis/
    # optional user-owned analysis scripts
  .urteil/                 # append-only audit log
    events/                  # one file per command
    specs/                   # urteil.yaml snapshots
    samples/                 # sampled CSV subsets
    runs/                    # recorded run results
    labels/                  # imported label files
    exports/                 # final export records
    scores/                  # scorecards, source ratings, contributions, and scores
    ...
```

---

## Next Steps

- `urteil docs show getting-started` — step-by-step walkthrough
- `urteil docs show workflow` — phase guide
- `urteil docs show scoring` — codebooks, scorecards, and Rudin migration
