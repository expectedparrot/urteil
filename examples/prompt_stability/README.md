# Controlled SMS prompt-sensitivity experiment

Four variants of the same SMS classification task produced reference agreement
between 91% and 94%. All four agreed on 94 of 100 messages, including six labels
that disagreed with the existing UCI reference. Prompt agreement alone therefore
did not establish correctness in this experiment.

| Variant | Change from original | Reference agreement | Labels changed | Reported cost |
|---|---|---:|---:|---:|
| Original | Baseline | 91% | 0 | $0.0000 |
| Reworded | Equivalent question wording | 94% | 3 | $0.0030 |
| Directive | Equivalent instruction wording | 92% | 5 | $0.0028 |
| Reversed options | `spam, ham` instead of `ham, spam` | 91% | 2 | $0.0032 |

The reworded prompt corrected three original errors on this frame. Reversing
answer order changed two labels while leaving overall accuracy unchanged.
These observations do not establish that one prompt is universally better.

## Design and execution

The [frozen design](design.json) specifies GPT-4o mini, temperature zero, the same
100 messages and five pilot IDs for every variant, and the exact wording/options.
There were no prompt changes after inspecting results. Each five-message pilot
was inspected and approved for reuse before completing the remaining 95 rows.
Labeling created and recorded jobs; all execution went through `ep`.

The verifier reconstructs metadata from archived jobs and results, including
reused pilots. It confirms identical model parameters, agents, iterations, other
survey controls, and per-item input hashes. It checks actual evidence rather than
trusting the descriptions in this document. Semantic equivalence remains a
researcher judgment, and a provider alias cannot establish unchanged backend
internals.

The experimental model scenarios included only the message ID and text. Gold
labels were excluded. The data come from the earlier [SMS example](../sms_spam/README.md):
Almeida and Hidalgo's [UCI SMS Spam Collection](https://doi.org/10.24432/C5CC84),
distributed under CC BY 4.0. The portable snapshot retains original IDs and labels;
message text stays in ignored local files.

## Evidence and costs

- [All 100 paired labels](results/labels.csv)
- [Per-item stability diagnostics](results/items.csv)
- [Verified prompt and model metadata](results/verified_variants.json)
- [Metrics, provenance, and limitations](results/provenance.json)
- [Completed job status/cost receipts](results/job_statuses.json)
- [Execution job IDs](execution_jobs.json)

The eight jobs report **$0.0090 total**, with zero interview exceptions. These
amounts are rounded. Available token-cost metadata for the three changed prompts
sums to $0.0097251, so it should not be presented as identical to reported billing.

Default cache behavior was allowed. Exported Results omit per-answer cache
flags, so all 400 answers have **unknown cache status**, not zero cache hits.
The original jobs report zero cost and no token expenses, consistent with reuse,
but this does not identify individual cache hits. Cached outputs cannot count as
independent reruns. One answer per item/variant also does not separately estimate
stochastic response variation.

This is a small, balanced, public example, potentially present in model training
data. It is not a deployment benchmark or independently collected human validation.

## Replay

With this repository on `PYTHONPATH` or the current package installed, prepare each
variant in a **new** project directory:

```bash
python examples/prompt_stability/prepare.py --variant prompt_original --project new-prompt-study
```

The script never executes inference. Inspect the generated jobs, run the exact
returned `ep` command after cost approval, and use its matching `record_after`
command with `--label-source prompt_original_pilot`. Run `labeling next`, inspect
the preview, approve the reviewed sample, then plan the full run with
`--reuse-approved-sample`. After full-run approval, execute and record against that
plan with `--label-source prompt_original`. Repeat for the other three source
names in `design.json`, preserving every plan. The script refuses to replace an
existing prepared pilot.

After all four sources are recorded:

```bash
labeling metrics stability --question spam --sources prompt_original,prompt_reworded,prompt_directive,prompt_reversed
labeling next
labeling report context
```

`analyze.py` reproduces this run's portable snapshot from its ignored local project,
including the saved job receipts named by `execution_jobs.json`:

```bash
python examples/prompt_stability/analyze.py --output-dir prompt-analysis-replay
```

It uses the recorded sources directly and refuses to replace an existing analysis
directory. A newly executed study has new job IDs and requires its own receipt
index; the published index describes this completed experiment only.
