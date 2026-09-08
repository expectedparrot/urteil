# SMS spam LLM acceptance run

GPT-4o mini labeled all 100 messages on September 8, 2026 (UTC), matching 91
of the UCI reference labels. The fixed keyword baseline matched 70.

| Measure | Keyword baseline | GPT-4o mini |
| --- | ---: | ---: |
| Accuracy | 70.0% | 91.0% |
| Macro F1 | 0.682 | 0.910 |
| Spam precision | 88.5% | 86.0% |
| Spam recall | 46.0% | 98.0% |
| Spam F1 | 0.605 | 0.916 |
| Legitimate messages flagged as spam | 3 / 50 | 8 / 50 |
| Spam messages missed | 27 / 50 | 1 / 50 |

The model substantially improved spam recall, while flagging more legitimate
messages. Several disagreements concern informal personal messages, jokes, or
notifications. The model's pilot explanations treated missing context as
evidence of spam. A future rubric could distinguish those cases explicitly;
evaluate any revision on a fresh subset. Reference labels remain unchanged.

The dataset is a balanced public workflow example, not a deployment benchmark.
Its published contents may have appeared in model training data. See the
[example README](README.md) for dataset attribution and preparation details.

## Execution and verification

- Model: `openai:gpt-4o-mini`, temperature 0. Responses identify the model as
  `gpt-4o-mini-2024-07-18`.
- Prompt: "Is this SMS unsolicited promotional spam or a legitimate
  personal/service message (ham)?" followed by the message text. Options:
  `ham`, `spam`. Reference labels were excluded from model scenarios.
- Pilot: 20 randomly selected messages, seed 1729; 18 reference matches.
- Completion: 80 remaining messages with the same model and prompt. The
  pilot's 20 labels were reused, without rerunning those messages.
- Both runs completed with no interview exceptions and passed Labeling's
  originating-plan verification. The combined label source is `gpt4o_mini`.
- Expected Parrot reported $0.0006 for the pilot and $0.0027 for the remaining
  messages, totaling $0.0033. Summed token-cost metadata is $0.0033531;
  the job-status amounts are rounded.
- Export verification confirmed 100 unique IDs, complete label coverage, and
  preserved source columns and row order.

Remote job IDs:

- Pilot: `0eae1482-98ef-4d6e-bc4a-ce108906903b`
- Remaining messages: `d9a65073-4ef1-48a8-8b29-a11cf7600f0f`

## Local artifacts

These generated files remain in the ignored `project/` directory:

- [All 100 labels](project/data/cooked/llm_labeled_results.csv)
- [Nine disagreements, including raw model explanations](project/data/cooked/llm_disagreements.csv)
- [Classification metrics](project/.labeling/metrics/classification_20260908T013843Z/summary.json)
- [Combined source provenance](project/.labeling/runs/run_20260908T013842Z_full/manifest.json)
- [Bounded report context](project/.labeling/report_contexts/context_20260908T013844Z.json)

The joined export contains `message_id`, `text`, `gold_label`, and `label_spam`.
The raw `.ep` results, immutable job plans, and normalized labels are retained
locally for inspection and reproduction.
