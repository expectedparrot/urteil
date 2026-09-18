from __future__ import annotations

from pathlib import Path
from typing import Any

from .core import UrteilError, read_csv_rows, spec_dataset_path


def validate_spec(root: Path, spec: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[dict[str, Any]] = []
    warnings: list[str] = []
    dataset = spec.get("dataset") or {}
    questions = spec.get("questions") or []
    try:
        csv_path = spec_dataset_path(root, spec)
        columns, rows = read_csv_rows(csv_path)
    except UrteilError as e:
        return [e.to_json()], warnings
    except FileNotFoundError:
        return [{"code": "missing_dataset", "message": f"Dataset does not exist: {dataset.get('path')}", "path": "dataset.path"}], warnings

    id_column = dataset.get("id_column")
    if not id_column:
        errors.append({"code": "missing_id_column", "message": "dataset.id_column is required.", "path": "dataset.id_column"})
    elif id_column not in columns:
        errors.append({"code": "unknown_id_column", "message": f"id_column '{id_column}' is not present.", "path": "dataset.id_column"})
    else:
        ids = [row.get(id_column, "") for row in rows]
        if any(not value or not value.strip() for value in ids):
            errors.append({"code": "blank_row_id", "message": "Dataset IDs must not be blank.", "path": "dataset.id_column"})
        if len(ids) != len(set(ids)):
            errors.append({"code": "duplicate_row_id", "message": "Dataset IDs must be unique.", "path": "dataset.id_column"})
    if not rows:
        errors.append({"code": "empty_dataset", "message": "Dataset must contain at least one row."})
    for idx, col in enumerate(dataset.get("columns_used") or []):
        if col not in columns:
            errors.append({"code": "unknown_column", "message": f"Column '{col}' is not present.", "path": f"dataset.columns_used[{idx}]"})
    for col, question in (dataset.get("gold_columns") or {}).items():
        if col not in columns:
            errors.append({"code": "unknown_gold_column", "message": f"Gold column '{col}' is not present.", "path": f"dataset.gold_columns.{col}"})

    seen = set()
    qnames = set()
    supported = {"yes_no", "multiple_choice", "list", "free_text", "number", "linear_scale", "checkbox"}
    if not questions:
        errors.append({"code": "missing_questions", "message": "Define at least one urteil question."})
    visible = set(dataset.get("columns_used") or []) | {id_column}
    for i, q in enumerate(questions):
        name = q.get("name")
        if not name:
            errors.append({"code": "missing_question_name", "message": "Question name is required.", "path": f"questions[{i}].name"})
        elif name in seen:
            errors.append({"code": "duplicate_question_name", "message": f"Duplicate question name '{name}'.", "path": f"questions[{i}].name"})
        else:
            seen.add(name)
            qnames.add(name)
        qtype = q.get("type")
        if qtype not in supported:
            errors.append({"code": "unsupported_question_type", "message": f"Unsupported question type '{qtype}'.", "path": f"questions[{i}].type"})
        fields = q.get("fields") or []
        if not fields:
            errors.append({"code": "missing_question_fields", "message": "Question must reference at least one field.", "path": f"questions[{i}].fields"})
        for j, field in enumerate(fields):
            if field not in columns:
                errors.append({"code": "unknown_question_field", "message": f"Question field '{field}' is not present.", "path": f"questions[{i}].fields[{j}]"})
            elif field not in visible:
                errors.append({"code": "excluded_question_field", "message": f"Question field '{field}' must be included in dataset.columns_used.", "path": f"questions[{i}].fields[{j}]"})
        if qtype in {"multiple_choice", "linear_scale", "checkbox"} and not q.get("options"):
            errors.append({"code": "missing_options", "message": "Choice and scale questions require options.", "path": f"questions[{i}].options"})
    for i, q in enumerate(questions):
        skip = q.get("skip_if")
        if skip:
            referenced = [name for name in qnames if name in skip]
            if not referenced:
                warnings.append(f"questions[{i}].skip_if does not appear to reference a known question.")
    return errors, warnings



def render_field_block(fields: list[str]) -> str:
    return "\n".join([f"{field}: {{{{ scenario.{field} }}}}" for field in fields])


def build_jobs(spec: dict[str, Any], csv_path: Path):
    """Build an EDSL Jobs object without executing model inference."""
    try:
        from edsl import (
            Jobs,
            Model,
            ModelList,
            QuestionCheckBox,
            QuestionFreeText,
            QuestionLinearScale,
            QuestionList,
            QuestionMultipleChoice,
            QuestionNumerical,
            QuestionYesNo,
            ScenarioList,
            Survey,
        )
    except ImportError as exc:
        raise UrteilError(
            "missing_edsl",
            "EDSL is required to build Jobs.ep artifacts.",
            hint="Install the package dependencies with `python -m pip install -e .`.",
        ) from exc

    if not hasattr(Jobs, "git"):
        raise UrteilError("unsupported_edsl", "This EDSL installation lacks the portable .ep artifact API.",
                            hint="Reinstall Urteil with its pinned dependencies; released EDSL 1.0.8 is incompatible.")

    question_types = {
        "yes_no": QuestionYesNo,
        "multiple_choice": QuestionMultipleChoice,
        "list": QuestionList,
        "free_text": QuestionFreeText,
        "number": QuestionNumerical,
        "checkbox": QuestionCheckBox,
        "linear_scale": QuestionLinearScale,
    }
    questions = []
    for item in spec.get("questions") or []:
        text = (item.get("prompt", "") + "\n\n" + render_field_block(item.get("fields") or [])).strip()
        kwargs = {"question_name": item["name"], "question_text": text}
        if item.get("type") in {"multiple_choice", "checkbox", "linear_scale"}:
            kwargs["question_options"] = item.get("options")
        if item.get("type") == "linear_scale" and item.get("option_labels"):
            kwargs["option_labels"] = {int(k): v for k, v in item["option_labels"].items()}
        questions.append(question_types[item["type"]](**kwargs))
    survey = Survey(questions)
    for item in spec.get("questions") or []:
        if item.get("skip_if"):
            survey = survey.add_skip_rule(item["name"], item["skip_if"])

    dataset = spec.get("dataset") or {}
    columns_used = dataset.get("columns_used") or []
    keep = list(dict.fromkeys(([dataset.get("id_column")] if dataset.get("id_column") else []) + columns_used))
    scenarios = ScenarioList.from_source("csv", str(csv_path))
    if keep:
        scenarios = ScenarioList([scenario.select(*[column for column in keep if column]) for scenario in scenarios])

    models_config = spec.get("models") or []
    if not models_config:
        models_config = [spec.get("model") or {}]
    models = []
    for item in models_config:
        kwargs = {}
        if item.get("service"):
            kwargs["service_name"] = item["service"]
        if item.get("temperature") is not None:
            kwargs["temperature"] = item["temperature"]
        models.append(Model(model_name=item.get("name"), **kwargs))
    return Jobs(survey=survey, scenarios=scenarios, models=ModelList(models))
