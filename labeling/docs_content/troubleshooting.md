# Troubleshooting

Common errors, their codes, and recovery commands.

---

## Error Format

All errors are emitted as JSON:

```json
{
  "ok": false,
  "command": "validate",
  "errors": [{"code": "missing_spec", "message": "labeling.yaml does not exist.", "hint": "Run `labeling init <dir> --csv data.csv` first."}],
  "warnings": []
}
```

Read `errors[0].hint` for the recovery command.

---

## Error Reference

### `missing_spec`

`labeling.yaml` does not exist in the current directory or any parent.

**Fix:** Run `labeling init <dir> --csv path/to/data.csv` to create the project.

---

### `missing_csv`

The CSV path passed to `labeling init` does not exist.

**Fix:** Check the path. Use an absolute path or a path relative to your current directory.

---

### `missing_dataset_path`

`dataset.path` is not set in `labeling.yaml`.

**Fix:** Edit `labeling.yaml` and set `dataset.path` to your CSV file path (relative to the project root).

---

### `missing_dataset`

The CSV file referenced by `dataset.path` in `labeling.yaml` does not exist.

**Fix:** Check that `dataset.path` points to the correct file. If you moved the CSV, update the path in `labeling.yaml` and run `labeling validate`.

---

### `unknown_id_column`

`dataset.id_column` names a column that does not exist in the CSV.

**Fix:** Run `labeling inspect` to see the available columns, then update `dataset.id_column` in `labeling.yaml`.

---

### `unknown_column`

A column listed in `dataset.columns_used` does not exist in the CSV.

**Fix:** Run `labeling inspect` to see available columns, update `columns_used` in `labeling.yaml`.

---

### `unknown_question_field`

A field listed in a question's `fields` list does not exist in the CSV.

**Fix:** Check the column name against `labeling inspect` output. Update the question's `fields` list in `labeling.yaml`.

---

### `missing_question_fields`

A question has no `fields` listed.

**Fix:** Add at least one column to the question's `fields` list in `labeling.yaml`.

---

### `duplicate_question_name`

Two questions have the same `name`.

**Fix:** Rename one question in `labeling.yaml`. Question names must be unique and valid Python identifiers.

---

### `unsupported_question_type`

A question has an unrecognized `type`.

**Fix:** Use one of: `yes_no`, `multiple_choice`, `list`, `free_text`, `number`.

---

### `missing_options`

A `multiple_choice` question has no `options` list.

**Fix:** Add an `options` list to the question in `labeling.yaml`.

---

### `would_overwrite`

`labeling generate` found a hand-edited generated file and refused to overwrite it.

**Fix:** Either restore the file to its generated state, or pass `--replace-generated` to force overwrite (this discards your edits).

---

### `missing_results`

A results file passed to `labeling record run --results` does not exist.

**Fix:** Check that the results path is correct and the run completed successfully. The path should be relative to the project root or absolute.

---

### `missing_run`

No run target was provided and no latest run exists.

**Fix:** Run `labeling record run --kind sample --results data/results.sample.ep` to register a run first, or pass an explicit run directory path.

---

### `missing_labels`

A labels file passed to `labeling labels import` does not exist.

**Fix:** Check the file path. Use `labeling preview latest --output data/cooked/preview.csv` to export results if you haven't exported them yet.

---

### `unknown_label_column`

A column specified in `--label-columns` does not exist in the import CSV.

**Fix:** Run without `--label-columns` first (or check the column names with `labeling inspect --csv <file>`), then specify the correct column names.

---

### `missing_gold`

A gold label file passed to `labeling gold import` does not exist.

**Fix:** Check the file path.

---

### `missing_label_columns`

`labeling gold import` found no label columns to import.

**Fix:** Pass `--label-columns <column_name>` or `--label-columns <csv_col>:<question_name>` to specify which columns contain gold labels.

---

### `missing_ids_args`

`labeling sample --strategy ids` requires `--ids-from` and `--id-column`.

**Fix:** Pass both `--ids-from path/to/ids.csv --id-column <column>`.

---

### `missing_sample`

`labeling plan sample` found no sample and no `--sample` argument.

**Fix:** Run `labeling sample --n 20` first, then `labeling plan sample --latest`.

---

### `missing_rule`

A named rule does not exist.

**Fix:** Run `labeling rule list` to see available rules. Create one with `labeling rule create <name> --field <col> --terms <terms> --question <q>`.

---

### `not_implemented`

The requested operation is not yet implemented.

**Fix:** Check the command reference with `labeling docs show workflow` for alternatives.

---

### `internal_error`

An unexpected exception occurred.

**Fix:** Check your `labeling.yaml` for malformed YAML. If the error persists, report it with the full JSON output.

---

## Warnings vs Errors

Warnings appear in the `"warnings"` array but do not cause `"ok": false`. They indicate potential issues:

- **Likely label columns detected** — columns like `label`, `gold`, `target` were found in the dataset. These are excluded from generated prompts by default.
- **No id column was provided** — results may be harder to trace back to source rows.
- **`empty_metric_comparison`** — no row/question keys overlap. The command exits
  nonzero, creates no metric artifact, and reports available sources, questions,
  coverage, and a corrected command when one is unambiguous.

---

## Metrics Returns n=0

The most common cause is a question name mismatch between the reference and candidate raters. The warning message will list the question names each rater has. Example:

```
"No labels overlap for the requested reference, candidate, and question; no metric artifact was created."
```

**Fix:** Re-import with a consistent question name, or pass `--question <name>` that both raters share.

---

## Next Steps

- `labeling docs show workflow` — phase guide
- `labeling docs show data-model` — file format reference
