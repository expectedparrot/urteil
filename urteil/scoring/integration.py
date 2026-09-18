"""Connect portable scorecards to Urteil's spec and immutable label sources."""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import yaml

from ..core import (
    UrteilError,
    append_event,
    check_output_path,
    ensure_store,
    load_spec,
    now_id,
    project_root,
    project_spec_path,
    read_json,
    rel,
    sha256_file,
    snapshot_spec,
    unique_path,
    update_latest,
    urteil_dir,
    write_csv_rows,
    write_json,
)
from ..provenance import fingerprint
from ..sources import load_all_normalized_labels
from .model import Scorecard
from .rubric import Rubric, criterion_prompt
from .scoring import classify, coerce_feature_value, score_answers


def protect_paths(args: argparse.Namespace) -> None:
    """Preserve explicit rubric edits, but never overwrite generated artifacts."""
    root = project_root()
    inputs = {getattr(args, key).resolve() for key in ("rubric", "scorecard", "answers", "training_csv", "scenarios")
              if isinstance(getattr(args, key, None), Path)}
    for key in ("output", "humanize_output"):
        path = getattr(args, key, None)
        if path is not None:
            if path.resolve() in inputs:
                raise UrteilError("protected_output", "Output cannot overwrite a scoring input.")
            check_output_path(root, path)
    if args.command in {"question", "criterion", "threshold"}:
        check_output_path(root, args.rubric, replace=True)
    directory = getattr(args, "output_dir", None)
    if directory is not None:
        check_output_path(root, directory)


def configure_project(args: argparse.Namespace) -> dict:
    root = project_root()
    if not (project_spec_path(root)).is_file():
        raise UrteilError("missing_spec", "Initialize a Urteil project before configuring its codebook.")
    rubric = Rubric.from_dict(read_json(args.rubric))
    fields = list(dict.fromkeys(field.strip() for field in args.fields.split(",") if field.strip()))
    questions = []
    for criterion in rubric.questions:
        item = {"name": criterion.name, "prompt": criterion_prompt(criterion), "fields": fields}
        if criterion.kind == "yes_no":
            item.update(type="multiple_choice", options=[0, 1])
        elif criterion.kind == "linear_scale":
            low = criterion.min_value if criterion.min_value is not None else 0
            high = criterion.max_value if criterion.max_value is not None else 4
            item.update(type="linear_scale", options=list(range(low, high + 1)),
                        option_labels=criterion.labels)
        elif criterion.kind in {"multiple_choice", "checkbox"}:
            item.update(type=criterion.kind, options=[option.value for option in criterion.options])
        else:
            raise UrteilError("unsupported_criterion", f"Unknown criterion kind: {criterion.kind}")
        questions.append(item)
    spec = load_spec(root)
    spec["questions"] = questions
    # Keep prompt visibility explicit; a selected field must already be allowed.
    spec["scoring_codebook"] = {"rubric": rubric.to_dict(), "sha256": fingerprint(rubric.to_dict()),
                                "source": str(args.rubric.resolve())}
    from ..spec import validate_spec
    errors, warnings = validate_spec(root, spec)
    if errors:
        raise UrteilError("invalid_scoring_spec", "The rubric cannot be applied to this dataset.",
                            details={"validation_errors": errors})
    ensure_store(root)
    before = snapshot_spec(root)
    (project_spec_path(root)).write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    after = snapshot_spec(root)
    append_event(root, {"command": "scoring configure", "before": rel(before, root), "after": rel(after, root)})
    return {"ok": True, "command": "scoring configure", "criteria": len(questions),
            "artifacts": {"spec": project_spec_path(root).name, "snapshot": rel(after, root)}, "warnings": warnings,
            "next": [{"argv": ["urteil", "generate"], "reason": "Generate jobs with the frozen codebook prompts."}]}


def decode_answer(question, raw):
    if raw is None or raw == "":
        raise ValueError(f"Missing rating for {question.name}")
    value = raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except ValueError:
            pass
    if question.kind == "yes_no":
        if str(value).lower() in {"yes", "true", "1"}:
            return 1
        if str(value).lower() in {"no", "false", "0"}:
            return 0
    elif question.kind == "linear_scale":
        try:
            number = float(value)
        except (ValueError, TypeError):
            number = float("nan")
        low = 0 if question.min_value is None else question.min_value
        high = 4 if question.max_value is None else question.max_value
        if math.isfinite(number) and number.is_integer() and low <= number <= high:
            return int(number)
    elif question.kind in {"checkbox", "multiple_choice"}:
        options = {str(option.value): option.value for option in question.options}
        selected = value if question.kind == "checkbox" else [value]
        if isinstance(selected, list) and all(str(item) in options for item in selected):
            if len({str(item) for item in selected}) != len(selected):
                raise ValueError(f"Duplicate selections for {question.name}")
            decoded = [options[str(item)] for item in selected]
            return decoded if question.kind == "checkbox" else decoded[0]
    raise ValueError(f"Invalid rating for {question.name}: {raw!r}")


def _check_source_codebook(root: Path, rows: list[dict], card: Scorecard) -> list[str]:
    """Weights can change; criterion meanings cannot silently change under saved labels."""
    warnings = []
    run_ids = {row.get("run_id") for row in rows if row.get("run_id")}
    expected = [question.to_dict() for question in card.rubric.questions]
    verified = bool(run_ids)
    for run_id in sorted(run_ids):
        manifest = read_json(urteil_dir(root) / "runs" / run_id / "manifest.json")
        contract = manifest.get("contract") or {}
        path = contract.get("spec_snapshot")
        if not path:
            verified = False
            continue
        path = root / path
        if not path.is_file() or sha256_file(path) != contract.get("spec_sha256"):
            raise UrteilError("invalid_job_provenance", "The run's specification snapshot is missing or changed.")
        archived_spec = yaml.safe_load(path.read_text())
        recorded = archived_spec.get("scoring_codebook", {}).get("rubric")
        if recorded is None:
            verified = False
        elif recorded["questions"] != expected:
            raise UrteilError("scoring_codebook_mismatch", "These labels were collected under different criteria.",
                                hint="Use the original criterion definitions or collect new ratings.")
        else:
            prompts = {item["name"]: item.get("prompt") for item in archived_spec.get("questions", [])}
            if any(prompts.get(question.name) != criterion_prompt(question) for question in card.rubric.questions):
                raise UrteilError("scoring_codebook_mismatch", "The recorded prompts differ from the declared codebook.",
                                    hint="Reconfigure the codebook and collect new ratings.")
    if not verified:
        warnings.append("This source lacks a verified scoring codebook; confirm its ratings use the scorecard's criteria.")
    return warnings


def apply_source(args: argparse.Namespace) -> dict:
    root = project_root()
    card_data = read_json(args.scorecard)
    card = Scorecard.from_dict(card_data)
    questions = {question.name: question for question in card.rubric.questions}
    needed = {feature.name for feature in card.weights} | {item.question for item in card.answer_points}
    if not needed or not needed <= questions.keys():
        raise UrteilError("invalid_scorecard", "A scorecard needs weights or point maps referencing defined criteria.")
    rows = [row for row in load_all_normalized_labels(root) if row["rater_id"] == args.source]
    if not rows:
        raise UrteilError("unknown_label_source", f"No labels found for {args.source!r}.")
    warnings = _check_source_codebook(root, rows, card)
    grouped = defaultdict(dict)
    for row in rows:
        grouped[row["row_id"]][row["question_name"]] = row["label_value"]
    records = []
    details = []
    for row_id, ratings in sorted(grouped.items()):
        try:
            answers = {name: decode_answer(questions[name], ratings.get(name)) for name in sorted(needed)}
        except ValueError as exc:
            raise UrteilError("invalid_scoring_rating", f"Row {row_id}: {exc}") from exc
        contributions = {}
        maps = {item.question: item.points for item in card.answer_points}
        for name in sorted(needed):
            if name in maps:
                from .scoring import score_answer_points
                contributions[name] = score_answer_points(maps[name], answers[name])
            else:
                contributions[name] = sum(item.weight * int(coerce_feature_value(answers[name])) for item in card.weights if item.name == name)
        records.append({"row_id": row_id, "source": args.source, "score": score_answers(card, answers),
                        "classification": classify(card, answers)})
        details.append({**records[-1], "answers": answers, "intercept": card.intercept, "contributions": contributions})
    output = args.output
    if output:
        if not output.is_absolute():
            output = root / output
        if output.resolve() == args.scorecard.resolve():
            raise UrteilError("protected_output", "Output cannot overwrite the scorecard.")
        check_output_path(root, output, args.replace_output)
    ensure_store(root)
    directory = unique_path(urteil_dir(root) / "scores" / f"score_{now_id()}")
    directory.mkdir(parents=True)
    write_json(directory / "scorecard.json", card_data)
    write_json(directory / "labels.json", rows)
    write_json(directory / "details.json", details)
    columns = ["row_id", "source", "score", "classification"]
    write_csv_rows(directory / "scores.csv", columns, records)
    manifest = {"source": args.source, "rows": len(records), "scorecard_sha256": fingerprint(card_data),
                "labels_sha256": fingerprint(rows), "warnings": warnings,
                "artifacts": {name: rel(directory / name, root) for name in
                              ("scorecard.json", "labels.json", "details.json", "scores.csv")}}
    write_json(directory / "manifest.json", manifest)
    if output:
        write_csv_rows(output, columns, records)
    update_latest(root, {"scores": rel(directory, root)})
    append_event(root, {"command": "scoring apply", "scores": rel(directory, root), "source": args.source})
    return {"ok": True, "command": "scoring apply", "rows": len(records), "warnings": warnings,
            "artifacts": {"scores": rel(directory / "scores.csv", root),
                          "details": rel(directory / "details.json", root),
                          "manifest": rel(directory / "manifest.json", root),
                          **({"export": rel(output, root)} if output else {})}}


def scoring_state(root: Path) -> dict:
    manifests = sorted((urteil_dir(root) / "scores").glob("score_*/manifest.json"))
    return {"scoring_runs": [{"path": rel(path, root), **read_json(path)} for path in manifests]}
