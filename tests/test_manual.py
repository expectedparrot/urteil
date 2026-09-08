from __future__ import annotations

import hashlib
import json
from importlib import resources

import pytest

from labeling.cli import main
from labeling.manual import paired_comparison, wilson


def test_manual_build_recomputes_saved_labels_offline(tmp_path, capsys):
    output = tmp_path / "book"
    assert main(["docs", "manual", "--output-dir", str(output)]) == 0
    envelope = json.loads(capsys.readouterr().out)
    assert "pdf" not in envelope["artifacts"]
    calculations = json.loads((output / "calculations.json").read_text())
    assert calculations["rows"] == 100
    assert [m["accuracy"] for m in calculations["metrics"].values()] == [0.7, 0.91, 0.95, 0.98]
    assert calculations["unanimous_reference_errors"] == 2
    assert calculations["paired"][-1]["b_wins"] == 3
    assert calculations["paired"][-1]["exact_p_two_sided"] == 0.25
    demo = calculations["validation_illustration"]
    assert demo["reference_kind"] == "retrospective existing corpus labels"
    assert demo["validation_size"] == len(set(demo["selected_ids"])) == 20
    assert demo["estimate"] == pytest.approx(.47)
    assert demo["known_frame_mean"] == .5
    assert (output / "generated_validation.tex").is_file()
    assert (output / "05-research.tex").is_file()
    studies = calculations["research_studies"]
    assert len(studies["simulation"]["summary"]) == 126
    rare = next(s for s in studies["simulation"]["design"]["scenarios"] if s["name"] == "rare_false_positives")
    assert rare["accuracy"] == .919 and rare["model_mean"] == .121
    assert studies["prompt"]["rows"] == 100
    assert len(studies["prompt"]["scores"]) == 4
    assert (output / "generated_simulation_plots.tex").is_file()
    assert (output / "generated_prompt_tables.tex").is_file()
    assert not (tmp_path / ".labeling").exists()
    assert (output / "generated_prevalence.tex").is_file()
    manifest = json.loads((output / "build-manifest.json").read_text())
    assert manifest["model_execution"] is False
    for name, digest in manifest["files"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == digest
    assert (output / "01-measurement.tex").read_bytes() == resources.files("labeling").joinpath(
        "manual_content/01-measurement.tex"
    ).read_bytes()
    (output / "sentinel").write_text("preserve")
    assert main(["docs", "manual", "--output-dir", str(output)]) == 1
    assert json.loads(capsys.readouterr().out)["errors"][0]["code"] == "manual_output_exists"
    assert (output / "sentinel").read_text() == "preserve"


def test_manual_rejects_audit_destination(tmp_path, capsys):
    assert main(["docs", "manual", "--output-dir", str(tmp_path / ".labeling/book")]) == 1
    assert json.loads(capsys.readouterr().out)["errors"][0]["code"] == "protected_output"
    assert not (tmp_path / ".labeling").exists()


def test_manual_missing_tex_preserves_output_path(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("labeling.manual.shutil.which", lambda _: None)
    output = tmp_path / "book"
    assert main(["docs", "manual", "--output-dir", str(output), "--pdf"]) == 1
    assert json.loads(capsys.readouterr().out)["errors"][0]["code"] == "missing_pdflatex"
    assert not output.exists()


def test_manual_statistical_examples():
    assert wilson(0, 50)[0] == 0
    assert wilson(50, 50)[1] == 1
    assert wilson(49, 50) == pytest.approx([0.895045564, 0.996460740], abs=1e-8)
    reference = ["ham"] * 4
    compared = paired_comparison(reference, ["spam"] * 4, reference)
    assert compared["b_wins"] == 4 and compared["b_losses"] == 0
    assert compared["exact_p_two_sided"] == 0.125
    assert paired_comparison(reference, reference, reference)["kappa"] is None
    assert paired_comparison(reference, reference, reference)["exact_p_two_sided"] == 1
    with pytest.raises(ValueError):
        paired_comparison(reference, [], reference)
    with pytest.raises(ValueError):
        wilson(1, 0)
