from __future__ import annotations

from pathlib import Path
from typing import Any

from .core import project_spec_path, urteil_dir

CHECKLISTS: dict[str, list[str]] = {
    "init": [
        "Create a project: `urteil init <dir> --csv path/to/data.csv`",
        "Use `--id-column` to specify a unique row ID column, or `--add-row-id` to create one.",
    ],
    "spec": [
        "Edit `urteil.yaml` to define your questions, dataset columns, and model.",
        "Validate: `urteil validate`",
        "Generate a portable Jobs.ep artifact: `urteil generate`",
    ],
    "generated": [
        "Create a sample: `urteil sample --n 20`",
        "Make an execution plan: `urteil plan sample --latest`",
        "Run the returned `ep run` command outside Urteil.",
        "Record the results: `urteil record run --kind sample --results data/results.sample.ep`",
    ],
    "ran": [
        "Preview results: `urteil preview latest --human`",
        "Use the label_source returned by `record run` directly for metrics and export.",
        "Approve reviewed sample labels: `urteil approve sample`",
    ],
    "done": [
        "Create report-agent inputs: `urteil report context`",
        "Review exported files in `data/cooked/`.",
    ],
}

_NEXT_STEPS: dict[str, list[dict]] = {
    "init": [
        {"label": "Initialize project", "command": "urteil init <dir> --csv path/to/data.csv"},
    ],
    "spec": [
        {"label": "Validate spec", "command": "urteil validate"},
        {"label": "Generate code", "command": "urteil generate"},
    ],
    "generated": [
        {"label": "Create sample", "command": "urteil sample --n 20"},
        {"label": "Make execution plan", "command": "urteil plan sample --latest"},
    ],
    "ran": [
        {"label": "Preview results", "command": "urteil preview latest"},
        {"label": "Export final CSV", "command": "urteil export"},
    ],
    "done": [
        {"label": "Create report context", "command": "urteil report context"},
    ],
}


def infer_phase(root: Path) -> str:
    ld = urteil_dir(root)
    if not (project_spec_path(root)).exists() and not ld.exists():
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
    ld = urteil_dir(root)
    project_exists = (project_spec_path(root)).exists() or ld.exists()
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
