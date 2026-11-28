from __future__ import annotations

import argparse
import gzip
import json
import os
import random
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import yaml

from .core import (
    UrteilError,
    add_synthetic_row_id,
    append_event,
    check_output_path,
    emit,
    ensure_store,
    latest_manifest,
    likely_label_columns,
    load_spec,
    now_id,
    parse_csv_list,
    parse_label_columns,
    profile_dataset,
    project_root,
    project_spec_path,
    read_csv_rows,
    read_json,
    rel,
    sha256_file,
    snapshot_spec,
    spec_dataset_path,
    unique_path,
    update_latest,
    urteil_dir,
    write_csv_rows,
    write_json,
)
from .exports import command_export
from .metrics import command_metrics_classification
from .provenance import check_current_contract, job_contract, load_contract, validate_results
from .sources import (
    NORMALIZED_LABEL_FIELDS,
    label_source_catalog,
    labels_for_source,
    load_all_normalized_labels,
    normalize_results_ep,
    unique_labels,
    unique_source_id,
)
from .spec import build_jobs, validate_spec


def command_init(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.project).resolve()
    root.mkdir(parents=True, exist_ok=True)
    ensure_store(root)
    for d in ["data/uploaded", "data/cooked", "edsl_jobs/job_a", "analysis", "writeup"]:
        (root / d).mkdir(parents=True, exist_ok=True)

    csv_path = Path(args.csv).expanduser().resolve()
    if not csv_path.exists():
        raise UrteilError("missing_csv", f"CSV does not exist: {csv_path}")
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
            "name": "urteil_task",
            "description": "Describe the evaluation task.",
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
    spec_path = project_spec_path(root)
    if not spec_path.exists():
        spec_path.write_text(yaml.safe_dump(spec, sort_keys=False))

    profile = profile_dataset(dataset_path, args.id_column)
    dataset_record = unique_path(urteil_dir(root) / "datasets" / f"dataset_{now_id()}.json")
    write_json(dataset_record, profile)
    snapshot = snapshot_spec(root)
    append_event(root, {"command": "init", "dataset": rel(dataset_record, root)})
    update_latest(root, {"dataset": rel(dataset_record, root), "dataset_path": rel(dataset_path, root)})
    return {
        "ok": True,
        "command": "init",
        "project_root": str(root),
        "created": [rel(dataset_record, root), rel(snapshot, root)],
        "artifacts": {"spec": project_spec_path(root).name, "dataset": rel(dataset_record, root)},
        "warnings": warnings,
        "next": [{"command": "urteil validate", "reason": "Validate the starter urteil.yaml."}],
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
    path = unique_path(urteil_dir(root) / "datasets" / f"profile_{now_id()}.json")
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
        "next": [{"command": "urteil generate", "reason": "Generate runnable project code."}],
    }


def save_jobs_artifact(jobs, path: Path, message: str, *, replace: bool = False) -> None:
    """Save a new artifact; replacement must be explicitly authorized by the caller."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not replace:
        raise UrteilError("would_overwrite", f"Jobs artifact already exists: {path}")
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".jobs-") as temporary:
        staged = Path(temporary) / path.name
        jobs.git.save(str(staged), message=message)
        if replace:
            os.replace(staged, path)
        else:
            # A concurrent writer cannot make an append-only save replace a file.
            try:
                os.link(staged, path)
            except FileExistsError as exc:
                raise UrteilError("would_overwrite", f"Jobs artifact already exists: {path}") from exc


def command_generate(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    spec = load_spec(root)
    errors, warnings = validate_spec(root, spec)
    if errors:
        return {"ok": False, "command": "generate", "project_root": str(root), "errors": errors, "warnings": warnings}
    ts = now_id()
    gen_root = unique_path(urteil_dir(root) / "generated" / f"gen_{ts}")
    job_path = root / "edsl_jobs" / args.job / "jobs.ep"
    if not args.dry_run:
        check_output_path(root, job_path, args.replace_generated)
    jobs = build_jobs(spec, spec_dataset_path(root, spec))
    generated_job = gen_root / "jobs.ep"
    save_jobs_artifact(jobs, generated_job, "Create full evaluation jobs")
    if not args.dry_run:
        if job_path.exists() and not args.replace_generated:
            raise UrteilError(
                "would_overwrite",
                f"Generated Jobs artifact already exists: {rel(job_path, root)}",
                hint="Pass --replace-generated after reviewing the existing artifact.",
            )
        save_jobs_artifact(jobs, job_path, "Create full evaluation jobs", replace=args.replace_generated)
    files = [rel(job_path, root)] if not args.dry_run else []
    manifest = {
        "id": gen_root.name,
        "files": files,
        **job_contract(root, generated_job),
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
            {"command": "urteil sample --n 20", "reason": "Create a small sample before running the full dataset."},
        ],
    }


def command_sample(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    spec = load_spec(root)
    errors, warnings = validate_spec(root, spec)
    if errors:
        return {"ok": False, "command": "sample", "errors": errors, "warnings": warnings}
    csv_path = spec_dataset_path(root, spec)
    columns, rows = read_csv_rows(csv_path)
    selected: list[dict[str, str]]
    strategy = args.strategy
    n = args.n if args.n is not None else (spec.get("quality") or {}).get("sample_size", 20)
    if n <= 0:
        raise UrteilError("invalid_sample_size", "Sample size must be positive.")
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
            raise UrteilError("missing_ids_args", "--ids-from and --id-column are required for ids sampling.")
        _, id_rows = read_csv_rows(Path(args.ids_from))
        ids = {row.get(args.id_column, "") for row in id_rows}
        selected = [row for row in rows if row.get(args.id_column, "") in ids]
    else:
        raise UrteilError("unsupported_strategy", f"Unsupported sample strategy: {strategy}")
    if not selected:
        raise UrteilError("empty_sample", "The sampling criteria selected no rows.")
    ts = now_id()
    path = unique_path(urteil_dir(root) / "samples" / f"sample_{ts}_{strategy}_n{len(selected)}.csv")
    write_csv_rows(path, columns, selected)
    manifest = {
        "id": path.stem,
        "strategy": strategy,
        "rows": len(selected),
        "dataset_path": rel(csv_path, root),
        "dataset_sha256": sha256_file(csv_path),
        "seed": args.seed,
        "spec_sha256": sha256_file(project_spec_path(root)),
    }
    manifest_path = path.with_suffix(".json")
    jobs = build_jobs(spec, path)
    sample_jobs = path.with_name(f"{path.stem}_jobs.ep")
    save_jobs_artifact(jobs, sample_jobs, "Create sample evaluation jobs")
    runnable_jobs = unique_path(root / "edsl_jobs" / "job_a" / "sample_jobs.ep")
    save_jobs_artifact(jobs, runnable_jobs, "Create sample evaluation jobs")
    manifest.update(job_contract(root, sample_jobs))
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
        "next": [{"command": "urteil plan sample --latest", "reason": "Generate the shell command to run the sample."}],
    }


def command_plan(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    latest = latest_manifest(root)
    kind = args.kind
    path = unique_path(urteil_dir(root) / "plans" / f"plan_{now_id()}_{kind}.json")
    reuse = None
    if kind == "sample":
        sample_ref = args.sample or latest.get("sample")
        if not sample_ref:
            raise UrteilError("missing_sample", "Create a sample before planning its execution.")
        sample_path = Path(sample_ref)
        if not sample_path.is_absolute():
            direct = root / sample_path
            sample_path = direct if direct.exists() else urteil_dir(root) / "samples" / sample_path.name
        manifest_path = sample_path.with_suffix(".json")
        if not manifest_path.exists():
            raise UrteilError("missing_sample_manifest", "The sample has no job manifest; create a new sample.")
        contract = read_json(manifest_path)
    elif kind == "full":
        generated_ref = latest.get("generated")
        if not generated_ref:
            raise UrteilError("missing_jobs", "Generate the full Jobs artifact before planning execution.")
        contract = read_json(root / generated_ref / "manifest.json")
    else:
        raise UrteilError("not_implemented", "Incremental planning is not implemented.")
    check_current_contract(root, contract)
    load_contract(root, contract)
    if kind == "full" and args.reuse_approved_sample:
        approval_ref = latest.get("sample_approval")
        if not approval_ref:
            raise UrteilError("missing_sample_approval", "Review and approve a recorded sample before reuse.")
        approval = read_json(root / approval_ref)
        check_current_contract(root, approval)
        sample_run = root / approval["sample_run"]
        if sha256_file(sample_run / "normalized.csv") != approval["normalized_sha256"]:
            raise UrteilError("invalid_sample_provenance", "Approved sample labels have changed.")
        spec = load_spec(root)
        columns, dataset_rows = read_csv_rows(spec_dataset_path(root, spec))
        reused_ids = set(approval["row_ids"])
        id_column = spec["dataset"]["id_column"]
        if not reused_ids <= {row[id_column] for row in dataset_rows}:
            raise UrteilError("invalid_sample_provenance", "Approved sample IDs are outside the dataset.")
        remaining_rows = [row for row in dataset_rows if row[id_column] not in reused_ids]
        if not remaining_rows:
            raise UrteilError("no_remaining_rows", "The approved sample covers the dataset; export its label sources directly.")
        remaining_csv = urteil_dir(root) / "samples" / f"remaining_{path.stem}.csv"
        remaining_jobs = remaining_csv.with_suffix(".ep")
        write_csv_rows(remaining_csv, columns, remaining_rows)
        save_jobs_artifact(build_jobs(spec, remaining_csv), remaining_jobs, "Create jobs excluding approved sample")
        contract = {**contract, "jobs": rel(remaining_jobs, root), "jobs_sha256": sha256_file(remaining_jobs)}
        reuse = {
            "approval": approval_ref,
            "approval_sha256": sha256_file(root / approval_ref),
            "sample_run": approval["sample_run"],
            "sample_results": approval["sample_results"],
            "normalized_sha256": approval["normalized_sha256"],
            "reused_row_ids": sorted(reused_ids),
            "reused_rows": len(reused_ids),
            "remaining_rows": len(remaining_rows),
            "remaining_csv": rel(remaining_csv, root),
            "remaining_jobs": rel(remaining_jobs, root),
        }
    output = f"data/results.{path.stem}.ep"
    plan = {
        "ok": True,
        "command": f"plan {kind}",
        "kind": kind,
        "id": path.stem,
        "project_root": str(root),
        "contract": contract,
        "requires_user_approval": kind == "full",
        "commands": [{"cwd": ".", "argv": ["ep", "run", contract["jobs"], "--output", output], "expected_outputs": [output]}],
        "record_after": {"cwd": ".", "argv": ["urteil", "record", "run", "--kind", kind, "--results", output, "--plan", rel(path, root)]},
        "warnings": [],
    }
    if reuse:
        plan["reuse_approved_sample"] = reuse
    write_json(path, plan)
    update_latest(root, {"plan": rel(path, root), f"{kind}_plan": rel(path, root)})
    append_event(root, {"command": "plan", "kind": kind, "plan": rel(path, root)})
    plan["created"] = [rel(path, root)]
    plan["artifacts"] = {"plan": rel(path, root)}
    plan["next"] = [{**plan["record_after"], "reason": "Record Results after ep finishes, retaining this exact plan."}]
    return plan


def command_approve_sample(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    latest = latest_manifest(root)
    run_ref = latest.get("sample_run") if args.run == "latest" else args.run
    if not run_ref:
        raise UrteilError("missing_sample_run", "No recorded sample run is available to approve.")
    run_dir = Path(run_ref)
    if not run_dir.is_absolute():
        run_dir = root / run_dir
    manifest = read_json(run_dir / "manifest.json")
    if manifest.get("kind") != "sample":
        raise UrteilError("not_sample_run", f"Run {manifest.get('id')!r} is not a sample run.")
    normalized_path = run_dir / "normalized.csv"
    if not normalized_path.exists():
        raise UrteilError("missing_sample_labels", "The sample run has no normalized labels to approve.")
    _, rows = read_csv_rows(normalized_path)
    contract = manifest.get("contract")
    if not contract or not manifest.get("verified"):
        raise UrteilError(
            "unverified_sample_run",
            "Sample reuse requires results verified against their originating plan.",
            hint="Record results using the plan's record_after command, including --plan.",
        )
    check_current_contract(root, contract)
    jobs, spec = load_contract(root, contract)
    if sha256_file(normalized_path) != manifest.get("normalized_sha256"):
        raise UrteilError("invalid_sample_provenance", "Recorded labels have changed.")
    row_ids = sorted({str(s[spec["dataset"]["id_column"]]) for s in jobs.scenarios})
    approval = {
        "id": f"approval_{now_id()}_sample",
        "kind": "sample",
        "approved": True,
        "sample_run": rel(run_dir, root),
        "sample_results": manifest["results"],
        "label_source": manifest.get("label_source"),
        "label_sources": manifest["label_sources"],
        "row_ids": row_ids,
        "rows": len(row_ids),
        "questions": manifest.get("questions", []),
        **contract,
        "normalized_sha256": sha256_file(normalized_path),
    }
    path = unique_path(urteil_dir(root) / "approvals" / f"{approval['id']}.json")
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
                "argv": ["urteil", "plan", "full", "--reuse-approved-sample"],
                "reason": "Build the full-run plan without rerunning approved rows.",
            }
        ],
    }


def command_record_run(args: argparse.Namespace) -> dict[str, Any]:
    from edsl import Results

    root = project_root()
    ensure_store(root)
    results_path = Path(args.results)
    if not results_path.is_absolute():
        results_path = root / results_path
    if not results_path.is_file():
        raise UrteilError("missing_results", f"Results file does not exist: {results_path}")
    if results_path.suffix != ".ep":
        raise UrteilError("invalid_results_format", "Recorded EDSL results must use the portable .ep format.")
    try:
        results = Results.load(str(results_path))
    except Exception as exc:
        raise UrteilError("invalid_results_ep", f"Could not load Results: {results_path}", hint=str(exc)) from exc
    plan = None
    plan_path = None
    contract = None
    spec = load_spec(root)
    if args.plan:
        plan_path = root / args.plan
        plan = read_json(plan_path)
        if plan.get("kind") != args.kind or not plan.get("contract"):
            raise UrteilError("invalid_run_plan", "The originating plan must match the recorded run kind and contain a job contract.")
        contract = plan["contract"]
        jobs, spec = load_contract(root, contract)
        validate_results(results, jobs, spec)
    run_dir = unique_path(urteil_dir(root) / "runs" / f"run_{now_id()}_{args.kind}")
    dest = results_path if args.reference_only else run_dir / results_path.name
    source_id = unique_source_id(root, args.label_source or f"{args.kind}_run")
    normalized, coverage = normalize_results_ep(root, dest, run_dir.name, source_id, results=results, spec=spec)
    provenance = [{"run_id": run_dir.name, "kind": args.kind, "results": rel(dest, root)}]
    reuse = plan.get("reuse_approved_sample") if plan else None
    if reuse:
        if args.kind != "full":
            raise UrteilError("invalid_run_plan", "Only full plans can reuse a sample.")
        approval_path = root / reuse["approval"]
        sample_normalized = root / reuse["sample_run"] / "normalized.csv"
        if sha256_file(approval_path) != reuse["approval_sha256"] or sha256_file(sample_normalized) != reuse["normalized_sha256"]:
            raise UrteilError("invalid_sample_provenance", "Approved sample provenance has changed.")
        _, reused_rows = read_csv_rows(sample_normalized)
        if {row["row_id"] for row in normalized} & set(reuse["reused_row_ids"]):
            raise UrteilError("reused_rows_rerun", "Results rerun approved sample rows.")
        for row in reused_rows:
            identity = row.get("rater_key")
            if identity not in coverage["rater_sources"]:
                raise UrteilError("result_rater_mismatch", "Approved sample and remaining results use different raters.")
            row["rater_id"] = coverage["rater_sources"][identity]
            normalized.append(row)
        provenance.insert(0, {"run_id": Path(reuse["sample_run"]).name, "kind": "approved_sample", "results": reuse["sample_results"]})
    normalized = unique_labels(normalized)
    if not normalized:
        raise UrteilError("empty_results", "Results contain no nonempty labels to record.")
    coverage["rows"] = len({row["row_id"] for row in normalized})
    coverage["labels"] = len(normalized)
    coverage["questions"] = sorted({row["question_name"] for row in normalized})
    coverage["question_coverage"] = {
        question: len({row["row_id"] for row in normalized if row["question_name"] == question})
        for question in coverage["questions"]
    }
    run_dir.mkdir(parents=True, exist_ok=False)
    if not args.reference_only:
        shutil.copy2(results_path, dest)
    write_csv_rows(run_dir / "normalized.csv", NORMALIZED_LABEL_FIELDS, normalized)
    label_source = coverage["label_sources"][0] if len(coverage["label_sources"]) == 1 else None
    manifest = {
        "id": run_dir.name,
        "kind": args.kind,
        "results": rel(dest, root),
        "source_results": rel(results_path, root),
        "sha256": sha256_file(dest),
        "normalized_sha256": sha256_file(run_dir / "normalized.csv"),
        "reference_only": args.reference_only,
        "label_source": label_source,
        **coverage,
        "provenance": provenance,
        "verified": bool(plan),
        "contract": contract,
        "plan": rel(plan_path, root) if plan_path else None,
        "plan_sha256": sha256_file(plan_path) if plan_path else None,
    }
    write_json(run_dir / "manifest.json", manifest)
    update_latest(root, {"run": rel(run_dir, root), f"{args.kind}_run": rel(run_dir, root)})
    append_event(root, {"command": "record run", "run": rel(run_dir, root)})
    next_actions = [{"cwd": ".", "argv": ["urteil", "preview", "latest", "--human"], "reason": "Review recorded labels."}]
    next_actions.extend(
        {"cwd": ".", "argv": ["urteil", "export", "--final-label-source", source], "reason": "Export this individual rater's labels."}
        for source in coverage["label_sources"]
    )
    return {
        "ok": True,
        "command": "record run",
        "project_root": str(root),
        "created": [rel(run_dir, root)],
        "artifacts": {"run": rel(run_dir, root), "results": rel(dest, root), "normalized": rel(run_dir / "normalized.csv", root)},
        "run_id": run_dir.name,
        "label_source": label_source,
        **coverage,
        "verified": bool(plan),
        "warnings": [] if plan else ["No originating --plan supplied. Labels are available for analysis, but this run cannot be approved for sample reuse."],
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
        raise UrteilError("missing_run", "No run target was provided and no latest run exists.")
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
        raise UrteilError("missing_labels", f"Labels file does not exist: {source}")
    if args.rater in {item["id"] for item in label_source_catalog(root)}:
        raise UrteilError("source_collision", f"Source {args.rater!r} already exists; use a new ID for a revision.")
    columns, rows = read_csv_rows(source)
    if not columns:
        raise UrteilError("empty_labels", "The label file has no columns.")
    id_col = args.id_column or ("row_id" if "row_id" in columns else columns[0])
    if id_col not in columns:
        raise UrteilError("unknown_id_column", f"ID column {id_col!r} is not present.")
    normalized: list[dict[str, Any]] = []
    if {"row_id", "rater_id", "question_name", "label_value"}.issubset(columns):
        raters = {row["rater_id"] for row in rows}
        normalized = [{**row, "rater_id": args.rater if len(raters) == 1 else f"{args.rater}__{row['rater_id']}"} for row in rows]
    else:
        if getattr(args, "label_columns", None):
            pairs = parse_label_columns(args.label_columns, columns)
            missing_cols = [col for col, _ in pairs if col not in columns]
            if missing_cols:
                raise UrteilError("unknown_label_column", f"Label columns not present: {', '.join(missing_cols)}")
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
    normalized = unique_labels(normalized)
    source_ids = sorted({row["rater_id"] for row in normalized})
    if set(source_ids) & {item["id"] for item in label_source_catalog(root)}:
        raise UrteilError("source_collision", "An imported source already exists; use a new ID for a revision.")
    ts = now_id()
    import_dir = unique_path(urteil_dir(root) / "labels" / f"import_{ts}_{args.rater}")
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
        "label_sources": source_ids,
        "project_root": str(root),
        "created": [rel(import_dir, root)],
        "artifacts": {"labels_import": rel(import_dir, root), "normalized": rel(import_dir / "normalized.csv", root)},
        "rows": len(normalized),
        "warnings": [],
        "next": [{"command": "urteil export", "reason": "Export the labeled dataset once all labels are imported."}],
    }


def command_gold_import(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    source = Path(args.path)
    if not source.is_absolute():
        source = root / source
    if not source.exists():
        raise UrteilError("missing_gold", f"Gold label file does not exist: {source}")
    columns, rows = read_csv_rows(source)
    id_col = args.id_column or ("row_id" if "row_id" in columns else columns[0])
    pairs = parse_label_columns(args.label_columns or "", columns)
    if not pairs:
        raise UrteilError("missing_label_columns", "No gold label columns were provided or detected.")
    missing = [col for col, _ in pairs if col not in columns]
    if missing:
        raise UrteilError("unknown_gold_column", f"Gold columns are not present: {', '.join(missing)}")
    name = args.name or "gold"
    if name in {item["id"] for item in label_source_catalog(root)}:
        raise UrteilError("source_collision", f"Source {name!r} already exists; use a new ID for a revision.")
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
    normalized = unique_labels(normalized)
    ts = now_id()
    gold_dir = unique_path(urteil_dir(root) / "gold" / f"gold_{ts}_{name}")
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
    base = urteil_dir(root) / base_name
    if target == "latest":
        latest = latest_manifest(root).get(base_name[:-1] if base_name.endswith("s") else base_name)
        if latest:
            path = root / latest
            if path.exists():
                return path
        candidates = sorted([p for p in base.iterdir() if p.is_dir()]) if base.exists() else []
        if candidates:
            return candidates[-1]
        raise UrteilError("missing_artifact", f"No {base_name} artifact exists.")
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
        raise UrteilError("invalid_gold", f"Gold artifact is missing normalized.csv: {gold_dir}")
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
    base = urteil_dir(root) / "gold"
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
        raise UrteilError("missing_terms", "--terms must contain at least one keyword.")
    ts = now_id()
    rule_dir = unique_path(urteil_dir(root) / "rules" / f"rule_{ts}_{args.name}")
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
    base = urteil_dir(root) / "rules"
    if name == "latest":
        return resolve_latest_dir(root, "rules", "latest")
    matches = sorted(base.glob(f"rule_*_{name}"))
    if not matches:
        raise UrteilError("missing_rule", f"No rule named '{name}' exists.")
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
        raise UrteilError("missing_id_column", "An id column is required to apply a rule.")
    columns, rows = read_csv_rows(csv_path)
    if id_column not in columns:
        raise UrteilError("unknown_id_column", f"id column '{id_column}' is not present.")
    field = manifest["field"]
    if field not in columns:
        raise UrteilError("unknown_rule_field", f"Rule field '{field}' is not present.")
    terms = [t.lower() for t in manifest["terms"]]
    out_rows = []
    counts = Counter()
    source_id = unique_source_id(root, manifest["name"])
    for row in rows:
        text = row.get(field, "").lower()
        label = manifest["positive_label"] if any(term in text for term in terms) else manifest["negative_label"]
        counts[label] += 1
        out_rows.append(
            {
                "row_id": row.get(id_column, ""),
                "rater_id": source_id,
                "question_name": manifest["question"],
                "label_value": label,
                "label_raw": label,
                "confidence": "",
                "rationale": "",
                "labeled_at": "",
                "source_file": rel(csv_path, root),
            }
        )
    out_rows = unique_labels(out_rows)
    fields = ["row_id", "rater_id", "question_name", "label_value", "label_raw", "confidence", "rationale", "labeled_at", "source_file"]
    labels_path = unique_path(rule_dir / "labels.csv")
    write_csv_rows(labels_path, fields, out_rows)
    manifest["applied_to"] = rel(csv_path, root)
    manifest["labels"] = rel(labels_path, root)
    manifest["counts"] = dict(counts)
    manifest["label_source"] = source_id
    write_json(labels_path.with_suffix(".json"), manifest)
    update_latest(root, {"rule": rel(rule_dir, root)})
    append_event(root, {"command": "rule apply", "rule": rel(rule_dir, root)})
    return {
        "ok": True,
        "command": "rule apply",
        "label_source": source_id,
        "project_root": str(root),
        "created": [rel(labels_path, root)],
        "artifacts": {"rule": rel(rule_dir, root), "labels": rel(labels_path, root)},
        "counts": dict(counts),
        "warnings": [],
    }


def command_rule_list(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    items = []
    base = urteil_dir(root) / "rules"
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


def command_aggregate_create(args: argparse.Namespace) -> dict[str, Any]:
    root = project_root()
    ensure_store(root)
    if args.method != "majority-vote":
        raise UrteilError("not_implemented", "Only majority-vote aggregation is implemented in the MVP.")
    raters = list(dict.fromkeys(r.strip() for r in args.raters.split(",") if r.strip()))
    available = {item["id"] for item in label_source_catalog(root)}
    if not raters or set(raters) - available:
        raise UrteilError("unknown_label_source", "All requested raters must be existing label sources.")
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
    agg_dir = unique_path(urteil_dir(root) / "aggregations" / f"aggregation_{ts}_majority_vote")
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


def command_status(args: argparse.Namespace) -> dict[str, Any]:
    from .validation import research_evidence
    root = project_root()
    from .workflow import phase_state

    latest = latest_manifest(root)
    labels = load_all_normalized_labels(root)
    sources = label_source_catalog(root, labels)
    datasets = []
    for path in sorted((urteil_dir(root) / "datasets").glob("*.json")):
        item = read_json(path)
        item["id"] = path.stem
        item["path"] = rel(path, root)
        datasets.append(item)
    runs = []
    for path in sorted((urteil_dir(root) / "runs").glob("run_*/manifest.json")):
        item = read_json(path)
        item["path"] = rel(path.parent, root)
        runs.append(item)
    metrics = []
    for path in sorted((urteil_dir(root) / "metrics").glob("*/summary.json")):
        item = read_json(path)
        item["id"] = path.parent.name
        item["path"] = rel(path.parent, root)
        metrics.append(item)
    gold_ids = sorted(
        {
            read_json(path).get("name")
            for path in (urteil_dir(root) / "gold").glob("gold_*/manifest.json")
            if read_json(path).get("name")
        }
    )
    aggregate_ids = sorted(
        {
            read_json(path).get("id")
            for path in (urteil_dir(root) / "aggregations").glob("aggregation_*/manifest.json")
            if read_json(path).get("id")
        }
    )
    blockers = []
    actions = []
    def current_contract(contract):
        if not contract:
            return False
        try:
            check_current_contract(root, contract)
            load_contract(root, contract)
            return True
        except (UrteilError, OSError) as exc:
            blockers.append({"code": "stale_artifact", "message": str(exc)})
            return False

    generated = read_json(root / latest["generated"] / "manifest.json") if latest.get("generated") else {}
    sample_manifest = read_json(root / latest["sample_manifest"]) if latest.get("sample_manifest") else {}
    approval = read_json(root / latest["sample_approval"]) if latest.get("sample_approval") else {}
    jobs_current = current_contract(generated)
    sample_current = current_contract(sample_manifest)
    approval_current = current_contract(approval)
    sample_run = read_json(root / latest["sample_run"] / "manifest.json") if latest.get("sample_run") else {}
    sample_run_current = sample_run.get("verified") and current_contract(sample_run.get("contract"))
    full_run = read_json(root / latest["full_run"] / "manifest.json") if latest.get("full_run") else {}
    full_run_current = full_run.get("verified") and current_contract(full_run.get("contract"))
    approved_all = bool(approval_current and approval.get("rows") == len(read_csv_rows(spec_dataset_path(root, load_spec(root)))[1]))
    if not (project_spec_path(root)).exists():
        blockers.append({"code": "missing_spec", "message": "No urteil.yaml exists."})
        actions.append({"cwd": ".", "argv": ["urteil", "init", ".", "--csv", "<dataset.csv>", "--id-column", "<id>"], "reason": "Initialize a Urteil project with your dataset."})
    elif not jobs_current:
        argv = ["urteil", "generate"]
        if latest.get("jobs"):
            argv.extend(["--job", f"job_{now_id()}"])
        actions.append({"cwd": ".", "argv": argv, "reason": "Build current Jobs without replacing existing artifacts."})
    if jobs_current and not sample_current:
        actions.append({"cwd": ".", "argv": ["urteil", "sample", "--n", "20"], "reason": "Build a low-cost sample job."})
    if sample_current and not sample_run_current:
        actions.append({"cwd": ".", "argv": ["urteil", "plan", "sample", "--latest"], "reason": "Review the sample execution plan."})
    if sample_run_current and not approval_current:
        actions.append({"cwd": ".", "argv": ["urteil", "approve", "sample"], "reason": "Approve reviewed sample labels for reuse."})
    if approval_current and not approved_all and not full_run_current:
        actions.append(
            {
                "cwd": ".",
                "argv": ["urteil", "plan", "full", "--reuse-approved-sample"],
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
                                "urteil",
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
    preferred_run = {}
    if full_run_current or (full_run and not full_run.get("contract") and not sample_run_current):
        preferred_run = full_run
    elif sample_run_current:
        preferred_run = sample_run
    preferred_sources = preferred_run.get("label_sources") or ([preferred_run["label_source"]] if preferred_run.get("label_source") else [])
    for source in preferred_sources:
        output = unique_path(root / "data/cooked" / f"labeled_{source}.csv")
        actions.append({"cwd": ".", "argv": ["urteil", "export", "--final-label-source", source, "--output", rel(output, root)],
                        "reason": "Export the most recently recorded full run." if preferred_run is full_run else "Export available sample labels for review."})
    if sources:
        actions.append({"cwd": ".", "argv": ["urteil", "report", "context"], "reason": "Build bounded inputs for the report agent."})
    from .scoring.integration import scoring_state
    if (project_spec_path(root)).exists() and load_spec(root).get("scoring_codebook"):
        for source in sources:
            actions.append({"cwd": ".", "argv": ["urteil", "scoring", "apply", "<scorecard.json>", "--source", source["id"]],
                            "reason": "Apply a scorecard to saved ratings without model inference."})
    command_name = getattr(args, "command", "status")
    if latest.get("validation_sample"):
        actions.append({"cwd": ".", "argv": ["urteil", "docs", "show", "validation"],
                        "reason": "Resume independent annotation or estimation for the archived validation sample."})
    return {
        "ok": True,
        "command": command_name,
        "project_root": str(root),
        "state": phase_state(root),
        "readiness": {
            "sample_execution": sample_current,
            "sample_reuse": approval_current,
            "full_execution": jobs_current and approval_current and not approved_all,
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
        **research_evidence(root),
        **scoring_state(root),
        "blockers": blockers,
        "next": actions,
        "warnings": [],
    }


def command_report(args: argparse.Namespace) -> dict[str, Any]:
    from .report import gather_report_data, render_html_report, render_markdown_report
    from .report_context import bound_context
    from .scoring.integration import scoring_state
    from .validation import research_evidence

    root = project_root()
    ensure_store(root)
    action = args.report_command
    data = gather_report_data(root)
    if action == "context":
        ts = now_id()
        output = Path(args.output) if args.output else unique_path(urteil_dir(root) / "report_contexts" / f"context_{ts}.json")
        if not output.is_absolute():
            output = root / output
        if args.output:
            check_output_path(root, output, args.replace_output)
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
            "export_coverage": data["export_coverage"],
            "runs": data["runs"],
            "latest": data["latest"],
            **research_evidence(root),
            **scoring_state(root),
            "limitations": [
                "This context is analytical input, not a final reader-facing report.",
                "The report agent owns prose, branding, audience framing, and final canonical paths.",
            ],
        }
        context = bound_context(context)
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
                    "argv": ["urteil", "report", "template"],
                    "reason": "Create a noncanonical report-agent template.",
                }
            ],
        }
    if action == "template":
        output = Path(args.output) if args.output else root / "writeup" / "urteil_report_template.md"
        if not output.is_absolute():
            output = root / output
        check_output_path(root, output, args.replace_output)
        latest_context = sorted((urteil_dir(root) / "report_contexts").glob("context_*.json"))
        context_ref = rel(latest_context[-1], root) if latest_context else "<run `urteil report context`>"
        content = "\n".join(
            [
                "# Urteil evidence handoff",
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
                "## Prompt sensitivity and corrected population estimates",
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
    default_name = "urteil_package_report.html" if fmt == "html" else "urteil_package_report.md"
    output = Path(args.output) if args.output else root / "writeup" / default_name
    if not output.is_absolute():
        output = root / output
    check_output_path(root, output, args.replace_output)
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
        raise UrteilError(
            "unknown_topic",
            f"No doc '{args.topic}'.",
            hint=f"Run `urteil docs list` to see available topics. Available: {available}",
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
    parser = argparse.ArgumentParser(prog="urteil")
    parser.add_argument("--human", action="store_true", help="Render human-readable output.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init")
    p.add_argument("project")
    p.add_argument("--csv", required=True)
    p.add_argument("--id-column")
    p.add_argument("--add-row-id", nargs="?", const="_urteil_row_id", help="Create a synthetic row ID column.")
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
    rp.add_argument("--plan", help="Originating plan JSON, as provided by plan.record_after; required for sample reuse.")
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
    mp.add_argument("--zero-division", choices=["null", "0", "1"], default="null", help="Value for undefined precision/recall/F1 (default: null).")
    mp.set_defaults(func=command_metrics_classification)

    from .stability import command_stability
    from .validation import ANNOTATION_MODES, command_estimate, command_validation_import, command_validation_sample

    mp = metrics_sub.add_parser("stability", help="Compare recorded prompt variants on the same question.")
    mp.add_argument("--question", required=True)
    variant_input = mp.add_mutually_exclusive_group(required=True)
    variant_input.add_argument("--variants", help="JSON declarations; checked against archived jobs when available.")
    variant_input.add_argument("--sources", help="Comma-separated verified sources; derive prompt and model controls from archived jobs.")
    mp.set_defaults(func=command_stability)

    p = sub.add_parser("validation", help="Create blinded probability samples and import human references.")
    validation_sub = p.add_subparsers(dest="validation_command", required=True)
    vp = validation_sub.add_parser("sample")
    vp.add_argument("--candidate", required=True)
    vp.add_argument("--question", required=True)
    vp.add_argument("--n", required=True, type=int)
    vp.add_argument("--seed", type=int, default=1)
    vp.set_defaults(func=command_validation_sample)
    vp = validation_sub.add_parser("import")
    vp.add_argument("sample", help="Archived validation sample path, or latest.")
    vp.add_argument("--path", required=True)
    vp.add_argument("--rater", required=True)
    vp.add_argument("--annotation-mode", required=True, choices=ANNOTATION_MODES)
    vp.set_defaults(func=command_validation_import)

    p = sub.add_parser("estimate", help="Correct finite-dataset prevalence or means using independent validation.")
    estimate_sub = p.add_subparsers(dest="estimate_command", required=True)
    for kind in ("prevalence", "mean"):
        ep = estimate_sub.add_parser(kind)
        ep.add_argument("--sample", required=True)
        ep.add_argument("--reference", required=True)
        ep.add_argument("--confidence", type=float, default=0.95)
        if kind == "prevalence":
            ep.add_argument("--positive-label", required=True)
        else:
            ep.add_argument("--lower", type=float, required=True)
            ep.add_argument("--upper", type=float, required=True)
        ep.set_defaults(func=command_estimate)

    from .simulation import command_simulate
    p = sub.add_parser("simulate", help="Run an offline study of finite-population estimator bias, coverage, and precision.")
    p.add_argument("--output-dir", required=True)
    p.add_argument("--population-size", type=int, default=1000)
    p.add_argument("--sample-sizes", default="10,25,50,100,250,500,1000")
    p.add_argument("--replicates", type=int, default=1000)
    p.add_argument("--seed", type=int, default=1729)
    p.add_argument("--confidence", type=float, default=.95)
    p.set_defaults(func=command_simulate)

    p = sub.add_parser("export")
    p.add_argument("--output", default="data/cooked/labeled_results.csv")
    p.add_argument("--final-label-source")
    p.add_argument("--labels-only", action="store_true", help="Export the label table without joining the source dataset.")
    p.add_argument("--label-prefix", default="label_", help="Prefix for appended label columns (default: label_).")
    p.add_argument("--include-aggregates", action="store_true")
    p.add_argument("--replace-output", action="store_true", help="Explicitly replace an existing export file.")
    p.set_defaults(func=command_export)

    p = sub.add_parser("status")
    p.set_defaults(func=command_status)

    p = sub.add_parser("next", help="Return resumable project state and exact next actions.")
    p.set_defaults(func=command_status)

    p = sub.add_parser("report")
    report_sub = p.add_subparsers(dest="report_command", required=True)
    rp = report_sub.add_parser("context", help="Write bounded JSON inputs for an external report agent.")
    rp.add_argument("--output")
    rp.add_argument("--replace-output", action="store_true")
    rp.set_defaults(func=command_report)
    rp = report_sub.add_parser("template", help="Write a noncanonical Markdown handoff template.")
    rp.add_argument("--output")
    rp.add_argument("--replace-output", action="store_true")
    rp.set_defaults(func=command_report)
    rp = report_sub.add_parser("package", help="Optionally render a standalone package-owned analytical report.")
    rp.add_argument("--format", default="html", choices=["html", "markdown"])
    rp.add_argument("--output", help="Output path (default: writeup/urteil_package_report.{html,md})")
    rp.add_argument("--replace-output", action="store_true")
    rp.set_defaults(func=command_report)

    p = sub.add_parser("guide", help="Read the workflow guide.")
    p.set_defaults(func=command_docs_show, topic="workflow")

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

    from .manual import command_manual
    dp = docs_sub.add_parser("manual", help="Export the mathematical manual and recompute its worked tables offline.")
    dp.add_argument("--output-dir", required=True, help="A new directory for sources, calculations, and optional PDF.")
    dp.add_argument("--pdf", action="store_true", help="Compile with pdflatex (an optional system dependency).")
    dp.set_defaults(func=command_manual)

    from .scoring.cli import register_cli
    register_cli(sub)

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
    except UrteilError as e:
        result = {"ok": False, "command": getattr(args, "command", "unknown"), "errors": [e.to_json()], "warnings": []}
    except Exception as e:
        result = {"ok": False, "command": getattr(args, "command", "unknown"), "errors": [{"code": "internal_error", "message": str(e)}], "warnings": []}
    return emit(result, human=human)


if __name__ == "__main__":
    raise SystemExit(main())
