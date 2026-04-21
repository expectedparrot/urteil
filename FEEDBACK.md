# Feedback from Trial Run — AG News Multi-class Labeling

Trial run: `trial_runs/labeling/ag-news`  
Date: 2026-04-21  
Dataset: AG News test set (200 rows, 4 classes: World / Sports / Business / SciTech)  
Raters: `gpt-4o-mini`, `claude-haiku-4-5-20251001`, keyword rule baseline

---

## Issue 1: `labels import` has no column filter

**What happened:**  
`labeling labels import gpt_4o_mini data/cooked/sample_labeled.csv` ingested every column in the CSV (`id`, `title`, `description`, `true_label`, `label_category`) as a separate question. There is no `--label-columns` argument to select just the label column you want.

**Impact:**  
- The normalized label file had ~80 rows instead of 20 (one row per column per ID)
- Downstream metrics returned n=0 because question names were polluted
- Required a pre-processing step to reduce the CSV to `id` + label column before importing
- The report's label distribution table showed raw article text as "labels"

**Suggested fix:**  
Add a `--label-columns` flag (matching `gold import`) so the user can select which columns to treat as labels. Alternatively, warn when non-ID columns are detected that don't look like label values (e.g. long free text).

---

## Issue 2: Gold import and labels import don't coordinate on question names — silent n=0

**What happened:**  
`gold import --label-columns true_label` stored the question as `question_name: true_label`.  
`labels import` stored model predictions as `question_name: label_category` (derived from the CSV column name).  
`metrics classification --question category` silently returned n=0 with no error or explanation.

**Impact:**  
Required re-importing both gold and model labels with a normalized column name (`category`) to get any match. Not obvious to diagnose — the command succeeded with ok=true.

**Suggested fix:**  
When `metrics classification` finds zero overlapping rows, surface a diagnostic: list the question names present in each rater so the user can see the mismatch. E.g.:
```
warning: 0 rows matched. Reference has question_name=['true_label'], candidate has question_name=['label_category']. Did you mean --question true_label?
```

---

## Issue 3: Rule output is incompatible with multi-class metrics — no warning

**What happened:**  
`rule create` with `--positive-label Business` produces labels of "Business" or "No". When compared against gold labels with four classes (World/Sports/Business/SciTech), the overall accuracy was 4% — technically correct but meaningless and misleading. The CLI did not warn that a binary rater was being compared to a multi-class reference.

**Impact:**  
A user could plausibly misread the 4% accuracy as the rule performing badly rather than being incompatible with the metric. Precision/recall/F1 for the positive label (42% / 28% / 0.33) were the meaningful numbers, but they're secondary in the output.

**Suggested fix:**  
When `positive_label` is set and the candidate has only two distinct label values, suppress overall accuracy (or flag it clearly) and lead with precision/recall/F1. Optionally warn: "Candidate uses binary labels; overall accuracy is not meaningful for multi-class comparison."

---

## Issue 4: `rule create` flag name not discoverable

**What happened:**  
Tried `--label Business`; the correct flag is `--positive-label`. The error printed the full usage block with no pointer to the right flag name.

**Suggested fix:**  
Minor — add `--label` as an alias for `--positive-label`, or improve the error message to say "did you mean --positive-label?"

---

## Issue 5: Generated export script can't be used for sample runs

**What happened:**  
`analysis/export_labeled_csv.py` hardcodes `data/results.json.gz` as the results path. When the full run hasn't happened yet (only a sample run exists at `data/results.sample.json.gz`), the script fails with a FileNotFoundError.

**Impact:**  
The script was unusable for the intermediate sample-review step and we had to write an ad-hoc Python snippet instead.

**Suggested fix:**  
Add a `--results` argument to the generated export script (defaulting to `data/results.json.gz`) so it can be pointed at any results file, including sample runs.
