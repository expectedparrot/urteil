"""Recover prompt controls from verified jobs, results, and reused pilots."""
from __future__ import annotations

import json
from pathlib import Path

from .core import LabelingError, labeling_dir, read_csv_rows, read_json, rel, sha256_file
from .provenance import fingerprint, load_contract, rater_identity, validate_results
from .spec import render_field_block


def _checked(root, path, expected):
    path = root / path
    if not path.is_file() or sha256_file(path) != expected:
        raise LabelingError("invalid_variant_provenance", f"Missing or changed archived artifact: {rel(path, root)}")
    return path


def _verified_run(root: Path, directory: Path, cache: dict, active: set) -> dict:
    from edsl import Results

    key = str(directory.resolve())
    if key in cache:
        return cache[key]
    if key in active or not directory.resolve().is_relative_to((labeling_dir(root) / "runs").resolve()):
        raise LabelingError("invalid_variant_provenance", "Invalid or cyclic run ancestry.")
    active.add(key)
    manifest = read_json(directory / "manifest.json")
    if not manifest.get("verified") or not manifest.get("contract"):
        raise LabelingError("unverified_variant_source", "Prompt derivation requires results recorded against an originating plan.")
    plan_path = _checked(root, manifest["plan"], manifest["plan_sha256"])
    plan = read_json(plan_path)
    if fingerprint(plan["contract"]) != fingerprint(manifest["contract"]) or plan["kind"] != manifest["kind"]:
        raise LabelingError("invalid_variant_provenance", "The run and its originating plan have different contracts.")
    jobs, spec = load_contract(root, manifest["contract"])
    results_path = _checked(root, manifest["results"], manifest["sha256"])
    normalized_path = _checked(root, rel(directory / "normalized.csv", root), manifest["normalized_sha256"])
    results = Results.load(str(results_path))
    validate_results(results, jobs, spec)
    values, contexts = {}, {}
    id_column = spec["dataset"]["id_column"]
    for result in results:
        rid = str(result.scenario[id_column])
        identity = rater_identity(result)
        contexts[(rid, identity)] = {
            "scenario": dict(result.scenario), "model": result.model.to_dict(),
            "rater_sha256": identity, "survey": results.survey.to_dict(), "spec": spec,
        }
        for question, value in result.answer.items():
            if value is not None:
                values[(rid, question, identity)] = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    reuse = plan.get("reuse_approved_sample")
    ancestry = [{"run": rel(directory, root), "manifest_sha256": sha256_file(directory / "manifest.json"),
                 "plan": rel(plan_path, root), "plan_sha256": sha256_file(plan_path),
                 "results_sha256": manifest["sha256"], "normalized_sha256": manifest["normalized_sha256"],
                 "jobs_sha256": manifest["contract"]["jobs_sha256"], "spec_sha256": manifest["contract"]["spec_sha256"]}]
    if reuse:
        approval_path = _checked(root, reuse["approval"], reuse["approval_sha256"])
        approval = read_json(approval_path)
        if (approval["sample_run"] != reuse["sample_run"] or set(approval["row_ids"]) != set(reuse["reused_row_ids"])
                or approval["normalized_sha256"] != reuse["normalized_sha256"]):
            raise LabelingError("invalid_variant_provenance", "Reused pilot does not match its approval.")
        _checked(root, str(Path(reuse["sample_run"]) / "normalized.csv"), reuse["normalized_sha256"])
        pilot = _verified_run(root, root / reuse["sample_run"], cache, active)
        for field in ("spec_sha256", "dataset_sha256"):
            if pilot["manifest"]["contract"][field] != manifest["contract"][field]:
                raise LabelingError("invalid_variant_provenance", "Pilot and completion use different data or rubrics.")
        if (set(k[0] for k in pilot["values"]) != set(reuse["reused_row_ids"])
                or set(k[0] for k in values) & set(reuse["reused_row_ids"])):
            raise LabelingError("invalid_variant_provenance", "Pilot reuse has missing or repeated items.")
        values.update(pilot["values"])
        contexts.update(pilot["contexts"])
        ancestry.extend(pilot["ancestry"])
    _, normalized = read_csv_rows(normalized_path)
    observed = {}
    for row in normalized:
        label_key = (row["row_id"], row["question_name"], row["rater_key"])
        if label_key in observed or manifest["rater_sources"].get(row["rater_key"]) != row["rater_id"]:
            raise LabelingError("invalid_variant_provenance", "Normalized labels do not match their recorded rater identity.")
        observed[label_key] = row["label_value"]
    if observed != values:
        raise LabelingError("invalid_variant_provenance", "Normalized answers differ from archived results and approved pilot labels.")
    payload = {"manifest": manifest, "values": values, "contexts": contexts, "ancestry": ancestry}
    cache[key] = payload
    active.remove(key)
    return payload


def derive_variant(root: Path, source: str, question: str, cache: dict) -> dict | None:
    owners = []
    for path in (labeling_dir(root) / "runs").glob("run_*/manifest.json"):
        manifest = read_json(path)
        if source in manifest.get("label_sources", []):
            owners.append((path.parent, manifest))
    if not owners:
        return None
    if len(owners) != 1:
        raise LabelingError("ambiguous_variant_source", "A variant source has multiple owning run manifests.")
    path, manifest = owners[0]
    if not manifest.get("verified"):
        return None
    verified = _verified_run(root, path, cache, set())
    identities = [key for key, value in manifest["rater_sources"].items() if value == source]
    if len(identities) != 1:
        raise LabelingError("ambiguous_variant_source", "Each variant must identify exactly one model/agent/iteration.")
    identity = identities[0]
    selected = {k: v for k, v in verified["values"].items() if k[1] == question and k[2] == identity}
    if not selected:
        raise LabelingError("missing_variant_labels", f"No verified labels for {source!r}, question {question!r}.")
    records, scenarios = [], {}
    for rid, _, _ in sorted(selected):
        context = verified["contexts"][(rid, identity)]
        survey = json.loads(json.dumps(context["survey"]))
        q = next(q for q in survey["questions"] if q["question_name"] == question)
        item = next(q for q in context["spec"]["questions"] if q["name"] == question)
        expected_text = (item.get("prompt", "") + "\n\n" + render_field_block(item.get("fields", []))).strip()
        if q["question_text"] != expected_text:
            raise LabelingError("variant_rubric_mismatch", "The archived rubric does not describe the actual job question text.")
        if q["question_type"] not in {"multiple_choice", "yes_no"}:
            raise LabelingError("incomparable_variants", "Prompt stability requires categorical questions.")
        options = q.get("question_options", ["Yes", "No"])
        model = context["model"]
        record = {"source": source, "prompt": item["prompt"], "question_text": q["question_text"],
                  "options": options, "fields": item["fields"], "model": model["model"],
                  "service": model.get("inference_service"), "model_parameters": model.get("parameters", {}),
                  "rater_sha256": context["rater_sha256"], "survey_sha256": fingerprint(survey)}
        q.pop("question_text")
        q["question_options"] = sorted(options)
        # EDSL duplicates question text in the memory-plan index. Normalize
        # only the varied question's copy; retain actual memory links and all
        # other question text as experimental controls.
        memory = survey.get("memory_plan", {})
        names = memory.get("survey_question_names", [])
        if question in names:
            memory["survey_question_texts"][names.index(question)] = "<varied question>"
        record["survey_controls_sha256"] = fingerprint(survey)
        records.append(record)
        scenarios[rid] = fingerprint(context["scenario"])
    if len({fingerprint(record) for record in records}) != 1:
        raise LabelingError("incomparable_variants", "A source mixes prompts or controls across its recorded rows.")
    return {**records[0], "verification": "archived_jobs_and_results", "scenarios_sha256": scenarios,
            "ancestry": verified["ancestry"]}


def resolve_variants(root: Path, requested: list[dict], question: str, require_verified: bool) -> tuple[list[dict], list[str]]:
    cache, resolved = {}, []
    for declaration in requested:
        derived = derive_variant(root, declaration["source"], question, cache)
        if derived is None:
            if require_verified:
                raise LabelingError("unverified_variant_source", f"Source {declaration['source']!r} needs a verified originating plan; use explicit --variants for unverified imports.")
            resolved.append({**declaration, "verification": "caller_declared"})
            continue
        for field in ("prompt", "options", "model"):
            if field in declaration and declaration[field] != derived[field]:
                raise LabelingError("variant_declaration_mismatch", f"Declared {field} differs from archived jobs for {declaration['source']!r}.")
        resolved.append(derived)
    verified = [v for v in resolved if v["verification"] == "archived_jobs_and_results"]
    if verified:
        for field in ("rater_sha256", "survey_controls_sha256", "fields"):
            if len({fingerprint(v[field]) for v in verified}) != 1:
                raise LabelingError("incomparable_variants", "Archived model settings, agents, iterations, fields, or survey controls differ across variants.")
        seen = {}
        for variant in verified:
            for rid, digest in variant["scenarios_sha256"].items():
                if rid in seen and seen[rid] != digest:
                    raise LabelingError("variant_scenario_mismatch", f"Item {rid!r} has different archived input text across variants.")
                seen[rid] = digest
    warnings = []
    if len(verified) != len(resolved):
        warnings.append("Some variants are caller-declared: their model settings and input text cannot be verified from archived jobs.")
    return resolved, warnings
