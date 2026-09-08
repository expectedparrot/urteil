# Exporting labeled data

```bash
labeling export --final-label-source full_run
```

When `labeling.yaml` exists, export joins labels onto `dataset.path` using
`dataset.id_column`. It preserves source column names, string values, row order,
and all source rows. For a sample run, unlabeled rows remain with blank label
cells. A custom source ID column keeps its original name; export does not rename
it to `row_id` or replace an unrelated source column named `row_id`.

One selected source produces columns such as `label_topic`. Without
`--final-label-source`, each source gets its own columns, such as
`label_topic_alice` and `label_topic_bob`.

## Coverage

The response and export manifest include `coverage`:

- `rows_complete`, `rows_partial`, `rows_unlabeled`, and `rows_labeled`;
- `labels_present`, `labels_expected`, and `label_coverage`;
- per-column source/question identities, present/missing counts, and fractions.

`artifacts.coverage` points to an audited CSV with one record per exported row,
its status, and the JSON-encoded list of missing label columns.
`artifacts.coverage_summary` points to the complete JSON summary. Report context
includes the latest export's coverage.

For sources whose questions overlap the current spec, expected coverage includes
all configured questions, even when a question has no answers. Other imported
sources use their observed question names. Coverage measures stored answer
presence: intentionally skipped questions count as absent, while a stored empty
string counts as present. Consult the rubric before interpreting absence as a
failure.

## Conflicts and historical data

Source IDs must be unique and nonblank. Unknown label IDs are errors rather than
silently dropped rows. Labels recorded against a different dataset fingerprint
cannot be joined to modified source data; restore the matching dataset or export
the historical label table with `--labels-only`.

Generated columns cannot overwrite source columns or collide with one another.
Use a different prefix when the source already contains `label_topic`:

```bash
labeling export --final-label-source full_run --label-prefix model_
```

For intentionally exporting only the label table:

```bash
labeling export --final-label-source full_run --labels-only --output labels.csv
```

Without a spec, imports-only projects retain this labels-only behavior. Coverage
then has `scope: labeled_ids`; it cannot measure rows absent from the label store.

Existing outputs require a new `--output` or explicit `--replace-output`.
The source dataset, spec, and audit store remain protected destinations.
