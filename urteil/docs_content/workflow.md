# Urteil Workflow

Phase-by-phase guide from project creation through final export. The tool infers the current phase from what artifacts exist on disk.

---

## Phase Overview

```
init → spec → generated → ran → done
```

| Phase | Condition | Next action |
|-------|-----------|-------------|
| `init` | No `urteil.yaml` or `.urteil/` | Run `urteil init` |
| `spec` | `urteil.yaml` exists, no generated Jobs | Edit spec, run `validate` + `generate` |
| `generated` | Generated Jobs exist, no recorded runs | Sample, plan, run externally, record |
| `ran` | A run is recorded, no exports | Import labels or export |
| `done` | Export exists | Run `urteil report context` |

Check the current phase:
```bash
urteil status     # readiness, sources, blockers, and recorded scoring runs
urteil next       # same state with actionable next steps
```

---

## Phase 1: init

**Condition:** No `urteil.yaml` and no `.urteil/` directory.

**Goal:** Create the project structure and a starter spec.

```bash
urteil init my-project --csv data/articles.csv --id-column article_id
```

Options:
- `--copy-csv` — copy the CSV into `data/uploaded/` so the project is self-contained
- `--add-row-id` — add a synthetic `_urteil_row_id` column if no ID exists
- `--columns-used title,body` — specify which columns will appear in prompts
- `--exclude-columns label` — exclude likely label columns from prompts

After init, `urteil inspect` profiles the dataset and writes a profile to `.urteil/datasets/`.

---

## Phase 2: spec

**Condition:** `urteil.yaml` exists but no generated Jobs artifact in `.urteil/generated/`.

**Goal:** Edit `urteil.yaml` to define the labeling task, then validate and generate.

```bash
# Edit urteil.yaml with your questions
urteil validate           # check spec is correct
urteil generate           # create edsl_jobs/job_a/jobs.ep
```

`validate` checks:
- Dataset path exists, `id_column` is present and contains unique, nonblank IDs
- All `columns_used` exist in the CSV
- All question `fields` exist in the CSV and survive `columns_used` filtering
- Question names are unique
- Question types are supported (`yes_no`, `multiple_choice`, `list`, `free_text`, `number`, `linear_scale`, `checkbox`)

`generate` creates `edsl_jobs/job_a/jobs.ep`, a portable EDSL Jobs artifact.
Urteil does not run it. Use `--replace-generated` after reviewing an existing
artifact when regenerating from a changed spec.

---

## Phase 3: generated

**Condition:** Generated Jobs exist. No recorded runs yet.

**Goal:** Run a sample labeling job and verify the labels look correct before committing to the full dataset.

```bash
urteil sample --n 20                    # random sample of 20 rows
urteil plan sample --latest             # get the shell command to run
```

The plan output includes `commands[0].argv` for `ep` execution and
`record_after.argv` for recording against the originating plan. Inspect the
job and get cost approval before execution, then run those exact commands.
The recording command includes `--plan`; each plan has a unique results path.

```bash
urteil preview latest --human
urteil approve sample
```

### Iterating on the spec

If the sample labels need revision, edit `urteil.yaml` and repeat:
```bash
urteil validate
urteil generate --job revision_2
urteil sample --n 20
urteil plan sample --latest
# After approval, execute commands[0].argv, then record_after.argv.
urteil preview latest --human
```

Choose a new job directory for each revision, or explicitly authorize
`--replace-generated`. Each sample and plan preserves its archived job.
A changed dataset or spec invalidates earlier approvals for reuse.

### Sampling strategies

```bash
urteil sample --strategy random --n 20                              # default
urteil sample --strategy keyword --terms "AI,ChatGPT" --n 30        # keyword-matched rows
urteil sample --strategy longest --field body --n 20                # longest text rows
urteil sample --strategy ids --ids-from gold.csv --id-column id     # specific IDs
```

---

## Phase 4: ran

**Condition:** At least one run has been recorded.

**Goal:** Review results, import labels, and prepare for export.

### Preview results

```bash
urteil preview latest --human
urteil preview latest --output data/cooked/sample_preview.csv
```

### Import labels from model runs

```bash
urteil labels import model_v1 data/cooked/sample_labeled.csv \
    --label-columns label_topic --id-column article_id
```

The `--label-columns` flag selects which columns to treat as labels. Without it, all non-ID columns are imported as labels (which can pollute the label store if your CSV has many columns).

### Import human labels

```bash
urteil labels import alice data/review/alice_labels.csv \
    --label-columns topic:topic --id-column article_id
```

### Add gold standards

```bash
urteil gold import data/gold_labels.csv \
    --id-column article_id \
    --label-columns true_topic:topic
```

The `source:question` format (e.g. `true_topic:topic`) maps a CSV column name to a question name in your spec.

### Compute metrics

```bash
urteil metrics classification \
    --reference gold \
    --candidate model_v1 \
    --question topic
```

### Aggregate multiple raters

```bash
urteil aggregate create \
    --method majority-vote \
    --raters alice,bob,model_v1 \
    --question topic \
    --tie-policy mark_unclear
```

### Full dataset run

After user approval:
```bash
urteil plan full --reuse-approved-sample  # requires_user_approval: true
# run externally
# Execute this plan’s record_after.argv, including --plan.
```

---

## Phase 5: done

**Condition:** An export artifact exists in `.urteil/exports/`.

**Goal:** Deliver labeled data and bounded evidence to the external report agent.

```bash
urteil export --final-label-source full_run
urteil report context
urteil report template
```

The export creates `data/cooked/labeled_results.csv` with columns:
- `row_id`
- `label_<question_name>` — one column per question (when `--final-label-source` is set)
- or `label_<question_name>_<rater_id>` — multi-rater columns (when no final source is set)

---

## Advanced Patterns

### Keyword rules as a baseline rater

```bash
urteil rule create sports_keywords \
    --field title \
    --terms "game,match,player,score,team" \
    --question topic \
    --positive-label Sports \
    --negative-label Other

urteil rule apply sports_keywords
urteil metrics classification \
    --reference gold \
    --candidate sports_keywords \
    --question topic
```

### Inter-rater reliability

```bash
urteil labels import alice data/alice_labels.csv --label-columns topic --id-column id
urteil labels import bob data/bob_labels.csv --label-columns topic --id-column id
# use metrics classification with one rater as reference:
urteil metrics classification --reference alice --candidate bob --question topic
```

### Append-only policy

The `.urteil/` directory is treated as an audit log:
- Never overwrite existing timestamped artifacts
- Only `.urteil/manifests/latest.json` is updated in place
- Re-running any command creates a new artifact, not a replacement

---

## Next Steps

- `urteil docs show getting-started` — step-by-step walkthrough
- `urteil docs show data-model` — file format reference
- `urteil docs show troubleshooting` — common errors

## Source and output integrity

Each model/agent/iteration has its own label source. Use `label_sources` from a
recorded multi-rater run. Imports require a fresh source ID for each revision;
identical duplicate rows count as one vote, and conflicting duplicates are errors.
For long-form multi-rater imports, source IDs are prefixed with the requested import
name (for example, `panel__alice`).

Exports and report files require `--replace-output` to replace an existing file.
Report context is capped at 64 KiB and includes `bounds` metadata describing
truncation. Full source artifacts remain available in the audit store.

## Optional scoring workflow

For item evaluations, use `urteil scoring configure rubric.json --fields body`
after initialization to replace the question list with a codebook's criteria and
anchors. The fields must already be allowed by `dataset.columns_used`. Configure
models in `urteil.yaml`, then follow the same generation, sample, execution,
and recording workflow above.

After recording or importing ratings, run:

```bash
urteil scoring apply scorecard.json --source SOURCE --output scores.csv
```

Use the actual source ID returned by recording/import. This local operation
creates `.urteil/scores/` artifacts and does not advance the export-based phase
by itself. `status`, `next`, and `report context` include the scoring runs.
Reweighting requires no new inference. Changed criteria require reconfiguration
and new ratings for verified codebook runs. See `urteil docs show scoring`.
