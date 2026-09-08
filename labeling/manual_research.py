"""Verified study snapshots and offline tables/plots for the research chapters."""
from __future__ import annotations

import csv
import hashlib
import io
import json

from .core import LabelingError
from .metrics import classification_scores

SCENARIO_TITLES = {
    "balanced_good": "Balanced, good", "balanced_false_positives": "Excess false positives",
    "balanced_false_negatives": "Excess false negatives", "rare_false_positives": "Rare, false positives",
    "uninformative": "Uninformative", "perfect": "Perfect",
}
PROMPT_TITLES = {"prompt_original": "Original", "prompt_reworded": "Reworded", "prompt_directive": "Directive", "prompt_reversed": "Reversed options"}


def research_results(package) -> dict:
    simulation_manifest = json.loads(package.joinpath("simulation_provenance.json").read_text())
    for name in ("summary.csv", "frames.csv", "design.json"):
        data = package.joinpath("simulation_" + name).read_bytes()
        if hashlib.sha256(data).hexdigest() != simulation_manifest["files"][name]:
            raise LabelingError("manual_data_mismatch", "Packaged simulation inputs do not match their recorded hashes.")
    design = json.loads(package.joinpath("simulation_design.json").read_text())
    simulation = list(csv.DictReader(io.StringIO(package.joinpath("simulation_summary.csv").read_text())))
    prompt = json.loads(package.joinpath("prompt_provenance.json").read_text())
    receipt_bytes = package.joinpath("prompt_job_statuses.json").read_bytes()
    if hashlib.sha256(receipt_bytes).hexdigest() != prompt["job_statuses_sha256"]:
        raise LabelingError("manual_data_mismatch", "Prompt cost receipts do not match their recorded hash.")
    receipts = json.loads(receipt_bytes)
    for source, stages in prompt["execution_jobs"].items():
        cost = sum(receipts[job]["data"]["latest_job_run_details"]["cost_usd"] for job in stages.values())
        if abs(cost - prompt["costs"][source]["reported_cost_usd"]) > 1e-12:
            raise LabelingError("manual_data_mismatch", "Prompt cost summaries differ from the saved job receipts.")
    data = package.joinpath("prompt_labels.csv").read_bytes()
    if hashlib.sha256(data).hexdigest() != prompt["labels_sha256"]:
        raise LabelingError("manual_data_mismatch", "Packaged prompt labels do not match their provenance hash.")
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
    sources = [v["source"] for v in prompt["design"]["variants"]]
    if len(rows) != prompt["design"]["population_size"] or len({r["message_id"] for r in rows}) != len(rows):
        raise LabelingError("manual_data_mismatch", "Prompt study rows do not match the frozen design.")
    if any(r.get(s) not in {"ham", "spam"} for r in rows for s in ["gold_label", *sources]):
        raise LabelingError("manual_data_mismatch", "Prompt study requires complete categorical reference and candidate labels.")
    scores = {s: classification_scores([r["gold_label"] for r in rows], [r[s] for r in rows], "spam", "0") for s in sources}
    for source in sources:
        if scores[source]["accuracy"] != prompt["classification"][source]["accuracy"]:
            raise LabelingError("manual_data_mismatch", "Recomputed prompt scores differ from the recorded comparison.")
    unanimous = [r for r in rows if len({r[s] for s in sources}) == 1]
    return {"simulation": {"design": design, "summary": simulation, "manifest": simulation_manifest},
            "prompt": {"scores": scores, "rows": len(rows), "unanimous_rows": len(unanimous),
                       "unanimous_reference_errors": sum(r[sources[0]] != r["gold_label"] for r in unanimous),
                       "changed_vs_original": {s: sum(r[s] != r[sources[0]] for r in rows) for s in sources},
                       "costs": prompt["costs"], "recorded_provenance": prompt}}


def simulation_tables(research: dict) -> str:
    study = research["simulation"]
    rows = {(r["scenario"], int(r["sample_size"]), r["method"]): r for r in study["summary"]}
    lines = [r"\begin{tabular}{lrrrrr}\toprule", r"Scenario & Accuracy & True share & Model share & Human RMSE & Corrected RMSE \\\midrule"]
    for scenario in study["design"]["scenarios"]:
        name = scenario["name"]
        human, corrected = rows[name, 100, "human_only"], rows[name, 100, "corrected"]
        lines.append(f"{SCENARIO_TITLES[name]} & {scenario['accuracy']:.3f} & {scenario['realized_prevalence']:.3f} & "
                     f"{scenario['model_mean']:.3f} & {float(human['rmse']):.4f} & {float(corrected['rmse']):.4f}" + r" \\")
    lines += [r"\bottomrule\end{tabular}", r"\par\bigskip", r"\begin{tabular}{llrrrr}\toprule",
              r"Scenario & Method & $n$ & Availability & Normal coverage & Bound coverage \\\midrule"]
    for name in ("balanced_false_positives", "rare_false_positives"):
        for n in (25, 100, 500):
            for method in ("human_only", "corrected"):
                row = rows[name, n, method]
                coverage = row["normal_coverage_when_available"]
                normal = f"{float(coverage):.3f}" if coverage else "---"
                lines.append(f"{SCENARIO_TITLES[name]} & {'Human' if method == 'human_only' else 'Corrected'} & {n} & "
                             f"{float(row['normal_availability']):.3f} & {normal} & {float(row['conservative_coverage_when_available']):.3f}" + r" \\")
    return "\n".join(lines + [r"\bottomrule\end{tabular}", ""])


def simulation_plots(research: dict) -> str:
    rows = research["simulation"]["summary"]
    lines = [r"\begin{center}"]
    for scenario in ("balanced_false_positives", "rare_false_positives"):
        lines += [r"\begin{tikzpicture}", r"\begin{axis}[width=.88\textwidth,height=5.4cm,xmode=log,log basis x=10,",
                  r"xlabel={Validation sample size},ylabel={RMSE},ymin=0,grid=major,legend pos=north east,",
                  "title={" + SCENARIO_TITLES[scenario] + "}]"]
        for method, title in [("model_only", "Model only"), ("human_only", "Human only"), ("corrected", "Corrected")]:
            selected = sorted([r for r in rows if r["scenario"] == scenario and r["method"] == method], key=lambda r: int(r["sample_size"]))
            coordinates = " ".join(f"({r['sample_size']},{float(r['rmse']):.8f})" for r in selected)
            lines += [r"\addplot+[thick] coordinates {" + coordinates + "};", r"\addlegendentry{" + title + "}"]
        lines += [r"\end{axis}\end{tikzpicture}", r"\par\medskip"]
    return "\n".join(lines + [r"\end{center}", ""])


def prompt_tables(research: dict) -> str:
    prompt = research["prompt"]
    lines = [r"\begin{tabular}{lrrrrr}\toprule", r"Variant & Accuracy & Spam F1 & Changes & Missing cache flags & Cost$^*$ \\\midrule"]
    for source, scores in prompt["scores"].items():
        cost = prompt["costs"][source]
        lines.append(f"{PROMPT_TITLES[source]} & {scores['accuracy']:.2f} & {scores['f1']:.3f} & "
                     f"{prompt['changed_vs_original'][source]} & {cost['unknown_cache_status']} & {cost['reported_cost_usd']:.4f}" + r" \\")
    lines += [r"\bottomrule\end{tabular}", r"\par\small $^*$Rounded USD reported by the completed jobs, not an invoice.",
              r"\par\normalsize", f"All variants agree on {prompt['unanimous_rows']} of {prompt['rows']} messages; "
              f"{prompt['unanimous_reference_errors']} of those unanimous labels disagree with the corpus reference."]
    return "\n".join(lines) + "\n"
