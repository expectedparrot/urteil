"""Blinded validation packets, declared annotation provenance, and estimation."""
from __future__ import annotations

import math
import random
import re
import shutil
from pathlib import Path

from .core import (
    LabelingError,
    append_event,
    ensure_store,
    labeling_dir,
    latest_manifest,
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
from .inference import corrected_mean
from .sources import label_source_catalog, labels_for_source, load_all_normalized_labels
from .spec import validate_spec

ANNOTATION_MODES = ["independent-human", "model-assisted", "adjudicated", "existing-reference"]


def research_evidence(root: Path) -> dict:
    """Read analytical summaries for status and the bounded report handoff."""
    return {name: [{**read_json(path), "artifact": rel(path, root)} for path in
                   sorted((labeling_dir(root) / directory).glob(pattern))]
            for name, directory, pattern in [("estimates", "estimates", "*/summary.json"),
                                              ("prompt_stability", "comparisons", "stability_*/summary.json")]}


def load_sample(root: Path, target: str) -> tuple[Path, dict, list[dict]]:
    if target == "latest":
        target = latest_manifest(root).get("validation_sample", "")
    path = root / target
    if not path.is_dir() or not path.resolve().is_relative_to((labeling_dir(root) / "validation").resolve()):
        raise LabelingError("unknown_validation_sample", "Use the validation_sample path returned by validation sample.")
    manifest = read_json(path / "manifest.json")
    for name, expected in manifest["files"].items():
        artifact = path / name
        if not artifact.resolve().is_relative_to(path.resolve()) or not artifact.is_file() or sha256_file(artifact) != expected:
            raise LabelingError("invalid_validation_provenance", f"Missing or modified validation artifact: {name}")
    _, frame = read_csv_rows(path / "frame.csv")
    ids = [r["row_id"] for r in frame]
    selected = manifest["selected_ids"]
    n, population = manifest["sample_size"], manifest["population_size"]
    expected = random.Random(manifest["seed"]).sample(sorted(ids), n)
    if (manifest["design"] != "srs_without_replacement" or len(ids) != population or len(set(ids)) != population
            or selected != expected or manifest["inclusion_probability"] != n / population):
        raise LabelingError("invalid_validation_provenance", "Validation selection does not match the archived sampling design.")
    return path, manifest, frame


def command_validation_sample(args) -> dict:
    root = project_root()
    spec = load_spec(root)
    errors, _ = validate_spec(root, spec)
    if errors:
        raise LabelingError("invalid_validation_spec", "Fix the spec before drawing a validation sample.", details={"validation_errors": errors})
    question = next((q for q in spec["questions"] if q["name"] == args.question), None)
    if not question:
        raise LabelingError("unknown_question", f"Unknown question: {args.question}")
    if question["type"] not in {"multiple_choice", "yes_no", "number"} or question.get("skip_if"):
        raise LabelingError("unsupported_validation_question", "Validation requires an unconditional categorical or numeric question.")
    dataset = spec_dataset_path(root, spec)
    _, rows = read_csv_rows(dataset)
    id_column = spec["dataset"]["id_column"]
    by_id = {row[id_column]: row for row in rows}
    n, population = args.n, len(rows)
    if not 1 <= n <= population:
        raise LabelingError("invalid_validation_size", "Require 1 <= n <= the dataset row count; sample size is never silently capped.")
    labels = load_all_normalized_labels(root)
    predictions = {key[0]: value for key, value in labels_for_source(labels, args.candidate, args.question).items()}
    if set(predictions) != set(by_id) or any(not value.strip() for value in predictions.values()):
        raise LabelingError("incomplete_frame_predictions", "The candidate must have exactly one nonblank prediction for every dataset row and no extra IDs.")
    fields = list(dict.fromkeys(question["fields"]))
    # Explicit prompt fields are the only text exposed. Prefixing avoids clashes
    # with our review identity and response columns, even for a field named label.
    review_fields = ["row_id", *[f"input_{f}" for f in fields], "label_value"]
    selected = random.Random(args.seed).sample(sorted(by_id), n)
    ensure_store(root)
    path = unique_path(labeling_dir(root) / "validation" / f"sample_{now_id()}")
    path.mkdir(parents=True, exist_ok=False)
    frame = [{"row_id": rid, "prediction": predictions[rid]} for rid in sorted(by_id)]
    write_csv_rows(path / "frame.csv", ["row_id", "prediction"], frame)
    packet = [{"row_id": rid, **{f"input_{f}": by_id[rid][f] for f in fields}, "label_value": ""} for rid in selected]
    write_csv_rows(path / "review.csv", review_fields, packet)
    write_csv_rows(path / "selection.csv", ["row_id", "inclusion_probability"],
                   [{"row_id": rid, "inclusion_probability": n / population} for rid in selected])
    write_json(path / "rubric.json", {"task": spec.get("task", {}), "question": question})
    shutil.copy2(root / "labeling.yaml", path / "spec.yaml")
    review_dir = unique_path(root / "data/review" / path.name)
    review_dir.mkdir(parents=True, exist_ok=False)
    for name in ("review.csv", "rubric.json"):
        shutil.copy2(path / name, review_dir / name)
    manifest = {
        "id": path.name, "design": "srs_without_replacement", "seed": args.seed,
        "population_size": population, "sample_size": n, "inclusion_probability": n / population,
        "selected_ids": selected, "question": args.question, "candidate": args.candidate,
        "dataset": rel(dataset, root), "dataset_sha256": sha256_file(dataset),
        "candidate_provenance": next(item for item in label_source_catalog(root, labels) if item["id"] == args.candidate),
        "review_packet": rel(review_dir, root),
        "files": {p.name: sha256_file(p) for p in sorted(path.iterdir())},
    }
    write_json(path / "manifest.json", manifest)
    update_latest(root, {"validation_sample": rel(path, root)})
    append_event(root, {"command": "validation sample", "validation_sample": rel(path, root)})
    return {
        "ok": True, "command": "validation sample", "created": [rel(path, root), rel(review_dir, root)],
        "artifacts": {"validation_sample": rel(path, root), "review_packet": rel(review_dir, root),
                      "review_csv": rel(review_dir / "review.csv", root)},
        "design": {key: manifest[key] for key in ("design", "seed", "population_size", "sample_size", "inclusion_probability")},
        "warnings": ["Give annotators only the review packet. Inspect rubric and input text for embedded answers; blinding cannot be guaranteed by column filtering.",
                     "Freeze the rubric and model; do not tune on this sample. Choose the sample size and seed before inspecting reference labels."],
        "next": [{"cwd": ".", "argv": ["labeling", "validation", "import", rel(path, root), "--path",
                    rel(review_dir / "review.csv", root), "--rater", "<new-human-source>", "--annotation-mode", "independent-human"],
                  "reason": "After independent human annotation, import the completed packet and declare its actual provenance."}],
    }


def command_validation_import(args) -> dict:
    root = project_root()
    sample_path, sample, _ = load_sample(root, args.sample)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.rater):
        raise LabelingError("invalid_source_id", "Use a source ID containing letters, digits, dots, hyphens, or underscores.")
    if args.rater in {s["id"] for s in label_source_catalog(root)}:
        raise LabelingError("source_collision", "Use a new label-source ID for each annotation revision.")
    source = root / args.path
    if not source.is_file():
        raise LabelingError("missing_labels", f"Labels file does not exist: {source}")
    columns, rows = read_csv_rows(source)
    if not {"row_id", "label_value"}.issubset(columns):
        raise LabelingError("invalid_validation_labels", "The completed packet needs row_id and label_value columns.")
    ids = [r["row_id"] for r in rows]
    if len(ids) != len(set(ids)) or set(ids) != set(sample["selected_ids"]) or any(not r["label_value"].strip() for r in rows):
        raise LabelingError("incomplete_validation", "Return each selected ID exactly once with a nonblank label; selective nonresponse is unsupported.")
    packet_fields, packet_rows = read_csv_rows(sample_path / "review.csv")
    archived = {row["row_id"]: row for row in packet_rows}
    inputs = [field for field in packet_fields if field != "label_value"]
    if not set(inputs).issubset(columns) or any(row[field] != archived[row["row_id"]][field] for row in rows for field in inputs):
        raise LabelingError("modified_review_inputs", "Keep the packet's IDs and input fields unchanged; edit only label_value.")
    question = read_json(sample_path / "rubric.json")["question"]
    options = [str(v) for v in question.get("options", [])] if question["type"] != "yes_no" else ["Yes", "No"]
    if question["type"] in {"yes_no", "multiple_choice"} and any(r["label_value"] not in options for r in rows):
        raise LabelingError("invalid_validation_label", "Reference labels must match the archived rubric's options exactly.")
    if question["type"] == "number":
        for row in rows:
            numeric_value(row["label_value"])
    path = unique_path(labeling_dir(root) / "labels" / f"import_{now_id()}_{args.rater}")
    path.mkdir(parents=True, exist_ok=False)
    shutil.copy2(source, path / "original.csv")
    normalized = [{"row_id": row["row_id"], "rater_id": args.rater, "question_name": sample["question"],
                   "label_value": row["label_value"], "label_raw": row["label_value"],
                   "source_file": rel(source, root), "annotation_mode": args.annotation_mode,
                   "validation_sample": rel(sample_path, root)} for row in rows]
    write_csv_rows(path / "normalized.csv", list(normalized[0]), normalized)
    manifest = {"id": path.name, "rater_id": args.rater, "rows": len(rows),
                "annotation_mode": args.annotation_mode, "provenance_basis": "user-declared",
                "validation_sample": rel(sample_path, root), "sample_manifest_sha256": sha256_file(sample_path / "manifest.json"),
                "normalized_sha256": sha256_file(path / "normalized.csv"), "original_sha256": sha256_file(path / "original.csv")}
    write_json(path / "manifest.json", manifest)
    update_latest(root, {"validation_import": rel(path, root), "labels_import": rel(path, root)})
    append_event(root, {"command": "validation import", "labels_import": rel(path, root)})
    return {"ok": True, "command": "validation import", "label_source": args.rater, "label_sources": [args.rater],
            "created": [rel(path, root)], "artifacts": {"labels_import": rel(path, root), "normalized": rel(path / "normalized.csv", root)},
            "annotation_mode": args.annotation_mode, "warnings": ["Annotation provenance is declared by the caller, not independently verified."],
            "next": [{"cwd": ".", "argv": ["labeling", "docs", "show", "validation"],
                      "reason": "Select prevalence or bounded numeric mean estimation; only independent-human validation is eligible."}]}


def numeric_value(value: str) -> float:
    try:
        number = float(value)
    except (ValueError, TypeError) as exc:
        raise LabelingError("invalid_numeric_label", f"Expected a finite numeric label, got {value!r}.") from exc
    if not math.isfinite(number):
        raise LabelingError("invalid_numeric_label", "Numeric labels must be finite.")
    return number


def command_estimate(args) -> dict:
    root = project_root()
    sample_path, sample, frame = load_sample(root, args.sample)
    matches = []
    for path in (labeling_dir(root) / "labels").glob("import_*/manifest.json"):
        manifest = read_json(path)
        if manifest.get("rater_id") == args.reference and manifest.get("validation_sample") == rel(sample_path, root):
            matches.append((path, manifest))
    if len(matches) != 1:
        raise LabelingError("unbound_validation_reference", "Use a source created by validation import for this sample.")
    import_path, imported = matches[0]
    if imported["annotation_mode"] != "independent-human":
        raise LabelingError("nonindependent_validation", "Corrected estimates require declared independent-human labels, not model-assisted, adjudicated, or existing references.")
    if imported["sample_manifest_sha256"] != sha256_file(sample_path / "manifest.json"):
        raise LabelingError("invalid_validation_provenance", "The validation sample manifest has changed since annotation import.")
    for name, key in [("normalized.csv", "normalized_sha256"), ("original.csv", "original_sha256")]:
        if sha256_file(import_path.parent / name) != imported[key]:
            raise LabelingError("invalid_validation_provenance", "Validation labels have changed since import.")
    _, labels = read_csv_rows(import_path.parent / "normalized.csv")
    reference = {row["row_id"]: row["label_value"] for row in labels}
    if len(reference) != len(labels) or set(reference) != set(sample["selected_ids"]):
        raise LabelingError("incomplete_validation", "Reference must cover the entire selected sample exactly once.")
    question = read_json(sample_path / "rubric.json")["question"]
    if args.estimate_command == "prevalence":
        options = ["Yes", "No"] if question["type"] == "yes_no" else [str(x) for x in question.get("options", [])]
        if question["type"] not in {"yes_no", "multiple_choice"} or args.positive_label not in options:
            raise LabelingError("invalid_positive_label", "Select an option from the archived categorical rubric.")
        if any(v not in options for v in [r["prediction"] for r in frame] + list(reference.values())):
            raise LabelingError("invalid_prediction_label", "All predictions and references must match archived rubric options.")
        def transform(value):
            return float(value == args.positive_label)
        lower, upper = 0.0, 1.0
    else:
        if question["type"] != "number":
            raise LabelingError("unsupported_estimate_question", "Mean estimation requires a numeric question.")
        transform = numeric_value
        lower, upper = args.lower, args.upper
    predictions = {row["row_id"]: transform(row["prediction"]) for row in frame}
    selected = sample["selected_ids"]
    summary = corrected_mean(list(predictions.values()), [predictions[rid] for rid in selected],
                             [transform(reference[rid]) for rid in selected], lower, upper, args.confidence)
    summary.update({"kind": args.estimate_command, "question": sample["question"], "candidate": sample["candidate"],
                    "reference": args.reference, "annotation_mode": imported["annotation_mode"],
                    "validation_sample": rel(sample_path, root), "sample_manifest_sha256": sha256_file(sample_path / "manifest.json"),
                    "reference_manifest": rel(import_path, root), "reference_manifest_sha256": sha256_file(import_path),
                    "dataset_sha256": sample["dataset_sha256"],
                    "positive_label": getattr(args, "positive_label", None)})
    path = unique_path(labeling_dir(root) / "estimates" / f"estimate_{now_id()}")
    path.mkdir(parents=True, exist_ok=False)
    write_json(path / "summary.json", summary)
    write_csv_rows(path / "residuals.csv", ["row_id", "prediction", "reference", "residual", "inclusion_probability"],
                   [{"row_id": rid, "prediction": predictions[rid], "reference": transform(reference[rid]),
                     "residual": transform(reference[rid]) - predictions[rid], "inclusion_probability": sample["inclusion_probability"]} for rid in selected])
    update_latest(root, {"estimate": rel(path, root)})
    append_event(root, {"command": f"estimate {args.estimate_command}", "estimate": rel(path, root)})
    return {"ok": True, "command": f"estimate {args.estimate_command}", "created": [rel(path, root)],
            "artifacts": {"estimate": rel(path, root), "summary": rel(path / "summary.json", root)},
            "summary": summary, "warnings": summary["warnings"]}
