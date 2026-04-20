from __future__ import annotations

import gzip
import json
from pathlib import Path

import yaml

from research_labeling.cli import main


def run_cli(capsys, argv: list[str]) -> dict:
    code = main(argv)
    captured = capsys.readouterr()
    assert code == 0, captured.err + captured.out
    return json.loads(captured.out)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_init_validate_generate_sample_plan_record_preview(tmp_path, monkeypatch, capsys):
    source = tmp_path / "input.csv"
    write(source, "id,text\n1,alpha yes\n2,beta no\n3,gamma yes\n")
    project = tmp_path / "project"

    result = run_cli(capsys, ["init", str(project), "--csv", str(source), "--id-column", "id", "--copy-csv"])
    assert result["ok"] is True
    assert (project / "labeling.yaml").exists()

    monkeypatch.chdir(project)
    result = run_cli(capsys, ["validate"])
    assert result["ok"] is True

    result = run_cli(capsys, ["generate"])
    assert result["ok"] is True
    assert (project / "edsl_jobs/job_a/run_job.py").exists()

    result = run_cli(capsys, ["sample", "--n", "2"])
    sample = project / result["artifacts"]["sample"]
    assert sample.exists()

    result = run_cli(capsys, ["plan", "sample", "--latest"])
    assert result["commands"][0]["argv"][0:2] == ["python", "run_job.py"]
    assert "--sample" in result["commands"][0]["argv"]

    results_json = project / "data/results.sample.json"
    write(results_json, '[{"row_id":"1","label":"Yes"}]')
    with gzip.open(project / "data/results.sample.json.gz", "wt", encoding="utf-8") as f:
        f.write(results_json.read_text())

    result = run_cli(capsys, ["record", "run", "--kind", "sample", "--results", "data/results.sample.json.gz"])
    assert Path(project / result["artifacts"]["run"]).exists()

    result = run_cli(capsys, ["preview", "latest"])
    assert result["rows"][0]["row_id"] == "1"


def test_validate_rejects_unknown_columns(tmp_path, monkeypatch, capsys):
    write(tmp_path / "input.csv", "id,text\n1,alpha\n")
    write(
        tmp_path / "labeling.yaml",
        yaml.safe_dump(
            {
                "dataset": {"path": "input.csv", "id_column": "id", "columns_used": ["missing"]},
                "questions": [{"name": "label", "type": "yes_no", "prompt": "x", "fields": ["text"]}],
            }
        ),
    )
    monkeypatch.chdir(tmp_path)
    code = main(["validate"])
    captured = capsys.readouterr()
    assert code == 1
    result = json.loads(captured.out)
    assert result["errors"][0]["code"] == "unknown_column"


def test_init_allows_explicit_prompt_columns(tmp_path, capsys):
    source = tmp_path / "input.csv"
    write(source, "id,label,text\n1,yes,alpha\n")
    project = tmp_path / "project"

    run_cli(
        capsys,
        [
            "init",
            str(project),
            "--csv",
            str(source),
            "--id-column",
            "id",
            "--columns-used",
            "text",
            "--copy-csv",
        ],
    )

    spec = yaml.safe_load((project / "labeling.yaml").read_text())
    assert spec["dataset"]["columns_used"] == ["text"]


def test_init_can_add_synthetic_row_id_and_warn_on_label_columns(tmp_path, capsys):
    source = tmp_path / "input.csv"
    write(source, "species,text\nAdelie,alpha\nGentoo,beta\n")
    project = tmp_path / "project"

    result = run_cli(
        capsys,
        [
            "init",
            str(project),
            "--csv",
            str(source),
            "--add-row-id",
            "row_id",
            "--copy-csv",
        ],
    )

    assert any("Likely label columns" in warning for warning in result["warnings"])
    spec = yaml.safe_load((project / "labeling.yaml").read_text())
    assert spec["dataset"]["id_column"] == "row_id"
    assert spec["dataset"]["columns_used"] == ["text"]
    assert "row_id,species,text" in (project / "data/uploaded/input_with_row_id.csv").read_text()


def test_labels_majority_vote_metrics_and_export(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".labeling").mkdir()
    write(tmp_path / "alice.csv", "row_id,topic\n1,A\n2,B\n3,A\n")
    write(tmp_path / "bob.csv", "row_id,topic\n1,A\n2,A\n3,A\n")
    write(tmp_path / "gold.csv", "row_id,topic\n1,A\n2,B\n3,B\n")

    run_cli(capsys, ["labels", "import", "alice", "alice.csv"])
    run_cli(capsys, ["labels", "import", "bob", "bob.csv"])
    run_cli(capsys, ["labels", "import", "gold", "gold.csv"])

    result = run_cli(
        capsys,
        ["aggregate", "create", "--method", "majority-vote", "--raters", "alice,bob", "--question", "topic"],
    )
    aggregate_id = Path(result["artifacts"]["aggregation"]).name
    assert (tmp_path / result["artifacts"]["aggregated_labels"]).exists()

    result = run_cli(
        capsys,
        ["metrics", "classification", "--reference", "gold", "--candidate", aggregate_id, "--question", "topic"],
    )
    assert result["summary"]["n"] == 3
    assert result["summary"]["accuracy"] == 1 / 3

    result = run_cli(capsys, ["export", "--final-label-source", aggregate_id])
    output = tmp_path / result["artifacts"]["output"]
    assert output.exists()
    assert "label_topic" in output.read_text()


def test_gold_import_and_keyword_rule_apply_feed_metrics(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    write(
        tmp_path / "emails.csv",
        "email_id,label,text\n1,spam,free prize\n2,ham,meeting notes\n3,spam,urgent money offer\n",
    )
    run_cli(
        capsys,
        [
            "init",
            ".",
            "--csv",
            "emails.csv",
            "--id-column",
            "email_id",
            "--columns-used",
            "text",
        ],
    )

    result = run_cli(capsys, ["gold", "import", "emails.csv", "--id-column", "email_id", "--label-columns", "label:spam_label"])
    assert result["rows"] == 3
    result = run_cli(capsys, ["gold", "validate", "latest"])
    assert result["rows"] == 3

    run_cli(
        capsys,
        [
            "rule",
            "create",
            "keyword_spam",
            "--field",
            "text",
            "--terms",
            "free,urgent,money",
            "--question",
            "spam_label",
            "--positive-label",
            "spam",
            "--negative-label",
            "ham",
        ],
    )
    result = run_cli(capsys, ["rule", "apply", "keyword_spam"])
    assert result["counts"] == {"spam": 2, "ham": 1}

    result = run_cli(
        capsys,
        [
            "metrics",
            "classification",
            "--reference",
            "gold",
            "--candidate",
            "keyword_spam",
            "--question",
            "spam_label",
            "--positive-label",
            "spam",
        ],
    )
    assert result["summary"]["accuracy"] == 1.0
