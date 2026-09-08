# Classification metrics

For controlled prompt-variant comparisons, see `labeling docs show validation`
and `labeling metrics stability`. Corrected prevalence and numeric means are
available through `labeling estimate`; classification accuracy alone is not a
correction for downstream measurement error.

```bash
labeling metrics classification --reference human_gold --candidate full_run --question topic --zero-division 0
```

Scores align the two sources on `(row_id, question_name)`. If only one question
is shared, it can be inferred. When multiple questions are shared, choose one
with `--question`; unrelated label spaces are not pooled.

## Scores

`summary.per_class` contains each observed class's reference support, predicted
support, TP/FP/FN/TN, precision, recall, F1, and `undefined_metrics`.
The class universe is the union of reference and candidate labels among matched
rows. A class predicted but never present in the reference has support zero.

- Precision = TP / (TP + FP).
- Recall = TP / (TP + FN).
- F1 = 2 TP / (2 TP + FP + FN).

F1 is zero when there are errors but no true positives, including when precision
and recall are both zero. It is undefined only when its own denominator is zero.

`summary.averages` contains:

- `macro`: equal weight for each included class;
- `weighted`: weight by reference support;
- `micro`: pooled counts across all classes, equal to accuracy for this
  single-label classification setting.

The top-level precision/recall/F1 fields describe the chosen `--positive-label`.
For binary comparisons, omitting it preserves the historical lexicographic
default and emits a warning. For multiclass comparisons, use the per-class and
average scores, or name a positive class for a one-vs-rest summary.

## Undefined scores

`--zero-division` accepts:

| Value | Behavior |
|---|---|
| `null` (default) | Undefined scores are JSON null and blank in CSV. Averages exclude null scores separately for each metric. |
| `0` | Replace undefined scores with zero and include them in averages. |
| `1` | Replace undefined scores with one and include them in averages. |

`undefined_metrics` always records which denominators were zero, independent of
the replacement policy. Macro and weighted summaries expose `defined_classes`
and `included_support` per metric. Weighted averages renormalize over the support
of included classes when null scores are excluded. The chosen policy and warnings
are saved with the metrics and shown in reports.

## Evaluation coverage

Accuracy and F1 use overlapping labels only. The response's `coverage` records
reference/candidate totals, compared labels, unmatched counts, and the fraction
of each source evaluated. Missing predictions do not become a synthetic class or
silently count as evaluated rows. Any unmatched rows produce a warning, even if
accuracy on the matched subset is 100%.

The audit directory contains `summary.json`, `per_class.csv`, `confusion.csv`,
`unmatched.csv`, and disagreement examples when present. An empty comparison fails
without creating metric artifacts. Report context and package HTML/Markdown
reports include the richer scores and evaluation coverage.
