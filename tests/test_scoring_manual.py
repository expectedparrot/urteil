"""Check that the book reports executed rules and preserves reproducible inputs."""
import hashlib
from pathlib import Path

import pytest

from urteil.scoring import FeatureWeight, Rubric, Scorecard, Threshold
from urteil.scoring.cli import main
from urteil.scoring.fit import read_csv_rows
from urteil.scoring.io import read_json
from urteil.scoring.manual import build_manual, evaluate, select_threshold
from urteil.scoring.scoring import classify, score_answers


def test_core_manual_executes_examples_and_packages_sources(tmp_path: Path):
    root = tmp_path / "book"
    assert main(["docs", "manual", "--output-dir", str(root), "--without-fit"]) == 0
    results = read_json(root / "results.json")
    assert results["grant"]["score"] == 7
    assert results["grant"]["classification"] == "advance"
    assert not (root / "startup-fitted.json").exists()
    assert "No fitted coefficients" in (root / "generated/fit-results.tex").read_text()
    assert (root / "manual.tex").exists()
    assert len(list(root.glob("[0-9]*.tex"))) == 9
    manifest = read_json(root / "manifest.json")
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest
    commands = read_json(root / "commands.json")["commands"]
    assert all(c["result"]["ok"] for c in commands)
    assert not any(c["argv"][2] == "fit" for c in commands)
    with pytest.raises(ValueError, match="must be new"):
        build_manual(root, with_fit=False)
    assert read_json(root / "results.json") == results


def test_threshold_selection_includes_extremes_and_breaks_ties():
    card = Scorecard(Rubric("example", "invest", []), [FeatureWeight("x", 1)], [])
    # Every partition makes at least one mistake; t=3 ties t=1 and is preferred.
    rows = [{"x": 1, "invest": 1}, {"x": 2, "invest": 0}, {"x": 3, "invest": 1}]
    cutoff, curve = select_threshold(card, rows)
    assert [r["threshold"] for r in curve] == [1, 2, 3, 4]
    assert cutoff == 3
    assert curve[0]["positive_rate"] == 1
    assert curve[-1]["positive_rate"] == 0
    all_negative = [{"x": 1, "invest": 0}, {"x": 3, "invest": 0}]
    assert select_threshold(card, all_negative)[0] == 4


def test_fitted_manual_metrics_match_saved_rules(tmp_path: Path):
    pytest.importorskip("sklearn")
    root = tmp_path / "book"
    build_manual(root)
    results = read_json(root / "results.json")
    card = Scorecard.from_dict(read_json(root / "startup-fitted.json"))
    tuned = Scorecard.from_dict(read_json(root / "startup-tuned.json"))
    rows = read_csv_rows(root / "test/synthetic_startups.csv")
    # Reconstruct confusion counts independently from the generated predictions.
    predictions = read_csv_rows(root / "test-predictions.csv")
    assert len(predictions) == len(rows) == 480
    for label, metric in [("fitted_class", "test_scorecard"), ("tuned_class", "test_tuned")]:
        pairs = [(int(r["invest"]), r[label] == "invest") for r in predictions]
        counts = {"tp": sum(y == 1 and p for y, p in pairs),
                  "fp": sum(y == 0 and p for y, p in pairs),
                  "fn": sum(y == 1 and not p for y, p in pairs),
                  "tn": sum(y == 0 and not p for y, p in pairs)}
        assert all(results["fitted"][metric][k] == v for k, v in counts.items())
    assert evaluate(tuned, rows) == results["fitted"]["test_tuned"]
    assert tuned.weights == card.weights
    assert tuned.intercept == card.intercept
    cutoff, _ = select_threshold(card, read_csv_rows(root / "validation/synthetic_startups.csv"))
    assert tuned.thresholds == [Threshold("invest", cutoff)]
    for row, prediction in zip(rows, predictions, strict=True):
        assert int(prediction["fitted_score"]) == score_answers(card, row)
        assert prediction["tuned_class"] == classify(tuned, row)


def test_book_cases_match_exported_compute_templates(tmp_path: Path):
    jinja = pytest.importorskip("jinja2")
    from urteil.scoring.export import classification_template, score_template
    root = tmp_path / "book"
    build_manual(root, with_fit=False)
    card = Scorecard.from_dict(read_json(root / "grant/scorecard.json"))
    # Covers both thresholds, multiple risks, and answer-map precedence.
    for evidence, risks in [(0, []), (1, []), (2, ["staffing"]), (2, ["staffing", "access"])]:
        answers = {"clear_problem": 1, "evidence": evidence, "readiness": "ready", "risks": risks}
        for scenario in (True, False):
            context = answers if scenario else {k: {"answer": v} for k, v in answers.items()}
            total = jinja.Template(score_template(card, scenario)).render(**context).strip()
            label = jinja.Template(classification_template(card, scenario)).render(**context).strip()
            assert float(total) == score_answers(card, answers)
            assert label == classify(card, answers)
