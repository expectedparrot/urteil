# Getting Started

Complete walkthrough from a raw CSV to a labeled dataset and report.

---

## Prerequisites

- `labeling` installed: `pip install -e .` (from the `labeling/` package directory)
- A CSV file with your data
- An EDSL-compatible model API key set in your environment

---

## Step 1: Initialize the Project

```bash
labeling init my-project --csv ~/data/articles.csv --id-column article_id
```

This creates:
- `my-project/` with a starter directory layout
- `my-project/labeling.yaml` — the task spec to edit
- `my-project/.labeling/` — the append-only audit log

If your CSV has no unique row ID, add a synthetic one:
```bash
labeling init my-project --csv ~/data/articles.csv --add-row-id
```

If your CSV is already in the project directory:
```bash
cd my-project
labeling init . --csv data/uploaded/articles.csv --id-column article_id
```

**Output:** JSON with `project_root`, `created` files, `warnings` about likely label columns.

---

## Step 2: Inspect the Dataset

```bash
cd my-project
labeling inspect
```

This profiles your CSV: row count, columns, missingness, text lengths, likely label columns. Useful before writing questions to understand what fields are available.

---

## Step 3: Edit `labeling.yaml`

Open `labeling.yaml` and define your questions. The init command creates a starter that you'll edit:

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
- `id_column` must match a column name in your CSV

---

## Step 4: Validate the Spec

```bash
labeling validate
```

Checks that all columns referenced in questions exist, question names are unique, and types are supported. On success it snapshots the spec to `.labeling/specs/`.

Fix any errors reported before proceeding.

---

## Step 5: Generate Code

```bash
labeling generate
```

Creates Python files in `edsl_jobs/job_a/` from `labeling.yaml`:
- `study_survey.py` — the EDSL Survey object
- `study_scenario_list.py` — loads your CSV as a ScenarioList
- `study_model_list.py` — the model(s) to use
- `run_job.py` — runs the survey and saves results

Also creates `analysis/export_labeled_csv.py`.

---

## Step 6: Sample and Preview

Create a sample before running the full dataset:

```bash
labeling sample --n 20
labeling plan sample --latest
```

`plan sample` returns the exact shell command to run, e.g.:
```json
{
  "commands": [{"cwd": "edsl_jobs/job_a", "argv": ["python", "run_job.py", "--sample", "../../.labeling/samples/sample_...csv", "--output", "data/results.sample"]}]
}
```

Run that command (outside the CLI):
```bash
cd edsl_jobs/job_a
python run_job.py --sample ../../.labeling/samples/sample_....csv --output data/results.sample
```

Then record the results:
```bash
labeling record run --kind sample --results data/results.sample.json.gz
labeling preview latest --human
```

Review the preview. If the labels look wrong, edit `labeling.yaml` and run `labeling validate && labeling generate` again, then draw a new sample and repeat.

---

## Step 7: Run the Full Dataset

After the user approves the sample labels:

```bash
labeling plan full
```

This returns `requires_user_approval: true`. **Do not proceed without explicit user consent** — running the full dataset incurs model API costs.

After approval, run the generated command, then record:
```bash
labeling record run --kind full --results data/results.json.gz
```

---

## Step 8: Import Labels and Export

```bash
labeling labels import model_v1 .labeling/runs/<run_dir>/results.json.gz
labeling export --final-label-source model_v1
```

Or export directly from the run:
```bash
labeling export
```

The export writes `data/cooked/labeled_results.csv` with columns like `label_<question_name>`.

---

## Step 9: Report

```bash
labeling report
```

Generates `writeup/report.html` (or `report.md` with `--format markdown`) summarizing the dataset, labeling task, label distributions, and quality metrics.

---

## Quick Reference

| Goal | Command |
|------|---------|
| Start a new project | `labeling init <dir> --csv data.csv` |
| Check current state | `labeling status` |
| Validate spec | `labeling validate` |
| Generate EDSL code | `labeling generate` |
| Create a sample | `labeling sample --n 20` |
| Plan a sample run | `labeling plan sample --latest` |
| Record run results | `labeling record run --kind sample --results data/results.sample.json.gz` |
| Preview results | `labeling preview latest --human` |
| Import labels | `labeling labels import <rater_id> <file.csv>` |
| Export labeled CSV | `labeling export` |
| Generate report | `labeling report` |

---

## Next Steps

- `labeling docs show workflow` — detailed phase guide
- `labeling docs show data-model` — labeling.yaml reference and file formats
- `labeling docs show troubleshooting` — error codes and fixes
