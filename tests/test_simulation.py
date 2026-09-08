from __future__ import annotations

import itertools
import json
import random
from statistics import fmean

import pytest

from labeling.cli import main
from labeling.core import LabelingError
from labeling.simulation import SCENARIOS, human_mean, make_frame, simulation_study, summarize_draws


def test_exact_frame_counts_expose_high_accuracy_prevalence_bias():
    scenario = next(s for s in SCENARIOS if s["name"] == "rare_false_positives")
    y, p = make_frame(1000, scenario, random.Random(1))
    assert sum(y) == 50
    assert sum(p) == 121
    assert sum(a == b for a, b in zip(y, p)) == 919


def test_reference_mean_and_variance_match_exact_enumeration():
    population = [1., 1., 0., 0.]
    estimates = [human_mean(list(selected), len(population), .95) for selected in itertools.combinations(population, 2)]
    truth = fmean(population)
    assert fmean(e["estimate"] for e in estimates) == truth
    assert fmean(e["standard_error"] ** 2 for e in estimates) == pytest.approx(fmean((e["estimate"] - truth) ** 2 for e in estimates))


def test_simulation_reproducibility_and_census_identities():
    results, frames, metadata = simulation_study(40, (5, 40), 20, 9)
    reordered, repeated_frames, _ = simulation_study(40, (40, 5), 20, 9)
    def sort_key(r):
        return (r["scenario"], r["sample_size"], r["method"])
    assert sorted(results, key=sort_key) == sorted(reordered, key=sort_key)
    assert frames == repeated_frames
    assert len(frames) == 40 * len(SCENARIOS)
    for row in results:
        if row["sample_size"] == 40 and row["method"] != "model_only":
            assert row["bias"] == pytest.approx(0, abs=1e-14)
            assert row["rmse"] == pytest.approx(0, abs=1e-14)
            assert row["conservative_coverage_when_available"] == 1
            assert row["normal_availability"] == 1
            assert row["normal_mean_width"] == 0


def test_unavailable_intervals_are_not_silently_dropped():
    draws = [{"estimate": .5, "standard_error": 0., "interval": [0., 1.], "normal_interval_approximate": None},
             {"estimate": .4, "standard_error": .1, "interval": [0., 1.], "normal_interval_approximate": [.3, .6]}]
    summary = summarize_draws(draws, .5)
    assert summary["normal_availability"] == .5
    assert summary["normal_coverage_when_available"] == 1
    assert summary["normal_available"] == 1
    assert summary["bias"] == pytest.approx(-.05)
    assert summary["bias_mcse"] == pytest.approx(.05)


def test_simulation_cli_preserves_outputs_and_records_design(tmp_path, capsys):
    output = tmp_path / "study"
    args = ["simulate", "--output-dir", str(output), "--population-size", "40", "--sample-sizes", "5,40", "--replicates", "10"]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["cells"] == 36
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["model_execution"] is False
    assert set(manifest["files"]) == {"design.json", "summary.csv", "frames.csv"}
    original = (output / "summary.csv").read_bytes()
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["errors"][0]["code"] == "simulation_output_exists"
    assert (output / "summary.csv").read_bytes() == original


@pytest.mark.parametrize("population,sizes,replicates", [(10, (2,), 10), (20, (1,), 10), (20, (21,), 10), (20, (2, 2), 10), (20, (2,), 1)])
def test_bad_simulation_designs_fail(population, sizes, replicates):
    with pytest.raises(LabelingError):
        simulation_study(population, sizes, replicates)
