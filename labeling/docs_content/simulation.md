# Offline estimator simulation study

```bash
labeling simulate --output-dir simulation-study --replicates 1000
```

This command needs no project, human data, API key, or model execution. It writes
only to a new output directory outside `.labeling/`. Rerun with a new directory
to preserve earlier studies.

## Design

Default settings: population size 1,000; SRS validation sizes 10, 25, 50, 100, 250,
500, and 1,000; 1,000 replicates per scenario/sample-size cell; seed 1729;
95% nominal confidence. Each replicate uses the **same selected IDs** for the
human-only and corrected methods. A frame is randomized once and then held fixed.
This studies randomness in validation sampling, not repeated generation of a
superpopulation or stochastic changes to the predictor.

```bash
labeling simulate --output-dir smaller-study --population-size 200 \
  --sample-sizes 10,50,200 --replicates 500 --seed 42 --confidence 0.95
```

Six synthetic cases vary prevalence and class-conditional prediction errors:
balanced good predictions, excess false positives, excess false negatives, a rare
class with excess false positives, uninformative predictions, and perfect
predictions. The frame uses exact class/error counts rounded to integers. Inspect
realized counts and accuracy in `design.json`, especially for small populations.

## Comparators and uncertainty

- `model_only`: the full-frame prediction mean, with no human correction. It has
  zero variation across validation draws and may have substantial fixed bias.
  No confidence interval is invented for it.
- `human_only`: the sample reference mean. Its estimated variance is
  `(1-n/N) * s_y²/n`. Its conservative binary Hoeffding half-width is
  `sqrt(log(2/alpha)/(2n))`.
- `corrected`: the production generalized difference estimator from
  `labeling.inference.corrected_mean`, with its residual variance and intervals.

The conservative residual interval can be wider than the human-only interval:
the residual bound has range two, while a binary reference has range one. This
bound does not adapt to prediction quality. Useful predictions can still reduce
the estimator's variance and its approximate normal interval width.

Noncensus normal intervals with zero observed variance are withheld for both
methods. Report `normal_availability` together with
`normal_coverage_when_available`; coverage conditional on having an interval is
not unconditional 95% coverage. At a census, both reference-based methods have
zero sampling uncertainty.

## Outputs

- `frames.csv`: all synthetic row identities, known reference values, and predictions.
- `design.json`: parameters, realized scenario characteristics, and interpretation rules.
- `summary.csv`: method/scenario/sample-size cells with bias, bias Monte Carlo
  standard error (MCSE), RMSE, empirical SD, analytical design bias/SE, mean
  estimated SE, interval availability, coverage, coverage MCSE, and mean width.
- `manifest.json`: file hashes, Python version, and simulation/estimator source hashes.

Bias MCSE is sample SD of replicate errors divided by the square root of the
replicate count. Coverage MCSE uses the number of available intervals. An observed
coverage of 100% produces a plug-in MCSE of zero; it does not establish exact
population coverage. Analytical design bias and SE provide non-Monte Carlo checks
for this fixed-frame experiment.

The study illustrates that classifier accuracy does not determine prevalence
bias, correction can reduce bias while increasing variance, and small-sample
normal intervals can under-cover. Symmetric errors can also cancel in a population
mean despite poor individual predictions. These conclusions concern the declared
synthetic cases, not a deployment benchmark or human annotation validity.
