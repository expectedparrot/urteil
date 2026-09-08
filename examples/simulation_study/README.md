# Finite-population simulation study

Correction removes design bias under the stated sampling assumptions, but it
does not always improve precision. This study makes that tradeoff visible using
known synthetic reference labels, with no model execution or human annotation.

Reproduce it in a new directory:

```bash
python -m labeling simulate --output-dir simulation-replay --replicates 1000
```

The [saved design](results/design.json) fixes six populations of 1,000 items and
uses seven validation sample sizes, with 1,000 SRS draws per cell. Human-only and
corrected estimators share each draw. The [summary](results/summary.csv) contains
126 method/scenario/sample-size rows, including Monte Carlo standard errors;
[frames.csv](results/frames.csv) contains every synthetic reference and prediction.
The [manifest](results/manifest.json) records hashes and source versions.

Standalone vector figures: [estimation error](figures/precision.pdf) and
[normal-interval coverage and availability](figures/normal_intervals.pdf).
SVG versions are also provided. With matplotlib installed, recreate them using
`python examples/simulation_study/plot.py --output-dir new-figures`.

At a validation sample size of 100:

| Scenario | Classifier accuracy | True share | Model share | Human-only RMSE | Corrected RMSE |
|---|---:|---:|---:|---:|---:|
| Balanced, good | 95.0% | 50.0% | 50.0% | 0.0471 | 0.0213 |
| Excess false positives | 91.0% | 50.0% | 57.0% | 0.0485 | 0.0285 |
| Excess false negatives | 84.0% | 50.0% | 36.0% | 0.0467 | 0.0347 |
| Rare class, false positives | 91.9% | 5.0% | 12.1% | 0.0205 | 0.0273 |
| Uninformative | 50.0% | 50.0% | 50.0% | 0.0467 | 0.0655 |
| Perfect | 100.0% | 50.0% | 50.0% | 0.0489 | 0.0000 |

RMSE is measured in proportion units. The uncorrected bias is fixed across
validation draws: 7.1 percentage points in the rare-class case. The corrected
estimator is analytically design-unbiased in every case; its simulated rare-class
bias is 0.0002, with sampling variation summarized in the CSV. Its larger RMSE
than human-only sampling in that case reflects a larger residual variance.

Symmetric prediction errors can cancel in a mean: the uninformative model happens
to have the correct population share while classifying only half the items
correctly. This is a property of that constructed frame, not evidence that an
uninformative model is generally a reliable prevalence estimator.

Normal intervals are approximations. For example, the rare-class human-only
interval was available in 995 of 1,000 draws and covered the truth in 89.25% of
those draws. Reporting its coverage without availability would hide the five
withheld intervals. Zero-variance noncensus intervals are withheld consistently
for both human-only and corrected methods.

The bounded-residual Hoeffding intervals were much more conservative. They do
not adapt to the model's error variance, so their width need not improve with
prediction quality. The perfect model has exactly correct point estimates but
still receives a wide conservative interval until the census; the software cannot
infer population perfection merely from zero errors in a sample.

The finite-population variance formulas supply exact design benchmarks alongside
Monte Carlo summaries. Empirical coverage of 100% and a plug-in MCSE of zero do
not establish exact coverage. These are fixed synthetic populations, not evidence
about the quality of human reference judgments or a deployment setting.
