from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
import yaml

from labeling.cli import main
from labeling.core import read_csv_rows


@pytest.fixture
def cli(capsys):
    def call(*argv, error=None):
        code = main(list(argv))
        data = json.loads(capsys.readouterr().out)
        if error:
            assert code == 1, data
            assert data["errors"][0]["code"] == error, data
        else:
            assert code == 0, data
        return data
    return call


def csv_file(path, fields, rows):
    with Path(path).open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(fields)
        writer.writerows(rows)


@pytest.fixture
def project(tmp_path, monkeypatch, cli):
    monkeypatch.chdir(tmp_path)
    csv_file("input.csv", ["id", "text", "row_id", "amount"], [
        ["009", "first\nline, quoted", "original-a", "001.20"],
        ["003", "second", "original-b", ""], ["010", "third", "original-c", "-1"],
    ])
    cli("init", ".", "--csv", "input.csv", "--id-column", "id", "--columns-used", "text")
    return tmp_path


def import_labels(cli, source, values, question="label"):
    path = f"{source}.csv"
    csv_file(path, ["row_id", question], values)
    return cli("labels", "import", source, path)


def test_join_preserves_original_fields_order_ids_and_unlabeled_rows(project, cli):
    original_fields, original_rows = read_csv_rows(project / "input.csv")
    import_labels(cli, "alice", [("003", "Yes")])
    exported = cli("export", "--final-label-source", "alice")
    fields, rows = read_csv_rows(project / exported["artifacts"]["output"])
    assert fields == original_fields + ["label_label"]
    assert [{k: row[k] for k in original_fields} for row in rows] == original_rows
    assert [row["label_label"] for row in rows] == ["", "Yes", ""]
    assert exported["coverage"]["rows_unlabeled"] == 2
    assert exported["coverage"]["label_coverage"] == 1 / 3
    _, coverage = read_csv_rows(project / exported["artifacts"]["coverage"])
    assert [row["status"] for row in coverage] == ["unlabeled", "complete", "unlabeled"]
    assert json.loads(coverage[0]["missing_columns"]) == ["label_label"]
    manifest = json.loads((project / exported["artifacts"]["export"] / "manifest.json").read_text())
    assert manifest["dataset"]["id_column"] == "id"
    assert manifest["output_sha256"]
    assert cli("report", "context")["context"]["export_coverage"]["rows_unlabeled"] == 2


def test_entirely_unanswered_question_is_in_coverage(project, cli):
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["questions"].append({"name": "rationale", "type": "free_text", "prompt": "Why?", "fields": ["text"]})
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    import_labels(cli, "alice", [("003", "Yes")])
    exported = cli("export", "--final-label-source", "alice")
    assert exported["coverage"]["labels_expected"] == 6
    assert exported["coverage"]["rows_partial"] == 1
    assert exported["coverage"]["rows_complete"] == 0
    columns = {row["column"]: row for row in exported["coverage"]["columns"]}
    assert columns["label_rationale"]["missing"] == 3


def test_multiple_sources_have_independent_coverage(project, cli):
    import_labels(cli, "alice", [("003", "Yes"), ("009", "No")])
    import_labels(cli, "bob", [("003", "No")])
    result = cli("export")
    assert result["coverage"]["rows_complete"] == 1
    assert result["coverage"]["rows_partial"] == 1
    assert result["coverage"]["rows_unlabeled"] == 1
    fields, _ = read_csv_rows(project / result["artifacts"]["output"])
    assert fields[-2:] == ["label_label_alice", "label_label_bob"]


def test_empty_answer_is_present_not_missing(project, cli):
    csv_file("long.csv", ["row_id", "rater_id", "question_name", "label_value"], [("003", "a", "label", "")])
    cli("labels", "import", "alice", "long.csv")
    assert cli("export")["coverage"]["labels_present"] == 1


def test_column_collision_never_changes_original_values(project, cli):
    csv_file("input.csv", ["id", "text", "label_label"], [("003", "message", "original")])
    import_labels(cli, "alice", [("003", "Yes")])
    cli("export", "--final-label-source", "alice", error="export_column_collision")
    assert not (project / "data/cooked/labeled_results.csv").exists()
    result = cli("export", "--final-label-source", "alice", "--label-prefix", "model_")
    _, rows = read_csv_rows(project / result["artifacts"]["output"])
    assert rows[0]["label_label"] == "original"
    assert rows[0]["model_label"] == "Yes"


def test_ambiguous_generated_column_names_fail(project, cli):
    import_labels(cli, "c", [("003", "A")], "a_b")
    import_labels(cli, "b_c", [("003", "B")], "a")
    cli("export", error="export_column_collision")


def test_unknown_ids_require_explicit_labels_only_export(project, cli):
    import_labels(cli, "alice", [("999", "Yes")])
    cli("export", error="unknown_export_row_ids")
    result = cli("export", "--labels-only")
    assert result["coverage"]["scope"] == "labeled_ids"
    assert result["rows"] == 1
    assert result["warnings"]


@pytest.mark.parametrize("data,error", [
    ("id,text\n1,a\n1,b\n", "duplicate_row_id"),
    ("id,text\n,a\n", "blank_row_id"),
])
def test_invalid_join_ids_are_rejected(project, cli, data, error):
    import_labels(cli, "alice", [("003", "Yes")])
    Path("input.csv").write_text(data)
    cli("export", error=error)


def test_labels_only_compatibility_without_spec(tmp_path, monkeypatch, cli):
    monkeypatch.chdir(tmp_path)
    import_labels(cli, "alice", [("1", "Yes")])
    result = cli("export")
    assert not result["joined_dataset"]
    assert result["warnings"]
    assert result["coverage"]["scope"] == "labeled_ids"


def test_multiclass_metrics_match_hand_calculated_counts(project, cli):
    import_labels(cli, "gold", list(enumerate(["A", "A", "A", "B", "B", "C"])))
    import_labels(cli, "model", list(enumerate(["A", "A", "B", "B", "C", "C"])))
    result = cli("metrics", "classification", "--reference", "gold", "--candidate", "model")
    summary = result["summary"]
    per_class = {row["label"]: row for row in summary["per_class"]}
    assert (per_class["A"]["tp"], per_class["A"]["fp"], per_class["A"]["fn"]) == (2, 0, 1)
    assert per_class["A"]["f1"] == 0.8
    assert per_class["B"]["f1"] == 0.5
    assert per_class["C"]["f1"] == 2 / 3
    assert summary["accuracy"] == 2 / 3
    assert summary["averages"]["macro"]["precision"] == pytest.approx(2 / 3)
    assert summary["averages"]["macro"]["recall"] == pytest.approx(13 / 18)
    assert summary["averages"]["macro"]["f1"] == pytest.approx(59 / 90)
    assert summary["averages"]["weighted"]["precision"] == 0.75
    assert summary["averages"]["weighted"]["f1"] == pytest.approx(61 / 90)
    assert summary["averages"]["micro"]["f1"] == 2 / 3
    _, per_class_csv = read_csv_rows(project / result["artifacts"]["per_class"])
    assert len(per_class_csv) == 3
    html = cli("report", "package")
    assert "Per-class scores" in (project / html["artifacts"]["report"]).read_text()
    md = cli("report", "package", "--format", "markdown")
    assert "macro average" in (project / md["artifacts"]["report"]).read_text()


@pytest.mark.parametrize("policy,undefined,macro", [("null", None, 2 / 3), ("0", 0, 1 / 3), ("1", 1, 5 / 6)])
def test_undefined_precision_policy_does_not_turn_zero_f1_into_null(project, cli, policy, undefined, macro):
    import_labels(cli, "gold", [("1", "A"), ("2", "A"), ("3", "B")])
    import_labels(cli, "model", [("1", "A"), ("2", "A"), ("3", "A")])
    result = cli("metrics", "classification", "--reference", "gold", "--candidate", "model", "--positive-label", "B", "--zero-division", policy)
    summary = result["summary"]
    assert summary["precision"] == undefined
    assert summary["recall"] == 0
    assert summary["f1"] == 0
    assert summary["positive_label_scores"]["undefined_metrics"] == ["precision"]
    assert summary["averages"]["macro"]["precision"] == pytest.approx(macro)
    assert result["warnings"]


def test_total_misclassification_has_zero_f1(project, cli):
    import_labels(cli, "gold", [("1", "A"), ("2", "B")])
    import_labels(cli, "model", [("1", "B"), ("2", "A")])
    summary = cli("metrics", "classification", "--reference", "gold", "--candidate", "model", "--positive-label", "A")["summary"]
    assert summary["precision"] == summary["recall"] == summary["f1"] == 0


def test_predicted_only_class_and_absent_positive_have_explicit_undefined_scores(project, cli):
    import_labels(cli, "gold", [("1", "A"), ("2", "B")])
    import_labels(cli, "model", [("1", "C"), ("2", "C")])
    summary = cli("metrics", "classification", "--reference", "gold", "--candidate", "model", "--positive-label", "absent")["summary"]
    predicted_only = next(row for row in summary["per_class"] if row["label"] == "C")
    assert predicted_only["support"] == 0
    assert predicted_only["recall"] is None
    assert predicted_only["f1"] == 0
    assert summary["f1"] is None
    assert summary["positive_label_scores"]["undefined_metrics"] == ["precision", "recall", "f1"]


def test_metric_coverage_exposes_unmatched_labels_without_inflating_class_universe(project, cli):
    import_labels(cli, "gold", [("1", "A"), ("2", "B"), ("3", "C")])
    import_labels(cli, "model", [("1", "A"), ("2", "B"), ("99", "D")])
    result = cli("metrics", "classification", "--reference", "gold", "--candidate", "model")
    assert result["summary"]["classes"] == ["A", "B"]
    assert result["summary"]["accuracy"] == 1
    assert result["summary"]["coverage"]["reference_coverage"] == 2 / 3
    assert result["summary"]["coverage"]["reference_only"] == 1
    assert result["summary"]["coverage"]["candidate_only"] == 1
    _, unmatched = read_csv_rows(project / result["artifacts"]["unmatched"])
    assert len(unmatched) == 2
    assert any("overlapping" in warning for warning in result["warnings"])


def test_multiple_questions_require_an_explicit_choice(project, cli):
    for name in ("gold", "model"):
        csv_file(f"{name}.csv", ["row_id", "topic", "urgency"], [("1", "A", "high")])
        cli("labels", "import", name, f"{name}.csv")
    cli("metrics", "classification", "--reference", "gold", "--candidate", "model", error="ambiguous_metric_question")
    assert not list((project / ".labeling/metrics").iterdir())
