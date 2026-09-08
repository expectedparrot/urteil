from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from .core import LabelingError, labeling_dir, load_spec, read_csv_rows, rel
from .provenance import rater_identity

NORMALIZED_LABEL_FIELDS = [
    "row_id",
    "rater_id",
    "question_name",
    "label_value",
    "label_raw",
    "confidence",
    "rationale",
    "labeled_at",
    "source_file",
    "model",
    "run_id",
    "rater_key",
    "iteration",
]


def _available_source_ids(root: Path) -> set[str]:
    return {row.get("rater_id", "") for row in load_all_normalized_labels(root) if row.get("rater_id")}


def unique_source_id(root: Path, requested: str) -> str:
    existing = _available_source_ids(root)
    if requested not in existing:
        return requested
    for index in range(2, 1000):
        candidate = f"{requested}_{index}"
        if candidate not in existing:
            return candidate
    raise LabelingError("source_collision", f"Could not allocate a unique label source based on {requested!r}.")


def normalize_results_ep(root: Path, results_path: Path, run_id: str, source_id: str, *, results=None, spec=None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    try:
        from edsl import Results

        if results is None:
            results = Results.load(str(results_path))
    except Exception as exc:
        raise LabelingError(
            "invalid_results_ep",
            f"Could not load EDSL Results artifact: {results_path}",
            hint=str(exc),
        ) from exc

    spec = spec if spec is not None else load_spec(root)
    id_column = (spec.get("dataset") or {}).get("id_column")
    if not id_column:
        raise LabelingError("missing_id_column", "dataset.id_column is required to normalize recorded results.")
    normalized: list[dict[str, Any]] = []
    models: set[str] = set()
    identities = sorted({rater_identity(result) for result in results})
    rater_sources = {
        identity: source_id if len(identities) == 1 else unique_source_id(root, f"{source_id}__{identity[:12]}")
        for identity in identities
    }
    seen = set()
    for result in results:
        scenario = dict(getattr(result, "scenario", {}) or {})
        answer = dict(getattr(result, "answer", {}) or {})
        row_id = scenario.get(id_column)
        if row_id is None or str(row_id) == "":
            raise LabelingError(
                "missing_result_row_id",
                f"A Results row does not contain dataset ID column {id_column!r}.",
                details={"available_scenario_fields": sorted(scenario)},
            )
        identity = rater_identity(result)
        key = (str(row_id), identity)
        if key in seen:
            raise LabelingError("duplicate_result", f"Repeated result for row {row_id!r} and the same rater.")
        seen.add(key)
        model_obj = getattr(result, "model", None)
        model_name = str(
            getattr(model_obj, "model", None)
            or getattr(model_obj, "model_name", None)
            or getattr(model_obj, "_model_", None)
            or "unknown"
        )
        models.add(model_name)
        for question, value in answer.items():
            if value is None:
                continue
            normalized.append(
                {
                    "row_id": str(row_id),
                    "rater_id": rater_sources[identity],
                    "question_name": str(question),
                    "label_value": value if isinstance(value, str) else json.dumps(value, sort_keys=True),
                    "label_raw": value if isinstance(value, str) else json.dumps(value, sort_keys=True),
                    "confidence": "",
                    "rationale": "",
                    "labeled_at": "",
                    "source_file": rel(results_path, root),
                    "model": model_name,
                    "run_id": run_id,
                    "rater_key": identity,
                    "iteration": result.get("iteration", 0),
                }
            )
    questions = sorted({row["question_name"] for row in normalized})
    row_ids = sorted({row["row_id"] for row in normalized})
    coverage = {question: len({row["row_id"] for row in normalized if row["question_name"] == question}) for question in questions}
    return normalized, {
        "rows": len(row_ids),
        "labels": len(normalized),
        "questions": questions,
        "question_coverage": coverage,
        "models": sorted(models),
        "label_sources": sorted(rater_sources.values()),
        "rater_sources": rater_sources,
    }



def load_all_normalized_labels(root: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    runs_base = labeling_dir(root) / "runs"
    if runs_base.exists():
        for path in sorted(runs_base.glob("run_*/normalized.csv")):
            _, part = read_csv_rows(path)
            rows.extend(part)
    base = labeling_dir(root) / "labels"
    if base.exists():
        for path in sorted(base.glob("import_*/normalized.csv")):
            _, part = read_csv_rows(path)
            rows.extend(part)
    gold_base = labeling_dir(root) / "gold"
    if gold_base.exists():
        for path in sorted(gold_base.glob("gold_*/normalized.csv")):
            _, part = read_csv_rows(path)
            rows.extend(part)
    rule_base = labeling_dir(root) / "rules"
    if rule_base.exists():
        for path in sorted(rule_base.glob("rule_*/labels*.csv")):
            _, part = read_csv_rows(path)
            rows.extend(part)
    agg_base = labeling_dir(root) / "aggregations"
    if agg_base.exists():
        for path in sorted(agg_base.glob("aggregation_*/aggregated_labels.csv")):
            _, part = read_csv_rows(path)
            for row in part:
                rows.append(
                    {
                        "row_id": row.get("row_id", ""),
                        "rater_id": row.get("aggregate_id", ""),
                        "question_name": row.get("question_name", ""),
                        "label_value": row.get("label_value", ""),
                        "label_raw": row.get("label_raw", ""),
                        "confidence": "",
                        "rationale": "",
                        "labeled_at": "",
                        "source_file": rel(path, root),
                    }
                )
    return unique_labels(rows)


def unique_labels(rows: list[dict]) -> list[dict]:
    """One vote per source/row/question, including stores created by older versions."""
    found = {}
    for row in rows:
        key = tuple(row.get(k, "") for k in ("rater_id", "row_id", "question_name"))
        if not all(str(value).strip() for value in key):
            raise LabelingError("invalid_label_identity", "Labels require nonempty source, row ID, and question names.")
        if key in found and found[key].get("label_value") != row.get("label_value"):
            raise LabelingError("conflicting_labels", f"Source {key[0]!r} has conflicting labels for row {key[1]!r}, question {key[2]!r}.",
                                hint="Import each rater or revision under a distinct source ID.")
        found.setdefault(key, row)
    return list(found.values())


def label_source_catalog(root: Path, rows: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    rows = rows if rows is not None else load_all_normalized_labels(root)
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        if row.get("rater_id"):
            grouped[row["rater_id"]].append(row)
    catalog = []
    for source_id, source_rows in sorted(grouped.items()):
        questions = sorted({row.get("question_name", "") for row in source_rows if row.get("question_name")})
        row_ids = {row.get("row_id", "") for row in source_rows if row.get("row_id")}
        catalog.append(
            {
                "id": source_id,
                "rows": len(row_ids),
                "labels": len(source_rows),
                "questions": questions,
                "question_coverage": {
                    question: len({row.get("row_id", "") for row in source_rows if row.get("question_name") == question})
                    for question in questions
                },
                "run_ids": sorted({row.get("run_id", "") for row in source_rows if row.get("run_id")}),
                "source_files": sorted({row.get("source_file", "") for row in source_rows if row.get("source_file")}),
                "annotation_modes": sorted({row.get("annotation_mode", "unspecified") for row in source_rows}),
                "validation_samples": sorted({row["validation_sample"] for row in source_rows if row.get("validation_sample")}),
            }
        )
    return catalog



def labels_for_source(rows: list[dict[str, str]], source: str, question: str | None) -> dict[tuple[str, str], str]:
    return {
        (row.get("row_id", ""), row.get("question_name", "")): row.get("label_value", "")
        for row in unique_labels(rows)
        if row.get("rater_id") == source and (not question or row.get("question_name") == question)
    }
