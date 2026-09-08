# SMS model comparison

GPT-4.1 matched 95 of 100 UCI reference labels, compared with 91 for GPT-4o mini.
It corrected four of the earlier model's errors and introduced no new errors
on this subset. Both models disagreed with the reference on five messages.

| Measure | Keywords | GPT-4o mini | GPT-4.1 |
| --- | ---: | ---: | ---: |
| Accuracy | 70% | 91% | 95% |
| Macro F1 | 0.682 | 0.910 | 0.950 |
| Spam precision | 88.5% | 86.0% | 92.5% |
| Spam recall | 46% | 98% | 98% |
| Spam F1 | 0.605 | 0.916 | 0.951 |
| False spam flags | 3 | 8 | 4 |
| Missed spam | 27 | 1 | 1 |
| Reported model cost | $0 | $0.0033 | $0.0428 |

The comparison held the 100 messages, binary prompt, and temperature (0)
constant. Human reference labels were excluded from scenarios. Both runs used
a 20-message pilot with seed 1729 followed by the remaining 80 messages; pilot
labels were reused. GPT-4.1 matched all 20 pilot labels. All results passed
originating-plan verification and both exports have complete coverage.

GPT-4.1 correctly recognized a riddle, a conversational fragment, a personal
message, and a chain-message game that GPT-4o mini flagged as spam. The five
shared disagreements show why model agreement alone is insufficient for
validation: the models agreed on 96 messages, including five reference errors.
Some remaining cases need sender or conversation context that the dataset does
not supply. Reference labels were preserved.

This is a small, balanced, public acceptance example. It does not establish
deployment accuracy or general model superiority, and the messages may have
appeared in model training data. A next experiment should freeze any revised
rubric before evaluating a fresh subset.

## Outputs

- [GPT-4.1 labeled dataset](project/data/cooked/gpt41_labeled_results.csv)
- [All 100 paired predictions and GPT-4.1 explanations](project/data/cooked/model_comparison.csv)
- [Nine rows requiring review across either model](project/data/cooked/model_comparison_review.csv)
- [GPT-4.1 classification metrics](project/.labeling/metrics/classification_20260908T015137Z/summary.json)
- [GPT-4.1 normalized source provenance](project/.labeling/runs/run_20260908T015137Z_full/manifest.json)

The normalized GPT-4.1 source is `gpt41`; the earlier source is `gpt4o_mini`.
Generated data and audit records remain local in ignored `project/` files.

Execution date: September 8, 2026 (UTC). Expected Parrot job IDs:

- Pilot: `ccb9bd4e-79ca-42ee-a69c-b2a89250ca32` ($0.0084 reported).
- Remaining 80: `007c9114-95e3-4efa-8265-7905c86fdf1d` ($0.0344 reported).

Summed token-cost metadata is $0.042956; reported job costs total $0.0428.
No interview exceptions were reported. See the
[earlier run](LLM_RESULTS.md) and [dataset attribution](README.md).
