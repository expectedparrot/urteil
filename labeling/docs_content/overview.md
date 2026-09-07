# Package Overview

`labeling` is a JSON-first CLI for research data labeling workflows. It structures the process of classifying, tagging, or extracting information from CSV rows using LLMs via EDSL surveys — with sampling, provenance, multi-rater support, and quality metrics built in.

---

## What It Does

Given a CSV, `labeling` helps you:

1. Define a labeling spec (`labeling.yaml`) with questions, dataset columns, and model config
2. Generate runnable EDSL Python code from the spec
3. Sample a small subset, run it, and iterate on the prompt design
4. Run the full dataset after user approval
5. Import labels from models, humans, or keyword rules
6. Compute inter-rater reliability and classification metrics
7. Aggregate multiple label sources into a final label
8. Export a labeled CSV and bounded quality context for the report agent

---

## When to Use It

Use `labeling` when:

- You have a CSV and want to classify each row using an LLM
- You need a repeatable, auditable labeling process
- You want to compare model labels against human annotations or gold standards
- You need to iterate on question wording before committing to a full run

Do not use `labeling` for:

- Real-time labeling pipelines — this is a batch-oriented CLI
- Large-scale production labeling — it is designed for research and analysis workflows

---

## Core Concepts

**`labeling.yaml`** — the human-editable task spec. Defines the dataset path, which columns to use, the questions to ask, and the model to use. The agent can generate a starter spec with `labeling init` and then edit it.

**`.labeling/`** — an append-only directory that tracks every command, sample, spec snapshot, run, label import, and export. Never modified in place; every new operation creates a new timestamped artifact.

**Phases** — the project moves through phases based on what artifacts exist on disk:
- `init` → `spec` → `generated` → `ran` → `done`

Run `labeling next` to see current readiness, source coverage, blockers, and exact next actions.

**Label sources** — any source of labels: a recorded model run, human annotations, a keyword rule, or an aggregate. `record run` normalizes `Results.ep` automatically, and all sources use the same long format.

**Questions** — define what to label. Supported types: `yes_no`, `multiple_choice`, `list`, `free_text`, `number`.

---

## Output Format

All commands emit JSON by default:

```json
{
  "ok": true,
  "command": "validate",
  "project_root": "/path/to/project",
  "created": [".labeling/specs/spec_20260421T153245Z.yaml"],
  "artifacts": {"spec_snapshot": ".labeling/specs/spec_20260421T153245Z.yaml"},
  "warnings": [],
  "next": [{"command": "labeling generate", "reason": "Generate runnable project code."}]
}
```

Errors:

```json
{
  "ok": false,
  "command": "validate",
  "errors": [{"code": "missing_spec", "message": "labeling.yaml does not exist.", "hint": "Run `labeling init <dir> --csv data.csv` first."}],
  "warnings": []
}
```

Pass `--human` for readable terminal output:

```bash
labeling status --human
labeling preview latest --human
labeling docs show workflow --human
```

---

## Project Layout

```
my-project/
  labeling.yaml              # task spec (edit this)
  data/
    uploaded/data.csv        # source dataset
    cooked/labeled_results.csv
  edsl_jobs/job_a/
    jobs.ep                  # full portable EDSL Jobs artifact
    sample_jobs.ep           # sample portable EDSL Jobs artifact
  analysis/
    # optional user-owned analysis scripts
  .labeling/                 # append-only audit log
    events/                  # one file per command
    specs/                   # labeling.yaml snapshots
    samples/                 # sampled CSV subsets
    runs/                    # recorded run results
    labels/                  # imported label files
    exports/                 # final export records
    ...
```

---

## Next Steps

- `labeling docs show getting-started` — step-by-step walkthrough
- `labeling docs show workflow` — phase guide
