"""Immutable job contracts and validation of externally executed results."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from .core import LabelingError, load_spec, rel, sha256_file, snapshot_spec, spec_dataset_path


def fingerprint(value: Any) -> str:
    if hasattr(value, "to_dict"):
        value = value.to_dict()

    def clean(item):
        if isinstance(item, dict):
            return {k: clean(v) for k, v in item.items() if k not in {"edsl_version", "edsl_class_name"}}
        if isinstance(item, (list, tuple)):
            return [clean(v) for v in item]
        return item

    return hashlib.sha256(json.dumps(clean(value), sort_keys=True).encode()).hexdigest()


def rater_identity(result) -> str:
    return fingerprint({
        "model": result.model.to_dict(),
        "agent": result.agent.to_dict(),
        "iteration": result.get("iteration", 0),
    })


def job_contract(root: Path, jobs_path: Path) -> dict[str, Any]:
    spec = load_spec(root)
    snapshot = snapshot_spec(root)
    return {
        "spec_snapshot": rel(snapshot, root),
        "spec_sha256": sha256_file(snapshot),
        "dataset_path": rel(spec_dataset_path(root, spec), root),
        "dataset_sha256": sha256_file(spec_dataset_path(root, spec)),
        "jobs": rel(jobs_path, root),
        "jobs_sha256": sha256_file(jobs_path),
    }


def check_current_contract(root: Path, contract: dict) -> None:
    if not contract.get("spec_sha256") or contract["spec_sha256"] != sha256_file(root / "labeling.yaml"):
        raise LabelingError("stale_spec", "The artifact uses a different spec. Generate and review a new sample.")
    dataset = spec_dataset_path(root, load_spec(root))
    if not dataset.exists() or contract.get("dataset_sha256") != sha256_file(dataset):
        raise LabelingError("stale_dataset", "The dataset has changed. Generate and review a new sample.")


def load_contract(root: Path, contract: dict):
    from edsl import Jobs

    for path_key, hash_key in [("jobs", "jobs_sha256"), ("spec_snapshot", "spec_sha256")]:
        path = root / contract.get(path_key, "")
        if not path.is_file() or sha256_file(path) != contract.get(hash_key):
            raise LabelingError("invalid_job_provenance", f"Missing or modified {path_key}; rebuild the plan.")
    spec = yaml.safe_load((root / contract["spec_snapshot"]).read_text())
    return Jobs.load(str(root / contract["jobs"])), spec


def validate_results(results, jobs, spec: dict) -> None:
    """Require the exact scenario/model/question universe, without running inference.

    Explicitly skipped answers may be null; an absent required answer is an error.
    Planned runs currently use one iteration and the job's default agent(s).
    """
    from edsl import Agent

    id_column = spec["dataset"]["id_column"]
    scenarios = {str(s[id_column]): dict(s) for s in jobs.scenarios}
    question_names = {q["name"] for q in spec["questions"]}
    skippable = {q["name"] for q in spec["questions"] if q.get("skip_if")}
    if fingerprint(results.survey) != fingerprint(jobs.survey):
        raise LabelingError("result_survey_mismatch", "Results use a different survey than the planned job.")
    model_ids = {fingerprint(model) for model in jobs.models}
    agent_ids = {fingerprint(agent) for agent in (jobs.agents or [Agent()])}
    expected = {(rid, model, agent) for rid in scenarios for model in model_ids for agent in agent_ids}
    seen = set()
    for result in results:
        scenario = dict(result.scenario)
        rid = str(scenario.get(id_column, ""))
        if rid not in scenarios or scenario != scenarios[rid]:
            raise LabelingError("result_scenario_mismatch", f"Result row {rid!r} is not an unchanged planned scenario.")
        key = (rid, fingerprint(result.model), fingerprint(result.agent))
        if key not in expected or result.get("iteration", 0) != 0:
            raise LabelingError("result_rater_mismatch", "Results contain an unplanned model, agent, or iteration.")
        if key in seen:
            raise LabelingError("duplicate_result", f"Repeated result for row {rid!r} and the same rater.")
        seen.add(key)
        answer = dict(result.answer)
        if set(answer) != question_names:
            raise LabelingError("result_question_mismatch", f"Result row {rid!r} does not contain the planned questions.")
        missing = [q for q in question_names - skippable if answer[q] is None]
        if missing:
            raise LabelingError("incomplete_results", f"Row {rid!r} has unanswered required questions: {missing}.")
    if seen != expected:
        raise LabelingError("incomplete_results", "Results do not cover every planned row and rater.",
                            details={"expected_interviews": len(expected), "actual_interviews": len(seen)})
