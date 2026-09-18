"""Offline manual build; statistical teaching helpers are not metrics CLI APIs."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import platform
import random
import shutil
import subprocess
from collections import Counter
from importlib import resources
from itertools import combinations
from pathlib import Path

from . import __version__
from .core import UrteilError
from .inference import corrected_mean
from .manual_research import prompt_tables, research_results, simulation_plots, simulation_tables
from .metrics import classification_scores

SOURCES = {"keywords": "Keywords", "gpt4o_mini": "GPT-4o mini", "gpt41": "GPT-4.1", "gpt5": "GPT-5"}


def wilson(successes: int, n: int, z: float = 1.959963984540054) -> list[float]:
    """Score interval under independent Bernoulli sampling; teaching only."""
    if n <= 0 or not 0 <= successes <= n:
        raise ValueError("Require n > 0 and 0 <= successes <= n.")
    p = successes / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [0.0 if successes == 0 else max(0.0, center - half),
            1.0 if successes == n else min(1.0, center + half)]


def paired_comparison(reference: list[str], a: list[str], b: list[str]) -> dict:
    """Exact conditional McNemar calculation and descriptive Cohen kappa."""
    if not reference or not len(reference) == len(a) == len(b):
        raise ValueError("Require equally sized, nonempty paired labels.")
    wins = sum(x != y and z == y for y, x, z in zip(reference, a, b))
    losses = sum(x == y and z != y for y, x, z in zip(reference, a, b))
    discordant = wins + losses
    p_value = min(1.0, 2 * sum(math.comb(discordant, j) for j in range(min(wins, losses) + 1)) / 2**discordant)
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in ca.keys() | cb.keys()) / n**2
    return {"n": n, "b_wins": wins, "b_losses": losses, "accuracy_difference": (wins - losses) / n,
            "exact_p_two_sided": p_value, "agreement": observed,
            "kappa": (observed - expected) / (1 - expected) if expected < 1 else None}


def worked_results(csv_text: str, provenance: dict) -> dict:
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    ids = [row["message_id"] for row in rows]
    if not rows or len(ids) != len(set(ids)) or any(not rid.strip() for rid in ids):
        raise ValueError("Manual inputs require unique, nonblank message IDs.")
    if any(row.get(key) not in {"ham", "spam"} for row in rows for key in ["gold_label", *SOURCES]):
        raise ValueError("Manual inputs require complete ham/spam labels.")
    reference = [row["gold_label"] for row in rows]
    metrics = {}
    for source in SOURCES:
        scores = classification_scores(reference, [r[source] for r in rows], "spam", "0")
        scores["reported_cost_usd"] = provenance["reported_cost_usd"][source]
        for score in scores["per_class"]:
            score["recall_wilson_95_illustration"] = wilson(score["tp"], score["support"])
        metrics[source] = scores
    paired = [
        {"a": a, "b": b, **paired_comparison(reference, [r[a] for r in rows], [r[b] for r in rows])}
        for a, b in combinations(list(SOURCES)[1:], 2)
    ]
    unanimous = [r for r in rows if len({r[k] for k in list(SOURCES)[1:]}) == 1]
    selected = random.Random(1729).sample(sorted(ids), 20)
    by_id = {r["message_id"]: r for r in rows}
    validation_demo = corrected_mean(
        [float(r["gpt4o_mini"] == "spam") for r in rows],
        [float(by_id[rid]["gpt4o_mini"] == "spam") for rid in selected],
        [float(by_id[rid]["gold_label"] == "spam") for rid in selected], 0, 1,
    )
    validation_demo.update({"seed": 1729, "selected_ids": selected, "reference_kind": "retrospective existing corpus labels",
                            "known_frame_mean": sum(r == "spam" for r in reference) / len(rows)})
    return {"rows": len(rows), "reference_counts": dict(Counter(reference)), "metrics": metrics, "paired": paired,
            "unanimous_rows": len(unanimous),
            "unanimous_reference_errors": sum(r["gpt5"] != r["gold_label"] for r in unanimous),
            "validation_illustration": validation_demo,
            "inference_scope": "Intervals and p-values illustrate assumptions; not deployment or confirmatory inference."}


def render_tables(results: dict) -> str:
    lines = [r"\begin{tabular}{lrrrrr}", r"\toprule",
             r"Source & Accuracy & Macro F1 & Spam precision & Spam recall & Cost (\$) \\", r"\midrule"]
    for name, scores in results["metrics"].items():
        lines.append(f"{SOURCES[name]} & {scores['accuracy']:.2f} & {scores['averages']['macro']['f1']:.3f} & "
                     f"{scores['precision']:.3f} & {scores['recall']:.2f} & {scores['reported_cost_usd']:.4f}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\par\bigskip",
              r"\begin{tabular}{lrrrr}", r"\toprule",
              r"Source & TP & FP & FN & TN \\", r"\midrule"]
    for name, scores in results["metrics"].items():
        s = scores["positive_label_scores"]
        lines.append(f"{SOURCES[name]} & {s['tp']} & {s['fp']} & {s['fn']} & {s['tn']}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\par\bigskip",
              r"\begin{tabular}{llrrrr}", r"\toprule",
              r"Model A & Model B & B wins & B losses & Exact $p$ & $\kappa$ \\", r"\midrule"]
    for pair in results["paired"]:
        lines.append(f"{SOURCES[pair['a']]} & {SOURCES[pair['b']]} & {pair['b_wins']} & {pair['b_losses']} & "
                     f"{pair['exact_p_two_sided']:.4f} & {pair['kappa']:.3f}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}", r"\par\bigskip",
              r"\begin{tabular}{lll}", r"\toprule",
              r"Source & Reference class & Illustrative 95\% recall interval \\", r"\midrule"]
    for name, scores in results["metrics"].items():
        for score in scores["per_class"]:
            lo, hi = score["recall_wilson_95_illustration"]
            lines.append(f"{SOURCES[name]} & {score['label']} & [{lo:.3f}, {hi:.3f}]" + r" \\")
    return "\n".join(lines + [r"\bottomrule", r"\end{tabular}", ""])


def render_prevalence(results: dict) -> str:
    lines = [r"\begin{center}", r"\begin{tikzpicture}",
             r"\begin{axis}[width=.88\textwidth,height=6cm,xmin=0,xmax=1,ymin=0,ymax=1,",
             r"xlabel={Assumed target spam prevalence},ylabel={Implied spam precision},",
             r"legend pos=south east,grid=major] "]
    for name in list(SOURCES)[1:]:
        s = results["metrics"][name]["positive_label_scores"]
        sensitivity = s["recall"]
        fpr = s["fp"] / (s["fp"] + s["tn"])
        points = []
        for i in range(1, 101):
            prevalence = i / 100
            precision = sensitivity * prevalence / (sensitivity * prevalence + fpr * (1 - prevalence))
            points.append(f"({prevalence:.2f},{precision:.6f})")
        lines.append(r"\addplot+[no marks,thick] coordinates {" + " ".join(points) + "};")
        lines.append(r"\addlegendentry{" + SOURCES[name] + "}")
    return "\n".join(lines + [r"\end{axis}", r"\end{tikzpicture}",
                              r"\par\small Curves hold observed class-conditional error rates fixed; they are not forecasts.",
                              r"\end{center}", ""])


def command_manual(args) -> dict:
    requested = Path(args.output_dir).expanduser()
    output = requested.resolve()
    if requested.exists() or requested.is_symlink() or output.exists():
        raise UrteilError("manual_output_exists", "Choose a new manual output directory; existing artifacts are preserved.")
    if any(marker in output.parts for marker in (".urteil", ".labeling")):
        raise UrteilError("protected_output", "Manual builds cannot write inside a .urteil audit store.")
    engine = shutil.which("pdflatex") if args.pdf else None
    if args.pdf and not engine:
        raise UrteilError("missing_pdflatex", "PDF compilation requires pdflatex; omit --pdf to export sources and calculations.")
    package = resources.files("urteil").joinpath("manual_content")
    csv_text = package.joinpath("sms_labels.csv").read_text(encoding="utf-8")
    provenance = json.loads(package.joinpath("sms_provenance.json").read_text(encoding="utf-8"))
    csv_bytes = package.joinpath("sms_labels.csv").read_bytes()
    if hashlib.sha256(csv_bytes).hexdigest() != provenance["labels_sha256"]:
        raise UrteilError("manual_data_mismatch", "Packaged worked-example labels do not match their provenance hash.")
    results = worked_results(csv_text, provenance)
    results["research_studies"] = research_results(package)
    output.mkdir(parents=True, exist_ok=False)
    for source in package.iterdir():
        if source.name.endswith((".tex", ".csv", ".json")):
            (output / source.name).write_bytes(source.read_bytes())
    (output / "generated_tables.tex").write_text(render_tables(results), encoding="utf-8")
    (output / "generated_prevalence.tex").write_text(render_prevalence(results), encoding="utf-8")
    for name, renderer in [("simulation_tables", simulation_tables), ("simulation_plots", simulation_plots), ("prompt_tables", prompt_tables)]:
        (output / f"generated_{name}.tex").write_text(renderer(results["research_studies"]), encoding="utf-8")
    demo = results["validation_illustration"]
    (output / "generated_validation.tex").write_text(
        r"\begin{tabular}{lr}\toprule Quantity & Value \\\midrule" + "\n" +
        "\n".join(f"{label} & {demo[key]:.4f}" + r" \\" for label, key in [
            ("Full-frame prediction mean", "model_mean"), ("Reference sample mean", "reference_sample_mean"),
            ("Residual correction", "correction"), ("Corrected estimate", "estimate"),
            ("Estimated standard error", "standard_error"), ("Known frame reference mean", "known_frame_mean")]) +
        "\n" + f"Conservative 95\\% interval & [{demo['interval'][0]:.4f}, {demo['interval'][1]:.4f}]" +
        r" \\\bottomrule\end{tabular}" + "\n", encoding="utf-8")
    (output / "version.tex").write_text(r"\newcommand{\UrteilVersion}{" + __version__ + "}\n", encoding="utf-8")
    (output / "calculations.json").write_text(json.dumps(results, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    compiler = None
    if engine:
        compiler = subprocess.run([engine, "--version"], capture_output=True, text=True, check=True, timeout=10).stdout.splitlines()[0]
        for _ in range(3):
            try:
                proc = subprocess.run([engine, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", "manual.tex"],
                                      cwd=output, capture_output=True, text=True, timeout=60)
            except subprocess.TimeoutExpired as exc:
                raise UrteilError("manual_pdf_timeout", "TeX compilation timed out; inspect retained sources and logs.") from exc
            (output / "compiler-output.txt").write_text(proc.stdout + proc.stderr, encoding="utf-8")
            if proc.returncode:
                raise UrteilError("manual_pdf_failed", "TeX compilation failed; inspect compiler-output.txt in the output directory.",
                                    hint="Install the LaTeX packages listed by `urteil docs show manual`.")
    manifest = {"urteil_version": __version__, "python_version": platform.python_version(), "compiler": compiler,
                "model_execution": False, "input_kind": "observed_labels_and_synthetic_simulation",
                "study_input_kinds": {"sms_comparison": provenance["source_kind"],
                                      "prompt_stability": "observed_labels_from_completed_runs",
                                      "simulation": "synthetic_finite_populations"},
                "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.iterdir()) if p.is_file()}}
    (output / "build-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "command": "docs manual", "created": [str(output)],
            "artifacts": {"sources": str(output / "manual.tex"), "calculations": str(output / "calculations.json"),
                          "manifest": str(output / "build-manifest.json"),
                          **({"pdf": str(output / "manual.pdf")} if args.pdf else {})},
            "warnings": ["Statistical inference in this manual is illustrative; the public balanced sample is not a deployment benchmark."]}
