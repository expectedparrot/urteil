"""Analyze recorded prompt sources offline and publish a portable label snapshot."""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
from pathlib import Path

from edsl import Results
from prepare import call

from labeling.core import load_spec, read_csv_rows, read_json, sha256_file, spec_dataset_path, write_csv_rows
from labeling.sources import labels_for_source, load_all_normalized_labels


def analyze(project: Path, output: Path):
    if output.exists():
        raise ValueError("Choose a new output directory; previous evidence is preserved.")
    design = json.loads(Path(__file__).with_name("design.json").read_text())
    sources = [variant["source"] for variant in design["variants"]]
    os.chdir(project)
    dataset = spec_dataset_path(project, load_spec(project))
    if sha256_file(dataset) != design["dataset_sha256"]:
        raise ValueError("Dataset has changed from the frozen experimental design.")
    _, rows = read_csv_rows(dataset)
    ids = {r["message_id"] for r in rows}
    labels = load_all_normalized_labels(project)
    mapped = {s: {key[0]: value for key, value in labels_for_source(labels, s, "spam").items()} for s in sources}
    if any(set(values) != ids for values in mapped.values()) or len(ids) != design["population_size"]:
        raise ValueError("Every variant must cover the entire frozen frame exactly once.")
    stability = call("metrics", "stability", "--question", "spam", "--sources", ",".join(sources))
    call("next")
    classification = {}
    for source in sources:
        classification[source] = call("metrics", "classification", "--question", "spam", "--reference", "human_gold",
                                      "--candidate", source, "--positive-label", "spam")["summary"]
        call("next")
    costs = {}
    job_index = json.loads(Path(__file__).with_name("execution_jobs.json").read_text())
    job_receipts = {}
    for variant in stability["summary"]["variant_metadata"]:
        cached, uncached, unknown = 0, 0, 0
        cost, missing_cost = 0., 0
        for run in variant["ancestry"]:
            manifest = read_json(project / run["run"] / "manifest.json")
            results = Results.load(str(project / manifest["results"]))
            for result in results:
                flags = result.data.get("cache_used_dict", {})
                used = flags.get("spam", flags.get("spam_cache_used"))
                cached += used is True
                uncached += used is False
                unknown += not isinstance(used, bool)
                value = result.data.get("raw_model_response", {}).get("spam_cost")
                if isinstance(value, (float, int)) and math.isfinite(value):
                    cost += value
                else:
                    missing_cost += 1
        reported_cost = 0.
        for stage, expected_count in [("pilot", design["pilot_size"]), ("full", design["population_size"] - design["pilot_size"])]:
            job_id = job_index[variant["source"]][stage]
            receipt = read_json(project / "experiment" / f"job_{job_id}.json")
            data = receipt["data"]
            details = data["latest_job_run_details"]
            if (data["job_uuid"] != job_id or data["status"] != "completed"
                    or details["interview_details"]["completed_interviews"] != expected_count
                    or details["interview_details"]["interviews_with_exceptions"]):
                raise ValueError("Job receipt does not show a complete error-free experimental stage.")
            reported_cost += details["cost_usd"]
            job_receipts[job_id] = receipt
        costs[variant["source"]] = {"cached": cached, "uncached": uncached, "unknown_cache_status": unknown,
                                    "available_token_cost_usd": cost if missing_cost < len(ids) else None,
                                    "missing_token_cost": missing_cost, "reported_cost_usd": reported_cost}
    snapshot = [{"message_id": r["message_id"], "gold_label": r["gold_label"],
                 **{source: mapped[source][r["message_id"]] for source in sources}} for r in rows]
    output.mkdir(parents=True, exist_ok=False)
    write_csv_rows(output / "labels.csv", ["message_id", "gold_label", *sources], snapshot)
    shutil.copy2(project / stability["artifacts"]["items"], output / "items.csv")
    shutil.copy2(project / stability["artifacts"]["stability"] / "variants.json", output / "verified_variants.json")
    (output / "job_statuses.json").write_text(json.dumps(job_receipts, indent=2) + "\n")
    provenance = {"source_kind": "observed_outputs_with_explicit_cache_accounting", "design": design,
                  "labels_sha256": sha256_file(output / "labels.csv"), "classification": classification,
                  "stability": stability["summary"], "costs": costs,
                  "execution_jobs": job_index, "job_statuses_sha256": sha256_file(output / "job_statuses.json"),
                  "cost_scope": "Reported job costs are rounded. Token costs describe available returned-answer metadata; missing cache flags remain unknown and costs are not an invoice.",
                  "reference": {"kind": "existing_corpus_reference", "doi": "https://doi.org/10.24432/C5CC84", "license": "CC BY 4.0"},
                  "limitations": ["Small balanced public frame; not deployment performance.",
                                  "Prompt meanings were reviewed by the researcher; semantic equivalence is not machine-verified.",
                                  "One output per item and variant; stochastic response variation is not separately estimated.",
                                  "Provider model alias and requested settings are controlled; backend internals are not verified."]}
    (output / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    call("report", "context")
    call("next")
    print(json.dumps({"output": str(output), "accuracy": {s: classification[s]["accuracy"] for s in sources},
                      "unanimity": stability["summary"]["unanimity"], "costs": costs}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path(__file__).with_name("project"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    analyze(args.project.resolve(), args.output_dir.resolve())
