# Labeling Workflow

Phase-by-phase guide from project creation through final export. The tool infers the current phase from what artifacts exist on disk.

---

## Phase Overview

```
init → spec → generated → ran → done
```

| Phase | Condition | Next action |
|-------|-----------|-------------|
| `init` | No `labeling.yaml` or `.labeling/` | Run `labeling init` |
| `spec` | `labeling.yaml` exists, no generated code | Edit spec, run `validate` + `generate` |
| `generated` | Generated code exists, no recorded runs | Sample, plan, run externally, record |
| `ran` | A run is recorded, no exports | Import labels or export |
| `done` | Export exists | Run `labeling report` |

Check the current phase:
```bash
labeling status     # full bootstrap payload
labeling status          # latest manifest summary
```

---

## Phase 1: init

**Condition:** No `labeling.yaml` and no `.labeling/` directory.

**Goal:** Create the project structure and a starter spec.

```bash
labeling init my-project --csv data/articles.csv --id-column article_id
```

Options:
- `--copy-csv` — copy the CSV into `data/uploaded/` so the project is self-contained
- `--add-row-id` — add a synthetic `_labeling_row_id` column if no ID exists
- `--columns-used title,body` — specify which columns will appear in prompts
- `--exclude-columns label` — exclude likely label columns from prompts

After init, `labeling inspect` profiles the dataset and writes a profile to `.labeling/datasets/`.

---

## Phase 2: spec

**Condition:** `labeling.yaml` exists but no generated code in `.labeling/generated/`.

**Goal:** Edit `labeling.yaml` to define the labeling task, then validate and generate.

```bash
# Edit labeling.yaml with your questions
labeling validate           # check spec is correct
labeling generate           # create edsl_jobs/job_a/ code
```

`validate` checks:
- Dataset path exists, `id_column` is present
- All `columns_used` exist in the CSV
- All question `fields` exist in the CSV
- Question names are unique
- Question types are supported (`yes_no`, `multiple_choice`, `list`, `free_text`, `number`)

`generate` creates:
- `edsl_jobs/job_a/study_survey.py`
- `edsl_jobs/job_a/study_scenario_list.py`
- `edsl_jobs/job_a/study_model_list.py`
- `edsl_jobs/job_a/run_job.py`
- `analysis/export_labeled_csv.py`

These files are stamped as generated and can be replaced with `--replace-generated` if you re-run after editing the spec. Hand-edited files are protected.

---

## Phase 3: generated

**Condition:** Generated code exists. No recorded runs yet.

**Goal:** Run a sample labeling job and verify the labels look correct before committing to the full dataset.

```bash
labeling sample --n 20                    # random sample of 20 rows
labeling plan sample --latest             # get the shell command to run
```

The plan output includes exact commands:
```json
{"commands": [{"cwd": "edsl_jobs/job_a", "argv": ["python", "run_job.py", "--sample", "../../.labeling/samples/sample_....csv", "--output", "data/results.sample"]}]}
```

Run the command externally, then record:
```bash
labeling record run --kind sample --results data/results.sample.json.gz
labeling preview latest --human
```

### Iterating on the spec

If the sample labels don't look right, edit `labeling.yaml` and repeat:
```bash
labeling validate && labeling generate
labeling sample --n 20
labeling plan sample --latest
# run externally
labeling record run --kind sample --results data/results.sample.json.gz
labeling preview latest --human
```

Each iteration appends new artifacts; old samples and runs are preserved.

### Sampling strategies

```bash
labeling sample --strategy random --n 20                              # default
labeling sample --strategy keyword --terms "AI,ChatGPT" --n 30        # keyword-matched rows
labeling sample --strategy longest --field body --n 20                # longest text rows
labeling sample --strategy ids --ids-from gold.csv --id-column id     # specific IDs
```

---

## Phase 4: ran

**Condition:** At least one run has been recorded.

**Goal:** Review results, import labels, and prepare for export.

### Preview results

```bash
labeling preview latest --human
labeling preview latest --output data/cooked/sample_preview.csv
```

### Import labels from model runs

```bash
labeling labels import model_v1 data/cooked/sample_labeled.csv \
    --label-columns label_topic --id-column article_id
```

The `--label-columns` flag selects which columns to treat as labels. Without it, all non-ID columns are imported as labels (which can pollute the label store if your CSV has many columns).

### Import human labels

```bash
labeling labels import alice data/review/alice_labels.csv \
    --label-columns topic:topic --id-column article_id
```

### Add gold standards

```bash
labeling gold import data/gold_labels.csv \
    --id-column article_id \
    --label-columns true_topic:topic
```

The `source:question` format (e.g. `true_topic:topic`) maps a CSV column name to a question name in your spec.

### Compute metrics

```bash
labeling metrics classification \
    --reference gold \
    --candidate model_v1 \
    --question topic
```

### Aggregate multiple raters

```bash
labeling aggregate create \
    --method majority-vote \
    --raters alice,bob,model_v1 \
    --question topic \
    --tie-policy mark_unclear
```

### Full dataset run

After user approval:
```bash
labeling plan full          # requires_user_approval: true — confirm with user first
# run externally
labeling record run --kind full --results data/results.json.gz
```

---

## Phase 5: done

**Condition:** An export artifact exists in `.labeling/exports/`.

**Goal:** Generate a report and deliver the labeled dataset.

```bash
labeling export --final-label-source model_v1
labeling report
labeling report --format markdown
```

The export creates `data/cooked/labeled_results.csv` with columns:
- `row_id`
- `label_<question_name>` — one column per question (when `--final-label-source` is set)
- or `label_<question_name>_<rater_id>` — multi-rater columns (when no final source is set)

---

## Advanced Patterns

### Keyword rules as a baseline rater

```bash
labeling rule create sports_keywords \
    --field title \
    --terms "game,match,player,score,team" \
    --question topic \
    --positive-label Sports \
    --negative-label Other

labeling rule apply sports_keywords
labeling metrics classification \
    --reference gold \
    --candidate sports_keywords \
    --question topic
```

### Inter-rater reliability

```bash
labeling labels import alice data/alice_labels.csv --label-columns topic --id-column id
labeling labels import bob data/bob_labels.csv --label-columns topic --id-column id
# use metrics classification with one rater as reference:
labeling metrics classification --reference alice --candidate bob --question topic
```

### Append-only policy

The `.labeling/` directory is treated as an audit log:
- Never overwrite existing timestamped artifacts
- Only `.labeling/manifests/latest.json` is updated in place
- Re-running any command creates a new artifact, not a replacement

---

## Next Steps

- `labeling docs show getting-started` — step-by-step walkthrough
- `labeling docs show data-model` — file format reference
- `labeling docs show troubleshooting` — common errors
