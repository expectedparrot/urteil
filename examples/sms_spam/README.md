# SMS spam acceptance example

The completed [LLM acceptance run](LLM_RESULTS.md) labeled all 100 messages with
GPT-4o mini, achieving 91% reference agreement at a reported cost of $0.0033.
The subsequent [controlled model comparison](MODEL_COMPARISON.md) reached 95%
with GPT-4.1 using the same messages and prompt.
Adding [GPT-5](GPT5_RESULTS.md) reached 98% at a reported cost of $0.1847,
with all three models available in a paired comparison CSV.

This example uses existing reference labels from the
[UCI SMS Spam Collection](https://archive.ics.uci.edu/dataset/228/sms+spam+collection).
The pinned archive contains 5,574 messages: 4,827 ham and 747 spam. The collection
combines manually collected spam and legitimate messages from public research
corpora; its composition is described on the UCI page.

Attribution: Almeida, T. & Hidalgo, J. (2011). *SMS Spam Collection*.
UCI Machine Learning Repository. [DOI: 10.24432/C5CC84](https://doi.org/10.24432/C5CC84).
UCI lists the dataset under CC BY 4.0. Downloaded text is kept in ignored local
files; the preparation script records the source checksum and selection IDs.

Run these commands with the current Labeling package installed, from this
example directory:

```bash
python prepare.py
labeling init project --csv data/sms100.csv --id-column message_id --columns-used text
cp spec.example.yaml project/labeling.yaml
cd project
labeling validate
labeling next
labeling gold import ../data/sms100.csv --id-column message_id --label-columns gold_label:spam --name human_gold
labeling next
labeling rule create keywords --field text --terms free,prize,claim,winner --question spam --positive-label spam --negative-label ham
labeling rule apply keywords
labeling next
labeling metrics classification --reference human_gold --candidate keywords --question spam --positive-label spam --zero-division 0
labeling next
labeling export --final-label-source keywords
labeling next
labeling report context
```

The default subset has 50 messages from each class, chosen with seed 1729. It
exercises the workflow; its class balance and published contents make it unsuitable
for estimating natural spam prevalence or deployment accuracy. This baseline
uses a fixed keyword rule, with no model inference or model charges.

The export retains `message_id`, `text`, and `gold_label`, then appends
`label_spam`. Its audit directory contains per-row and per-column coverage.
Metrics include per-class scores, macro/micro/weighted summaries, and unmatched
IDs. Repeat applications receive distinct source IDs; use the returned source.

For an LLM pilot, choose an explicit model in `labeling.yaml`, then generate,
sample, and plan. Only `text` is prompt-visible; `gold_label` is excluded. Inspect
the returned jobs and obtain cost approval before executing `ep`. Record using
the exact plan's `record_after.argv`. A full run requires separate approval.

`prepare.py --archive /path/to/official.zip` reuses a downloaded archive offline.
Use a different `--output` and `--per-class` to create additional subsets.
