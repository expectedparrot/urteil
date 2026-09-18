"""Build a worked book from actual local CLI runs and held-out evaluations."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from importlib import metadata, resources, util
from pathlib import Path

from . import __version__
from .fit import read_csv_rows
from .io import read_json, write_json
from .model import Scorecard
from .rubric import Threshold
from .scoring import classify, score_answers

MANUAL_WEIGHTS = {
    "founder_market_fit": 3, "technical_moat": 2, "customer_pain": 2,
    "traction_quality": 3, "market_size": 1, "sales_efficiency": 2,
    "gross_margin_potential": 1, "regulatory_risk": -2,
    "capital_intensity": -2, "competitive_crowding": -1,
}


def tex_escape(value: object) -> str:
    replacements = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%",
                    "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
                    "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(replacements.get(c, c) for c in str(value))


def table(headers: list[str], rows: list[list[object]]) -> str:
    return "\n".join([
        r"\begin{center}\small", r"\begin{tabular}{l" + "r" * (len(headers) - 1) + "}",
        r"\toprule", " & ".join(map(tex_escape, headers)) + r" \\", r"\midrule",
        *[" & ".join(map(tex_escape, row)) + r" \\" for row in rows],
        r"\bottomrule", r"\end{tabular}\end{center}", "",
    ])


def evaluate(card: Scorecard, rows: list[dict], positive_label: str = "invest") -> dict:
    """Measure the saved scorecard, including its actual classification bands."""
    counts = Counter()
    for row in rows:
        truth = int(row["invest"])
        prediction = int(classify(card, row) == positive_label)
        counts[{(1, 1): "tp", (0, 1): "fp", (1, 0): "fn", (0, 0): "tn"}[truth, prediction]] += 1
    tp, fp, fn, tn = (counts[k] for k in ("tp", "fp", "fn", "tn"))
    return {"rows": len(rows), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "accuracy": (tp + tn) / len(rows),
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "positive_rate": (tp + fp) / len(rows)}


def select_threshold(card: Scorecard, rows: list[dict]) -> tuple[int, list[dict]]:
    """Minimize validation FP + FN; break ties toward the higher threshold."""
    scores = [score_answers(card, row) for row in rows]
    candidates = sorted(set(scores) | {max(scores) + 1})
    curve = []
    for threshold in candidates:
        binary = replace(card, thresholds=[Threshold("invest", threshold)])
        metrics = evaluate(binary, rows)
        curve.append({"threshold": threshold, **metrics})
    best = min(curve, key=lambda row: (row["fp"] + row["fn"], -row["threshold"]))
    return best["threshold"], curve


class ExampleRunner:
    def __init__(self, root: Path):
        self.root = root
        self.commands: list[dict] = []

    def run(self, group: str, *args: str) -> dict:
        # An absolute import path also supports a checkout without an editable install.
        env = os.environ.copy()
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2]) + os.pathsep + env.get("PYTHONPATH", "")
        process = subprocess.run([sys.executable, "-m", "urteil", "scoring", *args],
                                 cwd=self.root, env=env, capture_output=True, text=True)
        try:
            envelope = json.loads(process.stdout)
        except ValueError as exc:
            raise RuntimeError(f"Manual command returned invalid JSON: {args!r}\n{process.stderr}") from exc
        self.commands.append({"argv": ["urteil", "scoring", *args], "result": envelope})
        write_json(self.root / "commands.json", {"commands": self.commands})
        if process.returncode or not envelope.get("ok"):
            raise RuntimeError(f"Manual command failed: {args!r}\n{process.stdout}\n{process.stderr}")
        # Format the *executed* command as a readable, reusable shell listing.
        chunks: list[str] = []
        for arg in ["urteil", "scoring", *args]:
            token = shlex.quote(arg)
            if chunks and len(chunks[-1]) + len(token) > 72:
                chunks[-1] += " \\"
                chunks.append("  " + token)
            elif chunks:
                chunks[-1] += " " + token
            else:
                chunks.append(token)
        with (self.root / "generated" / f"{group}.sh").open("a", encoding="utf-8") as handle:
            handle.write("\n".join(chunks) + "\n\n")
        return envelope["data"]


def build_manual(output_dir: Path, *, pdf: bool = False, with_fit: bool = True) -> dict:
    root = output_dir.resolve()
    if root.exists():
        raise ValueError(f"Manual output directory must be new: {root}")
    if with_fit and util.find_spec("sklearn") is None:
        raise ValueError("The fitted example needs scikit-learn: install 'urteil[manual]' or use --without-fit")
    if pdf and shutil.which("pdflatex") is None:
        raise ValueError("PDF compilation needs pdflatex; omit --pdf to build sources and results")
    root.mkdir(parents=True)
    (root / "generated").mkdir()
    for source in resources.files("urteil.scoring").joinpath("manual_content").iterdir():
        if source.name.endswith(".tex"):
            (root / source.name).write_bytes(source.read_bytes())
    (root / "generated/version.tex").write_text(
        r"\newcommand{\RudinVersion}{" + tex_escape(__version__) + "}\n", encoding="utf-8")
    runner = ExampleRunner(root)
    results: dict = {"synthetic": True, "with_fit": with_fit,
                     "splits": {"train": {"rows": 240, "seed": 7},
                                "validation": {"rows": 240, "seed": 19},
                                "test": {"rows": 480, "seed": 23}}}
    build_grant_example(runner, results)
    for split, settings in results["splits"].items():
        runner.run("data", "example", "startup-investment", "--output-dir", split,
                   "--rows", str(settings["rows"]), "--seed", str(settings["seed"]))
    weights = [arg for name, value in MANUAL_WEIGHTS.items() for arg in ("--weight", f"{name}={value}")]
    runner.run("startup-manual", "scorecard", "create", "train/rubric.json",
               "--output", "startup-manual.json", *weights)
    manual = Scorecard.from_dict(read_json(root / "startup-manual.json"))
    test_rows = read_csv_rows(root / "test/synthetic_startups.csv")
    results["manual_test"] = evaluate(manual, test_rows)
    if with_fit:
        build_fitted_example(runner, results, manual, test_rows)
    else:
        (root / "generated/fit-results.tex").write_text(
            "This build used \\code{--without-fit}. No fitted coefficients, fitted metrics, "
            "or threshold experiment were generated. Install \\code{urteil[manual]} and "
            "build into a new directory to run them.\n", encoding="utf-8")
    (root / "generated/manual-results.tex").write_text(table(
        ["Manual rule, test data", "Value"],
        [[k, f"{v:.3f}" if isinstance(v, float) else v] for k, v in results["manual_test"].items()]), encoding="utf-8")
    runner.run("export", "export-survey", "grant/scorecard.json", "--format", "spec", "--output", "grant/survey-spec.json")
    runner.run("export", "export-survey", "grant/scorecard.json", "--format", "edsl-py", "--output", "grant/respondent_survey.py")
    runner.run("present", "present", "grant/scorecard.json", "--output", "grant/scoring-rule.md")
    write_json(root / "results.json", results)
    versions = {"urteil": __version__, "python": platform.python_version()}
    for package in ("scikit-learn", "numpy", "scipy"):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            pass
    write_json(root / "manifest.json", {"synthetic": True, "versions": versions,
        "with_fit": with_fit, "splits": results["splits"],
        "sha256": {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                   for path in sorted(root.rglob("*")) if path.is_file()}})
    if pdf:
        compile_pdf(root)
    return {"directory": str(root), "source": str(root / "manual.tex"),
            "results": str(root / "results.json"), "commands": len(runner.commands),
            "with_fit": with_fit, **({"pdf": str(root / "manual.pdf")} if pdf else {})}


def build_grant_example(runner: ExampleRunner, results: dict) -> None:
    runner.run("rubric", "rubric", "create", "pilot grant triage", "--outcome", "advance", "--output", "grant/rubric.json")
    runner.run("rubric", "question", "add", "grant/rubric.json", "clear_problem", "--text", "Is the problem specific and supported by evidence?", "--kind", "yes_no",
               "--example", "0=0::Vague problem statement", "--example", "1=1::Specific problem with an external source")
    runner.run("rubric", "question", "add", "grant/rubric.json", "evidence", "--text", "How strong is the evidence for the proposed mechanism?", "--kind", "linear_scale", "--min-value", "0", "--max-value", "4", "--label", "0=Absent", "--label", "4=Replicated", "--example", "4=4::Independent replications in a relevant setting")
    runner.run("rubric", "criterion", "example", "add", "grant/rubric.json", "evidence", "--answer", "2", "--score", "2", "--rationale", "One relevant pilot, with unresolved confounding")
    runner.run("choices", "question", "add", "grant/rubric.json", "readiness", "--text", "What is the implementation stage?", "--kind", "multiple_choice", "--option", "Idea=idea", "--option", "Pilot=pilot", "--option", "Ready=ready")
    runner.run("choices", "question", "add", "grant/rubric.json", "risks", "--text", "Which delivery risks are present?", "--kind", "checkbox", "--option", "Staffing gap=staffing", "--option", "Missing access=access")
    runner.run("points", "threshold", "add", "grant/rubric.json", "review", "--minimum-score", "4")
    runner.run("points", "threshold", "add", "grant/rubric.json", "advance", "--minimum-score", "7")
    runner.run("points", "scorecard", "create", "grant/rubric.json", "--output", "grant/scorecard.json",
               "--weight", "clear_problem=2", "--weight", "evidence=2",
               "--point", "readiness.idea=0", "--point", "readiness.pilot=1", "--point", "readiness.ready=3",
               "--point", "risks.staffing=-2", "--point", "risks.access=-3")
    answers = {"clear_problem": 1, "evidence": 2, "readiness": "ready", "risks": ["staffing"]}
    write_json(runner.root / "grant/answers.json", answers)
    result = runner.run("score", "score", "grant/scorecard.json", "grant/answers.json", "--output", "grant/score.json")
    results["grant"] = {"answers": answers, "score": result["score"], "classification": result["classification"]}
    (runner.root / "generated/grant-result.tex").write_text(
        f"The executed command returns score {result['score']} and classification "
        + r"\textbf{" + tex_escape(result["classification"]) + "}.\n", encoding="utf-8")


def build_fitted_example(runner: ExampleRunner, results: dict, manual: Scorecard, test_rows: list[dict]) -> None:
    root = runner.root
    runner.run("fit", "fit", "train/rubric.json", "train/synthetic_startups.csv", "--target", "invest",
               "--backend", "sklearn", "--max-points", "10", "--output", "startup-fitted.json")
    card = Scorecard.from_dict(read_json(root / "startup-fitted.json"))
    validation = read_csv_rows(root / "validation/synthetic_startups.csv")
    threshold, curve = select_threshold(card, validation)
    tuned = replace(card, thresholds=[Threshold("invest", threshold)])
    write_json(root / "startup-tuned.json", tuned.to_dict())
    write_json(root / "threshold-sweep.json", {"selection_split": "validation", "loss": "fp + fn",
        "tie_break": "higher threshold", "selected_threshold": threshold, "curve": curve})
    training = read_csv_rows(root / "train/synthetic_startups.csv")
    results["fitted"] = {"backend": card.backend, "backend_metrics": card.metrics,
        "intercept": card.intercept, "weights": {w.name: w.weight for w in card.weights},
        "training_scorecard": evaluate(card, training), "test_scorecard": evaluate(card, test_rows),
        "validation_selected_threshold": threshold, "test_tuned": evaluate(tuned, test_rows)}
    predictions = []
    for i, row in enumerate(test_rows):
        predictions.append({"row": i, "invest": int(row["invest"]),
            "manual_score": score_answers(manual, row), "manual_class": classify(manual, row),
            "fitted_score": score_answers(card, row), "fitted_class": classify(card, row),
            "tuned_class": classify(tuned, row)})
    with (root / "test-predictions.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(predictions[0]))
        writer.writeheader()
        writer.writerows(predictions)
    answers = read_json(root / "train/sample_answers.json")
    contribution_rows = [[w.name.replace("_", " "), answers[w.name], w.weight, w.weight * answers[w.name]] for w in card.weights]
    contribution_rows.extend([["Intercept", "", "", card.intercept], ["Total", "", "", score_answers(card, answers)]])
    runner.run("sample", "score", "startup-fitted.json", "train/sample_answers.json", "--output", "startup-sample-score.json")
    runner.run("visualize", "visualize", "startup-fitted.json", "train/synthetic_startups.csv", "--output-dir", "figures")
    text = r"\section{The fitted rule in this build}" + "\n"
    text += "Backend: \\code{" + card.backend + "}. The logistic model's training accuracy is " + f"{card.metrics['training_accuracy']:.3f}. "
    text += "The following tables evaluate the integer rule separately.\n"
    text += table(["Feature", "Manual", "Fitted"], [[w.name.replace("_", " "), MANUAL_WEIGHTS[w.name], w.weight] for w in card.weights])
    text += r"\section{One case, contribution by contribution}" + "\n"
    text += table(["Feature", "Answer", "Weight", "Points"], contribution_rows)
    text += r"\lstinputlisting{generated/sample.sh}" + "\n"
    text += r"\section{Evaluate the rule that will actually run}" + "\n"
    text += table(["Rule / data", "TP", "FP", "FN", "TN", "Accuracy"], [
        [label, *[metric[k] for k in ("tp", "fp", "fn", "tn")], f"{metric['accuracy']:.3f}"]
        for label, metric in [("Manual / test", results["manual_test"]),
                              ("Fitted / train", results["fitted"]["training_scorecard"]),
                              ("Fitted / test", results["fitted"]["test_scorecard"]),
                              ("Tuned / test", results["fitted"]["test_tuned"])]] )
    text += f"Validation selected threshold {threshold} using equal costs for false positives and false negatives. "
    text += "The tuned rule has a single invest band; all lower scores are negative. The original rules count only the invest band as a positive prediction.\n"
    coords = " ".join(f"({r['threshold']},{r['fp'] + r['fn']})" for r in curve)
    text += r"""
\begin{figure}[htbp]
\centering
\begin{tikzpicture}
\begin{axis}[width=.92\textwidth,height=6cm,xlabel={Invest threshold},ylabel={Validation errors},grid=major]
\addplot+[mark=none,thick,color=RudinGreen] coordinates {""" + coords + r"""};
\end{axis}
\end{tikzpicture}
\caption{Threshold choice on the validation split only. Test labels do not enter this curve.}
\end{figure}
"""
    text += r"\section{Sensitivity to the point budget}" + "\n"
    sensitivity = []
    # Each budget is a separate demonstration, not a search using the test set.
    for budget in (3, 5):
        runner.run("budgets", "fit", "train/rubric.json", "train/synthetic_startups.csv", "--target", "invest",
                   "--backend", "sklearn", "--max-points", str(budget), "--output", f"startup-points-{budget}.json")
        small = Scorecard.from_dict(read_json(root / f"startup-points-{budget}.json"))
        cut, _ = select_threshold(small, validation)
        calibrated = replace(small, thresholds=[Threshold("invest", cut)])
        write_json(root / f"startup-points-{budget}-tuned.json", calibrated.to_dict())
        sensitivity.append({"max_points": budget, "nonzero": sum(w.weight != 0 for w in small.weights),
                            "threshold": cut, "test": evaluate(calibrated, test_rows)})
    sensitivity.append({"max_points": 10, "nonzero": sum(w.weight != 0 for w in card.weights),
                        "threshold": threshold, "test": results["fitted"]["test_tuned"]})
    results["point_budget_sensitivity"] = sensitivity
    text += table(["Max points", "Nonzero weights", "Threshold", "Test accuracy"],
                  [[r["max_points"], r["nonzero"], r["threshold"], f"{r['test']['accuracy']:.3f}"] for r in sensitivity])
    text += "The three budgets were specified in advance. These test comparisons illustrate sensitivity; "
    text += "they do not select a winning budget. Choosing one from this table would require a fresh final test set.\n"
    (root / "generated/fit-results.tex").write_text(text, encoding="utf-8")


def compile_pdf(root: Path) -> None:
    for pass_number in range(1, 4):
        process = subprocess.run(["pdflatex", "-no-shell-escape", "-interaction=nonstopmode",
                                  "-halt-on-error", "manual.tex"], cwd=root, capture_output=True, text=True)
        log = root / f"pdflatex-pass-{pass_number}.log"
        log.write_text(process.stdout + process.stderr, encoding="utf-8")
        if process.returncode:
            raise RuntimeError(f"LaTeX compilation failed; sources and results retained in {root}. See {log}")
