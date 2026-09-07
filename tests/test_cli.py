from __future__ import annotations

import json
from pathlib import Path

import yaml
from edsl import Agent, Jobs, Model, QuestionFreeText, Results, Scenario, Survey
from edsl.results import Result

import labeling.cli as labeling_cli
from labeling.cli import main


def run_cli(capsys, argv: list[str]) -> dict:
    code = main(argv)
    captured = capsys.readouterr()
    assert code == 0, captured.err + captured.out
    return json.loads(captured.out)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def write_results_ep(path: Path, rows: list[dict], question_name: str = "label", jobs=None) -> None:
    question = QuestionFreeText(question_name=question_name, question_text="Label {{ scenario.text }}")
    survey = jobs.survey if jobs is not None else Survey([question])
    results = Results(
        survey=survey,
        data=[
            Result(
                agent=Agent(),
                scenario=Scenario({"id": str(row["id"]), "text": row.get("text", "")}),
                model=jobs.models[0] if jobs is not None else Model("test"),
                iteration=0,
                answer={question_name: row[question_name]},
                survey=survey,
            )
            for row in rows
        ],
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    results.git.save(str(path), message="Create test Results")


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
    assert (project / "edsl_jobs/job_a/jobs.ep").exists()
    full_jobs = Jobs.load(str(project / "edsl_jobs/job_a/jobs.ep"))
    assert len(full_jobs.scenarios) == 3

    result = run_cli(capsys, ["sample", "--n", "2"])
    sample = project / result["artifacts"]["sample"]
    assert sample.exists()
    sample_jobs = Jobs.load(str(project / result["artifacts"]["jobs"]))
    assert len(sample_jobs.scenarios) == 2

    result = run_cli(capsys, ["plan", "sample", "--latest"])
    assert result["commands"][0]["argv"][0:2] == ["ep", "run"]
    assert result["commands"][0]["argv"][2].endswith("_jobs.ep")

    result = run_cli(capsys, ["plan", "full"])
    assert result["requires_user_approval"] is True
    assert result["commands"][0]["argv"][:2] == ["ep", "run"]
    assert result["commands"][0]["argv"][2] == result["contract"]["jobs"]
    assert result["record_after"]["argv"][-2:] == ["--plan", result["artifacts"]["plan"]]

    results_path = project / "data/results.sample.ep"
    write_results_ep(results_path, [{"id": "1", "text": "alpha yes", "label": "Yes"}])

    result = run_cli(capsys, ["record", "run", "--kind", "sample", "--results", "data/results.sample.ep"])
    assert Path(project / result["artifacts"]["run"]).exists()

    result = run_cli(capsys, ["preview", "latest"])
    assert result["rows"][0]["id"] == "1"


def test_record_run_requires_results_ep(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    write(tmp_path / "results.json.gz", "[]")

    code = main(["record", "run", "--kind", "sample", "--results", "results.json.gz"])
    captured = capsys.readouterr()

    assert code == 1
    assert json.loads(captured.out)["errors"][0]["code"] == "invalid_results_format"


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


def test_recorded_results_are_first_class_sources_and_report_handoff(tmp_path, monkeypatch, capsys):
    source = tmp_path / "input.csv"
    write(source, "id,text\n1,alpha\n2,beta\n3,gamma\n")
    project = tmp_path / "project"
    run_cli(capsys, ["init", str(project), "--csv", str(source), "--id-column", "id", "--copy-csv"])
    monkeypatch.chdir(project)

    results_path = project / "data/results.ep"
    write_results_ep(
        results_path,
        [
            {"id": "1", "text": "alpha", "label": "Yes"},
            {"id": "2", "text": "beta", "label": "No"},
            {"id": "3", "text": "gamma", "label": "Yes"},
        ],
    )
    recorded = run_cli(capsys, ["record", "run", "--kind", "full", "--results", "data/results.ep"])
    assert recorded["label_source"] == "full_run"
    assert recorded["rows"] == 3
    assert recorded["questions"] == ["label"]
    assert (project / recorded["artifacts"]["normalized"]).exists()

    write(project / "gold.csv", "id,label\n1,Yes\n2,No\n3,Yes\n")
    run_cli(
        capsys,
        ["gold", "import", "gold.csv", "--id-column", "id", "--label-columns", "label", "--name", "human_gold"],
    )
    metric = run_cli(
        capsys,
        ["metrics", "classification", "--reference", "human_gold", "--candidate", "full_run", "--question", "label"],
    )
    assert metric["summary"]["n"] == 3
    assert metric["summary"]["accuracy"] == 1.0

    exported = run_cli(capsys, ["export", "--final-label-source", "full_run"])
    assert exported["rows"] == 3
    context = run_cli(capsys, ["report", "context"])
    assert context["context"]["label_sources"][0]["id"] in {"full_run", "human_gold"}
    template = run_cli(capsys, ["report", "template"])
    assert template["artifacts"]["template"] == "writeup/labeling_report_template.md"
    package_report = run_cli(capsys, ["report", "package"])
    assert package_report["artifacts"]["report"] == "writeup/labeling_package_report.html"
    assert not (project / "writeup/report.html").exists()

    status = run_cli(capsys, ["next"])
    assert status["readiness"]["metrics"] is True
    assert {item["id"] for item in status["label_sources"]} >= {"full_run", "human_gold"}
    assert any(item["argv"][:3] == ["labeling", "report", "context"] for item in status["next"])


def test_empty_metrics_fail_without_artifact(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".labeling").mkdir()
    write(tmp_path / "gold.csv", "row_id,label\n1,Yes\n")
    write(tmp_path / "candidate.csv", "row_id,other\n2,No\n")
    run_cli(capsys, ["labels", "import", "gold", "gold.csv"])
    run_cli(capsys, ["labels", "import", "candidate", "candidate.csv"])

    code = main(
        ["metrics", "classification", "--reference", "gold", "--candidate", "candidate", "--question", "label"]
    )
    captured = capsys.readouterr()
    result = json.loads(captured.out)

    assert code == 1
    assert result["errors"][0]["code"] == "empty_metric_comparison"
    assert result["errors"][0]["available_label_sources"]
    assert not list((tmp_path / ".labeling/metrics").glob("classification_*"))


def test_full_plan_reuses_approved_sample_and_merges_provenance(tmp_path, monkeypatch, capsys):
    source = tmp_path / "input.csv"
    write(source, "id,text\n1,alpha\n2,beta\n3,gamma\n")
    project = tmp_path / "project"
    run_cli(capsys, ["init", str(project), "--csv", str(source), "--id-column", "id", "--copy-csv"])
    monkeypatch.chdir(project)
    run_cli(capsys, ["validate"])
    run_cli(capsys, ["generate"])
    sample = run_cli(capsys, ["sample", "--n", "1", "--seed", "7"])
    _, sample_rows = labeling_cli.read_csv_rows(project / sample["artifacts"]["sample"])
    sample_row = sample_rows[0]
    sample_plan = run_cli(capsys, ["plan", "sample", "--latest"])
    write_results_ep(
        project / "data/results.sample.ep",
        [{"id": sample_row["id"], "text": sample_row["text"], "label": "Yes"}],
        jobs=Jobs.load(str(project / sample_plan["contract"]["jobs"])),
    )
    run_cli(capsys, ["record", "run", "--kind", "sample", "--results", "data/results.sample.ep", "--plan", sample_plan["artifacts"]["plan"]])
    approval = run_cli(capsys, ["approve", "sample"])
    assert approval["approval"]["rows"] == 1

    plan = run_cli(capsys, ["plan", "full", "--reuse-approved-sample"])
    assert plan["reuse_approved_sample"]["reused_rows"] == 1
    assert plan["reuse_approved_sample"]["remaining_rows"] == 2
    remaining_jobs = Jobs.load(str(project / plan["reuse_approved_sample"]["remaining_jobs"]))
    assert len(remaining_jobs.scenarios) == 2

    _, remaining_rows = labeling_cli.read_csv_rows(project / plan["reuse_approved_sample"]["remaining_csv"])
    write_results_ep(
        project / "data/results.ep",
        [{"id": row["id"], "text": row["text"], "label": "No"} for row in remaining_rows],
        jobs=remaining_jobs,
    )
    full = run_cli(capsys, ["record", "run", "--kind", "full", "--results", "data/results.ep", "--plan", plan["artifacts"]["plan"]])
    assert full["rows"] == 3
    manifest = json.loads((project / full["artifacts"]["run"] / "manifest.json").read_text())
    assert [item["kind"] for item in manifest["provenance"]] == ["approved_sample", "full"]
