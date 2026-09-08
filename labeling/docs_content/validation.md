# Human validation, prompt sensitivity, and corrected estimates

These commands analyze saved labels offline. They never execute `ep` or call a
model. See `labeling docs show literature` for the research behind the design.

## 1. Freeze a candidate and draw an independent review sample

First define the target population: the **entire current dataset**. Record a
candidate source with one answer per row for one unconditional categorical or
numeric question. For externally executed model results, use the source returned
by `labeling record run`. Inspect jobs and obtain cost approval under the usual
sample/full execution workflow before running `ep`.

Choose the validation sample size and seed before looking at reference labels.
Then run:

```bash
labeling validation sample --candidate full_run --question topic --n 100 --seed 1729
labeling next
```

`--n` must be between 1 and the dataset size; it is never silently capped. This
uses simple random sampling without replacement (SRS), with inclusion probability
`n / N` for every frame row. This is a separate sample from the execution pilot
created by `labeling sample`. Keyword samples, uncertainty samples, and the
approved execution pilot are not automatically eligible validation designs.

The CLI returns `artifacts.validation_sample` and `artifacts.review_packet`.
The append-only sample archives all predictions, selected IDs, selection
probabilities, seed, dataset hash, rubric, and file hashes. Only give the annotator
the **review packet** under `data/review/`: `review.csv` and `rubric.json`.
The CSV contains row IDs, the question's input fields prefixed with `input_`,
and a blank `label_value` column. It omits other dataset columns and predictions.
Check that the prompt fields and rubric themselves do not disclose answers.
File separation cannot prevent someone with project access from viewing labels.

Freeze the model and rubric before sampling. Do not select a favorable seed,
stop annotation after inspecting estimates, or tune prompts on these references.
Changing model behavior needs a fresh validation design (or methods such as
cross-fitting, which this command does not implement).

## 2. Record actual human annotation provenance

The annotator fills `label_value` for every selected row while preserving IDs and
input text. Categorical answers must exactly match the archived rubric options;
numeric answers must be finite. Import the completed packet using the returned
sample path and a fresh source name:

```bash
labeling validation import .labeling/validation/sample_<id> \
  --path data/review/sample_<id>/review.csv \
  --rater alice_validation --annotation-mode independent-human
labeling next
```

The CLI rejects missing, blank, duplicate, foreign, or altered-input rows. Selective
nonresponse breaks this simple design; do not silently drop difficult examples.
The returned `label_source` works directly with classification metrics and exports.

`--annotation-mode` is mandatory and is a **caller declaration**, not a verified
claim about how a human worked:

| Mode | Meaning | Eligible for corrected estimation? |
|---|---|---|
| `independent-human` | Human judged without seeing candidate labels or rationales | Yes |
| `model-assisted` | Human saw model suggestions | No |
| `adjudicated` | Judgment followed review of other ratings or disagreements | No |
| `existing-reference` | Previously available benchmark or imported reference | No |

All modes remain available for descriptive comparisons. Keep separate sources for
individual raters and revisions. Gold imports and model consensus are not
automatically independent validation. Human error and disagreement still need
substantive assessment even with independent annotation.

## 3. Estimate a class prevalence or bounded numeric mean

```bash
labeling estimate prevalence --sample .labeling/validation/sample_<id> \
  --reference alice_validation --positive-label Sports

labeling estimate mean --sample .labeling/validation/sample_<numeric-id> \
  --reference alice_numeric --lower 0 --upper 10 --confidence 0.95
labeling next
labeling report context
```

Prevalence estimates the proportion in one named class, including a class in a
multiclass rubric. Numeric means require a `number` question and bounds declared
from the measurement scale, not the observed sample range. Those bounds must hold
for **every item in the population**, including unreviewed items. At least two
reviewed rows are required unless the frame contains one row.

The generalized difference estimate is the full-frame prediction average plus
the sample average of `human - prediction`. It targets the archived finite frame,
including reviewed rows, not a future population or a separate unlabeled sample.
For residual sample variance `s_e²`, its estimated design variance is
`(1 - n/N) * s_e² / n`. Prediction quality affects precision, not design unbiasedness,
when the predictions are fixed before random selection.

The summary contains:

- `model_mean`, `reference_sample_mean`, `correction`, and untruncated `estimate`;
- `standard_error` and `normal_interval_approximate` (a large-sample approximation);
- `interval`: a conservative two-sided Hoeffding interval at the requested
  confidence, intersected with the declared outcome bounds;
- the archived population and sample sizes, source bindings, assumptions, and warnings.

For outcomes bounded by `[L, U]`, residuals lie in `[-(U-L), U-L]`, giving
half-width `(U-L) * sqrt(2 * log(2/alpha) / n)` for `alpha = 1-confidence`.
The without-replacement version of Hoeffding's bound needs no estimated variance.
It can be wide, particularly for small samples. At a census (`n=N`) the result is
the reference mean with zero sampling uncertainty. A zero sample residual variance
otherwise suppresses the normal interval; it does not prove the model is perfect.
An estimate outside the outcome bounds is retained and flagged, not silently
clipped. An empty bounded confidence set is represented by `null` with a warning.

These intervals describe sampling error relative to the human reference rubric.
They do not cover human mismeasurement, selection of the dataset itself,
distribution shift, or prompt selection using validation outcomes. There is no
regression correction, unequal-probability design, adaptive stopping, or optimized
PPI weighting in this initial implementation. The manual derives the estimator and
explains how it relates to PPI and design-based supervised learning.

## 4. Evaluate prompt sensitivity on saved outputs

Create meaning-preserving prompt variants and/or reorder the same answer options.
Keep question name, model settings, input text, and evaluation IDs fixed. Generate
each revision into a new job directory, inspect a small sample, plan with
`labeling plan`, execute only through `ep` after cost approval, and record each
returned source. Preserve the job/spec/plan records for every variant.

For sources recorded against originating plans, derive the controls directly:

```bash
labeling metrics stability --question topic --sources wording_a,wording_b
```

This verifies archived job, plan, result, and normalized-label hashes; reconstructs
answers from results; follows reused approved pilots; and compares the actual
model parameters, agent, iteration, survey controls, and per-item scenario hashes.
Only the selected question's wording and answer order may differ. Metadata comes
from saved artifacts, so changing the working spec does not change a historical
comparison. Provider aliases are checked as recorded; this cannot prove an
unchanged provider backend or semantic equivalence of prompts.

For imported sources without verified plans, write `variants.json`, for example:

```json
[
  {"source": "wording_a", "model": "same-service-and-model", "prompt": "What is the primary topic?", "options": ["Sports", "Other"]},
  {"source": "wording_b", "model": "same-service-and-model", "prompt": "Select the main subject of this text.", "options": ["Other", "Sports"]}
]
```

```bash
labeling metrics stability --question topic --variants variants.json
labeling next
labeling report context
```

Imported variant descriptions remain caller-declared metadata. When a source has
verified job provenance, `--variants` checks supplied fields against that evidence
and derives omitted fields. Contradictory declarations or broken archived artifacts
fail rather than silently falling back to declarations. The CLI rejects
duplicate sources, identical variants, differing declared models, differing label
vocabularies, and labels outside those vocabularies. Wording and option-order
effects should be varied separately if you want to attribute their effects.

For each item with all `R` variants, it records unanimity, variation ratio
`1 - max_k count(k)/R`, and agreement among all unordered variant pairs. The
summary averages those diagnostics over the **same complete rows**. `items.csv`
also retains incomplete rows, their available labels, and missing sources without
calling a single available vote unanimous. Compare coverage alongside stability.

These are transparent descriptive diagnostics, **not an implementation of the
published Prompt Stability Score (PSS)**. Agreement does not establish accuracy,
and repeated deterministic or cached outputs do not provide independent evidence.
Sources from different models belong in a model comparison, not this controlled
prompt comparison.

Both prompt comparisons and estimates appear in `labeling next` and the bounded
`labeling report context` handoff. Full per-item data remain in the archived
artifacts; the report agent owns the final presentation.

## 5. Stress-test estimation without model costs

```bash
labeling simulate --output-dir simulation-study --replicates 1000
```

This runs a fixed-frame Monte Carlo study comparing model-only, human-only, and
corrected estimates across six error patterns and seven sample sizes. Outputs
include the synthetic frames, design, bias and RMSE summaries, confidence-interval
coverage, interval availability, Monte Carlo standard errors, and provenance
hashes. The output directory must be new. See `labeling docs show simulation` for
design details and interpretation.
