from __future__ import annotations

import argparse
from collections import Counter
from typing import Any

from .core import (
    LabelingError,
    append_event,
    ensure_store,
    labeling_dir,
    now_id,
    project_root,
    rel,
    unique_path,
    update_latest,
    write_csv_rows,
    write_json,
)
from .sources import label_source_catalog, labels_for_source, load_all_normalized_labels


def classification_scores(reference: list[str], candidate: list[str], positive_label: str | None, zero_division: str) -> dict:
    """Single-label classification over an aligned, nonempty population."""
    n = len(reference)
    reference_counts = Counter(reference)
    candidate_counts = Counter(candidate)
    correct = Counter(r for r, c in zip(reference, candidate) if r == c)
    classes = sorted(reference_counts.keys() | candidate_counts.keys())
    replacement = None if zero_division == "null" else int(zero_division)

    def scores(label):
        tp = correct[label]
        fp = candidate_counts[label] - tp
        fn = reference_counts[label] - tp
        numerators = {"precision": tp, "recall": tp, "f1": 2 * tp}
        denominators = {"precision": tp + fp, "recall": tp + fn, "f1": 2 * tp + fp + fn}
        return {
            "label": label, "support": reference_counts[label], "predicted_support": candidate_counts[label],
            "tp": tp, "fp": fp, "fn": fn, "tn": n - tp - fp - fn,
            **{key: numerators[key] / denominator if denominator else replacement for key, denominator in denominators.items()},
            "undefined_metrics": [key for key, denominator in denominators.items() if not denominator],
        }

    per_class = [scores(label) for label in classes]
    averages = {}
    for average in ("macro", "weighted"):
        values = {"support": n, "defined_classes": {}, "included_support": {}}
        for metric in ("precision", "recall", "f1"):
            included = [row for row in per_class if row[metric] is not None]
            weights = [row["support"] if average == "weighted" else 1 for row in included]
            denominator = sum(weights)
            values[metric] = sum(row[metric] * weight for row, weight in zip(included, weights)) / denominator if denominator else replacement
            values["defined_classes"][metric] = sum(metric not in row["undefined_metrics"] for row in per_class)
            values["included_support"][metric] = sum(row["support"] for row in included)
        averages[average] = values
    accuracy = sum(correct.values()) / n
    averages["micro"] = {"precision": accuracy, "recall": accuracy, "f1": accuracy, "support": n}
    positive = scores(positive_label) if positive_label is not None else None
    return {
        "n": n, "accuracy": accuracy, "classes": classes, "per_class": per_class, "averages": averages,
        "positive_label": positive_label,
        **{metric: positive[metric] if positive else None for metric in ("precision", "recall", "f1")},
        "positive_label_scores": positive,
        "zero_division": zero_division,
        "averaging_policy": "Null scores are excluded per metric; weighted averages use reference support of included classes. Numeric replacements are included.",
    }


def command_metrics_classification(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    rows = load_all_normalized_labels(root)
    common_questions = sorted(
        {row["question_name"] for row in rows if row["rater_id"] == args.reference}
        & {row["question_name"] for row in rows if row["rater_id"] == args.candidate}
    )
    if not args.question and len(common_questions) > 1:
        raise LabelingError("ambiguous_metric_question", "Select one --question; scores for unrelated label spaces cannot be pooled.",
                            details={"common_questions": common_questions})
    if not args.question and len(common_questions) == 1:
        args.question = common_questions[0]
    ref = labels_for_source(rows, args.reference, args.question)
    cand = labels_for_source(rows, args.candidate, args.question)
    keys = sorted(set(ref) & set(cand))
    warnings: list[str] = []

    if not keys:
        catalog = label_source_catalog(root, rows)
        catalog_by_id = {item["id"]: item for item in catalog}
        ref_questions = sorted({row.get("question_name", "") for row in rows if row.get("rater_id") == args.reference and row.get("question_name")})
        cand_questions = sorted({row.get("question_name", "") for row in rows if row.get("rater_id") == args.candidate and row.get("question_name")})
        common = [q for q in ref_questions if q in cand_questions]
        suggestion = None
        if common:
            suggestion = [
                "labeling",
                "metrics",
                "classification",
                "--reference",
                args.reference,
                "--candidate",
                args.candidate,
                "--question",
                common[0],
            ]
        raise LabelingError(
            "empty_metric_comparison",
            "No labels overlap for the requested reference, candidate, and question; no metric artifact was created.",
            hint="Run `labeling status` to inspect available label sources and coverage.",
            details={
                "reference": catalog_by_id.get(args.reference, {"id": args.reference, "rows": 0, "questions": []}),
                "candidate": catalog_by_id.get(args.candidate, {"id": args.candidate, "rows": 0, "questions": []}),
                "requested_question": args.question,
                "common_questions": common,
                "available_label_sources": catalog,
                "suggested_command": {"cwd": ".", "argv": suggestion} if suggestion else None,
            },
        )

    cand_label_set = {cand[key] for key in keys}
    ref_label_set = {ref[key] for key in keys}
    if len(cand_label_set) <= 2 and len(ref_label_set) > 2:
        warnings.append("The candidate predicts at most two labels for a multiclass reference. Inspect per-class recall and unexpected labels.")
    labels = sorted(ref_label_set | cand_label_set)
    positive = args.positive_label or (labels[0] if len(labels) == 2 else None)
    if positive is not None and not args.positive_label:
        warnings.append(f"Binary positive label defaults to {positive!r}; use --positive-label to select it explicitly.")
    confusion: Counter[tuple[str, str]] = Counter()
    examples = []
    for key in keys:
        r, c = ref[key], cand[key]
        confusion[(r, c)] += 1
        if r != c:
            examples.append({"row_id": key[0], "question_name": key[1], "reference": r, "candidate": c})
    scores = classification_scores([ref[key] for key in keys], [cand[key] for key in keys], positive, args.zero_division)
    if any(row["undefined_metrics"] for row in scores["per_class"]) or (scores["positive_label_scores"] or {}).get("undefined_metrics"):
        warnings.append(f"Some class scores have zero denominators; undefined scores use --zero-division {args.zero_division}. See per_class and positive_label_scores.")
    coverage = {
        "reference_labels": len(ref), "candidate_labels": len(cand), "compared_labels": len(keys),
        "reference_only": len(set(ref) - set(cand)), "candidate_only": len(set(cand) - set(ref)),
        "reference_coverage": len(keys) / len(ref), "candidate_coverage": len(keys) / len(cand),
    }
    if coverage["reference_only"] or coverage["candidate_only"]:
        warnings.append(f"Scores use only {len(keys)} overlapping labels; {coverage['reference_only']} reference labels lack predictions and {coverage['candidate_only']} predictions lack reference labels.")
    ts = now_id()
    metrics_dir = unique_path(labeling_dir(root) / "metrics" / f"classification_{ts}")
    metrics_dir.mkdir(parents=True, exist_ok=False)
    summary = {
        "reference": args.reference,
        "candidate": args.candidate,
        "question": args.question,
        **scores,
        "coverage": coverage,
        "warnings": warnings,
    }
    write_json(metrics_dir / "summary.json", summary)
    write_csv_rows(metrics_dir / "per_class.csv", ["label", "support", "predicted_support", "tp", "fp", "fn", "tn", "precision", "recall", "f1", "undefined_metrics"],
                   [{**row, "undefined_metrics": ",".join(row["undefined_metrics"])} for row in scores["per_class"]])
    unmatched = [
        {"row_id": key[0], "question_name": key[1], "side": side, "label_value": source[key]}
        for side, source, other in [("reference_only", ref, cand), ("candidate_only", cand, ref)]
        for key in sorted(set(source) - set(other))
    ]
    write_csv_rows(metrics_dir / "unmatched.csv", ["row_id", "question_name", "side", "label_value"], unmatched)
    write_csv_rows(metrics_dir / "confusion.csv", ["reference", "candidate", "count"], [{"reference": a, "candidate": b, "count": c} for (a, b), c in confusion.items()])
    if examples:
        write_csv_rows(metrics_dir / "disagreements.csv", ["row_id", "question_name", "reference", "candidate"], examples)
    write_json(metrics_dir / "manifest.json", summary)
    update_latest(root, {"metrics": rel(metrics_dir, root)})
    append_event(root, {"command": "metrics classification", "metrics": rel(metrics_dir, root)})
    return {
        "ok": True,
        "command": "metrics classification",
        "project_root": str(root),
        "created": [rel(metrics_dir, root)],
        "artifacts": {"metrics": rel(metrics_dir, root), "summary": rel(metrics_dir / "summary.json", root), "per_class": rel(metrics_dir / "per_class.csv", root), "unmatched": rel(metrics_dir / "unmatched.csv", root)},
        "summary": summary,
        "warnings": warnings,
    }
