# research-labeling

An agent-first CLI for data-labeling workflows. Every command outputs JSON by default so agents can parse it reliably. Pass `--human` for readable output. Projects are backed by an append-only `.labeling/` audit store so every sample, run, spec snapshot, and label import is traceable and reproducible.

The package installs a `labeling` command and is built to work with [EDSL](https://docs.expectedparrot.com/) for model-powered labeling jobs.

---

## Table of Contents

1. [Installation](#installation)
2. [Quick Start](#quick-start)
3. [Command Reference](#command-reference)
   - [init](#init)
   - [inspect](#inspect)
   - [validate](#validate)
   - [generate](#generate)
   - [sample](#sample)
   - [plan](#plan)
   - [record run](#record-run)
   - [preview](#preview)
   - [labels import](#labels-import)
   - [gold](#gold)
   - [rule](#rule)
   - [aggregate create](#aggregate-create)
   - [metrics classification](#metrics-classification)
   - [export](#export)
   - [status](#status)
   - [report](#report)
4. [labeling.yaml Reference](#labelingyaml-reference)
5. [Question Types](#question-types)
6. [Sampling Strategies](#sampling-strategies)
7. [Multiple Models](#multiple-models)
8. [Aggregation](#aggregation)
9. [Gold Standards](#gold-standards)
10. [Keyword Rules](#keyword-rules)
11. [Metrics](#metrics)
12. [Generated EDSL Files](#generated-edsl-files)
13. [.labeling/ Directory Reference](#labeling-directory-reference)
14. [Tips](#tips)
15. [Full Typical Workflow](#full-typical-workflow)

---

## Installation

```bash
pip install -e .
```

Requires Python ≥ 3.11 and PyYAML. EDSL must be installed separately to run model jobs.

---

## Quick Start

```bash
labeling init my-study --csv ~/data/job_posts.csv --id-column posting_id --copy-csv
cd my-study
labeling inspect
# edit labeling.yaml to define your task and questions
labeling validate
labeling generate
```

---

## Command Reference

All commands share one global flag:

| Flag | Description |
|---|---|
| `--human` | Render human-readable output instead of JSON. |

### JSON Output Shape

Every successful response:

```json
{
  "ok": true,
  "command": "init",
  "project_root": "/path/to/my-study",
  "created": [".labeling/datasets/dataset_20260420T153000Z.json"],
  "artifacts": {
    "spec": "labeling.yaml",
    "dataset": ".labeling/datasets/dataset_20260420T153000Z.json"
  },
  "warnings": [],
  "next": [{"command": "labeling validate", "reason": "Validate the starter labeling.yaml."}]
}
```

Every error response:

```json
{
  "ok": false,
  "command": "validate",
  "errors": [
    {
      "code": "unknown_column",
      "message": "Column 'description' is not present in the dataset.",
      "path": "questions[0].fields[1]"
    }
  ],
  "warnings": []
}
```

---

### init

Create a new labeling project with a starter `labeling.yaml` and `.labeling/` store.

```
labeling init PROJECT --csv PATH [--id-column COL] [--add-row-id [COL]]
                      [--columns-used COLS] [--exclude-columns COLS] [--copy-csv]
```

| Flag | Description |
|---|---|
| `PROJECT` | Directory name (created if it does not exist). Use `.` for the current directory. |
| `--csv PATH` | Source CSV file. Required. |
| `--id-column COL` | Column that uniquely identifies each row. |
| `--add-row-id [COL]` | Create a synthetic integer row ID column (default name `_labeling_row_id`) and write it to `data/uploaded/`. Sets `id_column` automatically. |
| `--columns-used COLS` | Comma-separated columns to include in generated prompts. Defaults to the first two non-label, non-ID columns. |
| `--exclude-columns COLS` | Comma-separated columns to exclude from prompts. Likely label columns are always excluded. |
| `--copy-csv` | Copy the CSV into `data/uploaded/` inside the project. |

`init` creates the standard directory layout, profiles the dataset, writes a starter `labeling.yaml`, and snapshots the spec.

```bash
labeling init ai-jobs \
  --csv ~/Downloads/job_posts.csv \
  --id-column posting_id \
  --copy-csv
```

```json
{
  "ok": true,
  "command": "init",
  "project_root": "/Users/alice/projects/ai-jobs",
  "created": [
    ".labeling/datasets/dataset_20260420T153000Z.json",
    ".labeling/specs/spec_20260420T153000Z.yaml"
  ],
  "artifacts": {
    "spec": "labeling.yaml",
    "dataset": ".labeling/datasets/dataset_20260420T153000Z.json"
  },
  "warnings": [],
  "next": [{"command": "labeling validate", "reason": "Validate the starter labeling.yaml."}]
}
```

---

### inspect

Profile the dataset and write an append-only profile to `.labeling/datasets/`.

```
labeling inspect [--csv PATH] [--id-column COL]
```

The profile includes row count, column names, likely label columns, missing-value counts, text length statistics (min/max/mean), duplicate ID count, and three sample rows.

```bash
labeling inspect
labeling inspect --human
labeling inspect --csv data/uploaded/job_posts.csv --id-column posting_id
```

```json
{
  "ok": true,
  "command": "inspect",
  "profile": {
    "rows": 1240,
    "columns": ["posting_id", "title", "description"],
    "likely_label_columns": [],
    "duplicate_ids": 0,
    "text_length": {"description": {"min": 12, "max": 4832, "mean": 612.4}}
  }
}
```

---

### validate

Validate `labeling.yaml` and snapshot it to `.labeling/specs/`.

```
labeling validate [--strict]
```

Checks that the dataset path exists, all referenced columns are present, question names are unique, question types are supported, `multiple_choice` questions have options, and `skip_if` expressions reference existing questions.

```bash
labeling validate
```

---

### generate

Generate EDSL project files from the current `labeling.yaml`.

```
labeling generate [--job JOB] [--dry-run] [--replace-generated]
```

| Flag | Description |
|---|---|
| `--job JOB` | Job subdirectory to generate into (default `job_a`). |
| `--dry-run` | Write files only to `.labeling/generated/` — do not copy to the working project. |
| `--replace-generated` | Overwrite previously generated project files. Without this flag the command refuses to overwrite any file it did not generate. |

Generated files (see [Generated EDSL Files](#generated-edsl-files)):

- `edsl_jobs/job_a/study_scenario_list.py`
- `edsl_jobs/job_a/study_survey.py`
- `edsl_jobs/job_a/study_model_list.py`
- `edsl_jobs/job_a/run_job.py`
- `analysis/export_labeled_csv.py`

A timestamped backup is always saved under `.labeling/generated/gen_TIMESTAMP/`.

```bash
labeling generate
labeling generate --dry-run
labeling generate --replace-generated
```

---

### sample

Draw a sample from the dataset and save it to `.labeling/samples/`.

```
labeling sample [--strategy random|keyword|longest|ids] [--n N] [--seed N]
                [--field F] [--terms T] [--ids-from F] [--id-column COL]
```

| Flag | Description |
|---|---|
| `--strategy` | Sampling strategy (default `random`). See [Sampling Strategies](#sampling-strategies). |
| `--n N` | Rows to sample. Defaults to `quality.sample_size` in `labeling.yaml`. |
| `--seed N` | Random seed (default `1`). |
| `--field F` | Column to use for `keyword` or `longest` strategies. |
| `--terms T` | Comma-separated keywords for the `keyword` strategy. |
| `--ids-from F` | CSV containing row IDs to select (`ids` strategy). |
| `--id-column COL` | ID column for the `ids` strategy. |

```bash
labeling sample --n 20 --seed 42
labeling sample --strategy keyword --terms "AI,ChatGPT,LLM" --field description --n 30
labeling sample --strategy longest --field description --n 20
labeling sample --strategy ids --ids-from gold_ids.csv --id-column posting_id
```

---

### plan

Generate an execution plan with the exact shell commands to run. The CLI never executes model jobs directly.

```
labeling plan sample|full [--sample PATH]
```

| Argument | Description |
|---|---|
| `sample` | Plan a labeling run over a sample CSV. |
| `full` | Plan a full-dataset run. Sets `requires_user_approval: true` in output. |

```bash
labeling plan sample
labeling plan full
```

```json
{
  "ok": true,
  "command": "plan sample",
  "requires_user_approval": false,
  "commands": [
    {
      "cwd": "edsl_jobs/job_a",
      "argv": ["python", "run_job.py",
               "--sample", "../../.labeling/samples/sample_20260420T153500Z_random_n20.csv",
               "--output", "data/results.sample"],
      "expected_outputs": ["data/results.sample.json.gz"]
    }
  ],
  "record_after": {
    "command": "labeling record run --kind sample --results data/results.sample.json.gz"
  }
}
```

---

### record run

Record a results file produced by an agent-run job.

```
labeling record run --kind sample|full --results PATH [--reference-only]
```

| Flag | Description |
|---|---|
| `--kind` | `sample` or `full`. Required. |
| `--results PATH` | Path to the results `.json.gz` file. Required. |
| `--reference-only` | Store a pointer to the file rather than copying it into `.labeling/runs/`. |

```bash
labeling record run --kind sample --results data/results.sample.json.gz
labeling record run --kind full --results data/results.json.gz
```

---

### preview

Preview rows from a recorded run.

```
labeling preview [TARGET] [--max-rows N] [--output PATH]
```

`TARGET` is a run directory path or `latest` (default).

```bash
labeling preview
labeling preview latest --max-rows 5
labeling preview .labeling/runs/run_20260420T160000Z_sample --output data/cooked/preview.csv
```

---

### labels import

Import labels from any rater (human, model, or rule) into the normalized long format stored under `.labeling/labels/`.

```
labeling labels import RATER PATH [--id-column COL]
```

| Argument | Description |
|---|---|
| `RATER` | Rater identifier (e.g. `alice`, `gpt_4o_mini`). Used as `rater_id` in the store. |
| `PATH` | Path to the labels CSV. |

Accepts two CSV shapes:
1. **Normalized format** — columns `row_id`, `rater_id`, `question_name`, `label_value` — imported as-is.
2. **Wide format** — non-ID columns are treated as question names and pivoted to the normalized format.

```bash
labeling labels import alice data/review/alice_labels.csv
labeling labels import gpt_4o_mini data/cooked/model_labels.csv --id-column posting_id
```

---

### gold

Manage gold-standard label sets.

#### gold import

```
labeling gold import PATH [--id-column COL] [--label-columns COLS] [--name NAME]
```

`--label-columns` accepts plain column names or `source_col:question_name` mappings (comma-separated). If omitted, likely label columns are auto-detected.

```bash
labeling gold import data/gold.csv \
  --id-column posting_id \
  --label-columns "mentions_ai_gold:mentions_ai" \
  --name gold_v1
```

#### gold validate / list / show

```bash
labeling gold validate           # validates latest
labeling gold validate PATH      # validates a specific import
labeling gold list               # lists all gold imports
labeling gold show               # shows manifest for latest
labeling gold show PATH          # shows manifest for a specific import
```

---

### rule

Create and apply deterministic keyword-matching baselines.

#### rule create

```
labeling rule create NAME --field F --terms T --question Q
                          [--positive-label L] [--negative-label L]
```

| Flag | Description |
|---|---|
| `--field F` | Dataset column to search. Required. |
| `--terms T` | Comma-separated keywords (case-insensitive substring match). Required. |
| `--question Q` | Question name this rule produces labels for. Required. |
| `--positive-label L` | Label when a term matches (default `Yes`). |
| `--negative-label L` | Label when no term matches (default `No`). |

#### rule apply

```
labeling rule apply NAME [--csv PATH] [--id-column COL]
```

Applies the rule to the dataset (or a supplied CSV) and writes `labels.csv` to the rule's directory under `.labeling/rules/`. Label counts are returned in the JSON response.

#### rule list / show

```bash
labeling rule list
labeling rule show NAME
```

```bash
labeling rule create ai_keywords \
  --field description \
  --terms "AI,ChatGPT,Copilot,LLM,machine learning" \
  --question mentions_ai

labeling rule apply ai_keywords
```

```json
{
  "ok": true,
  "command": "rule apply",
  "counts": {"Yes": 312, "No": 928}
}
```

> **Note on substring matching:** Terms like `AI` will match any substring, including incidental occurrences in words like `retain` or `maintain`. Use longer, more specific terms to avoid false positives, or consider whole-word matching in post-processing.

---

### aggregate create

Aggregate labels from multiple raters into a derived label source. See [Aggregation](#aggregation).

```
labeling aggregate create --method majority-vote --raters R1,R2,...
                           [--question Q] [--tie-policy POLICY]
```

```bash
labeling aggregate create \
  --method majority-vote \
  --raters alice,bob,gpt_4o_mini \
  --question mentions_ai \
  --tie-policy mark_unclear
```

---

### metrics classification

Compare two label sources using classification metrics. See [Metrics](#metrics).

```
labeling metrics classification --reference R --candidate C
                                 [--question Q] [--positive-label L]
```

```bash
labeling metrics classification \
  --reference gold_v1 \
  --candidate gpt_4o_mini \
  --question mentions_ai \
  --positive-label Yes
```

```json
{
  "ok": true,
  "command": "metrics classification",
  "summary": {
    "accuracy": 0.93,
    "precision": 0.91,
    "recall": 0.95,
    "f1": 0.93,
    "n": 100
  }
}
```

---

### export

Combine all recorded labels into a wide CSV.

```
labeling export [--output PATH] [--final-label-source SOURCE]
```

| Flag | Description |
|---|---|
| `--output PATH` | Output CSV (default `data/cooked/labeled_results.csv`). |
| `--final-label-source SOURCE` | If supplied, only labels from this rater are exported and columns are named `label_QUESTION`. Otherwise all raters are included with columns `label_QUESTION_RATER`. |

```bash
# All label sources
labeling export

# Single authoritative source
labeling export --final-label-source gpt_4o_mini
```

---

### status

Show the current project state by reading `.labeling/manifests/latest.json`.

```
labeling status [--human]
```

---

### report

Generate a self-contained project report from the `.labeling/` store.

```
labeling report [--format html|markdown] [--output PATH]
```

| Flag | Description |
|---|---|
| `--format` | `html` (default, self-contained) or `markdown`. |
| `--output PATH` | Defaults to `writeup/report.html` or `writeup/report.md`. |

Report sections: dataset summary, label distributions, per-rater label table, metrics (confusion matrix + F1 if computed), run history, and suggested next steps.

```bash
labeling report
labeling report --format markdown
```

---

## labeling.yaml Reference

The project spec lives in `labeling.yaml` at the project root. Edit it freely between commands — each `validate` call snapshots a new version.

```yaml
version: 1

dataset:
  # Required. Relative to project root or absolute.
  path: data/uploaded/job_posts.csv

  # Optional but strongly recommended.
  id_column: posting_id

  # Columns sent to the model as scenario fields.
  columns_used:
    - title
    - description

  # Mark CSV columns that contain trusted labels to exclude from prompts.
  # Format: {csv_column: question_name}
  gold_columns:
    privacy_risk_gold: privacy_risk

task:
  name: ai_tool_mentions
  description: >
    Identify whether job posts explicitly mention AI tools.
  use_external_knowledge: false
  ambiguous_policy: mark_unclear  # or: abstain, best_guess

# Single model
model:
  service: openai
  name: gpt-4o-mini
  temperature: 0

# Multiple models — overrides `model` when present
models:
  - name: gpt-4o-mini
    temperature: 0
  - name: claude-haiku-4-5-20251001
    temperature: 0

questions:
  - name: mentions_ai
    type: yes_no
    prompt: >
      Does this job post explicitly mention AI, machine learning, generative AI,
      LLMs, copilots, or named AI tools?
    fields:
      - title
      - description

  - name: ai_tools
    type: list
    prompt: >
      List the specific AI tools or model families mentioned.
      Return an empty list if none are mentioned.
    fields:
      - title
      - description
    # Skip when the screening question answered No.
    skip_if: "{{ mentions_ai.answer }} == 'No'"

  - name: job_category
    type: multiple_choice
    prompt: Classify this job post into the single best category.
    fields:
      - title
    options:
      - Engineering
      - Data Science
      - Product
      - Design
      - Other

quality:
  sample_size: 20
  require_user_approval_before_full_run: true
```

### Field reference

| Field | Required | Notes |
|---|---|---|
| `version` | Yes | Must be `1`. |
| `dataset.path` | Yes | Relative to project root or absolute. |
| `dataset.id_column` | No | Strongly recommended. Use `--add-row-id` if the CSV has none. |
| `dataset.columns_used` | No | Defaults to first two usable columns. |
| `dataset.gold_columns` | No | `{csv_col: question_name}` — excluded from generated prompts. |
| `task.name` | Yes | Machine-readable, no spaces. |
| `task.description` | Yes | Used in reports and codebooks. |
| `model.name` | Conditional | Required if `models` is not set. Use `null` as placeholder until known. |
| `models` | No | List of model configs. Overrides `model` when present. |
| `questions[].name` | Yes | Unique. Becomes column prefix in exports. |
| `questions[].type` | Yes | See [Question Types](#question-types). |
| `questions[].prompt` | Yes | Displayed verbatim in generated survey code. |
| `questions[].fields` | Yes | At least one CSV column that exists in the dataset. |
| `questions[].options` | Conditional | Required for `multiple_choice`. |
| `questions[].skip_if` | No | EDSL skip-rule expression referencing another question name. |
| `quality.sample_size` | No | Default `20`. |
| `quality.require_user_approval_before_full_run` | No | Default `true`. |

---

## Question Types

| Type | EDSL Class | Description | `options` required |
|---|---|---|---|
| `yes_no` | `QuestionYesNo` | Binary yes/no. | No |
| `multiple_choice` | `QuestionMultipleChoice` | Single choice from a fixed list. | Yes |
| `list` | `QuestionList` | Free list of extracted items. | No |
| `free_text` | `QuestionFreeText` | Open-ended text. | No |
| `number` | `QuestionNumerical` | Numeric answer. | No |

---

## Sampling Strategies

| Strategy | Description | Required flags |
|---|---|---|
| `random` | Uniform random sample (default). | — |
| `keyword` | Rows where any term appears as a substring of `--field`. | `--terms`, `--field` |
| `longest` | Rows with the longest text in `--field`. Good for stress-testing prompts. | `--field` |
| `ids` | Rows matching IDs from a CSV file. Good for gold-set evaluation. | `--ids-from`, `--id-column` |

Every sample is saved as a CSV plus a JSON manifest recording the strategy, seed, row count, and dataset hash.

---

## Multiple Models

Set a `models` list in `labeling.yaml` to label with several models in one job:

```yaml
models:
  - name: gpt-4o-mini
    temperature: 0
  - name: claude-haiku-4-5-20251001
    temperature: 0
  - name: gemini-1.5-flash
    temperature: 0
```

`labeling generate` will produce a `ModelList` containing all models. `run_job.py` runs `survey.by(scenarios).by(model_list)`, so EDSL automatically produces one result per scenario × model combination.

Results include a `model.model` dimension alongside the scenario and answer dimensions. When loading results for comparison, filter or pivot on `model.model`:

```python
from edsl import Results
r = Results.load("data/results.json.gz")
df = r.select("scenario.posting_id", "model.model", "answer.mentions_ai").to_pandas()
pivot = df.pivot(index="scenario.posting_id", columns="model.model", values="answer.mentions_ai")
```

Use `labeling labels import` to register each model's labels separately so you can compare them with `labeling metrics classification` and aggregate them with `labeling aggregate create`:

```bash
# Extract and import each model's labels separately
labeling labels import gpt_4o_mini data/cooked/labels_gpt.csv
labeling labels import claude_haiku data/cooked/labels_claude.csv

# Compare the two models against a gold standard
labeling metrics classification \
  --reference gold_v1 \
  --candidate gpt_4o_mini \
  --question mentions_ai

labeling metrics classification \
  --reference gold_v1 \
  --candidate claude_haiku \
  --question mentions_ai

# Or aggregate with majority vote across all models
labeling aggregate create \
  --method majority-vote \
  --raters gpt_4o_mini,claude_haiku \
  --question mentions_ai
```

---

## Aggregation

`aggregate create` merges labels from multiple raters into a derived label source. Currently only `majority-vote` is implemented.

```bash
labeling aggregate create \
  --method majority-vote \
  --raters alice,bob,gpt_4o_mini \
  --question mentions_ai \
  --tie-policy mark_unclear
```

Tie policies: `mark_unclear` (default), or any label value to use as a tiebreaker.

Output columns in `aggregated_labels.csv`:

| Column | Description |
|---|---|
| `row_id` | Row identifier. |
| `question_name` | Question being aggregated. |
| `aggregate_id` | Unique ID for this aggregation run. |
| `label_value` | Final label. |
| `label_raw` | JSON vote counts from all raters. |
| `support_count` | Votes for the winning label. |
| `source_count` | Total raters who labeled this row. |
| `tie_status` | `tie` or `none`. |

The `aggregate_id` can be used as `--final-label-source` in `export` or as `--reference`/`--candidate` in `metrics classification`.

---

## Gold Standards

Gold standards are trusted reference labels used to evaluate raters, models, and rules.

### Importing from a separate file

```bash
labeling gold import data/gold.csv \
  --id-column posting_id \
  --label-columns "mentions_ai_gold:mentions_ai" \
  --name gold_v1
```

### Importing from the same CSV as the dataset

Mark gold columns in `labeling.yaml` so they are excluded from prompts:

```yaml
dataset:
  gold_columns:
    privacy_risk_gold: privacy_risk
```

Then import with `labeling gold import` pointed at the same CSV.

### Column mapping syntax

`--label-columns` accepts:
- `col_name` — import as question `col_name`
- `source_col:question_name` — rename on import
- Multiple mappings comma-separated: `col_a,col_b:q2`

---

## Keyword Rules

Rules produce labels in the same normalized format as any other rater, so they feed directly into `aggregate create` and `metrics classification` without a separate import step.

```bash
# Create a keyword baseline
labeling rule create ai_keywords \
  --field description \
  --terms "AI,machine learning,LLM,ChatGPT,Copilot,Midjourney" \
  --question mentions_ai

# Apply to the full dataset
labeling rule apply ai_keywords

# Apply to a specific CSV
labeling rule apply ai_keywords --csv data/cooked/sample.csv --id-column posting_id
```

Rule labels are automatically included in `aggregate create` and `metrics classification` lookups.

> **Substring matching caveat:** Short terms like `AI` match anywhere in a word — `retain`, `maintain`, `retail` all trigger. Use longer synonyms or specific product names to reduce false positives.

---

## Metrics

### Classification metrics

Compare any two label sources (human, model, rule, gold, or aggregation) using standard classification metrics:

```bash
labeling metrics classification \
  --reference gold_v1 \
  --candidate gpt_4o_mini \
  --question mentions_ai \
  --positive-label Yes
```

Computed metrics: accuracy, precision, recall, F1. Written to `.labeling/metrics/classification_TIMESTAMP/`:

- `summary.json` — metric values.
- `confusion.csv` — true/predicted cross-tabulation.
- `disagreements.csv` — rows where reference and candidate differ.

`--positive-label` is optional for binary questions (auto-detected). For multi-class questions it is ignored and only accuracy is computed.

---

## Generated EDSL Files

`labeling generate` writes five files into the working project. Each file starts with a `# Generated by research-labeling.` marker so the CLI can safely regenerate them.

### `edsl_jobs/job_a/study_scenario_list.py`

Loads the dataset as a `ScenarioList` using `ScenarioList.from_source('csv', PATH)`, then selects only `columns_used` plus the ID column.

### `edsl_jobs/job_a/study_survey.py`

Builds the EDSL `Survey` from your `questions` list. Each question maps to an EDSL question class. `skip_if` rules are attached as survey skip rules.

### `edsl_jobs/job_a/study_model_list.py`

A `ModelList` generated from the `models` list (or the single `model`) in `labeling.yaml`. Fill in model names before running.

```python
# Single model
model_list = ModelList([Model("gpt-4o-mini", temperature=0)])

# Multiple models
model_list = ModelList([
    Model("gpt-4o-mini", temperature=0),
    Model("claude-haiku-4-5-20251001", temperature=0),
])
```

### `edsl_jobs/job_a/run_job.py`

Runs `survey.by(scenarios).by(model_list).run()` and saves results as `.json.gz`.

| Flag | Description |
|---|---|
| `--sample PATH` | CSV sample to label. If omitted, labels the full dataset. |
| `--output PATH` | Output path without extension (default `data/results`). EDSL appends `.json.gz`. |

```bash
cd edsl_jobs/job_a

# Sample run
python run_job.py \
  --sample ../../.labeling/samples/sample_20260420T153500Z_random_n20.csv \
  --output data/results.sample

# Full run
python run_job.py --output data/results
```

### `analysis/export_labeled_csv.py`

Loads `data/results.json.gz`, selects scenario and answer columns, renames them to `label_QUESTION`, and writes to `data/cooked/labeled_results.csv`.

---

## .labeling/ Directory Reference

The `.labeling/` directory is append-only. Files are never overwritten; every command adds new timestamped entries. The only mutable file is `manifests/latest.json`.

| Subdirectory | Contents |
|---|---|
| `events/` | One JSONL file per command — the full project history. |
| `datasets/` | Dataset profiles from `inspect`. |
| `specs/` | `labeling.yaml` snapshots from `validate` and `init`. |
| `generated/` | Backup copies of every `generate` run, keyed by timestamp. |
| `plans/` | Execution plans from `labeling plan`. |
| `samples/` | CSV samples and JSON manifests from `labeling sample`. |
| `runs/` | One subdirectory per `record run` call: manifest + results file. |
| `labels/` | Normalized label imports from `labels import`. |
| `gold/` | Gold standard imports from `gold import`. |
| `rules/` | Rule definitions and applied label outputs from `rule create`/`apply`. |
| `aggregations/` | Majority-vote outputs: aggregated labels, ties, disagreements. |
| `metrics/` | Classification metrics: summary, confusion matrix, disagreements. |
| `exports/` | Copies of exported labeled CSVs. |
| `manifests/latest.json` | Mutable pointer to the most recent artifact of each type. |
| `approvals/` | User approval records for full-dataset runs. |
| `reviews/` | Human review queues and decisions. |
| `raters/` | Rater registry entries. |
| `assignments/` | Multi-rater assignment plans. |
| `reliability/` | Inter-rater reliability reports. |
| `comparisons/` | Label comparison outputs across runs or raters. |
| `adjudications/` | Adjudication queues for disagreement resolution. |
| `canonicalizations/` | Canonicalization mappings for list/free-text outputs. |
| `schemas/` | Label schema snapshots. |

---

## Tips

### Human-readable output

Add `--human` to any command for readable stdout output (errors go to stderr):

```bash
labeling inspect --human
labeling status --human
labeling preview latest --human
```

### How to run generated EDSL files

1. `labeling generate` creates the files.
2. Open `edsl_jobs/job_a/study_model_list.py` and confirm the model name(s).
3. `labeling plan sample` prints the exact shell command to run.
4. Execute the command, then `labeling record run` to register the results.

### Keeping the dataset stable

The `.labeling/` store records dataset hashes. If the source CSV changes, `inspect` captures a new profile as a separate artifact. Prior samples, runs, and labels remain in place and continue to reference their original dataset hash.

### Multiple raters and label sources

The normalized label format (`row_id`, `rater_id`, `question_name`, `label_value`) is shared by human imports, model labels, rule outputs, gold sets, and aggregations. Use consistent rater IDs so they are recognized in aggregation and metrics.

### Reproducible samples

Supply `--seed` when you need reproducible samples:

```bash
labeling sample --strategy random --n 50 --seed 42
```

The seed is recorded in the sample manifest alongside the dataset hash.

---

## Full Typical Workflow

```bash
# 1. Initialize
labeling init ai-jobs \
  --csv ~/Downloads/job_posts.csv \
  --id-column posting_id \
  --copy-csv
cd ai-jobs

# 2. Profile the dataset
labeling inspect --human

# 3. Edit labeling.yaml: set model name(s), write question prompts, adjust columns_used

# 4. Validate
labeling validate

# 5. Generate EDSL files
labeling generate

# 6. Sample 20 rows for a low-cost trial
labeling sample --n 20 --seed 1

# 7. Get the exact shell command for the sample run
labeling plan sample

# 8. Execute the sample job (command printed by plan)
cd edsl_jobs/job_a
python run_job.py \
  --sample ../../.labeling/samples/sample_*.csv \
  --output data/results.sample
cd ../..

# 9. Record results
labeling record run --kind sample --results data/results.sample.json.gz

# 10. Preview and share with user for approval
labeling preview latest --human

# 11. Full run (requires user approval)
labeling plan full
cd edsl_jobs/job_a && python run_job.py --output data/results && cd ../..
labeling record run --kind full --results data/results.json.gz

# 12. Optionally compare against gold labels or a keyword baseline
labeling gold import data/gold.csv --id-column posting_id --label-columns gold_label --name gold_v1
labeling rule create keyword_baseline --field description --terms "AI,LLM" --question mentions_ai
labeling rule apply keyword_baseline
labeling labels import gpt_4o_mini data/cooked/model_labels.csv
labeling metrics classification --reference gold_v1 --candidate gpt_4o_mini --question mentions_ai

# 13. Aggregate multiple sources
labeling aggregate create \
  --method majority-vote \
  --raters gpt_4o_mini,keyword_baseline \
  --question mentions_ai

# 14. Export final labels
labeling export --final-label-source gpt_4o_mini

# 15. Report
labeling report

# Check status at any time
labeling status --human
```
