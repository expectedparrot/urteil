# Research Data Labeling CLI Spec

## Purpose

This document sketches a Python CLI for data-labeling exercises driven by an
agent. The CLI should make labeling projects repeatable, auditable, and easy to
resume. It should help an agent scaffold files, inspect datasets, define a
labeling contract, generate portable EDSL Jobs artifacts, collect review decisions, and produce
final labeled data.

The CLI is not intended to replace agent judgment. The agent still decides what
the labeling task means, how labels should be defined, and when user approval is
needed. The CLI provides structure, validation, and append-only records of what
happened.

The CLI is agent-first. All command output should be JSON by default so an agent
can parse it reliably. Human-readable output is available only when `--human` is
passed.

## Design Goals

- Keep the user-facing command syntax simple enough for an agent to use
  reliably.
- Store intermediate state in a hidden `.labeling/` directory.
- Treat `.labeling/` as append-only: never overwrite prior run records,
  samples, specs, or review artifacts.
- Make each labeling decision traceable to an input dataset, spec, model
  configuration, prompt/survey code, and run.
- Support sample-first workflows before full-dataset labeling.
- Support human review queues and iterative revisions.
- Generate normal project artifacts such as EDSL job files, exports, reports,
  and codebooks.

## Non-Goals

- The CLI should not be a general-purpose labeling UI.
- The CLI should not silently spend money by running large model jobs without an
  explicit agent-run command outside the CLI.
- The CLI should not require every labeling project to use a web app or notebook.
- The CLI should not hide generated jobs from the agent. `Jobs.ep` artifacts
  should be normal project files that can be inspected before execution.
- The CLI should not run model labeling jobs directly. It should generate
  portable jobs, execution plans, and manifests for `ep` to run.

## Command Name

Working command name:

```bash
labeling
```

Possible package/module name:

```bash
python -m research_labeling
```

The short `labeling` command is easier for agents and humans to use in project
directories.

## Output Contract

All commands emit JSON to stdout by default. The JSON should be stable enough for
agents to parse and should include paths to any created artifacts.

Human-readable output is opt-in:

```bash
labeling status --human
labeling inspect --human
labeling preview latest --human
```

Default JSON shape:

```json
{
  "ok": true,
  "command": "inspect",
  "project_root": "/path/to/project",
  "created": [
    ".labeling/datasets/profile_20260420T153122Z.json"
  ],
  "artifacts": {
    "dataset_profile": ".labeling/datasets/profile_20260420T153122Z.json"
  },
  "warnings": [],
  "next": [
    {
      "command": "labeling validate",
      "reason": "Validate labeling.yaml before generating code."
    }
  ]
}
```

Errors should also be JSON by default:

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

JSON output should avoid progress spinners and decorative text. If a command has
long-running non-model work, progress events may be emitted as JSON Lines when
`--jsonl` is passed. The default should remain a single JSON object.

## Project Model

A labeling project has two layers of files:

1. Normal study files used for execution and final deliverables.
2. Append-only `.labeling/` files used for state, provenance, samples, and
   review history.

Example project:

```text
my-study/
  labeling.yaml
  Makefile
  data/
    uploaded/
      job_posts.csv
    cooked/
      labeled_results.csv
      review_queue.csv
  edsl_jobs/
    job_a/
      jobs.ep
      sample_jobs.ep
  analysis/
    export_labeled_csv.py
  writeup/
    report.md
    codebook.md
  .labeling/
    events/
    datasets/
    specs/
    schemas/
    generated/
    plans/
    approvals/
    samples/
    runs/
    reviews/
    raters/
    assignments/
    labels/
    gold/
    reliability/
    aggregations/
    metrics/
    comparisons/
    adjudications/
    canonicalizations/
    rules/
    exports/
    manifests/
```

## Append-Only `.labeling/`

The `.labeling/` directory is the durable audit log for the project. Commands
may append new files, but should not edit or delete existing files.

If a user changes `labeling.yaml`, the next CLI command should snapshot the new
version into `.labeling/specs/` rather than mutate the previous snapshot.

If a sample is regenerated, it should get a new sample ID rather than replacing
the prior sample.

If a review queue is revised, the new queue should be written as a new file and
linked back to the prior queue.

### Directory Layout

```text
.labeling/
  events/
    20260420T153000Z_init.jsonl
    20260420T153122Z_inspect.jsonl
  datasets/
    dataset_20260420T153000Z.json
    dataset_20260427T153000Z.json
    profile_20260420T153122Z.json
    diff_20260427T153122Z.json
  specs/
    spec_20260420T153245Z.yaml
    spec_20260420T154830Z.yaml
  schemas/
    schema_20260420T153245Z.json
    diff_20260420T154830Z_from_20260420T153245Z.json
  generated/
    gen_20260420T153300Z/
      manifest.json
      jobs.ep
  plans/
    plan_20260420T153400Z_sample.json
    plan_20260420T155900Z_full.json
  approvals/
    approval_20260420T155800Z_full_run.json
  samples/
    sample_20260420T153500Z_random_n20.csv
    sample_20260420T154100Z_keyword_ai_n20.csv
  runs/
    run_20260420T160000Z_sample/
      manifest.json
      results.ep
      preview.csv
    run_20260420T170000Z_full/
      manifest.json
      results.ep
  reviews/
    review_20260420T161000Z_queue.csv
    review_20260420T163000Z_decisions.csv
  raters/
    rater_20260420T155000Z_alice.json
  assignments/
    assignment_20260420T160000Z.json
  labels/
    import_20260420T163000Z_alice/
      manifest.json
      original.csv
      normalized.csv
  gold/
    gold_20260420T164500Z_policy_risk/
      manifest.json
      original.csv
      normalized.csv
  reliability/
    reliability_20260420T170000Z/
      manifest.json
      summary.csv
  aggregations/
    aggregation_20260420T170200Z_majority_vote/
      manifest.json
      aggregated_labels.csv
  metrics/
    classification_20260420T170500Z/
      manifest.json
      summary.csv
  comparisons/
    compare_20260420T171000Z/
      manifest.json
      changed_labels.csv
  adjudications/
    adjudication_20260420T171000Z_queue.csv
  canonicalizations/
    canonicalization_20260420T171200Z_engagement_types/
      manifest.json
      mapping.csv
  rules/
    rule_20260420T171300Z_union_keywords/
      manifest.json
      labels.csv
  exports/
    export_20260420T171500Z/
      labeled_results.csv
      codebook.md
      quality_summary.csv
  manifests/
    latest.json
```

### Append-Only Rule

The CLI should follow these rules:

- Create a new timestamped file or directory for every meaningful command.
- Never overwrite existing timestamped artifacts.
- Update only pointer files that are explicitly defined as mutable, such as
  `.labeling/manifests/latest.json`.
- Record every mutable pointer update as an event in `.labeling/events/`.
- Prefer content hashes over implicit trust in file paths.

Mutable pointer files are allowed because they make the project usable. They
must be treated as indexes, not primary records.

## Labeling Spec

The CLI should use a human-editable `labeling.yaml` file as the primary task
definition. The agent can generate or edit this file. The CLI validates and
snapshots it.

Example:

```yaml
version: 1

dataset:
  path: data/uploaded/job_posts.csv
  id_column: posting_id
  columns_used:
    - title
    - description

task:
  name: ai_tool_mentions
  description: >
    Identify whether job posts explicitly mention AI tools and extract the
    specific tools mentioned.
  use_external_knowledge: false
  ambiguous_policy: mark_unclear

model:
  service: openai
  name: null
  temperature: 0

schema:
  version: 1
  label_prefix: label_

questions:
  - name: mentions_ai
    type: yes_no
    prompt: >
      Does this job post explicitly mention AI, machine learning, generative AI,
      LLMs, copilots, or named AI tools?
    fields:
      - title
      - description
    options:
      yes: Explicit AI mention is present.
      no: No explicit AI mention is present.

  - name: ai_tools
    type: list
    prompt: >
      List the specific AI tools, AI products, or AI model families mentioned.
      Return an empty list if none are mentioned.
    fields:
      - title
      - description
    skip_if: "{{ mentions_ai.answer }} == 'No'"

quality:
  sample_size: 20
  require_user_approval_before_full_run: true
  review:
    mode: uncertainty_and_disagreement
    spot_check_rate: 0.05

postprocess:
  canonicalizations:
    - question: ai_tools
      mode: mapping_file
      output_column: ai_tools_canonical
```

## Core Syntax

### Initialize

Create a project or initialize labeling metadata in an existing project.

```bash
labeling init PROJECT --csv path/to/file.csv
labeling init . --csv data/uploaded/job_posts.csv
```

Suggested behavior:

- Create standard study layout if missing.
- Copy or register the CSV.
- Create `.labeling/`.
- Create a starter `labeling.yaml`.
- Record dataset hash and initial event.

Options:

```bash
labeling init PROJECT \
  --csv path/to/file.csv \
  --id-column posting_id \
  --copy-csv \
  --study-type edsl
```

### Inspect

Profile the dataset and write an append-only profile.

```bash
labeling inspect
labeling inspect --csv data/uploaded/job_posts.csv
labeling inspect --human
```

Suggested output:

- row count
- column names
- inferred column types
- missingness
- duplicate IDs
- text length statistics
- sample values
- likely ID columns
- likely long-text columns

### Datasets

Register additional dataset versions and compare them to previous versions.
This supports recurring labeling jobs, changed source files, and incremental
labeling.

```bash
labeling dataset add --csv data/uploaded/reviews_week_2.csv --id-column review_id
labeling dataset list
labeling dataset diff --from dataset_20260420T153000Z --to latest
labeling dataset diff --against latest-recorded
```

Dataset records should include:

- source path
- row count
- column names
- ID column
- file hash
- added row IDs
- removed row IDs
- changed row IDs when an ID column is available

Diff outputs should be append-only records under `.labeling/datasets/`.

### Draft

Create or revise `labeling.yaml`.

```bash
labeling draft --task "Classify job posts that mention AI tools"
labeling draft --from examples/ai-tools.md
labeling draft --interactive
```

The MVP may simply create a template and leave the agent to edit it. A future
version could call an LLM, but that should be optional and explicit.

### Validate

Validate `labeling.yaml` and generated project files.

```bash
labeling validate
labeling validate --strict
```

Validation checks:

- dataset path exists
- `id_column` exists if provided
- all `columns_used` exist
- all `gold_columns` exist if provided
- gold columns are not included in generated prompt fields unless explicitly
  requested for an evaluation-only workflow
- every question references at least one field
- every field used by generated scenarios is referenced in question text
- question names are unique
- skip-rule references point to existing questions
- question types are supported
- output label column names are valid
- full-run approval is required unless explicitly disabled

### Schema

Inspect and compare label schemas derived from `labeling.yaml`. This is useful
when prompts or category definitions change and prior labels must remain
interpretable.

```bash
labeling schema snapshot
labeling schema diff --from previous --to current
labeling schema diff --from schema_20260420T153245Z --to schema_20260420T154830Z
```

Schema snapshots should include:

- question names and types
- allowed values
- ordinal value order when relevant
- output column names
- skip-rule dependencies
- canonicalization rules
- schema version

Schema diffs should identify added, removed, renamed, and changed labels. The
CLI should treat schema changes as meaningful even when generated code still
validates.

### Generate

Generate normal project files from `labeling.yaml`.

```bash
labeling generate
labeling generate --job job_a
labeling generate --dry-run
```

Suggested behavior:

- Snapshot the current spec.
- Generate `Jobs.ep` into `.labeling/generated/gen_TIMESTAMP/`.
- Copy it into `edsl_jobs/job_a/jobs.ep` unless `--dry-run` is used.
- Refuse to overwrite an existing working artifact unless
  `--replace-generated` is passed.

Generated artifacts include `edsl_jobs/job_a/jobs.ep` for the full dataset and
`edsl_jobs/job_a/sample_jobs.ep` after sampling.

### Plan

Generate an execution plan for commands that the agent should run outside the
CLI. The CLI does not execute model jobs directly.

```bash
labeling plan sample --sample sample_20260420T153500Z_random_n20
labeling plan sample --latest
labeling plan full
labeling plan incremental --rows new
labeling plan incremental --rows changed
```

Default JSON output should include exact shell commands, working directories,
expected outputs, and preflight warnings:

```json
{
  "ok": true,
  "command": "plan full",
  "requires_user_approval": true,
  "estimated_rows": 1240,
  "commands": [
    {
      "cwd": ".",
      "argv": ["ep", "run", "edsl_jobs/job_a/jobs.ep", "--output", "data/results.ep"],
      "expected_outputs": ["data/results.ep"]
    }
  ],
  "record_after": {
    "cwd": ".",
    "argv": ["labeling", "record", "run", "--kind", "full", "--results", "data/results.ep"]
  }
}
```

The agent can then run the returned command with normal shell tools. This keeps
model execution explicit and outside the CLI while preserving a structured plan.
Each plan should also be written to `.labeling/plans/` with a timestamped plan
ID.

Incremental plans should be based on dataset diffs and should generate commands
that label only selected row IDs. Generated job code should support:

- full dataset mode
- sample file mode
- explicit row-ID subset mode
- incremental mode based on dataset diff artifacts

### Sample

Create a sample set without necessarily running model labeling.

```bash
labeling sample --n 20
labeling sample --strategy random --n 20
labeling sample --strategy stratified --by department --n 50
labeling sample --strategy keyword --terms "AI,ChatGPT,Copilot" --n 50
labeling sample --strategy longest --field description --n 20
labeling sample --strategy ids --ids-from data/uploaded/gold_labels.csv --id-column document_id
labeling sample --strategy new-rows --n 30
labeling sample --strategy balanced-rule --rule union_keywords --n 100
```

Suggested behavior:

- Write sampled rows to `.labeling/samples/`.
- Include sample strategy, seed, spec hash, and dataset hash.
- Optionally write a project-visible copy to `data/cooked/sample_*.csv`.

Sampling strategies should support random exploration, positive-case enrichment,
gold-set evaluation, rule/model disagreement review, and recurring incremental
labeling.

### Record

Record outputs produced by agent-run code.

```bash
labeling record run --kind sample --results <sample-results.ep> --plan <sample-plan.json>
labeling record run --kind full --results <full-results.ep> --plan <full-plan.json>
labeling record preview --run run_20260420T160000Z_sample --path data/cooked/sample_preview.csv
```

Record behavior:

- With `--plan`, validate results against the originating job and rubric snapshot, including exact scenario contents, models, agents, and required question coverage.
- Validate that expected output files exist.
- Snapshot file hashes and metadata.
- Copy or reference results in a new `.labeling/runs/run_TIMESTAMP_KIND/`.
- Load `Results.ep` and write canonical `normalized.csv` beside the run manifest.
- Return `label_sources` for each model/agent/iteration, plus row count, question list, and coverage. A single-rater run also returns `label_source`.
- Bind an explicit `--plan` and its hash; never infer provenance from the latest plan. Unplanned runs remain usable for analysis but cannot be approved for reuse.
- Update mutable status pointers.

Full-run plans should require explicit user approval before the agent runs the
generated shell command. The CLI records that approval as metadata, but does not
perform the model execution itself.

Example approval record:

```bash
labeling approve sample
labeling plan full --reuse-approved-sample
```

Approval records are appended to `.labeling/approvals/` and bind the sample run
to the spec/model and dataset hashes. Reuse plans reject stale approvals, build
Jobs only for remaining row IDs, and merge corresponding rater sources with
explicit provenance. Each plan preserves its archived job and a unique results
path. Use the exact `commands[0].argv` and `record_after.argv` returned by that plan.

### Preview

Render compact results for user review.

```bash
labeling preview latest
labeling preview run_20260420T160000Z_sample
labeling preview latest --human
labeling preview latest --output data/cooked/sample_preview.md
```

Default preview output should be JSON with source fields, answer fields, skipped
answers, and optional confidence or rationale fields. `--human` may render a
Markdown or table view for user review.

### Review Queue

Create a human review queue from sample results or full-run results.

```bash
labeling review create --from latest
labeling review create --from latest --only disagreements
labeling review create --from latest --spot-check 0.05
labeling review create --from latest --where "confidence < 0.7"
```

Review queue output:

```text
row_id
source_title
source_description
model_mentions_ai
model_ai_tools
review_mentions_ai
review_ai_tools
review_notes
review_status
```

Import review decisions:

```bash
labeling review import data/cooked/review_decisions.csv
labeling review summarize
```

Imported review decisions should be appended to `.labeling/reviews/` and linked
to the source queue.

### Rules

Create simple deterministic baseline labelers. Rules are useful for enriched
sampling, model comparison, and sanity checks.

```bash
labeling rule create union_keywords --field article_text --terms "union,collective bargaining,strike,organizing"
labeling rule apply union_keywords
labeling rule list
labeling rule show union_keywords
```

Rule outputs should be appended under `.labeling/rules/` and may be imported as
labels from a rule rater:

```bash
labeling rater add union_keywords --kind rule
labeling labels import union_keywords .labeling/rules/rule_20260420T171300Z_union_keywords/labels.csv
```

Rule manifests should record the rule definition, source dataset ID, output
schema, and label counts.

### Canonicalization

Normalize extracted labels into controlled values. This is especially important
for list and free-text extraction tasks.

```bash
labeling canonicalize create --question ai_tools
labeling canonicalize suggest --from latest --question ai_tools
labeling canonicalize import data/cooked/ai_tool_mapping.csv
labeling canonicalize apply --question ai_tools --mapping latest
```

Canonicalization records should be append-only and should preserve:

- raw extracted values
- suggested canonical values
- accepted mapping file
- unmapped values
- output columns created

Supported matching modes may include exact string mapping, case-folded mapping,
alias mapping, and set-valued mapping for list outputs.

### Raters

Register raters and import labels from humans, models, or rules-based systems.
Raters are useful for inter-rater reliability, model-vs-human comparison, and
adjudication workflows.

```bash
labeling rater add alice --kind human
labeling rater add bob --kind human
labeling rater add gpt_4_1 --kind model
labeling rater add keyword_baseline --kind rule
labeling rater add gold_policy_risk --kind gold
labeling rater list
```

Rater registry records should be append-only:

```text
.labeling/raters/
  rater_20260420T155000Z_alice.json
  rater_20260420T155100Z_bob.json
  rater_20260420T155200Z_gpt_4_1.json
```

Suggested rater metadata:

```json
{
  "rater_id": "alice",
  "kind": "human",
  "display_name": "Alice",
  "created_at": "2026-04-20T15:50:00Z",
  "notes": "Primary domain reviewer"
}
```

### Rater Assignments

Create balanced assignments so multiple raters label overlapping rows.

```bash
labeling assign create --raters alice,bob --n 100 --overlap 1.0
labeling assign create --raters alice,bob,charlie --n 300 --overlap 0.25
labeling assign create --raters alice,bob --from sample_20260420T153500Z_random_n20
```

Assignment outputs should be appended:

```text
.labeling/assignments/
  assignment_20260420T160000Z.json
  assignment_20260420T160000Z_alice.csv
  assignment_20260420T160000Z_bob.csv
```

The assignment manifest should record:

- source dataset or sample ID
- rater IDs
- rows assigned to each rater
- overlap design
- random seed
- spec hash
- dataset hash

### Rater Labels

Import labels from raters. Imported labels should be normalized into a common
long format regardless of the original CSV shape.

```bash
labeling labels import alice data/review/alice_labels.csv
labeling labels import bob data/review/bob_labels.csv
# `record run` already exposed this Results.ep as a first-class source.
labeling labels validate
```

Recommended normalized label shape:

```text
row_id
rater_id
question_name
label_value
label_raw
confidence
rationale
labeled_at
source_file
```

The append-only store should preserve the original import and a normalized copy:

```text
.labeling/labels/
  import_20260420T163000Z_alice/
    manifest.json
    original.csv
    normalized.csv
  import_20260420T164000Z_bob/
    manifest.json
    original.csv
    normalized.csv
```

### Gold Standards

Register gold-standard labels when the dataset already contains trusted labels
or when a separate gold label file is available. Gold standards are used to
assess raters, prompts, models, rules, and aggregate methods.

```bash
labeling gold import data/uploaded/gold_labels.csv --id-column document_id
labeling gold import data/uploaded/policies.csv --id-column document_id --label-columns privacy_risk_gold
labeling gold validate latest
labeling gold list
labeling gold show latest
```

Gold imports should normalize labels into the same long label shape used for
raters while preserving the original file:

```text
.labeling/gold/
  gold_20260420T164500Z_policy_risk/
    manifest.json
    original.csv
    normalized.csv
```

Gold manifests should record:

- source file path and hash
- row ID column
- label columns imported
- corresponding question names
- gold standard name and version
- source dataset ID when known
- label schema/spec hash
- provenance notes

Gold standards should also be addressable as label sources:

```bash
labeling rater add gold_policy_risk --kind gold
labeling labels import gold_policy_risk .labeling/gold/gold_20260420T164500Z_policy_risk/normalized.csv
```

If the gold labels live in the same CSV as the input data, `labeling.yaml` should
be able to mark those columns as gold-only so generated prompts do not include
them as scenario fields:

```yaml
dataset:
  path: data/uploaded/policies.csv
  id_column: document_id
  columns_used:
    - title
    - text
  gold_columns:
    privacy_risk_gold: privacy_risk
```

### Aggregation

Aggregate labels from multiple sources into a derived label source. Aggregation
is useful when several human raters, models, rules, or adjudicated sources
produce labels for the same rows and questions.

```bash
labeling aggregate create --method majority-vote --raters alice,bob,charlie --question ticket_topic
labeling aggregate create --method weighted-vote --raters alice,bob,model_candidate_v1 --weights alice=2,bob=2,model_candidate_v1=1
labeling aggregate create --method unanimous --raters alice,bob --question mentions_ai
labeling aggregate create --method priority --sources adjudicated,gold,majority_vote,model_candidate_v1
labeling aggregate summarize latest
```

Supported aggregation methods should include:

- `majority-vote`: choose the label with the most votes
- `weighted-vote`: choose the label with the highest weighted vote total
- `unanimous`: emit a label only when all selected sources agree
- `priority`: choose the first available label from an ordered source list
- `threshold`: choose a positive label when a configured fraction of sources
  agree
- `mean`: average numeric or ordinal labels when appropriate
- `union`: combine set-valued extraction labels
- `intersection`: keep only set-valued extraction labels all sources returned
- `custom`: generate a stub aggregation script for agent editing

Aggregation should explicitly handle ties and missing labels:

```bash
labeling aggregate create \
  --method majority-vote \
  --raters alice,bob,charlie \
  --question ticket_topic \
  --tie-policy mark_unclear \
  --missing-policy ignore
```

Common tie policies:

- `mark_unclear`
- `abstain`
- `priority alice,bob,charlie`
- `adjudication_required`

Common missing-label policies:

- `ignore`
- `count_as_abstain`
- `require_all`

Aggregation outputs should be append-only:

```text
.labeling/aggregations/
  aggregation_20260420T170200Z_majority_vote/
    manifest.json
    aggregated_labels.csv
    disagreements.csv
    ties.csv
```

Recommended aggregated label shape:

```text
row_id
question_name
aggregate_id
aggregate_method
label_value
label_raw
support_count
source_count
source_raters
tie_status
missing_count
aggregation_status
```

Aggregations should be importable as label sources for downstream comparison,
metrics, adjudication, and export:

```bash
labeling rater add majority_vote_v1 --kind aggregate
labeling labels import majority_vote_v1 .labeling/aggregations/aggregation_20260420T170200Z_majority_vote/aggregated_labels.csv
```

### Reliability

Compute inter-rater reliability statistics from imported rater labels.

```bash
labeling reliability
labeling reliability --question mentions_ai
labeling reliability --raters alice,bob
labeling reliability --questions mentions_ai,ticket_topic
labeling reliability --by department
labeling reliability --bootstrap 1000
```

Suggested metrics:

- percent agreement for simple interpretability
- Cohen's kappa for two raters and nominal categories
- weighted Cohen's kappa for two raters and ordinal categories
- Fleiss' kappa for more than two raters with fixed rater counts
- Krippendorff's alpha for missing labels, variable rater counts, nominal
  labels, ordinal labels, interval labels, and set-like labels when supported
- Matthews correlation, precision, recall, and F1 when one rater is treated as
  reference or adjudicated truth
- confusion matrix for each rater pair
- per-label agreement rates

Reliability output should be appended:

```text
.labeling/reliability/
  reliability_20260420T170000Z/
    manifest.json
    summary.json
    summary.csv
    pairwise_kappa.csv
    confusion_mentions_ai_alice_bob.csv
    by_department.csv
```

Example summary:

```text
question_name,metric,value,n_rows,n_raters
mentions_ai,percent_agreement,0.91,100,2
mentions_ai,cohens_kappa,0.81,100,2
ticket_topic,krippendorffs_alpha_nominal,0.74,250,3
```

Reliability manifests should record:

- label import IDs
- rater IDs
- question names
- metric definitions
- missing-label policy
- weighting policy for ordinal labels
- bootstrap settings if used
- spec hash
- dataset hash

### Metrics

Compute classification and extraction metrics when one label source is treated
as reference truth. This is related to reliability, but the interpretation is
different: one source is the target to match.

```bash
labeling metrics classification --reference gold --candidate model_candidate_v1 --question privacy_risk
labeling metrics classification --reference gold_policy_risk --candidate alice --question privacy_risk
labeling metrics classification --reference adjudicated --candidate majority_vote_v1 --question mentions_ai
labeling metrics classification --reference adjudicated --candidate model_candidate_v1 --questions mentions_ai,ticket_topic
labeling metrics extraction --reference gold --candidate model_candidate_v1 --question ai_tools --match jaccard
```

Suggested classification metrics:

- accuracy
- precision
- recall
- F1
- macro and weighted averages for multi-class labels
- confusion matrix
- false-positive and false-negative examples

Suggested extraction metrics:

- exact set match
- Jaccard similarity
- entity-level precision, recall, and F1
- canonicalized-value precision, recall, and F1

Metrics outputs should be appended under `.labeling/metrics/`.

Gold-standard assessment should support per-rater summaries:

```bash
labeling metrics assess-rater alice --against gold_policy_risk --questions privacy_risk
labeling metrics assess-raters --raters alice,bob,model_candidate_v1 --against gold_policy_risk
```

Assessment outputs should report overall metrics, per-label metrics, confusion
matrices, and the specific false positives, false negatives, and disagreements
that need review.

### Comparisons

Compare label outputs across runs, specs, schemas, raters, and models.

```bash
labeling compare labels --from-run run_20260420T140000Z_full --to-run run_20260421T160000Z_full
labeling compare labels --from-rater gold --to-rater model_candidate_v1 --question privacy_risk
labeling compare labels --from-rater majority_vote_v1 --to-rater model_candidate_v1 --question mentions_ai
labeling compare schemas --from previous --to current
```

Comparison outputs should identify:

- rows with changed labels
- old and new values
- source run or rater IDs
- schema/spec versions
- whether the change is due to relabeling, schema evolution, adjudication, or
  canonicalization

Comparison records should be appended under `.labeling/comparisons/`.

### Adjudication

Create adjudication queues for rows where raters disagree or where model labels
disagree with human labels.

```bash
labeling adjudication create --from reliability_20260420T170000Z
labeling adjudication create --question mentions_ai --where disagreement
labeling adjudication import data/review/adjudicated_labels.csv
labeling adjudication summarize
```

Adjudicated labels should be stored separately from original rater labels and
used only when export explicitly requests them:

```bash
labeling export --include-adjudicated-labels
```

Final exports may include:

```text
label_mentions_ai_alice
label_mentions_ai_bob
label_mentions_ai_model
label_mentions_ai_majority_vote
label_mentions_ai_adjudicated
label_mentions_ai_final
label_mentions_ai_agreement_status
```

### Export

Create final labeled data and supporting documentation.

```bash
labeling export
labeling export --include-review-decisions
labeling export --include-adjudicated-labels
labeling export --include-aggregates
labeling export --final-label-source majority_vote_v1
labeling export --apply-canonicalization
labeling export --merge-history
labeling export --versioned-labels
labeling export --output data/cooked/labeled_results.csv
```

Suggested outputs:

- labeled CSV
- codebook
- quality summary
- run manifest
- review summary if available
- aggregation summary if available
- canonicalization summary if available
- schema version summary if labels are versioned

### Report handoff

Generate bounded analytical inputs for the external report agent. Labeling does
not own final prose, branding, or the canonical report path.

```bash
labeling report context
labeling report template
labeling report package --format html
```

Context sections:

- dataset summary
- labeling task
- label schema
- sampling approach
- model and run metadata
- label distribution
- review and disagreement summary
- limitations
- files generated

The optional package report defaults to
`writeup/labeling_package_report.html`, never `writeup/report.html`.

### Log

Show the append-only project history.

```bash
labeling log
labeling log --human
labeling log --since 2026-04-20
```

### Status

Show the current project state.

```bash
labeling next
labeling status --human
```

Suggested human output:

```text
Dataset: data/uploaded/job_posts.csv
Rows: 1,240
Current spec: spec_20260420T154830Z.yaml
Generated code: gen_20260420T154900Z
Latest sample: sample_20260420T155000Z_random_n20
Latest sample run: run_20260420T160000Z_sample
Full run: not started
Open review queue: review_20260420T161000Z_queue.csv
```

## Scenario 1: Simple Binary Labeling

Goal: label job posts as mentioning AI or not.

```bash
labeling init ai-jobs --csv ~/Downloads/job_posts.csv --id-column posting_id
cd ai-jobs
labeling inspect
labeling draft --task "Label whether each job post explicitly mentions AI tools"
```

The agent edits `labeling.yaml`:

```yaml
questions:
  - name: mentions_ai
    type: yes_no
    prompt: >
      Does the job post explicitly mention AI, machine learning, generative AI,
      LLMs, copilots, or named AI tools?
    fields:
      - title
      - description
```

Then:

```bash
labeling validate
labeling generate
labeling sample --n 20
labeling plan sample --latest
```

The agent runs the generated sample command, then records the produced results:

```bash
labeling record run --kind sample --results <sample-results.ep> --plan <sample-plan.json>
labeling preview latest --human
```

After user approval:

```bash
labeling approve full-run --message "User approved the sample labels."
labeling plan full
```

The agent runs the generated full-run command, then records and exports:

```bash
labeling record run --kind full --results <full-results.ep> --plan <full-plan.json>
labeling export
labeling report context
```

## Scenario 2: Screening Plus Extraction

Goal: find posts that mention AI, then extract the tools mentioned.

The spec includes a screening question and a skipped extraction question:

```yaml
questions:
  - name: mentions_ai
    type: yes_no
    prompt: Does this row explicitly mention AI tools?
    fields: [title, description]

  - name: ai_tools
    type: list
    prompt: >
      List all named AI tools, model families, or AI products mentioned.
      Return an empty list if none are mentioned.
    fields: [title, description]
    skip_if: "{{ mentions_ai.answer }} == 'No'"
```

Workflow:

```bash
labeling validate
labeling generate
labeling sample --strategy keyword --terms "AI,ChatGPT,Copilot,LLM" --n 30
labeling plan sample --latest
labeling record run --kind sample --results <sample-results.ep> --plan <sample-plan.json>
labeling preview latest --human
labeling review create --from latest
```

The review queue helps the user inspect borderline rows before a full run.

## Scenario 3: Multi-Class Categorization

Goal: classify support tickets by topic.

Spec:

```yaml
dataset:
  path: data/uploaded/tickets.csv
  id_column: ticket_id
  columns_used: [subject, body]

questions:
  - name: ticket_topic
    type: multiple_choice
    prompt: >
      Classify this support ticket into the single best topic.
    fields: [subject, body]
    options:
      - Billing
      - Account access
      - Bug report
      - Feature request
      - Other
      - Unclear
```

Workflow:

```bash
labeling inspect
labeling sample --strategy stratified --by product_area --n 50
labeling plan sample --latest
labeling record run --kind sample --results <sample-results.ep> --plan <sample-plan.json>
labeling preview latest --human
```

If the user notices that "Account access" is too broad, the agent edits
`labeling.yaml`, and the next validation snapshots a new spec:

```bash
labeling validate
labeling generate
labeling sample --strategy random --n 50
labeling plan sample --latest
labeling record run --kind sample --results <sample-results.ep> --plan <sample-plan.json>
```

The first sample remains in `.labeling/samples/`; the revised sample and spec
are appended.

## Scenario 4: Human Review and Final Export

Goal: label the full dataset, but require human review for uncertain rows.

```bash
labeling approve full-run --message "User approved full run after reviewing sample."
labeling plan full
labeling record run --kind full --results <full-results.ep> --plan <full-plan.json>
labeling review create --from latest --where "confidence < 0.7"
```

The user or agent fills in review columns in a copy of the queue:

```bash
labeling review import data/cooked/review_decisions.csv
labeling review summarize
labeling export --include-review-decisions
```

The final export should preserve both model labels and reviewed labels when
they differ:

```text
label_mentions_ai_model
label_mentions_ai_reviewed
label_mentions_ai_final
label_review_status
label_review_notes
```

## Scenario 5: Re-Labeling After Spec Revision

Goal: update the label definition and re-run without losing the original labels.

```bash
labeling status
```

The agent edits `labeling.yaml`, then:

```bash
labeling validate
labeling generate
labeling sample --n 20
labeling plan sample --latest
labeling record run --kind sample --results <sample-results.ep> --plan <sample-plan.json>
labeling preview latest --human
```

After approval:

```bash
labeling approve full-run --message "User approved revised spec."
labeling plan full
labeling record run --kind full --results <full-results.ep> --plan <full-plan.json>
labeling export --versioned-labels
```

Versioned exports may include both generations of labels:

```text
label_v1_mentions_ai
label_v2_mentions_ai
label_current_mentions_ai
```

The old run remains available in `.labeling/runs/`.

## Scenario 6: Inter-Rater Reliability

Goal: measure agreement between two human raters before trusting the labeling
schema for a full run.

```bash
labeling rater add alice --kind human
labeling rater add bob --kind human
labeling sample --strategy random --n 100
labeling assign create --raters alice,bob --from latest --overlap 1.0
```

Alice and Bob label their assigned CSV files. Then the agent imports both sets
of labels:

```bash
labeling labels import alice data/review/alice_labels.csv
labeling labels import bob data/review/bob_labels.csv
labeling labels validate
labeling reliability --question mentions_ai --raters alice,bob
```

If agreement is low, the agent inspects disagreements:

```bash
labeling aggregate create --method majority-vote --raters alice,bob --question mentions_ai --tie-policy adjudication_required
labeling adjudication create --question mentions_ai --where disagreement
```

The disagreement queue is used to revise the label definitions in
`labeling.yaml`. The prior labels, reliability report, and adjudication queue
remain in `.labeling/` as append-only records.

If agreement is acceptable, the user can approve a full run:

```bash
labeling approve full-run --message "Human rater agreement is acceptable."
labeling plan full
labeling record run --kind full --results <full-results.ep> --plan <full-plan.json>
labeling export --include-adjudicated-labels --include-aggregates
labeling report context
```

## Scenario 7: Gold-Standard Assessment

Goal: assess a human rater or model against trusted labels already available in
the dataset.

```bash
labeling init policy-risk --csv data/uploaded/policies.csv --id-column document_id
cd policy-risk
labeling inspect
labeling gold import data/uploaded/policies.csv --id-column document_id --label-columns privacy_risk_gold
labeling gold validate latest
```

The agent edits `labeling.yaml` so `privacy_risk_gold` is marked as a gold
column and excluded from prompt fields. Then it generates code and runs the
model only on the rows with gold labels:

```bash
labeling validate
labeling generate
labeling sample --strategy ids --ids-from .labeling/gold/latest/normalized.csv --id-column document_id
labeling plan sample --latest
labeling record run --kind sample --results data/results.gold_eval.ep
```

Register the model output as a candidate source and assess it:

```bash
labeling rater add model_candidate_v1 --kind model
# Use the label_source returned by `labeling record run` directly.
labeling metrics classification --reference gold --candidate model_candidate_v1 --question privacy_risk
labeling metrics assess-rater model_candidate_v1 --against gold --questions privacy_risk
```

If the rater is a human instead of a model:

```bash
labeling rater add alice --kind human
labeling labels import alice data/review/alice_policy_labels.csv
labeling metrics assess-rater alice --against gold --questions privacy_risk
```

The assessment output should identify whether the rater is accurate enough for
production labeling and should provide examples of errors for prompt or training
revision.

## Open Questions

- Should `labeling generate` copy files into the project by default, or only
  write to `.labeling/generated/` until an explicit `apply` command?
- How should generated execution plans represent shell commands: `argv` arrays
  only, shell strings only, or both?
- How should cost estimation be implemented for generated EDSL model runs?
- Should `.labeling/manifests/latest.json` be the only mutable file, or should
  status indexes also be mutable?
- Should human review queues be CSV-only, or should the CLI generate a simple
  HTML review page?
- Should the CLI support non-EDSL backends in the spec from the beginning, or
  keep the first version EDSL-only?
- How strict should append-only behavior be for normal project outputs like
  `data/cooked/labeled_results.csv`?
- Which reliability metrics should be implemented in the MVP, and which should
  be deferred to optional dependencies?
- Should reliability treat model outputs as raters by default, or require
  explicit registration as model raters?
- Should gold standards be represented only through the `gold` command family,
  or also as `rater kind=gold` records in every case?
- How should the CLI prevent accidental leakage when gold labels live in the
  same CSV as prompt fields?
- Which aggregation methods should be implemented in the MVP: majority vote,
  priority, unanimous, weighted vote, set union/intersection, or custom scripts?
- Should aggregate outputs automatically become label sources, or require an
  explicit `rater add --kind aggregate` and `labels import` step?
- How should set-valued extraction labels be compared for reliability: exact
  set match, Jaccard similarity, canonicalized entity matching, or all of these?
- Should deterministic rules be limited to simple keyword/regex baselines in the
  MVP, or support arbitrary Python predicates through generated code?
- Should incremental exports maintain one current label column plus history, or
  always emit versioned label columns?
- How should the CLI represent artifact aliases such as `latest`,
  `latest-recorded`, `previous`, and `current` in a JSON-first way?
- Should canonicalization mappings live in `labeling.yaml`, separate mapping
  files, or both?
