from __future__ import annotations

from pathlib import Path
from typing import Any


CHECKLISTS: dict[str, list[str]] = {
    "init": [
        "Create a project: `labeling init <dir> --csv path/to/data.csv`",
        "Use `--id-column` to specify a unique row ID column, or `--add-row-id` to create one.",
    ],
    "spec": [
        "Edit `labeling.yaml` to define your questions, dataset columns, and model.",
        "Validate: `labeling validate`",
        "Generate runnable code: `labeling generate`",
    ],
    "generated": [
        "Create a sample: `labeling sample --n 20`",
        "Make an execution plan: `labeling plan sample --latest`",
        "Run the generated command in `edsl_jobs/job_a/` (outside the CLI).",
        "Record the results: `labeling record run --kind sample --results data/results.sample.json.gz`",
    ],
    "ran": [
        "Preview results: `labeling preview latest --human`",
        "Import labels: `labeling labels import <rater_id> <labels.csv>`",
        "Or export directly: `labeling export`",
    ],
    "done": [
        "Generate a report: `labeling report`",
        "Review exported files in `data/cooked/`.",
    ],
}

_NEXT_STEPS: dict[str, list[dict]] = {
    "init": [
        {"label": "Initialize project", "command": "labeling init <dir> --csv path/to/data.csv"},
    ],
    "spec": [
        {"label": "Validate spec", "command": "labeling validate"},
        {"label": "Generate code", "command": "labeling generate"},
    ],
    "generated": [
        {"label": "Create sample", "command": "labeling sample --n 20"},
        {"label": "Make execution plan", "command": "labeling plan sample --latest"},
    ],
    "ran": [
        {"label": "Preview results", "command": "labeling preview latest"},
        {"label": "Import labels", "command": "labeling labels import <rater_id> <labels.csv>"},
        {"label": "Export final CSV", "command": "labeling export"},
    ],
    "done": [
        {"label": "Generate report", "command": "labeling report"},
    ],
}


def infer_phase(root: Path) -> str:
    ld = root / ".labeling"
    if not (root / "labeling.yaml").exists() and not ld.exists():
        return "init"
    exports = list((ld / "exports").glob("export_*/manifest.json")) if (ld / "exports").exists() else []
    if exports:
        return "done"
    runs = list((ld / "runs").glob("run_*/manifest.json")) if (ld / "runs").exists() else []
    if runs:
        return "ran"
    generated = list((ld / "generated").glob("gen_*/manifest.json")) if (ld / "generated").exists() else []
    if generated:
        return "generated"
    return "spec"


def next_steps(phase: str) -> list[dict]:
    return _NEXT_STEPS.get(phase, [])


def phase_state(root: Path) -> dict[str, Any]:
    ld = root / ".labeling"
    project_exists = (root / "labeling.yaml").exists() or ld.exists()
    phase = infer_phase(root)
    counts: dict[str, int] = {}
    if ld.exists():
        for dirname in ["specs", "generated", "samples", "runs", "labels", "gold", "rules", "aggregations", "exports"]:
            d = ld / dirname
            if d.exists():
                n = len([p for p in d.iterdir() if p.is_dir()])
                if n:
                    counts[dirname] = n
    return {
        "phase": phase,
        "project_exists": project_exists,
        "counts": counts,
        "checklist": CHECKLISTS.get(phase, []),
        "recommended_next_steps": next_steps(phase),
    }
