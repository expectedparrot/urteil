# Rubrics and scorecards

Rudin's complete scoring functionality now lives in `urteil scoring` and the
`urteil.scoring` Python package. Existing rubric and scorecard JSON files remain
usable. Replace the command prefix `rudin` with `urteil scoring`.

## Create a codebook and scoring rule

```bash
urteil scoring rubric create "investment ideas" --outcome prioritize --output rubric.json
urteil scoring question add rubric.json traction --text "How strong is the evidence of traction?" --kind linear_scale --min-value 0 --max-value 4 --label '0=None' --label '4=Compelling' --example '0=0::No paying customers' --example '4=4::Repeat paid usage with strong retention'
urteil scoring threshold add rubric.json prioritize --minimum-score 6
urteil scoring scorecard create rubric.json --weight traction=2 --output scorecard.json
```

All four criterion types are supported: yes/no, linear scale, multiple choice,
and checkbox. Add structured anchors with `criterion example add`. Scorecards
support an integer intercept, integer weights, answer-specific point maps
(`--point criterion.answer=points`), and inclusive minimum-score thresholds.
An answer map takes precedence over a weight on the same criterion. Checkbox
point maps sum over selected answers. Below every threshold, the category is
`negative`; without thresholds it is always `negative`.

Anchors describe how to interpret answers. They do not automatically become a
scorecard's weights or point maps; declare that arithmetic explicitly.

## Collect criterion ratings with Urteil

Start from a CSV with a stable ID and an item description, such as `id,memo`:

```bash
urteil init study --csv ideas.csv --id-column id --columns-used memo --copy-csv
cd study
urteil scoring configure ../rubric.json --fields memo
urteil validate
urteil generate
urteil sample --n 10
urteil plan sample --latest
```

`configure` replaces the project's question list with the codebook's criteria.
It preserves the previous specification snapshot, embeds the complete rubric,
and includes option meanings, scale labels, and scoring anchors in prompts.
Selected fields must exist and already be included in `dataset.columns_used`.
Model settings stay in `urteil.yaml`. Codebook yes/no ratings use numeric 0/1;
checkbox questions retain their constrained option sets.

Inspect the plan, execute its returned `ep run` command, and register the native
Results with the returned `urteil record run` command. Urteil never executes
model inference itself. Review the sample and follow the existing full-run,
quality-check, and human-validation workflows. Editing the original rubric file
does not silently change an existing study: rerun `configure` to adopt a revision.

## Score saved labels without inference

Use an exact source ID returned by `record run`, `labels import`, or aggregation:

```bash
urteil scoring apply ../scorecard.json --source sample_run --output scores.csv
```

This writes a CSV of item scores and classifications plus an immutable bundle in
`.urteil/scores/`: the scorecard, source labels, per-item criterion contributions,
and a manifest containing hashes. `status`, `next`, and `report context` expose
these scoring records. Each application creates a new record. A changed weight
or threshold can be applied to the same labels without inference.

Every scored item must have a valid rating for every weighted or point-mapped
criterion. Missing or out-of-range ratings fail instead of becoming zero. For
runs with a verified codebook, changed criterion definitions also fail. Imported
or aggregated sources without a verified codebook are explicitly identified in
warnings; confirm they use the intended definitions. Scores cover the items in
the chosen source, which may be only a sample, not the whole dataset.

Standalone `score SCORECARD ANSWERS.json` retains Rudin's permissive coercion for
backward compatibility, including missing answers defaulting to zero. Prefer
`apply` for validated study ratings. Generated files are protected from accidental
overwrite; choose a new path (or `apply --replace-output` for a reviewed CSV).

## Complete command migration

Every original command remains available under `urteil scoring`:

| Commands | Functionality |
|---|---|
| `rubric create`, `rubric show`, `draft` | Incremental or starter rubrics; `draft --humanize-output` exports the rubric-owner elicitation payload |
| `question add`, `criterion example add`, `threshold add` | Criteria, anchors, and decision bands |
| `scorecard create`, `fit` | Manual rules or learned small integer weights |
| `score`, `present`, `visualize` | Local scoring, Markdown rule explanation, and SVG weights/distributions/correlations |
| `export-survey`, `export-scenarios`, `export-job` | EDSL surveys, scenarios, and scoring-job scaffolds |
| `example startup-investment` | Reproducible synthetic training data and rubric |
| `docs manual` | Executed grant and investment examples, held-out evaluation, LaTeX sources, optional PDF |
| `version`, `--version` | Package version |

`export-survey` supports `spec`, `edsl-py`, `edsl-json`, and native Git-backed
`ep` output. The `--mode scoring|respondent` flag controls the `ep` export:
scoring reads already-coded scenario fields; respondent asks the rubric questions
first. Other formats retain respondent-style behavior. Native surveys preserve
`rudin_score` and `rudin_classification` question names for compatibility. Plain
JSON exports remain available through `--format edsl-json`. `export-job` preserves
the compute-only Python/JSON scaffold; constructing it does not execute the job.
Its optional generated Python entry point performs only local arithmetic.

Python imports move from `rudin` to `urteil.scoring`, for example:

```python
from urteil.scoring import Rubric, Scorecard, score_answers
from urteil.scoring.export import build_edsl_survey
```

Install optional fitting dependencies with `pip install 'urteil[modeling]'`.
`fit --backend auto` tries SLIM via imodels, then falls back to L1 logistic regression
and rounded/rescaled coefficients. Historical fitting semantics are preserved;
training accuracy is not a held-out assessment of the resulting integer rule.
The worked manual explicitly evaluates saved rules on held-out data:

```bash
urteil scoring docs manual --output-dir scoring-book --without-fit
# With scikit-learn and pdflatex installed:
urteil scoring docs manual --output-dir scoring-book-full --pdf
```

Rudin 0.2 is a deprecated compatibility package that delegates to Urteil. It
keeps the `rudin` command's legacy `status/data` JSON envelope and warns on stderr.
Canonical Urteil commands use Urteil's `ok` envelope. The compatibility
package requires urteil 0.2 or later; release Urteil first.
