from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .core import (
    LabelingError,
    append_event,
    check_output_path,
    ensure_store,
    labeling_dir,
    load_spec,
    now_id,
    project_root,
    read_csv_rows,
    read_json,
    rel,
    sha256_file,
    spec_dataset_path,
    unique_path,
    update_latest,
    write_csv_rows,
    write_json,
)
from .sources import label_source_catalog, load_all_normalized_labels


def command_export(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    labels = load_all_normalized_labels(root)
    final_source = args.final_label_source
    if final_source:
        selected = [row for row in labels if row.get("rater_id") == final_source]
        if not selected:
            raise LabelingError(
                "unknown_label_source",
                f"No labels exist for source {final_source!r}.",
                hint="Run `labeling status` to inspect available sources.",
                details={"available_label_sources": label_source_catalog(root, labels)},
            )
        labels = selected
    if not labels:
        raise LabelingError(
            "no_labels_to_export",
            "No normalized labels are available to export.",
            hint="Record a Results.ep run or import a label source first.",
        )
    warnings = []
    dataset_info = None
    spec = None
    joined = not args.labels_only and (root / "labeling.yaml").exists()
    if joined:
        spec = load_spec(root)
        dataset_path = spec_dataset_path(root, spec)
        if not dataset_path.is_file():
            raise LabelingError("missing_dataset", "The source dataset is missing; restore it or request --labels-only.")
        original_fields, original_rows = read_csv_rows(dataset_path)
        id_column = spec.get("dataset", {}).get("id_column")
        if not id_column or id_column not in original_fields:
            raise LabelingError("missing_id_column", "Joined export requires dataset.id_column to name an existing column.")
        ids = [row.get(id_column, "") for row in original_rows]
        if any(not rid or not rid.strip() for rid in ids):
            raise LabelingError("blank_row_id", "Source dataset IDs must not be blank.")
        if len(ids) != len(set(ids)):
            raise LabelingError("duplicate_row_id", "Source dataset IDs must be unique for a joined export.")
        if len(original_fields) != len(set(original_fields)):
            raise LabelingError("duplicate_column", "Source dataset column names must be unique.")
        unknown = sorted({row["row_id"] for row in labels} - set(ids))
        if unknown:
            raise LabelingError("unknown_export_row_ids", "Selected labels include IDs outside the source dataset.",
                                hint="Choose the matching dataset/source, or use --labels-only to export without a join.",
                                details={"unknown_count": len(unknown), "examples": unknown[:20]})
        dataset_hash = sha256_file(dataset_path)
        for run_id in {row.get("run_id") for row in labels if row.get("run_id")}:
            manifest_path = labeling_dir(root) / "runs" / run_id / "manifest.json"
            if manifest_path.exists():
                contract = read_json(manifest_path).get("contract") or {}
                if contract.get("dataset_sha256") and contract["dataset_sha256"] != dataset_hash:
                    raise LabelingError("stale_export_dataset", "Recorded labels belong to a different dataset snapshot.",
                                        hint="Restore that snapshot, or use --labels-only to export historical labels.")
        dataset_info = {"path": rel(dataset_path, root), "sha256": dataset_hash, "id_column": id_column}
    else:
        id_column = "row_id"
        original_fields = [id_column]
        ids = sorted({row["row_id"] for row in labels})
        original_rows = [{id_column: rid} for rid in ids]
        warnings.append("Labels-only export: coverage is measured over labeled IDs, not the original dataset.")

    questions_by_source = defaultdict(set)
    for row in labels:
        questions_by_source[row["rater_id"]].add(row["question_name"])
    spec_questions = {q["name"] for q in (spec or {}).get("questions", [])}
    for questions in questions_by_source.values():
        if questions & spec_questions:
            questions.update(spec_questions)
    column_map = {}
    for source, questions in sorted(questions_by_source.items()):
        for question in sorted(questions):
            column = f"{args.label_prefix}{question}" if final_source else f"{args.label_prefix}{question}_{source}"
            if column in original_fields or column in column_map:
                raise LabelingError("export_column_collision", f"Label column {column!r} would overwrite another column.",
                                    hint="Use a different --label-prefix or select one --final-label-source.")
            column_map[column] = (source, question)
    values = {(row["row_id"], row["rater_id"], row["question_name"]): row["label_value"] for row in labels}
    rows = []
    row_coverage = []
    present_counts = Counter()
    for original in original_rows:
        rid = original[id_column]
        row = dict(original)
        missing = []
        for column, (source, question) in column_map.items():
            key = (rid, source, question)
            row[column] = values.get(key, "")
            if key in values:
                present_counts[column] += 1
            else:
                missing.append(column)
        present = len(column_map) - len(missing)
        status = "complete" if not missing else "partial" if present else "unlabeled"
        row_coverage.append({"row_id": rid, "status": status, "labels_present": present,
                             "labels_expected": len(column_map), "missing_columns": json.dumps(missing)})
        rows.append(row)
    fields = original_fields + list(column_map)
    statuses = Counter(row["status"] for row in row_coverage)
    expected = len(rows) * len(column_map)
    present = sum(present_counts.values())
    coverage = {
        "scope": "dataset" if joined else "labeled_ids", "rows_total": len(rows),
        "rows_complete": statuses["complete"], "rows_partial": statuses["partial"], "rows_unlabeled": statuses["unlabeled"],
        "rows_labeled": len(rows) - statuses["unlabeled"], "labels_present": present, "labels_expected": expected,
        "label_coverage": present / expected if expected else None,
        "columns": [{"column": column, "source": source, "question": question,
                     "present": present_counts[column], "missing": len(rows) - present_counts[column],
                     "coverage": present_counts[column] / len(rows) if rows else None}
                    for column, (source, question) in column_map.items()],
    }
    if coverage["rows_partial"] or coverage["rows_unlabeled"]:
        warnings.append(f"Export includes {coverage['rows_partial']} partially labeled and {coverage['rows_unlabeled']} unlabeled rows; inspect the coverage artifact.")
    output = Path(args.output)
    if not output.is_absolute():
        output = root / output
    check_output_path(root, output, args.replace_output)
    write_csv_rows(output, fields, rows)
    ts = now_id()
    export_dir = unique_path(labeling_dir(root) / "exports" / f"export_{ts}")
    export_dir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(output, export_dir / output.name)
    write_csv_rows(export_dir / "coverage.csv", ["row_id", "status", "labels_present", "labels_expected", "missing_columns"], row_coverage)
    write_json(export_dir / "coverage.json", coverage)
    manifest = {"id": export_dir.name, "output": rel(output, root), "rows": len(rows), "final_label_source": final_source,
                "joined_dataset": joined, "dataset": dataset_info, "coverage": coverage, "output_sha256": sha256_file(output)}
    write_json(export_dir / "manifest.json", manifest)
    update_latest(root, {"export": rel(export_dir, root)})
    append_event(root, {"command": "export", "export": rel(export_dir, root)})
    return {
        "ok": True,
        "command": "export",
        "project_root": str(root),
        "created": [rel(output, root), rel(export_dir, root)],
        "artifacts": {"output": rel(output, root), "export": rel(export_dir, root), "coverage": rel(export_dir / "coverage.csv", root), "coverage_summary": rel(export_dir / "coverage.json", root)},
        "rows": len(rows),
        "warnings": warnings,
        "joined_dataset": joined,
        "coverage": coverage,
        "next": [{"command": "labeling report context", "reason": "Create bounded report evidence."}],
    }
