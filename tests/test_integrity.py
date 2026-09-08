from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from edsl import Agent, Jobs, Model, Results, Scenario
from edsl.results import Result

from labeling.cli import main
from labeling.core import read_csv_rows, sha256_file
from labeling.report_context import MAX_CONTEXT_BYTES
from labeling.sources import unique_labels


@pytest.fixture
def cli(capsys):
    def call(*argv, error=None):
        code = main(list(argv))
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        if error:
            assert code == 1, data
            assert error in {item["code"] for item in data["errors"]}, data
        else:
            assert code == 0, data
        return data
    return call


@pytest.fixture
def project(tmp_path, monkeypatch, cli):
    root = tmp_path / "project"
    root.mkdir()
    (root / "input.csv").write_text("id,text\n1,alpha\n2,beta\n3,gamma\n")
    cli("init", str(root), "--csv", str(root / "input.csv"), "--id-column", "id", "--columns-used", "text")
    monkeypatch.chdir(root)
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["model"] = {"name": "test"}
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    return root


def make_results(root, plan, mutate=None, name="results.ep"):
    jobs = Jobs.load(str(root / plan["contract"]["jobs"]))
    rows = [
        Result(agent=Agent(), scenario=Scenario(dict(scenario)), model=model, iteration=0,
               answer={q.question_name: "Yes" for q in jobs.survey.questions}, survey=jobs.survey)
        for scenario in jobs.scenarios for model in jobs.models
    ]
    if mutate:
        mutate(rows)
    results = Results(survey=jobs.survey, data=rows)
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    results.git.save(str(path), message="Synthetic regression fixture; no inference")
    return str(path)


def sample_plan(cli):
    cli("sample", "--n", "1")
    return cli("plan", "sample", "--latest")


def record(cli, plan, path, **kwargs):
    return cli("record", "run", "--kind", plan["kind"], "--results", path,
               "--plan", plan["artifacts"]["plan"], **kwargs)


def approved_sample(cli, project):
    cli("generate")
    plan = sample_plan(cli)
    record(cli, plan, make_results(project, plan, name="sample.ep"))
    return cli("approve", "sample")


@pytest.mark.parametrize("csv,error", [
    ("id,text\n1,alpha\n1,beta\n", "duplicate_row_id"),
    ("id,text\n,alpha\n", "blank_row_id"),
    ("id,text\n   ,alpha\n", "blank_row_id"),
])
def test_validation_rejects_invalid_ids(project, cli, csv, error):
    Path("input.csv").write_text(csv)
    before = list((project / ".labeling/specs").iterdir())
    cli("validate", error=error)
    cli("sample", error=error)
    assert list((project / ".labeling/specs").iterdir()) == before


def test_validation_rejects_hidden_prompt_field(project, cli):
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["dataset"]["columns_used"] = []
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    cli("validate", error="excluded_question_field")
    cli("generate", error="excluded_question_field")
    assert not list((project / ".labeling/generated").iterdir())


def test_old_results_cannot_be_approved_as_a_new_sample(project, cli):
    old_plan = sample_plan(cli)
    path = make_results(project, old_plan)
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["questions"][0]["prompt"] = "A different rubric"
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    new_plan = sample_plan(cli)
    record(cli, new_plan, path, error="result_survey_mismatch")
    assert not list((project / ".labeling/runs").iterdir())
    record(cli, old_plan, path)
    cli("approve", "sample", error="stale_spec")
    assert not list((project / ".labeling/approvals").iterdir())


def test_unplanned_results_do_not_inherit_latest_sample(project, cli):
    plan = sample_plan(cli)
    path = make_results(project, plan)
    unverified = cli("record", "run", "--kind", "sample", "--results", path)
    assert not unverified["verified"]
    assert unverified["warnings"]
    cli("approve", "sample", error="unverified_sample_run")


@pytest.mark.parametrize("change,error", [("dataset", "stale_dataset"), ("spec", "stale_spec")])
def test_changed_inputs_invalidate_approval_and_full_jobs(project, cli, change, error):
    approved_sample(cli, project)
    if change == "dataset":
        Path("input.csv").write_text("id,text\n1,CHANGED\n2,beta\n3,gamma\n")
    else:
        spec = yaml.safe_load(Path("labeling.yaml").read_text())
        spec["questions"][0]["prompt"] += " New criterion."
        Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    cli("plan", "full", error=error)
    cli("plan", "full", "--reuse-approved-sample", error=error)
    status = cli("next")
    assert not status["readiness"]["sample_reuse"]
    assert not status["readiness"]["full_execution"]
    assert status["blockers"]


@pytest.mark.parametrize("mutation,error", [
    (lambda rows: rows.pop(), "incomplete_results"),
    (lambda rows: rows[0].scenario.update({"id": "999"}), "result_scenario_mismatch"),
    (lambda rows: rows[0].scenario.update({"text": "changed"}), "result_scenario_mismatch"),
    (lambda rows: rows[0].answer.clear(), "result_question_mismatch"),
    (lambda rows: rows[0].answer.update({"label": None}), "incomplete_results"),
    (lambda rows: rows[0].data.update({"model": Model("test", temperature=999)}), "result_rater_mismatch"),
    (lambda rows: rows[0].data.update({"iteration": 1}), "result_rater_mismatch"),
    (lambda rows: rows.append(rows[0]), "duplicate_result"),
])
def test_full_results_must_match_planned_interviews(project, cli, mutation, error):
    cli("generate")
    plan = cli("plan", "full")
    record(cli, plan, make_results(project, plan, mutation), error=error)
    assert not list((project / ".labeling/runs").iterdir())


def test_remaining_results_cannot_substitute_unrelated_ids(project, cli):
    approved_sample(cli, project)
    plan = cli("plan", "full", "--reuse-approved-sample")
    def replace_ids(rows):
        for i, row in enumerate(rows):
            row.scenario["id"] = str(998 + i)
    record(cli, plan, make_results(project, plan, replace_ids), error="result_scenario_mismatch")
    assert len(list((project / ".labeling/runs").iterdir())) == 1


def test_newer_plan_does_not_change_recorded_full_provenance(project, cli):
    approved_sample(cli, project)
    full_plan = cli("plan", "full", "--reuse-approved-sample")
    cli("plan", "sample", "--latest")
    full = record(cli, full_plan, make_results(project, full_plan))
    assert full["rows"] == 3
    status = cli("next")
    exports = [action for action in status["next"] if action["argv"][1] == "export"]
    assert exports
    assert all(action["argv"][3] == full["label_source"] for action in exports)
    exported = cli(*exports[0]["argv"][1:])
    assert exported["rows"] == 3


def test_multiple_models_and_iterations_remain_separate_sources(project, cli):
    cli("generate")
    plan = cli("plan", "full")
    def add_rater(rows):
        first = rows[0]
        rows.append(Result(agent=Agent(), scenario=Scenario(dict(first.scenario)), model=Model("test", temperature=1),
                           iteration=1, answer={"label": "No"}, survey=Jobs.load(str(project / plan["contract"]["jobs"])).survey))
    path = make_results(project, plan, add_rater)
    run = cli("record", "run", "--kind", "full", "--results", path)
    assert run["label_source"] is None
    assert len(run["label_sources"]) == 2
    labels = []
    for source in run["label_sources"]:
        exported = cli("export", "--final-label-source", source, "--output", f"{source}.csv")
        _, rows = read_csv_rows(project / exported["artifacts"]["output"])
        labels.append(rows[0]["label_label"])
    assert sorted(labels) == ["No", "Yes"]


def test_multiple_models_reuse_sample_without_collapsing_sources(project, cli):
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["models"] = [{"name": "test", "temperature": 0}, {"name": "test", "temperature": 1}]
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    approved_sample(cli, project)
    plan = cli("plan", "full", "--reuse-approved-sample")
    run = record(cli, plan, make_results(project, plan))
    assert run["labels"] == 6
    assert len(run["label_sources"]) == 2
    for source in run["label_sources"]:
        exported = cli("export", "--final-label-source", source, "--output", f"{source}.csv")
        assert exported["rows"] == 3


def test_duplicate_import_cannot_add_extra_votes(project, cli):
    Path("alice.csv").write_text("row_id,label\n1,Yes\n1,Yes\n")
    Path("bob.csv").write_text("row_id,label\n1,No\n")
    cli("labels", "import", "alice", "alice.csv")
    cli("labels", "import", "alice", "alice.csv", error="source_collision")
    cli("labels", "import", "bob", "bob.csv")
    aggregate = cli("aggregate", "create", "--method", "majority-vote", "--raters", "alice,bob")
    _, rows = read_csv_rows(project / aggregate["artifacts"]["aggregated_labels"])
    assert rows[0]["tie_status"] == "tie"
    assert rows[0]["source_count"] == "2"


def test_legacy_duplicate_labels_have_one_vote_and_conflicts_fail():
    from labeling.core import LabelingError
    row = {"rater_id": "alice", "row_id": "1", "question_name": "label", "label_value": "Yes"}
    assert unique_labels([row, dict(row)]) == [row]
    with pytest.raises(LabelingError, match="conflicting"):
        unique_labels([row, {**row, "label_value": "No"}])


def test_long_import_preserves_multiple_raters(project, cli):
    Path("long.csv").write_text("row_id,rater_id,question_name,label_value\n1,alice,label,Yes\n1,bob,label,No\n")
    imported = cli("labels", "import", "panel", "long.csv")
    assert imported["label_sources"] == ["panel__alice", "panel__bob"]
    cli("labels", "import", "panel", "long.csv", error="source_collision")


def test_sampling_and_planning_preserve_previous_jobs(project, cli):
    cli("generate")
    first_sample = cli("sample", "--n", "1")
    first_plan = cli("plan", "sample", "--latest")
    artifact_paths = [first_sample["artifacts"]["jobs"], first_plan["contract"]["jobs"], first_plan["artifacts"]["plan"]]
    hashes = {path: sha256_file(project / path) for path in artifact_paths}
    second_sample = cli("sample", "--n", "2")
    second_plan = cli("plan", "sample", "--latest")
    assert first_sample["artifacts"]["jobs"] != second_sample["artifacts"]["jobs"]
    assert first_plan["commands"][0]["expected_outputs"] != second_plan["commands"][0]["expected_outputs"]
    assert hashes == {path: sha256_file(project / path) for path in artifact_paths}
    cli("generate", error="would_overwrite")
    assert len(list((project / ".labeling/generated").iterdir())) == 1


def test_export_requires_explicit_replacement_and_protects_inputs(project, cli):
    Path("labels.csv").write_text("row_id,label\n1,Yes\n")
    cli("labels", "import", "alice", "labels.csv")
    cli("export")
    cli("export", error="would_overwrite")
    cli("export", "--replace-output")
    original_hash = sha256_file(project / "input.csv")
    cli("export", "--output", "input.csv", "--replace-output", error="protected_output")
    cli("export", "--output", ".labeling/evil.csv", "--replace-output", error="protected_output")
    assert sha256_file(project / "input.csv") == original_hash


def test_report_context_is_bounded_and_append_only(project, cli):
    import csv
    with Path("labels.csv").open("w") as output:
        writer = csv.writer(output)
        writer.writerow(["row_id", "label"])
        for i in range(100):
            writer.writerow([i, "x" * 10000 + str(i)])
    cli("labels", "import", "alice", "labels.csv")
    first = cli("report", "context")
    context_path = project / first["artifacts"]["context"]
    first_hash = sha256_file(context_path)
    second = cli("report", "context")
    assert second["artifacts"]["context"] != first["artifacts"]["context"]
    assert sha256_file(context_path) == first_hash
    assert context_path.stat().st_size <= MAX_CONTEXT_BYTES
    assert first["context"]["bounds"]["truncated"]


def test_status_does_not_initialize_an_empty_directory(tmp_path, monkeypatch, cli):
    monkeypatch.chdir(tmp_path)
    status = cli("next")
    assert status["state"]["phase"] == "init"
    assert status["next"][0]["argv"][:2] == ["labeling", "init"]
    assert not (tmp_path / ".labeling").exists()


def test_getting_started_commands_complete_the_documented_handoff(project, cli):
    """Execute the guide's CLI blocks, synthesizing ep output at each handoff."""
    import re
    import shlex

    from labeling.docs import load_doc

    Path("input.csv").write_text("id,text\n" + "".join(f"{i},row {i}\n" for i in range(30)))
    guide = load_doc("getting-started")
    workflow = guide[guide.index("## Step 4:"):guide.index("## Quick Reference")]
    planned_ids = []
    for block in re.findall(r"```bash\n(.*?)```", workflow, re.S):
        for line in block.splitlines():
            argv = shlex.split(line, comments=True)
            if not argv:
                continue
            assert argv[0] == "labeling", "Execution must use the returned plan, never a hardcoded ep job."
            result = cli(*argv[1:])
            if argv[1] == "plan":
                jobs = Jobs.load(str(project / result["commands"][0]["argv"][2]))
                planned_ids.append({s["id"] for s in jobs.scenarios})
                make_results(project, result, name=result["commands"][0]["expected_outputs"][0])
                recorded = cli(*result["record_after"]["argv"][1:])
                assert recorded["verified"]
    assert len(planned_ids) == 2
    assert not (planned_ids[0] & planned_ids[1])
    assert len(planned_ids[0] | planned_ids[1]) == 30
    _, exported = read_csv_rows(project / "data/cooked/labeled_results.csv")
    assert len(exported) == 30
    assert (project / "writeup/labeling_report_template.md").is_file()


@pytest.mark.parametrize("action", ["template", "package"])
def test_report_files_require_explicit_replacement(project, cli, action):
    cli("report", action)
    cli("report", action, error="would_overwrite")
    cli("report", action, "--replace-output")


def test_approved_sample_covering_all_rows_needs_no_full_execution(project, cli):
    cli("generate")
    cli("sample", "--n", "20")
    plan = cli("plan", "sample", "--latest")
    recorded = record(cli, plan, make_results(project, plan))
    cli("approve", "sample")
    status = cli("next")
    assert not status["readiness"]["full_execution"]
    assert not any(a["argv"][1:3] == ["plan", "full"] for a in status["next"])
    assert cli("export", "--final-label-source", recorded["label_source"])["rows"] == 3


def test_revised_rubric_resumes_full_workflow_after_an_older_full_run(project, cli):
    approved_sample(cli, project)
    old_plan = cli("plan", "full", "--reuse-approved-sample")
    old = record(cli, old_plan, make_results(project, old_plan))
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["questions"][0]["prompt"] += " Revised criterion."
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    cli("generate", "--job", "revision_2")
    new_sample = sample_plan(cli)
    record(cli, new_sample, make_results(project, new_sample, name="new-sample.ep"))
    cli("approve", "sample")
    status = cli("next")
    assert any(a["argv"][1:3] == ["plan", "full"] for a in status["next"])
    assert not any(old["label_source"] in a["argv"] for a in status["next"] if a["argv"][1] == "export")


def test_failed_job_replacement_preserves_the_previous_artifact(tmp_path):
    from types import SimpleNamespace

    from labeling.cli import save_jobs_artifact

    path = tmp_path / "jobs.ep"
    path.write_bytes(b"original artifact")
    def failed_save(*args, **kwargs):
        raise OSError("disk failure")
    jobs = SimpleNamespace(git=SimpleNamespace(save=failed_save))
    with pytest.raises(OSError, match="disk failure"):
        save_jobs_artifact(jobs, path, "replacement", replace=True)
    assert path.read_bytes() == b"original artifact"


def test_joined_export_rejects_changed_text_for_recorded_labels(project, cli):
    cli("generate")
    plan = cli("plan", "full")
    run = record(cli, plan, make_results(project, plan))
    Path("input.csv").write_text("id,text\n1,changed\n2,beta\n3,gamma\n")
    cli("export", "--final-label-source", run["label_source"], error="stale_export_dataset")
    assert not (project / "data/cooked/labeled_results.csv").exists()
    result = cli("export", "--final-label-source", run["label_source"], "--labels-only")
    assert result["rows"] == 3
    assert result["coverage"]["scope"] == "labeled_ids"
