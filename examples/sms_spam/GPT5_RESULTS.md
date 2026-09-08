# GPT-5 SMS comparison

GPT-5 matched 98 of 100 UCI reference labels. It corrected three of GPT-4.1's
five reference disagreements and introduced no new errors on this subset.

| Measure | GPT-4o mini | GPT-4.1 | GPT-5 |
| --- | ---: | ---: | ---: |
| Accuracy | 91% | 95% | 98% |
| Macro F1 | 0.910 | 0.950 | 0.980 |
| Spam precision | 86.0% | 92.5% | 98.0% |
| Spam recall | 98% | 98% | 98% |
| False spam flags | 8 | 4 | 1 |
| Missed spam | 1 | 1 | 1 |
| Reported cost for 100 messages | $0.0033 | $0.0428 | $0.1847 |

All models saw the same messages and classification prompt, with reference
labels excluded. GPT-5 used the EDSL adapter's medium reasoning default and
temperature 1; the earlier models used temperature 0. The adapter raises its
completion limit to 5,000 tokens for GPT-5. This compares each model's runnable
configuration, rather than claiming identical sampling settings. OpenAI
documents GPT-5's configurable reasoning levels in its
[model reference](https://developers.openai.com/api/docs/models/gpt-5).

The 20-message pilot (seed 1729) matched all reference labels. The remaining
80 messages ran with the same GPT-5 configuration, and pilot labels were reused.
Both runs completed without interview exceptions and passed originating-plan
verification. The normalized source `gpt5` contains 100 labels. Export checks
confirmed unique IDs, complete coverage, and preserved source text and order.

## Remaining disagreements

All three models disagreed with the reference on the same two messages:

- `sms_00752`: a humorous observation about older women with tattoos. The
  reference is spam; all models chose ham.
- `sms_04730`: an INDYAROCKS contact notification mentioning free SMS and
  opt-out instructions. The reference is ham; all models chose spam.

The models were unanimous on 93 messages, including these two disagreements.
Consensus therefore does not eliminate the need for reference review. These
cases may depend on sender or conversation context unavailable in the text;
the original reference labels remain unchanged.

This small balanced public dataset is an acceptance example, not a deployment
benchmark. Its contents may have appeared in model training data. The observed
ranking is specific to this subset, prompt, and single run per model.

## Local outputs

- [GPT-5 labeled dataset](project/data/cooked/gpt5_labeled_results.csv)
- [All three models on all 100 messages](project/data/cooked/three_model_comparison.csv)
- [Two GPT-5 reference disagreements with model explanations](project/data/cooked/gpt5_disagreements.csv)
- [Review rows missed by any model](project/data/cooked/three_model_review.csv)
- [GPT-5 classification metrics](project/.labeling/metrics/classification_20260908T021035Z/summary.json)
- [GPT-5 source provenance](project/.labeling/runs/run_20260908T021034Z_full/manifest.json)

These generated files remain local in ignored `project/` files. The earlier
[GPT-4.1 comparison](MODEL_COMPARISON.md) and [dataset attribution](README.md)
remain available.

## Execution details

Run date: September 8, 2026 (UTC). Requested model: `openai:gpt-5`; responses
identify `gpt-5-2025-08-07`. No prompt revision was made after reviewing errors.

- Pilot job: `307e8711-5098-474e-9537-540c22cc6d11`, reported cost $0.0347.
- Remaining-80 job: `65599692-70d9-4457-8e96-5b3f1bb0f332`, reported cost $0.15.
- Total reported cost: $0.1847. Summed token-cost metadata: $0.1848725.
- Reasoning tokens reported across the 100 responses: 14,144.

The initial $0.093 server estimate excluded an explicit reasoning-token
allowance and was correctly treated as a lower bound.
