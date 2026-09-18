from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

URTEIL_DIRS = [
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
    "validation",
    "estimates",
    "scores",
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


class UrteilError(Exception):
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
        if any((path / name).exists() for name in (".urteil", "urteil.yaml", ".labeling", "labeling.yaml")):
            return path
    return current


def project_names(root: Path) -> tuple[str, str]:
    current = (root / "urteil.yaml").exists() or (root / ".urteil").exists()
    legacy = (root / "labeling.yaml").exists() or (root / ".labeling").exists()
    if current and legacy:
        raise UrteilError("ambiguous_project", "Both Urteil and legacy Labeling project markers exist.",
                          hint="Keep one project layout per directory; do not merge or rename audit paths blindly.")
    return ("labeling.yaml", ".labeling") if legacy else ("urteil.yaml", ".urteil")


def project_spec_path(root: Path) -> Path:
    return root / project_names(root)[0]


def urteil_dir(root: Path) -> Path:
    return root / project_names(root)[1]


def ensure_store(root: Path) -> None:
    base = urteil_dir(root)
    for name in URTEIL_DIRS:
        (base / name).mkdir(parents=True, exist_ok=True)


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def check_output_path(root: Path, path: Path, replace: bool = False) -> None:
    """Public output options cannot replace audit records or source inputs."""
    resolved = path.resolve()
    if any(resolved.is_relative_to((root / name).resolve()) for name in (".urteil", ".labeling")):
        raise UrteilError("protected_output", "Choose an output path outside the .urteil audit store.")
    protected = {root / "urteil.yaml", root / "labeling.yaml"}
    if (project_spec_path(root)).exists():
        protected.add(spec_dataset_path(root, load_spec(root)))
    if resolved in {p.resolve() for p in protected}:
        raise UrteilError("protected_output", "Output cannot replace the spec or source dataset.")
    if path.exists() and not replace:
        raise UrteilError("would_overwrite", f"Output already exists: {path}",
                            hint="Choose a new output path or pass --replace-output after reviewing the existing file.")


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
    raise UrteilError("path_collision", f"Could not create a unique append-only path for {path}")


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
    spec_path = project_spec_path(root)
    if not spec_path.exists():
        raise UrteilError("missing_spec", "urteil.yaml does not exist.", hint="Run `urteil init <dir> --csv data.csv` to create the project.")
    data = yaml.safe_load(spec_path.read_text()) or {}
    if not isinstance(data, dict):
        raise UrteilError("invalid_spec", "urteil.yaml must contain a mapping.", hint="Check urteil.yaml for YAML syntax errors.")
    return data


def spec_dataset_path(root: Path, spec: dict[str, Any]) -> Path:
    dataset = spec.get("dataset") or {}
    path = dataset.get("path")
    if not path:
        raise UrteilError("missing_dataset_path", "dataset.path is required.", "dataset.path", hint="Set `dataset.path` in urteil.yaml to the relative path of your CSV.")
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
    path = unique_path(urteil_dir(root) / "events" / f"{ts}_{event.get('command', 'event')}.jsonl")
    event = {"created_at": ts, **event}
    path.write_text(json.dumps(event, sort_keys=True) + "\n")
    return path


def update_latest(root: Path, updates: dict[str, Any]) -> Path:
    path = urteil_dir(root) / "manifests" / "latest.json"
    current = read_json(path) if path.exists() else {}
    current.update(updates)
    write_json(path, current)
    return path


def latest_manifest(root: Path) -> dict[str, Any]:
    path = urteil_dir(root) / "manifests" / "latest.json"
    return read_json(path) if path.exists() else {}


def snapshot_spec(root: Path) -> Path:
    ensure_store(root)
    source = project_spec_path(root)
    if not source.exists():
        raise UrteilError("missing_spec", "urteil.yaml does not exist.")
    dest = unique_path(urteil_dir(root) / "specs" / f"spec_{now_id()}.yaml")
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


# Compatibility for Python callers migrating from the labeling namespace.
LabelingError = UrteilError
LABELING_DIRS = URTEIL_DIRS
labeling_dir = urteil_dir
