from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import random
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

LABELING_DIRS = [
    "events",
    "datasets",
    "specs",
    "schemas",
    "generated",
    "plans",
    "approvals",
    "samples",
    "runs",
    "reviews",
    "raters",
    "assignments",
    "labels",
    "gold",
    "reliability",
    "aggregations",
    "metrics",
    "comparisons",
    "adjudications",
    "canonicalizations",
    "rules",
    "exports",
    "manifests",
    "report_contexts",
]

LIKELY_LABEL_NAMES = {
    "label",
    "labels",
    "target",
    "class",
    "category",
    "gold",
    "gold_label",
    "species",
    "sentiment",
    "outcome",
    "y",
}


class LabelingError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        path: str | None = None,
        hint: str = "",
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.path = path
        self.hint = hint
        self.details = details or {}

    def to_json(self) -> dict[str, Any]:
        item = {"code": self.code, "message": self.message}
        if self.path:
            item["path"] = self.path
        if self.hint:
            item["hint"] = self.hint
        item.update(self.details)
        return item


def now_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def project_root() -> Path:
    current = Path.cwd()
    for path in [current, *current.parents]:
        if (path / ".labeling").exists() or (path / "labeling.yaml").exists():
            return path
    return current


def labeling_dir(root: Path) -> Path:
    return root / ".labeling"


def ensure_store(root: Path) -> None:
    base = labeling_dir(root)
    for name in LABELING_DIRS:
        (base / name).mkdir(parents=True, exist_ok=True)


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    if path.suffix:
        stem = path.with_suffix("")
        suffix = path.suffix
    else:
        stem = path
        suffix = ""
    for i in range(2, 1000):
        candidate = Path(f"{stem}_{i}{suffix}")
        if not candidate.exists():
            return candidate
    raise LabelingError("path_collision", f"Could not create a unique append-only path for {path}")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text())


def emit(data: dict[str, Any], human: bool = False) -> int:
    if data.get("command") in {"meta", "agent", "readme"} and "markdown" in data:
        print(data["markdown"])
        return 0 if data.get("ok") else 1
    if human:
        if data.get("ok"):
            print(data.get("message") or json.dumps(data, indent=2))
            artifacts = data.get("artifacts") or {}
            for key, value in artifacts.items():
                print(f"{key}: {value}")
        else:
            for error in data.get("errors", []):
                print(f"{error.get('code')}: {error.get('message')}", file=sys.stderr)
    else:
        print(json.dumps(data, indent=2, sort_keys=True))
    return 0 if data.get("ok") else 1


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_spec(root: Path) -> dict[str, Any]:
    spec_path = root / "labeling.yaml"
    if not spec_path.exists():
        raise LabelingError("missing_spec", "labeling.yaml does not exist.", hint="Run `labeling init <dir> --csv data.csv` to create the project.")
    data = yaml.safe_load(spec_path.read_text()) or {}
    if not isinstance(data, dict):
        raise LabelingError("invalid_spec", "labeling.yaml must contain a mapping.", hint="Check labeling.yaml for YAML syntax errors.")
    return data


def spec_dataset_path(root: Path, spec: dict[str, Any]) -> Path:
    dataset = spec.get("dataset") or {}
    path = dataset.get("path")
    if not path:
        raise LabelingError("missing_dataset_path", "dataset.path is required.", "dataset.path", hint="Set `dataset.path` in labeling.yaml to the relative path of your CSV.")
    p = Path(path)
    return p if p.is_absolute() else root / p


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = [dict(row) for row in reader]
        return list(reader.fieldnames or []), rows


def write_csv_rows(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def likely_label_columns(columns: list[str]) -> list[str]:
    out = []
    for col in columns:
        normalized = col.strip().lower()
        if normalized in LIKELY_LABEL_NAMES or normalized.endswith("_label") or normalized.endswith("_gold"):
            out.append(col)
    return out


def parse_csv_list(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def parse_label_columns(value: str, available: list[str]) -> list[tuple[str, str]]:
    columns = parse_csv_list(value)
    if not columns:
        columns = [c for c in likely_label_columns(available)]
    pairs = []
    for item in columns:
        if ":" in item:
            source, question = item.split(":", 1)
            pairs.append((source.strip(), question.strip()))
        else:
            pairs.append((item, item))
    return pairs


def add_synthetic_row_id(source: Path, output: Path, column: str) -> Path:
    columns, rows = read_csv_rows(source)
    if column in columns:
        return source
    new_columns = [column] + columns
    new_rows = []
    for i, row in enumerate(rows, start=1):
        new_rows.append({column: str(i), **row})
    write_csv_rows(output, new_columns, new_rows)
    return output


def append_event(root: Path, event: dict[str, Any]) -> Path:
    ensure_store(root)
    ts = now_id()
    path = unique_path(labeling_dir(root) / "events" / f"{ts}_{event.get('command', 'event')}.jsonl")
    event = {"created_at": ts, **event}
    path.write_text(json.dumps(event, sort_keys=True) + "\n")
    return path


def update_latest(root: Path, updates: dict[str, Any]) -> Path:
    path = labeling_dir(root) / "manifests" / "latest.json"
    current = read_json(path) if path.exists() else {}
    current.update(updates)
    write_json(path, current)
    return path


def latest_manifest(root: Path) -> dict[str, Any]:
    path = labeling_dir(root) / "manifests" / "latest.json"
    return read_json(path) if path.exists() else {}


def snapshot_spec(root: Path) -> Path:
    ensure_store(root)
    source = root / "labeling.yaml"
    if not source.exists():
        raise LabelingError("missing_spec", "labeling.yaml does not exist.")
    dest = unique_path(labeling_dir(root) / "specs" / f"spec_{now_id()}.yaml")
    shutil.copy2(source, dest)
    update_latest(root, {"spec": rel(dest, root), "spec_sha256": sha256_file(dest)})
    return dest


def profile_dataset(path: Path, id_column: str | None = None) -> dict[str, Any]:
    columns, rows = read_csv_rows(path)
    missing: dict[str, int] = {c: 0 for c in columns}
    lengths: dict[str, list[int]] = {c: [] for c in columns}
    for row in rows:
        for c in columns:
            value = row.get(c, "")
            if value == "" or value is None:
                missing[c] += 1
            lengths[c].append(len(str(value)))
    text_stats = {}
    for c, vals in lengths.items():
        vals_sorted = sorted(vals)
        text_stats[c] = {
            "min": vals_sorted[0] if vals_sorted else 0,
            "max": vals_sorted[-1] if vals_sorted else 0,
            "mean": round(sum(vals_sorted) / len(vals_sorted), 2) if vals_sorted else 0,
        }
    duplicate_ids = 0
    if id_column and id_column in columns:
        ids = [row.get(id_column, "") for row in rows]
        duplicate_ids = len(ids) - len(set(ids))
    return {
        "path": str(path),
        "sha256": sha256_file(path),
        "rows": len(rows),
        "columns": columns,
        "likely_label_columns": likely_label_columns(columns),
        "missing": missing,
        "text_length": text_stats,
        "duplicate_ids": duplicate_ids,
        "sample_rows": rows[:3],
    }


def command_init(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.project).resolve()
    root.mkdir(parents=True, exist_ok=True)
    ensure_store(root)
    for d in ["data/uploaded", "data/cooked", "edsl_jobs/job_a", "analysis", "writeup"]:
        (root / d).mkdir(parents=True, exist_ok=True)

    csv_path = Path(args.csv).expanduser().resolve()
    if not csv_path.exists():
        raise LabelingError("missing_csv", f"CSV does not exist: {csv_path}")
    dataset_path = csv_path
    if args.copy_csv:
        dataset_path = root / "data" / "uploaded" / csv_path.name
        shutil.copy2(csv_path, dataset_path)

    warnings = []
    columns, _ = read_csv_rows(dataset_path)
    if args.add_row_id:
        id_output = root / "data" / "uploaded" / f"{dataset_path.stem}_with_row_id{dataset_path.suffix}"
        dataset_path = add_synthetic_row_id(dataset_path, id_output, args.add_row_id)
        args.id_column = args.add_row_id
        columns, _ = read_csv_rows(dataset_path)
    elif not args.id_column:
        warnings.append("No id column was provided. Use --add-row-id to create a stable synthetic row ID.")

    likely_labels = likely_label_columns(columns)
    if likely_labels:
        warnings.append(
            f"Likely label columns detected: {', '.join(likely_labels)}. Exclude them from prompt fields unless intentional."
        )

    excluded = set(parse_csv_list(args.exclude_columns))
    excluded.update(likely_labels)
    if args.id_column:
        excluded.add(args.id_column)
    if args.columns_used:
        usable = parse_csv_list(args.columns_used)
    else:
        usable = [c for c in columns if c not in excluded]
    spec = {
        "version": 1,
        "dataset": {
            "path": rel(dataset_path, root),
            "id_column": args.id_column,
            "columns_used": usable[:2] if usable else columns[:1],
        },
        "task": {
            "name": "labeling_task",
            "description": "Describe the labeling task.",
            "use_external_knowledge": False,
            "ambiguous_policy": "mark_unclear",
        },
        "model": {"service": "openai", "name": None, "temperature": 0},
        "questions": [
            {
                "name": "label",
                "type": "yes_no",
                "prompt": "Does this row match the target concept?",
                "fields": usable[:2] if usable else columns[:1],
            }
        ],
        "quality": {"sample_size": 20, "require_user_approval_before_full_run": True},
    }
    spec_path = root / "labeling.yaml"
    if not spec_path.exists():
        spec_path.write_text(yaml.safe_dump(spec, sort_keys=False))

    profile = profile_dataset(dataset_path, args.id_column)
    dataset_record = unique_path(labeling_dir(root) / "datasets" / f"dataset_{now_id()}.json")
    write_json(dataset_record, profile)
    snapshot = snapshot_spec(root)
    append_event(root, {"command": "init", "dataset": rel(dataset_record, root)})
    update_latest(root, {"dataset": rel(dataset_record, root), "dataset_path": rel(dataset_path, root)})
    return {
        "ok": True,
        "command": "init",
        "project_root": str(root),
        "created": [rel(dataset_record, root), rel(snapshot, root)],
        "artifacts": {"spec": "labeling.yaml", "dataset": rel(dataset_record, root)},
        "warnings": warnings,
        "next": [{"command": "labeling validate", "reason": "Validate the starter labeling.yaml."}],
    }


def command_inspect(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    if args.csv:
        csv_path = Path(args.csv)
        csv_path = csv_path if csv_path.is_absolute() else root / csv_path
        id_column = args.id_column
    else:
        spec = load_spec(root)
        csv_path = spec_dataset_path(root, spec)
        id_column = (spec.get("dataset") or {}).get("id_column")
    profile = profile_dataset(csv_path, id_column)
    path = unique_path(labeling_dir(root) / "datasets" / f"profile_{now_id()}.json")
    write_json(path, profile)
    append_event(root, {"command": "inspect", "profile": rel(path, root)})
    update_latest(root, {"dataset_profile": rel(path, root)})
    return {
        "ok": True,
        "command": "inspect",
        "project_root": str(root),
        "created": [rel(path, root)],
        "artifacts": {"dataset_profile": rel(path, root)},
        "profile": profile,
        "warnings": [],
    }


def validate_spec(root: Path, spec: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[dict[str, Any]] = []
    warnings: list[str] = []
    dataset = spec.get("dataset") or {}
    questions = spec.get("questions") or []
    try:
        csv_path = spec_dataset_path(root, spec)
        columns, _ = read_csv_rows(csv_path)
    except LabelingError as e:
        return [e.to_json()], warnings
    except FileNotFoundError:
        return [{"code": "missing_dataset", "message": f"Dataset does not exist: {dataset.get('path')}", "path": "dataset.path"}], warnings

    id_column = dataset.get("id_column")
    if id_column and id_column not in columns:
        errors.append({"code": "unknown_id_column", "message": f"id_column '{id_column}' is not present.", "path": "dataset.id_column"})
    for idx, col in enumerate(dataset.get("columns_used") or []):
        if col not in columns:
            errors.append({"code": "unknown_column", "message": f"Column '{col}' is not present.", "path": f"dataset.columns_used[{idx}]"})
    for col, question in (dataset.get("gold_columns") or {}).items():
        if col not in columns:
            errors.append({"code": "unknown_gold_column", "message": f"Gold column '{col}' is not present.", "path": f"dataset.gold_columns.{col}"})

    seen = set()
    qnames = set()
    supported = {"yes_no", "multiple_choice", "list", "free_text", "number"}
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
        if qtype == "multiple_choice" and not q.get("options"):
            errors.append({"code": "missing_options", "message": "multiple_choice questions require options.", "path": f"questions[{i}].options"})
    for i, q in enumerate(questions):
        skip = q.get("skip_if")
        if skip:
            referenced = [name for name in qnames if name in skip]
            if not referenced:
                warnings.append(f"questions[{i}].skip_if does not appear to reference a known question.")
    return errors, warnings


def command_validate(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    spec = load_spec(root)
    errors, warnings = validate_spec(root, spec)
    if errors:
        return {"ok": False, "command": "validate", "project_root": str(root), "errors": errors, "warnings": warnings}
    snapshot = snapshot_spec(root)
    append_event(root, {"command": "validate", "spec": rel(snapshot, root)})
    return {
        "ok": True,
        "command": "validate",
        "project_root": str(root),
        "created": [rel(snapshot, root)],
        "artifacts": {"spec_snapshot": rel(snapshot, root)},
        "warnings": warnings,
        "next": [{"command": "labeling generate", "reason": "Generate runnable project code."}],
    }


def render_field_block(fields: list[str]) -> str:
    return "\\n".join([f"{field}: {{{{ scenario.{field} }}}}" for field in fields])


def build_jobs(spec: dict[str, Any], csv_path: Path):
    """Build an EDSL Jobs object without executing model inference."""
    try:
        from edsl import (
            Jobs,
            Model,
            ModelList,
            QuestionFreeText,
            QuestionList,
            QuestionMultipleChoice,
            QuestionNumerical,
            QuestionYesNo,
            ScenarioList,
            Survey,
        )
    except ImportError as exc:
        raise LabelingError(
            "missing_edsl",
            "EDSL is required to build Jobs.ep artifacts.",
            hint="Install the package dependencies with `python -m pip install -e .`.",
        ) from exc

    question_types = {
        "yes_no": QuestionYesNo,
        "multiple_choice": QuestionMultipleChoice,
        "list": QuestionList,
        "free_text": QuestionFreeText,
        "number": QuestionNumerical,
    }
    questions = []
    for item in spec.get("questions") or []:
        text = (item.get("prompt", "") + "\n\n" + render_field_block(item.get("fields") or [])).strip()
        kwargs = {"question_name": item["name"], "question_text": text}
        if item.get("type") == "multiple_choice":
            kwargs["question_options"] = item.get("options")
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


def save_jobs_artifact(jobs, path: Path, message: str) -> None:
    """Save a portable Jobs.ep artifact, replacing only generated output."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    jobs.git.save(str(path), message=message)


def command_generate(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    spec = load_spec(root)
    errors, warnings = validate_spec(root, spec)
    if errors:
        return {"ok": False, "command": "generate", "project_root": str(root), "errors": errors, "warnings": warnings}
    ts = now_id()
    gen_root = unique_path(labeling_dir(root) / "generated" / f"gen_{ts}")
    jobs = build_jobs(spec, spec_dataset_path(root, spec))
    generated_job = gen_root / "jobs.ep"
    save_jobs_artifact(jobs, generated_job, "Create full labeling jobs")
    job_path = root / "edsl_jobs" / args.job / "jobs.ep"
    if not args.dry_run:
        if job_path.exists() and not args.replace_generated:
            raise LabelingError(
                "would_overwrite",
                f"Generated Jobs artifact already exists: {rel(job_path, root)}",
                hint="Pass --replace-generated after reviewing the existing artifact.",
            )
        save_jobs_artifact(jobs, job_path, "Create full labeling jobs")
    files = [rel(job_path, root)] if not args.dry_run else []
    manifest = {
        "id": f"gen_{ts}",
        "files": files,
        "jobs": rel(generated_job, root),
        "spec_sha256": sha256_file(root / "labeling.yaml"),
        "format": "edsl_jobs_ep",
    }
    write_json(gen_root / "manifest.json", manifest)
    latest_updates = {"generated": rel(gen_root, root)}
    if not args.dry_run:
        latest_updates["jobs"] = rel(job_path, root)
    update_latest(root, latest_updates)
    append_event(root, {"command": "generate", "generated": rel(gen_root, root)})
    return {
        "ok": True,
        "command": "generate",
        "project_root": str(root),
        "created": [rel(gen_root, root)],
        "artifacts": {"generated": rel(gen_root, root), "jobs": rel(job_path, root) if not args.dry_run else rel(generated_job, root)},
        "warnings": warnings,
        "next": [
            {"command": "labeling sample --n 20", "reason": "Create a small sample before running the full dataset."},
        ],
    }


def command_sample(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    spec = load_spec(root)
    csv_path = spec_dataset_path(root, spec)
    columns, rows = read_csv_rows(csv_path)
    selected: list[dict[str, str]]
    strategy = args.strategy
    n = args.n or (spec.get("quality") or {}).get("sample_size") or 20
    rng = random.Random(args.seed)
    if strategy == "random":
        selected = rng.sample(rows, min(n, len(rows)))
    elif strategy == "keyword":
        terms = [t.strip().lower() for t in (args.terms or "").split(",") if t.strip()]
        field = args.field
        def hit(row: dict[str, str]) -> bool:
            text = " ".join([row.get(field, "")] if field else row.values()).lower()
            return any(term in text for term in terms)
        matched = [row for row in rows if hit(row)]
        selected = matched[:n]
    elif strategy == "longest":
        field = args.field or ((spec.get("dataset") or {}).get("columns_used") or columns)[0]
        selected = sorted(rows, key=lambda r: len(r.get(field, "")), reverse=True)[:n]
    elif strategy == "ids":
        if not args.ids_from or not args.id_column:
            raise LabelingError("missing_ids_args", "--ids-from and --id-column are required for ids sampling.")
        _, id_rows = read_csv_rows(Path(args.ids_from))
        ids = {row.get(args.id_column, "") for row in id_rows}
        selected = [row for row in rows if row.get(args.id_column, "") in ids]
    else:
        raise LabelingError("unsupported_strategy", f"Unsupported sample strategy: {strategy}")
    ts = now_id()
    path = unique_path(labeling_dir(root) / "samples" / f"sample_{ts}_{strategy}_n{len(selected)}.csv")
    write_csv_rows(path, columns, selected)
    manifest = {
        "id": path.stem,
        "strategy": strategy,
        "rows": len(selected),
        "dataset_path": rel(csv_path, root),
        "dataset_sha256": sha256_file(csv_path),
        "seed": args.seed,
        "spec_sha256": sha256_file(root / "labeling.yaml"),
    }
    manifest_path = path.with_suffix(".json")
    write_json(manifest_path, manifest)
    jobs = build_jobs(spec, path)
    sample_jobs = path.with_name(f"{path.stem}_jobs.ep")
    save_jobs_artifact(jobs, sample_jobs, "Create sample labeling jobs")
    runnable_jobs = root / "edsl_jobs" / "job_a" / "sample_jobs.ep"
    save_jobs_artifact(jobs, runnable_jobs, "Create sample labeling jobs")
    manifest["jobs"] = rel(sample_jobs, root)
    write_json(manifest_path, manifest)
    update_latest(
        root,
        {"sample": rel(path, root), "sample_manifest": rel(manifest_path, root), "sample_jobs": rel(runnable_jobs, root)},
    )
    append_event(root, {"command": "sample", "sample": rel(path, root)})
    return {
        "ok": True,
        "command": "sample",
        "project_root": str(root),
        "created": [rel(path, root), rel(manifest_path, root), rel(sample_jobs, root), rel(runnable_jobs, root)],
        "artifacts": {
            "sample": rel(path, root),
            "manifest": rel(manifest_path, root),
            "jobs": rel(runnable_jobs, root),
        },
        "warnings": [],
        "next": [{"command": "labeling plan sample --latest", "reason": "Generate the shell command to run the sample."}],
    }


def command_plan(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    latest = latest_manifest(root)
    kind = args.kind
    ts = now_id()
    commands = []
    reuse_approved_sample = None
    if kind == "sample":
        sample = args.sample or latest.get("sample")
        if not sample:
            raise LabelingError("missing_sample", "No sample was provided and no latest sample exists.")
        jobs_path = latest.get("sample_jobs")
        if args.sample:
            sample_path = Path(args.sample)
            if not sample_path.is_absolute():
                direct_path = root / sample_path
                sample_path = direct_path if direct_path.exists() else labeling_dir(root) / "samples" / sample_path.name
            candidate = sample_path.with_name(f"{sample_path.stem}_jobs.ep")
            jobs_path = rel(candidate, root) if candidate.exists() else None
        if not jobs_path:
            raise LabelingError("missing_sample_jobs", "No sample Jobs.ep artifact exists.", hint="Run `labeling sample` again.")
        commands.append({
            "cwd": ".",
            "argv": ["ep", "run", jobs_path, "--output", "data/results.sample.ep"],
            "expected_outputs": ["data/results.sample.ep"],
        })
    elif kind == "full":
        jobs_path = Path(latest.get("jobs") or "edsl_jobs/job_a/jobs.ep")
        if not jobs_path.is_absolute():
            jobs_path = root / jobs_path
        if not jobs_path.exists():
            raise LabelingError("missing_jobs", "Full Jobs.ep artifact does not exist.", hint="Run `labeling generate`.")
        if args.reuse_approved_sample:
            approval_ref = latest.get("sample_approval")
            if not approval_ref:
                raise LabelingError(
                    "missing_sample_approval",
                    "No approved sample is available for reuse.",
                    hint="Review the sample and run `labeling approve sample`.",
                )
            approval = read_json(root / approval_ref)
            current_spec_sha = sha256_file(root / "labeling.yaml")
            if approval.get("spec_sha256") != current_spec_sha:
                raise LabelingError(
                    "stale_sample_approval",
                    "The approved sample used a different labeling spec or model configuration.",
                    hint="Generate and review a new sample before requesting reuse.",
                )
            generated_ref = latest.get("generated")
            generated_manifest = read_json(root / generated_ref / "manifest.json") if generated_ref else {}
            if generated_manifest.get("spec_sha256") != current_spec_sha:
                raise LabelingError(
                    "stale_full_jobs",
                    "The full Jobs.ep artifact was generated from a different spec.",
                    hint="Run `labeling generate --replace-generated` before planning the full run.",
                )
            spec = load_spec(root)
            dataset_path = spec_dataset_path(root, spec)
            columns, dataset_rows = read_csv_rows(dataset_path)
            id_column = (spec.get("dataset") or {}).get("id_column")
            reused_ids = set(approval.get("row_ids") or [])
            remaining_rows = [row for row in dataset_rows if str(row.get(id_column, "")) not in reused_ids]
            if not remaining_rows:
                raise LabelingError("no_remaining_rows", "The approved sample already covers every dataset row.")
            remaining_csv = unique_path(labeling_dir(root) / "samples" / f"remaining_{ts}.csv")
            write_csv_rows(remaining_csv, columns, remaining_rows)
            remaining_jobs = root / "edsl_jobs" / "job_a" / "remaining_jobs.ep"
            save_jobs_artifact(build_jobs(spec, remaining_csv), remaining_jobs, "Create labeling jobs excluding approved sample")
            jobs_path = remaining_jobs
            reuse_approved_sample = {
                "approval": approval_ref,
                "sample_run": approval["sample_run"],
                "sample_results": approval["sample_results"],
                "reused_row_ids": sorted(reused_ids),
                "reused_rows": len(reused_ids),
                "remaining_rows": len(remaining_rows),
                "remaining_csv": rel(remaining_csv, root),
                "remaining_jobs": rel(remaining_jobs, root),
                "spec_sha256": current_spec_sha,
            }
        commands.append({
            "cwd": ".",
            "argv": ["ep", "run", rel(jobs_path, root), "--output", "data/results.ep"],
            "expected_outputs": ["data/results.ep"],
        })
    elif kind == "incremental":
        raise LabelingError("not_implemented", "Incremental planning is not implemented in the MVP.")
    else:
        raise LabelingError("unsupported_plan", f"Unsupported plan kind: {kind}")
    plan = {
        "ok": True,
        "command": f"plan {kind}",
        "id": f"plan_{ts}_{kind}",
        "project_root": str(root),
        "requires_user_approval": kind == "full",
        "commands": commands,
        "record_after": {
            "cwd": ".",
            "argv": [
                "labeling",
                "record",
                "run",
                "--kind",
                kind,
                "--results",
                commands[0]["expected_outputs"][0],
            ],
        },
        "warnings": [],
    }
    if reuse_approved_sample:
        plan["reuse_approved_sample"] = reuse_approved_sample
    path = unique_path(labeling_dir(root) / "plans" / f"plan_{ts}_{kind}.json")
    write_json(path, plan)
    update_latest(root, {"plan": rel(path, root)})
    append_event(root, {"command": "plan", "kind": kind, "plan": rel(path, root)})
    plan["created"] = [rel(path, root)]
    plan["artifacts"] = {"plan": rel(path, root)}
    plan["next"] = [
        {
            **plan["record_after"],
            "reason": "Record and normalize the Results.ep artifact after `ep` finishes.",
        }
    ]
    return plan


def command_approve_sample(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    latest = latest_manifest(root)
    run_ref = latest.get("sample_run") if args.run == "latest" else args.run
    if not run_ref:
        raise LabelingError("missing_sample_run", "No recorded sample run is available to approve.")
    run_dir = Path(run_ref)
    if not run_dir.is_absolute():
        run_dir = root / run_dir
    manifest = read_json(run_dir / "manifest.json")
    if manifest.get("kind") != "sample":
        raise LabelingError("not_sample_run", f"Run {manifest.get('id')!r} is not a sample run.")
    normalized_path = run_dir / "normalized.csv"
    if not normalized_path.exists():
        raise LabelingError("missing_sample_labels", "The sample run has no normalized labels to approve.")
    _, rows = read_csv_rows(normalized_path)
    sample_manifest_ref = manifest.get("sample_manifest") or latest.get("sample_manifest")
    sample_manifest = read_json(root / sample_manifest_ref) if sample_manifest_ref else {}
    current_spec_sha = sha256_file(root / "labeling.yaml")
    if sample_manifest.get("spec_sha256") != current_spec_sha:
        raise LabelingError(
            "stale_sample_run",
            "The latest sample was built from a different spec or model configuration.",
            hint="Generate and record a new sample before approving it.",
        )
    row_ids = sorted({row.get("row_id", "") for row in rows if row.get("row_id")})
    approval = {
        "id": f"approval_{now_id()}_sample",
        "kind": "sample",
        "approved": True,
        "sample_run": rel(run_dir, root),
        "sample_results": manifest["results"],
        "label_source": manifest.get("label_source"),
        "row_ids": row_ids,
        "rows": len(row_ids),
        "questions": manifest.get("questions", []),
        "spec_sha256": current_spec_sha,
    }
    path = unique_path(labeling_dir(root) / "approvals" / f"{approval['id']}.json")
    write_json(path, approval)
    update_latest(root, {"sample_approval": rel(path, root)})
    append_event(root, {"command": "approve sample", "approval": rel(path, root)})
    return {
        "ok": True,
        "command": "approve sample",
        "project_root": str(root),
        "approval": approval,
        "artifacts": {"approval": rel(path, root)},
        "warnings": [],
        "next": [
            {
                "cwd": ".",
                "argv": ["labeling", "plan", "full", "--reuse-approved-sample"],
                "reason": "Build the full-run plan without rerunning approved rows.",
            }
        ],
    }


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


def normalize_results_ep(root: Path, results_path: Path, run_id: str, source_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    try:
        from edsl import Results

        results = Results.load(str(results_path))
    except Exception as exc:
        raise LabelingError(
            "invalid_results_ep",
            f"Could not load EDSL Results artifact: {results_path}",
            hint=str(exc),
        ) from exc

    spec = load_spec(root)
    id_column = (spec.get("dataset") or {}).get("id_column")
    if not id_column:
        raise LabelingError("missing_id_column", "dataset.id_column is required to normalize recorded results.")
    normalized: list[dict[str, Any]] = []
    models: set[str] = set()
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
                    "rater_id": source_id,
                    "question_name": str(question),
                    "label_value": value if isinstance(value, str) else json.dumps(value, sort_keys=True),
                    "label_raw": value if isinstance(value, str) else json.dumps(value, sort_keys=True),
                    "confidence": "",
                    "rationale": "",
                    "labeled_at": "",
                    "source_file": rel(results_path, root),
                    "model": model_name,
                    "run_id": run_id,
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
    }


def command_record_run(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    results = Path(args.results)
    if not results.is_absolute():
        results = root / results
    if not results.exists():
        raise LabelingError("missing_results", f"Results file does not exist: {results}")
    if results.suffix != ".ep":
        raise LabelingError(
            "invalid_results_format",
            "Recorded EDSL results must use the portable .ep format.",
            path=str(results),
            hint="Run the generated Jobs artifact with `ep run <jobs.ep> --output <results.ep>`.",
        )
    ts = now_id()
    run_dir = unique_path(labeling_dir(root) / "runs" / f"run_{ts}_{args.kind}")
    run_dir.mkdir(parents=True, exist_ok=False)
    dest = run_dir / results.name
    if args.reference_only:
        dest = results
    else:
        shutil.copy2(results, dest)
    source_id = unique_source_id(root, args.label_source or f"{args.kind}_run")
    normalized, coverage = normalize_results_ep(root, dest, run_dir.name, source_id)
    provenance = [{"run_id": run_dir.name, "kind": args.kind, "results": rel(dest, root)}]
    latest_plan_ref = latest_manifest(root).get("plan")
    if args.kind == "full" and latest_plan_ref:
        latest_plan_path = root / latest_plan_ref
        latest_plan = read_json(latest_plan_path) if latest_plan_path.exists() else {}
        reuse = latest_plan.get("reuse_approved_sample")
        if reuse:
            sample_run_dir = root / reuse["sample_run"]
            sample_normalized = sample_run_dir / "normalized.csv"
            if not sample_normalized.exists():
                raise LabelingError("missing_reused_labels", "Approved sample run is missing normalized labels.")
            _, reused_rows = read_csv_rows(sample_normalized)
            reused_ids = {row.get("row_id", "") for row in reused_rows}
            new_ids = {row.get("row_id", "") for row in normalized}
            duplicate_ids = sorted(reused_ids & new_ids)
            if duplicate_ids:
                raise LabelingError(
                    "reused_rows_rerun",
                    "The remaining Results artifact contains approved sample rows.",
                    details={"duplicate_row_ids": duplicate_ids},
                )
            expected_remaining = int(reuse.get("remaining_rows", 0))
            if len(new_ids) != expected_remaining:
                raise LabelingError(
                    "incomplete_remaining_results",
                    f"Expected {expected_remaining} remaining result rows but found {len(new_ids)}.",
                    details={"expected_rows": expected_remaining, "actual_rows": len(new_ids)},
                )
            for row in reused_rows:
                row["rater_id"] = source_id
                normalized.append(row)
            provenance.insert(0, {"run_id": sample_run_dir.name, "kind": "approved_sample", "results": reuse["sample_results"]})
            coverage["rows"] = len({row["row_id"] for row in normalized})
            coverage["labels"] = len(normalized)
            coverage["questions"] = sorted({row["question_name"] for row in normalized})
            coverage["question_coverage"] = {
                question: len({row["row_id"] for row in normalized if row["question_name"] == question})
                for question in coverage["questions"]
            }
    write_csv_rows(run_dir / "normalized.csv", NORMALIZED_LABEL_FIELDS, normalized)
    manifest = {
        "id": run_dir.name,
        "kind": args.kind,
        "results": rel(dest, root),
        "source_results": rel(results, root),
        "sha256": sha256_file(results),
        "reference_only": args.reference_only,
        "label_source": source_id,
        **coverage,
        "provenance": provenance,
    }
    if args.kind == "sample":
        manifest["sample_manifest"] = latest_manifest(root).get("sample_manifest")
    write_json(run_dir / "manifest.json", manifest)
    update_latest(root, {"run": rel(run_dir, root), f"{args.kind}_run": rel(run_dir, root)})
    append_event(root, {"command": "record run", "run": rel(run_dir, root)})
    next_actions = [
        {"cwd": ".", "argv": ["labeling", "preview", "latest", "--human"], "reason": "Review recorded labels."},
        {
            "cwd": ".",
            "argv": ["labeling", "export", "--final-label-source", source_id],
            "reason": "Export this label source.",
        },
    ]
    all_rows = load_all_normalized_labels(root)
    for other in label_source_catalog(root, all_rows):
        if other["id"] == source_id:
            continue
        for question in sorted(set(other["questions"]) & set(coverage["questions"])):
            if set(labels_for_source(all_rows, other["id"], question)) & set(
                labels_for_source(all_rows, source_id, question)
            ):
                next_actions.insert(
                    1,
                    {
                        "cwd": ".",
                        "argv": [
                            "labeling",
                            "metrics",
                            "classification",
                            "--reference",
                            other["id"],
                            "--candidate",
                            source_id,
                            "--question",
                            question,
                        ],
                        "reason": "Compare the recorded run with an overlapping label source.",
                    },
                )
                break
    return {
        "ok": True,
        "command": "record run",
        "project_root": str(root),
        "created": [rel(run_dir, root), rel(run_dir / "manifest.json", root)],
        "artifacts": {
            "run": rel(run_dir, root),
            "results": rel(dest, root),
            "normalized": rel(run_dir / "normalized.csv", root),
        },
        "run_id": run_dir.name,
        "label_source": source_id,
        **coverage,
        "warnings": [],
        "next": next_actions,
    }


def read_result_preview(path: Path, max_rows: int) -> list[dict[str, Any]]:
    if path.suffix == ".ep":
        try:
            from edsl import Results

            results = Results.load(str(path))
            dataset = results.select("scenario.*", "answer.*")
            rows = dataset.to_dicts() if hasattr(dataset, "to_dicts") else dataset.to_list()
            return rows[:max_rows]
        except Exception as exc:
            return [{"preview_unavailable": str(path), "reason": str(exc)}]
    if path.suffix == ".csv":
        _, rows = read_csv_rows(path)
        return rows[:max_rows]
    opener = gzip.open if path.suffix == ".gz" else open
    try:
        with opener(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data[:max_rows]
        if isinstance(data, dict):
            for key in ["rows", "data", "results"]:
                if isinstance(data.get(key), list):
                    return data[key][:max_rows]
            return [data]
    except Exception:
        return [{"preview_unavailable": str(path), "reason": "Unsupported result format for MVP preview."}]
    return []


def command_preview(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    latest = latest_manifest(root)
    run_ref = latest.get("run") if args.target == "latest" else args.target
    if not run_ref:
        raise LabelingError("missing_run", "No run target was provided and no latest run exists.")
    run_dir = Path(run_ref)
    if not run_dir.is_absolute():
        run_dir = root / run_dir
    manifest = read_json(run_dir / "manifest.json")
    results = Path(manifest["results"])
    if not results.is_absolute():
        results = root / results
    rows = read_result_preview(results, args.max_rows)
    out = {"ok": True, "command": "preview", "project_root": str(root), "run": rel(run_dir, root), "rows": rows, "warnings": []}
    if args.output:
        output = Path(args.output)
        if not output.is_absolute():
            output = root / output
        if rows:
            write_csv_rows(output, list(rows[0].keys()), rows)
        else:
            write_csv_rows(output, [], [])
        out["created"] = [rel(output, root)]
        out["artifacts"] = {"preview": rel(output, root)}
    return out


def command_labels_import(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    source = Path(args.path)
    if not source.is_absolute():
        source = root / source
    if not source.exists():
        raise LabelingError("missing_labels", f"Labels file does not exist: {source}")
    columns, rows = read_csv_rows(source)
    id_col = args.id_column or ("row_id" if "row_id" in columns else columns[0])
    normalized: list[dict[str, Any]] = []
    if {"row_id", "rater_id", "question_name", "label_value"}.issubset(columns):
        normalized = rows
    else:
        if getattr(args, "label_columns", None):
            pairs = parse_label_columns(args.label_columns, columns)
            missing_cols = [col for col, _ in pairs if col not in columns]
            if missing_cols:
                raise LabelingError("unknown_label_column", f"Label columns not present: {', '.join(missing_cols)}")
        else:
            skip = {id_col, "rater_id", "confidence", "rationale", "labeled_at", "source_file"}
            pairs = [(col, col) for col in columns if col not in skip]
        for row in rows:
            for source_col, question in pairs:
                value = row.get(source_col, "")
                if value == "":
                    continue
                normalized.append(
                    {
                        "row_id": row.get(id_col, ""),
                        "rater_id": args.rater,
                        "question_name": question,
                        "label_value": value,
                        "label_raw": value,
                        "confidence": row.get("confidence", ""),
                        "rationale": row.get("rationale", ""),
                        "labeled_at": row.get("labeled_at", ""),
                        "source_file": rel(source, root),
                    }
                )
    ts = now_id()
    import_dir = unique_path(labeling_dir(root) / "labels" / f"import_{ts}_{args.rater}")
    import_dir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(source, import_dir / f"original{source.suffix}")
    fields = ["row_id", "rater_id", "question_name", "label_value", "label_raw", "confidence", "rationale", "labeled_at", "source_file"]
    write_csv_rows(import_dir / "normalized.csv", fields, normalized)
    manifest = {"id": import_dir.name, "rater_id": args.rater, "source": rel(source, root), "rows": len(normalized)}
    write_json(import_dir / "manifest.json", manifest)
    update_latest(root, {"labels_import": rel(import_dir, root)})
    append_event(root, {"command": "labels import", "import": rel(import_dir, root)})
    return {
        "ok": True,
        "command": "labels import",
        "project_root": str(root),
        "created": [rel(import_dir, root)],
        "artifacts": {"labels_import": rel(import_dir, root), "normalized": rel(import_dir / "normalized.csv", root)},
        "rows": len(normalized),
        "warnings": [],
        "next": [{"command": "labeling export", "reason": "Export the labeled dataset once all labels are imported."}],
    }


def command_gold_import(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    source = Path(args.path)
    if not source.is_absolute():
        source = root / source
    if not source.exists():
        raise LabelingError("missing_gold", f"Gold label file does not exist: {source}")
    columns, rows = read_csv_rows(source)
    id_col = args.id_column or ("row_id" if "row_id" in columns else columns[0])
    pairs = parse_label_columns(args.label_columns or "", columns)
    if not pairs:
        raise LabelingError("missing_label_columns", "No gold label columns were provided or detected.")
    missing = [col for col, _ in pairs if col not in columns]
    if missing:
        raise LabelingError("unknown_gold_column", f"Gold columns are not present: {', '.join(missing)}")
    name = args.name or "gold"
    normalized = []
    for row in rows:
        for source_col, question in pairs:
            value = row.get(source_col, "")
            if value == "":
                continue
            normalized.append(
                {
                    "row_id": row.get(id_col, ""),
                    "rater_id": name,
                    "question_name": question,
                    "label_value": value,
                    "label_raw": value,
                    "confidence": "",
                    "rationale": "",
                    "labeled_at": "",
                    "source_file": rel(source, root),
                }
            )
    ts = now_id()
    gold_dir = unique_path(labeling_dir(root) / "gold" / f"gold_{ts}_{name}")
    gold_dir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(source, gold_dir / f"original{source.suffix}")
    fields = ["row_id", "rater_id", "question_name", "label_value", "label_raw", "confidence", "rationale", "labeled_at", "source_file"]
    write_csv_rows(gold_dir / "normalized.csv", fields, normalized)
    manifest = {
        "id": gold_dir.name,
        "name": name,
        "source": rel(source, root),
        "id_column": id_col,
        "label_columns": [{"source": source_col, "question": question} for source_col, question in pairs],
        "rows": len(normalized),
        "sha256": sha256_file(source),
    }
    write_json(gold_dir / "manifest.json", manifest)
    update_latest(root, {"gold": rel(gold_dir, root)})
    append_event(root, {"command": "gold import", "gold": rel(gold_dir, root)})
    return {
        "ok": True,
        "command": "gold import",
        "project_root": str(root),
        "created": [rel(gold_dir, root)],
        "artifacts": {"gold": rel(gold_dir, root), "normalized": rel(gold_dir / "normalized.csv", root)},
        "rows": len(normalized),
        "warnings": [],
    }


def resolve_latest_dir(root: Path, base_name: str, target: str) -> Path:
    base = labeling_dir(root) / base_name
    if target == "latest":
        latest = latest_manifest(root).get(base_name[:-1] if base_name.endswith("s") else base_name)
        if latest:
            path = root / latest
            if path.exists():
                return path
        candidates = sorted([p for p in base.iterdir() if p.is_dir()]) if base.exists() else []
        if candidates:
            return candidates[-1]
        raise LabelingError("missing_artifact", f"No {base_name} artifact exists.")
    path = Path(target)
    if not path.is_absolute():
        path = root / path
    return path


def command_gold_validate(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    gold_dir = resolve_latest_dir(root, "gold", args.target)
    manifest = read_json(gold_dir / "manifest.json")
    normalized = gold_dir / "normalized.csv"
    if not normalized.exists():
        raise LabelingError("invalid_gold", f"Gold artifact is missing normalized.csv: {gold_dir}")
    _, rows = read_csv_rows(normalized)
    return {
        "ok": True,
        "command": "gold validate",
        "project_root": str(root),
        "artifacts": {"gold": rel(gold_dir, root), "normalized": rel(normalized, root)},
        "manifest": manifest,
        "rows": len(rows),
        "warnings": [],
    }


def command_gold_list(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    base = labeling_dir(root) / "gold"
    items = []
    if base.exists():
        for manifest_path in sorted(base.glob("gold_*/manifest.json")):
            manifest = read_json(manifest_path)
            manifest["path"] = rel(manifest_path.parent, root)
            items.append(manifest)
    return {"ok": True, "command": "gold list", "project_root": str(root), "gold": items, "warnings": []}


def command_gold_show(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    gold_dir = resolve_latest_dir(root, "gold", args.target)
    return {
        "ok": True,
        "command": "gold show",
        "project_root": str(root),
        "artifacts": {"gold": rel(gold_dir, root)},
        "manifest": read_json(gold_dir / "manifest.json"),
        "warnings": [],
    }


def command_rule_create(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    terms = parse_csv_list(args.terms)
    if not terms:
        raise LabelingError("missing_terms", "--terms must contain at least one keyword.")
    ts = now_id()
    rule_dir = unique_path(labeling_dir(root) / "rules" / f"rule_{ts}_{args.name}")
    rule_dir.mkdir(parents=True, exist_ok=False)
    manifest = {
        "id": rule_dir.name,
        "name": args.name,
        "kind": "keyword",
        "field": args.field,
        "terms": terms,
        "question": args.question,
        "positive_label": args.positive_label,
        "negative_label": args.negative_label,
    }
    write_json(rule_dir / "manifest.json", manifest)
    update_latest(root, {"rule": rel(rule_dir, root)})
    append_event(root, {"command": "rule create", "rule": rel(rule_dir, root)})
    return {
        "ok": True,
        "command": "rule create",
        "project_root": str(root),
        "created": [rel(rule_dir, root)],
        "artifacts": {"rule": rel(rule_dir, root)},
        "warnings": [],
    }


def find_rule(root: Path, name: str) -> Path:
    base = labeling_dir(root) / "rules"
    if name == "latest":
        return resolve_latest_dir(root, "rules", "latest")
    matches = sorted(base.glob(f"rule_*_{name}"))
    if not matches:
        raise LabelingError("missing_rule", f"No rule named '{name}' exists.")
    return matches[-1]


def command_rule_apply(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    rule_dir = find_rule(root, args.name)
    manifest = read_json(rule_dir / "manifest.json")
    if args.csv:
        csv_path = Path(args.csv)
        if not csv_path.is_absolute():
            csv_path = root / csv_path
        id_column = args.id_column
    else:
        spec = load_spec(root)
        csv_path = spec_dataset_path(root, spec)
        id_column = args.id_column or (spec.get("dataset") or {}).get("id_column")
    if not id_column:
        raise LabelingError("missing_id_column", "An id column is required to apply a rule.")
    columns, rows = read_csv_rows(csv_path)
    if id_column not in columns:
        raise LabelingError("unknown_id_column", f"id column '{id_column}' is not present.")
    field = manifest["field"]
    if field not in columns:
        raise LabelingError("unknown_rule_field", f"Rule field '{field}' is not present.")
    terms = [t.lower() for t in manifest["terms"]]
    out_rows = []
    counts = Counter()
    for row in rows:
        text = row.get(field, "").lower()
        label = manifest["positive_label"] if any(term in text for term in terms) else manifest["negative_label"]
        counts[label] += 1
        out_rows.append(
            {
                "row_id": row.get(id_column, ""),
                "rater_id": manifest["name"],
                "question_name": manifest["question"],
                "label_value": label,
                "label_raw": label,
                "confidence": "",
                "rationale": "",
                "labeled_at": "",
                "source_file": rel(csv_path, root),
            }
        )
    fields = ["row_id", "rater_id", "question_name", "label_value", "label_raw", "confidence", "rationale", "labeled_at", "source_file"]
    labels_path = unique_path(rule_dir / "labels.csv")
    write_csv_rows(labels_path, fields, out_rows)
    manifest["applied_to"] = rel(csv_path, root)
    manifest["labels"] = rel(labels_path, root)
    manifest["counts"] = dict(counts)
    write_json(rule_dir / "manifest.json", manifest)
    update_latest(root, {"rule": rel(rule_dir, root)})
    append_event(root, {"command": "rule apply", "rule": rel(rule_dir, root)})
    return {
        "ok": True,
        "command": "rule apply",
        "project_root": str(root),
        "created": [rel(labels_path, root)],
        "artifacts": {"rule": rel(rule_dir, root), "labels": rel(labels_path, root)},
        "counts": dict(counts),
        "warnings": [],
    }


def command_rule_list(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    items = []
    base = labeling_dir(root) / "rules"
    if base.exists():
        for manifest_path in sorted(base.glob("rule_*/manifest.json")):
            manifest = read_json(manifest_path)
            manifest["path"] = rel(manifest_path.parent, root)
            items.append(manifest)
    return {"ok": True, "command": "rule list", "project_root": str(root), "rules": items, "warnings": []}


def command_rule_show(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    rule_dir = find_rule(root, args.name)
    return {
        "ok": True,
        "command": "rule show",
        "project_root": str(root),
        "artifacts": {"rule": rel(rule_dir, root)},
        "manifest": read_json(rule_dir / "manifest.json"),
        "warnings": [],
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
    return rows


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
            }
        )
    return catalog


def command_aggregate_create(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    if args.method != "majority-vote":
        raise LabelingError("not_implemented", "Only majority-vote aggregation is implemented in the MVP.")
    raters = [r.strip() for r in args.raters.split(",") if r.strip()]
    labels = [
        row for row in load_all_normalized_labels(root)
        if row.get("rater_id") in raters and (not args.question or row.get("question_name") == args.question)
    ]
    grouped: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in labels:
        grouped[(row.get("row_id", ""), row.get("question_name", ""))].append(row)
    out_rows = []
    ties = []
    disagreements = []
    for (row_id, question), group in sorted(grouped.items()):
        counts = Counter(row.get("label_value", "") for row in group)
        top = counts.most_common()
        if not top:
            continue
        tie = len(top) > 1 and top[0][1] == top[1][1]
        label_value = args.tie_policy if tie else top[0][0]
        unique_values = len(counts)
        row = {
            "row_id": row_id,
            "question_name": question,
            "aggregate_id": "",
            "aggregate_method": args.method,
            "label_value": label_value,
            "label_raw": json.dumps(dict(counts), sort_keys=True),
            "support_count": top[0][1],
            "source_count": len(group),
            "source_raters": ",".join(sorted({g.get("rater_id", "") for g in group})),
            "tie_status": "tie" if tie else "none",
            "missing_count": max(0, len(raters) - len({g.get("rater_id", "") for g in group})),
            "aggregation_status": "tie" if tie else "ok",
        }
        out_rows.append(row)
        if tie:
            ties.append(row)
        if unique_values > 1:
            disagreements.append(row)
    ts = now_id()
    agg_dir = unique_path(labeling_dir(root) / "aggregations" / f"aggregation_{ts}_majority_vote")
    agg_dir.mkdir(parents=True, exist_ok=False)
    aggregate_id = agg_dir.name
    for row in out_rows:
        row["aggregate_id"] = aggregate_id
    fields = ["row_id", "question_name", "aggregate_id", "aggregate_method", "label_value", "label_raw", "support_count", "source_count", "source_raters", "tie_status", "missing_count", "aggregation_status"]
    write_csv_rows(agg_dir / "aggregated_labels.csv", fields, out_rows)
    write_csv_rows(agg_dir / "ties.csv", fields, ties)
    write_csv_rows(agg_dir / "disagreements.csv", fields, disagreements)
    manifest = {"id": aggregate_id, "method": args.method, "raters": raters, "question": args.question, "rows": len(out_rows), "ties": len(ties)}
    write_json(agg_dir / "manifest.json", manifest)
    update_latest(root, {"aggregation": rel(agg_dir, root)})
    append_event(root, {"command": "aggregate create", "aggregation": rel(agg_dir, root)})
    return {
        "ok": True,
        "command": "aggregate create",
        "project_root": str(root),
        "created": [rel(agg_dir, root)],
        "artifacts": {"aggregation": rel(agg_dir, root), "aggregated_labels": rel(agg_dir / "aggregated_labels.csv", root)},
        "rows": len(out_rows),
        "warnings": [],
    }


def labels_for_source(rows: list[dict[str, str]], source: str, question: str | None) -> dict[tuple[str, str], str]:
    return {
        (row.get("row_id", ""), row.get("question_name", "")): row.get("label_value", "")
        for row in rows
        if row.get("rater_id") == source and (not question or row.get("question_name") == question)
    }


def command_metrics_classification(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    rows = load_all_normalized_labels(root)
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

    cand_label_set = set(cand.values())
    ref_label_set = set(ref.values())
    if keys and len(cand_label_set) <= 2 and len(ref_label_set) > 2:
        warnings.append(
            f"Candidate {args.candidate!r} uses binary labels {sorted(cand_label_set)}; "
            f"reference {args.reference!r} has {len(ref_label_set)} classes "
            f"({', '.join(sorted(ref_label_set))}). "
            "Overall accuracy is not meaningful for this comparison."
        )

    tp = fp = fn = tn = 0
    correct = 0
    labels = sorted(set(ref.values()) | set(cand.values()))
    positive = args.positive_label or (labels[0] if len(labels) == 2 else None)
    confusion: Counter[tuple[str, str]] = Counter()
    examples = []
    for key in keys:
        r = ref[key]
        c = cand[key]
        confusion[(r, c)] += 1
        if r == c:
            correct += 1
        else:
            examples.append({"row_id": key[0], "question_name": key[1], "reference": r, "candidate": c})
        if positive is not None:
            if r == positive and c == positive:
                tp += 1
            elif r != positive and c == positive:
                fp += 1
            elif r == positive and c != positive:
                fn += 1
            else:
                tn += 1
    accuracy = correct / len(keys) if keys else 0
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = (2 * precision * recall / (precision + recall)) if precision is not None and recall is not None and (precision + recall) else None
    ts = now_id()
    metrics_dir = unique_path(labeling_dir(root) / "metrics" / f"classification_{ts}")
    metrics_dir.mkdir(parents=True, exist_ok=False)
    summary = {
        "reference": args.reference,
        "candidate": args.candidate,
        "question": args.question,
        "n": len(keys),
        "accuracy": accuracy,
        "positive_label": positive,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }
    write_json(metrics_dir / "summary.json", summary)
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
        "artifacts": {"metrics": rel(metrics_dir, root), "summary": rel(metrics_dir / "summary.json", root)},
        "summary": summary,
        "warnings": warnings,
    }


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
    wide: dict[str, dict[str, Any]] = defaultdict(dict)
    for row in labels:
        rid = row.get("row_id", "")
        q = row.get("question_name", "")
        source = row.get("rater_id", "")
        if not rid or not q:
            continue
        wide[rid]["row_id"] = rid
        col = f"label_{q}" if final_source else f"label_{q}_{source}"
        wide[rid][col] = row.get("label_value", "")
    output = Path(args.output)
    if not output.is_absolute():
        output = root / output
    rows = list(wide.values())
    fields = sorted({key for row in rows for key in row.keys()})
    if "row_id" in fields:
        fields = ["row_id"] + [f for f in fields if f != "row_id"]
    write_csv_rows(output, fields, rows)
    ts = now_id()
    export_dir = unique_path(labeling_dir(root) / "exports" / f"export_{ts}")
    export_dir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(output, export_dir / output.name)
    manifest = {"id": export_dir.name, "output": rel(output, root), "rows": len(rows), "final_label_source": final_source}
    write_json(export_dir / "manifest.json", manifest)
    update_latest(root, {"export": rel(export_dir, root)})
    append_event(root, {"command": "export", "export": rel(export_dir, root)})
    return {
        "ok": True,
        "command": "export",
        "project_root": str(root),
        "created": [rel(output, root), rel(export_dir, root)],
        "artifacts": {"output": rel(output, root), "export": rel(export_dir, root)},
        "rows": len(rows),
        "warnings": [],
        "next": [{"command": "labeling report", "reason": "Generate a quality report for the labeled dataset."}],
    }


def command_status(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    from .workflow import phase_state

    latest = latest_manifest(root)
    labels = load_all_normalized_labels(root)
    sources = label_source_catalog(root, labels)
    datasets = []
    for path in sorted((labeling_dir(root) / "datasets").glob("*.json")):
        item = read_json(path)
        item["id"] = path.stem
        item["path"] = rel(path, root)
        datasets.append(item)
    runs = []
    for path in sorted((labeling_dir(root) / "runs").glob("run_*/manifest.json")):
        item = read_json(path)
        item["path"] = rel(path.parent, root)
        runs.append(item)
    metrics = []
    for path in sorted((labeling_dir(root) / "metrics").glob("*/summary.json")):
        item = read_json(path)
        item["id"] = path.parent.name
        item["path"] = rel(path.parent, root)
        metrics.append(item)
    gold_ids = sorted(
        {
            read_json(path).get("name")
            for path in (labeling_dir(root) / "gold").glob("gold_*/manifest.json")
            if read_json(path).get("name")
        }
    )
    aggregate_ids = sorted(
        {
            read_json(path).get("id")
            for path in (labeling_dir(root) / "aggregations").glob("aggregation_*/manifest.json")
            if read_json(path).get("id")
        }
    )
    blockers = []
    actions = []
    if not (root / "labeling.yaml").exists():
        blockers.append({"code": "missing_spec", "message": "No labeling.yaml exists."})
    elif not latest.get("jobs"):
        actions.append({"cwd": ".", "argv": ["labeling", "generate"], "reason": "Build the full Jobs.ep artifact."})
    if latest.get("jobs") and not latest.get("sample"):
        actions.append({"cwd": ".", "argv": ["labeling", "sample", "--n", "20"], "reason": "Build a low-cost sample job."})
    if latest.get("sample_jobs") and not latest.get("sample_run"):
        actions.append({"cwd": ".", "argv": ["labeling", "plan", "sample", "--latest"], "reason": "Review the sample execution plan."})
    if latest.get("sample_run") and not latest.get("sample_approval"):
        actions.append({"cwd": ".", "argv": ["labeling", "approve", "sample"], "reason": "Approve reviewed sample labels for reuse."})
    if latest.get("sample_approval") and not latest.get("full_run"):
        actions.append(
            {
                "cwd": ".",
                "argv": ["labeling", "plan", "full", "--reuse-approved-sample"],
                "reason": "Build a full plan excluding approved sample rows.",
            }
        )
    common_metrics = []
    for reference in sources:
        for candidate in sources:
            if reference["id"] >= candidate["id"]:
                continue
            for question in sorted(set(reference["questions"]) & set(candidate["questions"])):
                ref_ids = labels_for_source(labels, reference["id"], question)
                cand_ids = labels_for_source(labels, candidate["id"], question)
                overlap = len(set(ref_ids) & set(cand_ids))
                if overlap:
                    common_metrics.append(
                        {
                            "reference": reference["id"],
                            "candidate": candidate["id"],
                            "question": question,
                            "overlap_rows": overlap,
                            "argv": [
                                "labeling",
                                "metrics",
                                "classification",
                                "--reference",
                                reference["id"],
                                "--candidate",
                                candidate["id"],
                                "--question",
                                question,
                            ],
                        }
                    )
    if common_metrics and not metrics:
        actions.append({"cwd": ".", "argv": common_metrics[0]["argv"], "reason": "Evaluate overlapping label sources."})
    if len(sources) >= 2 and not common_metrics:
        blockers.append(
            {
                "code": "no_metric_overlap",
                "message": "Available label sources have no overlapping row/question coverage.",
                "source_ids": [source["id"] for source in sources],
            }
        )
    run_sources = [source for source in sources if source["run_ids"]]
    if run_sources:
        actions.append(
            {
                "cwd": ".",
                "argv": ["labeling", "export", "--final-label-source", run_sources[-1]["id"]],
                "reason": "Export a recorded run label source.",
            }
        )
    if sources:
        actions.append({"cwd": ".", "argv": ["labeling", "report", "context"], "reason": "Build bounded inputs for the report agent."})
    command_name = getattr(args, "command", "status")
    return {
        "ok": True,
        "command": command_name,
        "project_root": str(root),
        "state": phase_state(root),
        "readiness": {
            "sample_execution": bool(latest.get("sample_jobs")),
            "sample_reuse": bool(latest.get("sample_approval")),
            "full_execution": bool(latest.get("jobs")),
            "metrics": bool(common_metrics),
            "export": bool(sources),
            "report_context": bool(sources),
        },
        "approvals": {
            "sample": latest.get("sample_approval"),
            "full_execution_requires_user_approval": True,
            "full_run_recorded": bool(latest.get("full_run")),
        },
        "latest": latest,
        "datasets": datasets,
        "runs": runs,
        "label_sources": sources,
        "gold_sources": gold_ids,
        "aggregate_sources": aggregate_ids,
        "metric_comparisons": common_metrics,
        "metrics": metrics,
        "blockers": blockers,
        "next": actions,
        "warnings": [],
    }


def command_report(args: argparse.Namespace) -> dict[str, Any]:
    from .report import gather_report_data, render_html_report, render_markdown_report

    root = project_root()
    ensure_store(root)
    action = args.report_command
    data = gather_report_data(root)
    if action == "context":
        ts = now_id()
        output = Path(args.output) if args.output else labeling_dir(root) / "report_contexts" / f"context_{ts}.json"
        if not output.is_absolute():
            output = root / output
        context = {
            "schema_version": "1.0",
            "generated_at": data["generated_at"],
            "task": data["task"],
            "dataset": data["spec"].get("dataset", {}),
            "questions": data["spec"].get("questions", []),
            "models": data["models_cfg"],
            "label_sources": label_source_catalog(root, data["labels"]),
            "distributions": {
                question: {source: dict(counts) for source, counts in source_counts.items()}
                for question, source_counts in data["distributions"].items()
            },
            "metrics": data["metrics_list"],
            "runs": data["runs"],
            "latest": data["latest"],
            "limitations": [
                "This context is analytical input, not a final reader-facing report.",
                "The report agent owns prose, branding, audience framing, and final canonical paths.",
            ],
        }
        write_json(output, context)
        append_event(root, {"command": "report context", "output": rel(output, root)})
        return {
            "ok": True,
            "command": "report context",
            "project_root": str(root),
            "created": [rel(output, root)],
            "artifacts": {"context": rel(output, root)},
            "context": context,
            "warnings": [],
            "next": [
                {
                    "cwd": ".",
                    "argv": ["labeling", "report", "template"],
                    "reason": "Create a noncanonical report-agent template.",
                }
            ],
        }
    if action == "template":
        output = Path(args.output) if args.output else root / "writeup" / "labeling_report_template.md"
        if not output.is_absolute():
            output = root / output
        latest_context = sorted((labeling_dir(root) / "report_contexts").glob("context_*.json"))
        context_ref = rel(latest_context[-1], root) if latest_context else "<run `labeling report context`>"
        content = "\n".join(
            [
                "# Labeling evidence handoff",
                "",
                f"Context: `{context_ref}`",
                "",
                "## Study and rubric",
                "",
                "## Dataset and run provenance",
                "",
                "## Label distributions and quality evidence",
                "",
                "## Gold comparison and disagreements",
                "",
                "## Limitations",
                "",
                "> This is a report-agent input template, not the final reader-facing report.",
                "",
            ]
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content, encoding="utf-8")
        append_event(root, {"command": "report template", "output": rel(output, root)})
        return {
            "ok": True,
            "command": "report template",
            "project_root": str(root),
            "created": [rel(output, root)],
            "artifacts": {"template": rel(output, root)},
            "warnings": [],
        }
    fmt = args.format
    default_name = "labeling_package_report.html" if fmt == "html" else "labeling_package_report.md"
    output = Path(args.output) if args.output else root / "writeup" / default_name
    if not output.is_absolute():
        output = root / output
    output.parent.mkdir(parents=True, exist_ok=True)

    content = render_html_report(data) if fmt == "html" else render_markdown_report(data)
    output.write_text(content, encoding="utf-8")

    append_event(root, {"command": "report", "output": rel(output, root), "format": fmt})
    return {
        "ok": True,
        "command": "report package",
        "project_root": str(root),
        "created": [rel(output, root)],
        "artifacts": {"report": rel(output, root)},
        "format": fmt,
        "warnings": [],
    }


def command_docs_list(args: argparse.Namespace) -> dict[str, Any]:
    from .docs import DOCS
    topics = [{"topic": k, "title": v["title"], "summary": v["summary"]} for k, v in DOCS.items()]
    if args.human:
        lines = ["Available docs:\n"]
        for t in topics:
            lines.append(f"  {t['topic']:20s}  {t['summary']}")
        return {"ok": True, "command": "docs list", "topics": topics, "message": "\n".join(lines), "warnings": []}
    return {"ok": True, "command": "docs list", "topics": topics, "warnings": []}


def command_docs_show(args: argparse.Namespace) -> dict[str, Any]:
    from .docs import DOCS, load_doc
    if args.topic not in DOCS:
        available = ", ".join(DOCS.keys())
        raise LabelingError(
            "unknown_topic",
            f"No doc '{args.topic}'.",
            hint=f"Run `labeling docs list` to see available topics. Available: {available}",
        )
    text = load_doc(args.topic)
    return {"ok": True, "command": "docs show", "topic": args.topic, "markdown": text, "message": text, "warnings": []}


def command_docs_search(args: argparse.Namespace) -> dict[str, Any]:
    from .docs import search_docs
    matches = search_docs(args.query)
    if args.human:
        if not matches:
            return {"ok": True, "command": "docs search", "query": args.query, "matches": [], "message": f"No results for '{args.query}'.", "warnings": []}
        lines = [f"Results for '{args.query}':\n"]
        for m in matches:
            lines.append(f"  [{m['topic']}] {m['title']}")
            lines.append(f"    {m.get('snippet', '')[:120]}")
        return {"ok": True, "command": "docs search", "query": args.query, "matches": matches, "message": "\n".join(lines), "warnings": []}
    return {"ok": True, "command": "docs search", "query": args.query, "matches": matches, "warnings": []}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="labeling")
    parser.add_argument("--human", action="store_true", help="Render human-readable output.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init")
    p.add_argument("project")
    p.add_argument("--csv", required=True)
    p.add_argument("--id-column")
    p.add_argument("--add-row-id", nargs="?", const="_labeling_row_id", help="Create a synthetic row ID column.")
    p.add_argument("--columns-used", help="Comma-separated dataset columns to include in generated prompts.")
    p.add_argument("--exclude-columns", help="Comma-separated dataset columns to exclude from generated prompts.")
    p.add_argument("--copy-csv", action="store_true")
    p.set_defaults(func=command_init)

    p = sub.add_parser("inspect")
    p.add_argument("--csv")
    p.add_argument("--id-column")
    p.set_defaults(func=command_inspect)

    p = sub.add_parser("validate")
    p.add_argument("--strict", action="store_true")
    p.set_defaults(func=command_validate)

    p = sub.add_parser("generate")
    p.add_argument("--job", default="job_a")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--replace-generated", action="store_true")
    p.set_defaults(func=command_generate)

    p = sub.add_parser("sample")
    p.add_argument("--strategy", default="random", choices=["random", "keyword", "longest", "ids"])
    p.add_argument("--n", type=int)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--field")
    p.add_argument("--terms")
    p.add_argument("--ids-from")
    p.add_argument("--id-column")
    p.set_defaults(func=command_sample)

    p = sub.add_parser("plan")
    p.add_argument("kind", choices=["sample", "full", "incremental"])
    p.add_argument("--sample")
    p.add_argument("--latest", action="store_true")
    p.add_argument("--reuse-approved-sample", action="store_true")
    p.set_defaults(func=command_plan)

    p = sub.add_parser("approve")
    approve_sub = p.add_subparsers(dest="approve_command", required=True)
    ap = approve_sub.add_parser("sample", help="Approve a reviewed sample run for reuse in the full run.")
    ap.add_argument("--run", default="latest")
    ap.set_defaults(func=command_approve_sample)

    p = sub.add_parser("record")
    rec_sub = p.add_subparsers(dest="record_command", required=True)
    rp = rec_sub.add_parser("run")
    rp.add_argument("--kind", required=True, choices=["sample", "full", "incremental"])
    rp.add_argument("--results", required=True)
    rp.add_argument("--label-source", help="Stable label-source ID (defaults to sample_run or full_run).")
    rp.add_argument("--reference-only", action="store_true")
    rp.set_defaults(func=command_record_run)

    p = sub.add_parser("preview")
    p.add_argument("target", nargs="?", default="latest")
    p.add_argument("--max-rows", type=int, default=10)
    p.add_argument("--output")
    p.set_defaults(func=command_preview)

    p = sub.add_parser("labels")
    labels_sub = p.add_subparsers(dest="labels_command", required=True)
    lp = labels_sub.add_parser("import")
    lp.add_argument("rater")
    lp.add_argument("path")
    lp.add_argument("--id-column")
    lp.add_argument("--label-columns", help="Comma-separated columns or source:question mappings to import as labels.")
    lp.set_defaults(func=command_labels_import)

    p = sub.add_parser("gold")
    gold_sub = p.add_subparsers(dest="gold_command", required=True)
    gp = gold_sub.add_parser("import")
    gp.add_argument("path")
    gp.add_argument("--id-column")
    gp.add_argument("--label-columns", help="Comma-separated columns or source:question mappings.")
    gp.add_argument("--name")
    gp.set_defaults(func=command_gold_import)
    gp = gold_sub.add_parser("validate")
    gp.add_argument("target", nargs="?", default="latest")
    gp.set_defaults(func=command_gold_validate)
    gp = gold_sub.add_parser("list")
    gp.set_defaults(func=command_gold_list)
    gp = gold_sub.add_parser("show")
    gp.add_argument("target", nargs="?", default="latest")
    gp.set_defaults(func=command_gold_show)

    p = sub.add_parser("rule")
    rule_sub = p.add_subparsers(dest="rule_command", required=True)
    rp = rule_sub.add_parser("create")
    rp.add_argument("name")
    rp.add_argument("--field", required=True)
    rp.add_argument("--terms", required=True)
    rp.add_argument("--question", required=True)
    rp.add_argument("--positive-label", "--label", dest="positive_label", default="Yes")
    rp.add_argument("--negative-label", default="No")
    rp.set_defaults(func=command_rule_create)
    rp = rule_sub.add_parser("apply")
    rp.add_argument("name")
    rp.add_argument("--csv")
    rp.add_argument("--id-column")
    rp.set_defaults(func=command_rule_apply)
    rp = rule_sub.add_parser("list")
    rp.set_defaults(func=command_rule_list)
    rp = rule_sub.add_parser("show")
    rp.add_argument("name")
    rp.set_defaults(func=command_rule_show)

    p = sub.add_parser("aggregate")
    agg_sub = p.add_subparsers(dest="aggregate_command", required=True)
    ap = agg_sub.add_parser("create")
    ap.add_argument("--method", required=True)
    ap.add_argument("--raters", required=True)
    ap.add_argument("--question")
    ap.add_argument("--tie-policy", default="mark_unclear")
    ap.set_defaults(func=command_aggregate_create)

    p = sub.add_parser("metrics")
    metrics_sub = p.add_subparsers(dest="metrics_command", required=True)
    mp = metrics_sub.add_parser("classification")
    mp.add_argument("--reference", required=True)
    mp.add_argument("--candidate", required=True)
    mp.add_argument("--question")
    mp.add_argument("--positive-label")
    mp.set_defaults(func=command_metrics_classification)

    p = sub.add_parser("export")
    p.add_argument("--output", default="data/cooked/labeled_results.csv")
    p.add_argument("--final-label-source")
    p.add_argument("--include-aggregates", action="store_true")
    p.set_defaults(func=command_export)

    p = sub.add_parser("status")
    p.set_defaults(func=command_status)

    p = sub.add_parser("next", help="Return resumable project state and exact next actions.")
    p.set_defaults(func=command_status)

    p = sub.add_parser("report")
    report_sub = p.add_subparsers(dest="report_command", required=True)
    rp = report_sub.add_parser("context", help="Write bounded JSON inputs for an external report agent.")
    rp.add_argument("--output")
    rp.set_defaults(func=command_report)
    rp = report_sub.add_parser("template", help="Write a noncanonical Markdown handoff template.")
    rp.add_argument("--output")
    rp.set_defaults(func=command_report)
    rp = report_sub.add_parser("package", help="Optionally render a standalone package-owned analytical report.")
    rp.add_argument("--format", default="html", choices=["html", "markdown"])
    rp.add_argument("--output", help="Output path (default: writeup/labeling_package_report.{html,md})")
    rp.set_defaults(func=command_report)

    p = sub.add_parser("docs", help="Read built-in documentation.")
    docs_sub = p.add_subparsers(dest="docs_command", required=True)
    dp = docs_sub.add_parser("list", help="List available doc topics.")
    dp.set_defaults(func=command_docs_list)
    dp = docs_sub.add_parser("show", help="Show a doc topic.")
    dp.add_argument("topic", help="Topic name (e.g. overview, getting-started, workflow, data-model, troubleshooting)")
    dp.set_defaults(func=command_docs_show)
    dp = docs_sub.add_parser("search", help="Search docs by keyword.")
    dp.add_argument("query", help="Search query")
    dp.set_defaults(func=command_docs_search)

    return parser


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    human = "--human" in argv
    argv = [arg for arg in argv if arg != "--human"]
    parser = build_parser()
    args = parser.parse_args(argv)
    args.human = human
    try:
        result = args.func(args)
    except LabelingError as e:
        result = {"ok": False, "command": getattr(args, "command", "unknown"), "errors": [e.to_json()], "warnings": []}
    except Exception as e:
        result = {"ok": False, "command": getattr(args, "command", "unknown"), "errors": [{"code": "internal_error", "message": str(e)}], "warnings": []}
    return emit(result, human=human)


if __name__ == "__main__":
    raise SystemExit(main())
