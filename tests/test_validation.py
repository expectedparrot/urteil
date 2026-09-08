from __future__ import annotations

import itertools
import json
import math
from pathlib import Path
from statistics import fmean

import pytest
import yaml

from labeling.cli import main
from labeling.core import LabelingError, read_csv_rows, write_csv_rows
from labeling.inference import corrected_mean


@pytest.fixture
def cli(capsys):
    def call(*args, error=None):
        status = main(list(args))
        result = json.loads(capsys.readouterr().out)
        if error:
            assert status == 1, result
            assert result["errors"][0]["code"] == error, result
        else:
            assert status == 0, result
        return result
    return call


@pytest.fixture
def project(tmp_path, monkeypatch, cli):
    monkeypatch.chdir(tmp_path)
    write_csv_rows(Path("input.csv"), ["id", "text", "gold", "label_value"],
                   [{"id": str(i), "text": f"message {i}", "gold": "SECRET ANSWER", "label_value": "hidden"} for i in range(6)])
    cli("init", ".", "--csv", "input.csv", "--id-column", "id", "--columns-used", "text")
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["questions"] = [{"name": "topic", "type": "multiple_choice", "prompt": "Is this relevant?",
                          "fields": ["text"], "options": ["Yes", "No"]}]
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    import_source(cli, "model", ["Yes", "Yes", "Yes", "No", "No", "No"])
    return tmp_path


def import_source(cli, source, values):
    path = Path(f"{source}.csv")
    write_csv_rows(path, ["row_id", "topic"], [{"row_id": str(i), "topic": v} for i, v in enumerate(values)])
    cli("labels", "import", source, str(path), "--label-columns", "topic")


def sample(cli, n=4, candidate="model"):
    return cli("validation", "sample", "--candidate", candidate, "--question", "topic", "--n", str(n), "--seed", "1729")


def complete(cli, packet, mode="independent-human", rater="human"):
    source = Path(packet["artifacts"]["review_csv"])
    fields, rows = read_csv_rows(source)
    for row in rows:
        row["label_value"] = "Yes" if int(row["row_id"]) < 2 else "No"
    write_csv_rows(source, fields, rows)
    return cli("validation", "import", packet["artifacts"]["validation_sample"], "--path", str(source),
               "--rater", rater, "--annotation-mode", mode)


def estimate(cli, packet, reference="human", **kwargs):
    return cli("estimate", "prevalence", "--sample", packet["artifacts"]["validation_sample"],
               "--reference", reference, "--positive-label", "Yes", **kwargs)


def test_srs_blinding_reproducibility_and_append_only(project, cli):
    a, b = sample(cli), sample(cli)
    assert a["artifacts"]["validation_sample"] != b["artifacts"]["validation_sample"]
    assert a["artifacts"]["review_packet"] != b["artifacts"]["review_packet"]
    assert Path(a["artifacts"]["review_csv"]).read_bytes() == Path(b["artifacts"]["review_csv"]).read_bytes()
    columns, rows = read_csv_rows(Path(a["artifacts"]["review_csv"]))
    assert columns == ["row_id", "input_text", "label_value"]
    assert all(row["label_value"] == "" for row in rows)
    assert "SECRET" not in Path(a["artifacts"]["review_csv"]).read_text()
    manifest = json.loads((Path(a["artifacts"]["validation_sample"]) / "manifest.json").read_text())
    assert manifest["inclusion_probability"] == 4 / 6
    assert manifest["selected_ids"] == [r["row_id"] for r in rows]
    assert set(manifest["files"]) == {"frame.csv", "review.csv", "selection.csv", "rubric.json", "spec.yaml"}
    assert cli("next")["latest"]["validation_sample"] == b["artifacts"]["validation_sample"]


def test_reference_export_estimate_and_report(project, cli):
    packet = sample(cli, 6)
    imported = complete(cli, packet)
    assert imported["label_source"] == "human"
    summary = estimate(cli, packet)["summary"]
    assert summary["estimate"] == pytest.approx(2 / 6)
    assert summary["model_mean"] == 0.5
    assert summary["correction"] == pytest.approx(-1 / 6)
    assert summary["interval"] == pytest.approx([2 / 6, 2 / 6])
    assert summary["standard_error"] == 0
    export = cli("export", "--final-label-source", "human")
    assert export["coverage"]["rows_complete"] == 6
    context = cli("report", "context")["context"]
    assert context["estimates"][0]["estimate"] == summary["estimate"]
    human = next(s for s in context["label_sources"] if s["id"] == "human")
    assert human["annotation_modes"] == ["independent-human"]
    assert cli("next")["estimates"][0]["estimate"] == summary["estimate"]


@pytest.mark.parametrize("mode", ["model-assisted", "adjudicated", "existing-reference"])
def test_assisted_and_existing_labels_cannot_be_independent_validation(project, cli, mode):
    packet = sample(cli)
    complete(cli, packet, mode)
    estimate(cli, packet, error="nonindependent_validation")
    cli("metrics", "classification", "--candidate", "model", "--reference", "human", "--question", "topic")


def test_binding_and_frozen_population(project, cli):
    packet = sample(cli)
    complete(cli, packet)
    before = estimate(cli, packet)["summary"]
    # Subsequent data/rubric edits cannot silently retarget the archived estimate.
    Path("input.csv").write_text("id,text\nx,different population\n")
    Path("labeling.yaml").write_text("questions: []\n")
    after = estimate(cli, packet)["summary"]
    assert before["estimate"] == after["estimate"]
    assert after["population_size"] == 6
    estimate(cli, packet, "model", error="unbound_validation_reference")


@pytest.mark.parametrize("artifact", ["frame.csv", "rubric.json", "review.csv", "selection.csv", "spec.yaml"])
def test_validation_artifact_tampering_rejected(project, cli, artifact):
    packet = sample(cli)
    complete(cli, packet)
    path = Path(packet["artifacts"]["validation_sample"]) / artifact
    path.write_text(path.read_text() + "changed")
    estimate(cli, packet, error="invalid_validation_provenance")


def test_import_tampering_and_cross_sample_reference_rejected(project, cli):
    packet = sample(cli)
    imported = complete(cli, packet)
    other = sample(cli)
    estimate(cli, other, error="unbound_validation_reference")
    path = Path(imported["artifacts"]["normalized"])
    path.write_text(path.read_text().replace("Yes", "No"))
    estimate(cli, packet, error="invalid_validation_provenance")


@pytest.mark.parametrize("failure", ["blank", "missing", "duplicate", "foreign", "invalid"])
def test_selective_or_invalid_response_is_rejected(project, cli, failure):
    packet = sample(cli)
    path = Path(packet["artifacts"]["review_csv"])
    fields, rows = read_csv_rows(path)
    for row in rows:
        row["label_value"] = "Yes"
    if failure == "blank":
        rows[0]["label_value"] = " "
    elif failure == "missing":
        rows.pop()
    elif failure == "duplicate":
        rows.append(rows[0])
    elif failure == "foreign":
        rows[0]["row_id"] = "foreign"
    else:
        rows[0]["label_value"] = "typo"
    write_csv_rows(path, fields, rows)
    cli("validation", "import", packet["artifacts"]["validation_sample"], "--path", str(path), "--rater", "human",
        "--annotation-mode", "independent-human", error="invalid_validation_label" if failure == "invalid" else "incomplete_validation")
    assert not list(Path(".labeling/labels").glob("*human*"))


def test_sampling_requires_complete_predictions_and_valid_size(project, cli):
    import_source(cli, "partial", ["Yes"])
    cli("validation", "sample", "--candidate", "partial", "--question", "topic", "--n", "2", error="incomplete_frame_predictions")
    for n in (0, 7):
        cli("validation", "sample", "--candidate", "model", "--question", "topic", "--n", str(n), error="invalid_validation_size")
    assert not list(Path(".labeling/validation").iterdir())


def test_review_text_cannot_be_silently_changed(project, cli):
    packet = sample(cli)
    path = Path(packet["artifacts"]["review_csv"])
    fields, rows = read_csv_rows(path)
    for row in rows:
        row["label_value"] = "Yes"
    rows[0]["input_text"] = "a different item"
    write_csv_rows(path, fields, rows)
    cli("validation", "import", "latest", "--path", str(path), "--rater", "human", "--annotation-mode", "independent-human",
        error="modified_review_inputs")


def test_numeric_mean_workflow(project, cli):
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["questions"][0]["type"] = "number"
    spec["questions"][0].pop("options")
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    import_source(cli, "numeric", ["2", "2", "2", "2", "2", "2"])
    packet = sample(cli, 6, "numeric")
    path = Path(packet["artifacts"]["review_csv"])
    fields, rows = read_csv_rows(path)
    for row in rows:
        row["label_value"] = row["row_id"]
    write_csv_rows(path, fields, rows)
    cli("validation", "import", "latest", "--path", str(path), "--rater", "human", "--annotation-mode", "independent-human")
    result = cli("estimate", "mean", "--sample", "latest", "--reference", "human", "--lower", "0", "--upper", "5")
    assert result["summary"]["estimate"] == 2.5
    cli("estimate", "mean", "--sample", "latest", "--reference", "human", "--lower", "0", "--upper", "4", error="invalid_numeric_label")


def test_difference_estimator_is_design_unbiased_and_variance_matches_enumeration():
    predictions = [1., 1., 0., 0., 1., 0.]
    reference = [1., 0., 1., 0., 1., 1.]
    estimates = [corrected_mean(predictions, [predictions[i] for i in selected], [reference[i] for i in selected], 0, 1)
                 for selected in itertools.combinations(range(6), 3)]
    truth = fmean(reference)
    assert fmean(e["estimate"] for e in estimates) == pytest.approx(truth)
    design_variance = fmean((e["estimate"] - truth) ** 2 for e in estimates)
    assert fmean(e["standard_error"] ** 2 for e in estimates) == pytest.approx(design_variance)
    assert fmean(e["interval"][0] <= truth <= e["interval"][1] for e in estimates) >= .95


def test_zero_variance_and_out_of_bounds_are_not_false_certainty():
    result = corrected_mean([0.] * 100, [0.] * 10, [0.] * 10, 0, 1)
    assert result["standard_error"] == 0
    assert result["normal_interval_approximate"] is None
    assert result["interval"][1] > 0
    result = corrected_mean([1., 1., 0., 0.], [1., 1.], [0., 0.], 0, 1)
    assert result["estimate"] == -.5
    assert result["warnings"]
    assert result["interval"][0] == 0


@pytest.mark.parametrize("values", [([0], [0], [0], 1, 0), ([math.nan], [0], [0], 0, 1),
                                   ([0, 0], [0], [0], 0, 1), ([0], [], [], 0, 1)])
def test_invalid_estimation_inputs(values):
    with pytest.raises(LabelingError):
        corrected_mean(*values)


def test_extreme_but_valid_confidence_is_finite():
    result = corrected_mean([0., 1., 0.], [0., 1.], [1., 0.], 0, 1, math.nextafter(1., 0.))
    assert all(math.isfinite(x) for x in result["normal_interval_approximate"])


def test_census_avoids_numerical_cancellation():
    result = corrected_mean([1e16] * 3, [1e16] * 3, [.1] * 3, 0, 1e16)
    assert result["estimate"] == pytest.approx(.1)
    assert result["interval"] == pytest.approx([.1, .1])


def variants_file():
    design = [{"source": "model", "prompt": "Is this relevant?", "model": "same-model", "options": ["Yes", "No"]},
              {"source": "variant", "prompt": "Does this meet the relevance criterion?", "model": "same-model", "options": ["No", "Yes"]}]
    Path("variants.json").write_text(json.dumps(design))
    return design


def test_stability_alignment_missingness_and_report(project, cli):
    import_source(cli, "variant", ["Yes", "No", "Yes", "No", "No"])
    variants_file()
    result = cli("metrics", "stability", "--question", "topic", "--variants", "variants.json")
    assert result["summary"]["n"] == 5
    assert result["summary"]["unanimity"] == .8
    assert result["summary"]["mean_pairwise_agreement"] == .8
    assert result["summary"]["mean_variation_ratio"] == .1
    assert result["summary"]["coverage"]["incomplete_rows"] == 1
    _, items = read_csv_rows(Path(result["artifacts"]["items"]))
    assert items[-1]["unanimous"] == ""
    assert json.loads(items[-1]["missing_sources"]) == ["variant"]
    assert cli("report", "context")["context"]["prompt_stability"][0]["unanimity"] == .8
    assert cli("next")["prompt_stability"][0]["n"] == 5


@pytest.mark.parametrize("failure,code", [("duplicate", "duplicate_variant_source"), ("model", "incomparable_variants"),
                                          ("options", "incomparable_variants"), ("identical", "identical_variants")])
def test_stability_rejects_confounded_designs(project, cli, failure, code):
    design = variants_file()
    if failure == "duplicate":
        design[1]["source"] = "model"
    elif failure == "identical":
        design[1].update({"prompt": design[0]["prompt"], "options": design[0]["options"]})
    else:
        design[1][failure] = "other" if failure == "model" else ["A", "B"]
    Path("variants.json").write_text(json.dumps(design))
    cli("metrics", "stability", "--question", "topic", "--variants", "variants.json", error=code)
