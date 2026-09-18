# The mathematical manual

The expanded manual includes the LLM annotation literature, independent human
validation, descriptive prompt sensitivity, and a derivation of the finite-frame
generalized difference estimator with uncertainty. A retrospective arithmetic
example uses saved corpus references and is explicitly distinguished from fresh
human validation. Operational guidance is in `urteil docs show validation`.

The latest chapters include an executed four-prompt SMS study and a synthetic
simulation study of estimator bias, precision, and interval coverage. Builds
recompute prompt metrics from saved labels and render plots from saved Monte
Carlo summaries; they do not rerun model calls or the simulation. Use
`urteil simulate --output-dir new-study` to regenerate the simulation itself.

*From Messages to Measurements: The Mathematics of LLM-Assisted Labeling*
connects measurement definitions, coverage, confusion matrices, sampling,
agreement, uncertainty, and error costs to Urteil's workflow.

```bash
urteil docs manual --output-dir urteil-book --pdf
```

The directory must be new. Omit `--pdf` to export sources and calculations
without installing TeX. The command works outside a Urteil project and
preserves the current project and audit store.

PDF compilation needs `pdflatex`, Latin Modern, PGFPlots, and the standard LaTeX
packages used by the bundled sources (including `xurl`). For example, TeX Live's
latex-extra, pictures, and recommended-font collections plus `lmodern` provide
these dependencies on Ubuntu. TeX is optional, not a Python runtime dependency.
Compilation disables shell escape.

The build is offline and never executes `ep` or model calls. It recomputes tables
from packaged, observed labels for the 100-message UCI SMS example: a keyword
rule, GPT-4o mini, GPT-4.1, and GPT-5. The snapshot contains stable IDs, reference
labels, predictions, and provenance hashes. Message text, credentials, and the
full original audit store are not bundled. The source dataset's CC BY 4.0
attribution is retained.

Artifacts include editable `.tex` files, `manual.pdf` when requested,
`sms_labels.csv`, `sms_provenance.json`, `calculations.json`, generated tables
and a prevalence plot, and `build-manifest.json` with versions and file hashes.
Rebuilding replays arithmetic over saved predictions; reproducing inference
requires the original data, execution plans, and a separately authorized `ep`
run. PDFs may differ in metadata and rendering across TeX installations.

Classification tables use the same scoring function as `metrics classification`.
Kappa, Wilson recall intervals, and exact paired McNemar calculations are
manual teaching helpers, not general-purpose metrics CLI commands. Population
weighting, bootstrap, and probability calibration are explained mathematically
but not implemented as CLI options. The balanced public example is not a
deployment benchmark; the manual states the assumptions needed for inference.

## Companion scoring manual

Rudin's manual is maintained by Urteil as a separate companion book. It covers
rubric design, answer points, integer fitting, threshold selection, held-out
assessment, EDSL exports, and the connection to recorded labeling sources.

```bash
urteil scoring docs manual --output-dir scoring-book --without-fit --pdf
```

For the complete fitted study, install `urteil[manual]` and omit
`--without-fit`. Both builds are offline; TeX is needed only for `--pdf`. The
Urteil repository's `docs/scoring-manual.pdf` is the fitted edition. Use
`urteil docs show scoring` for operational instructions and the migration map.
