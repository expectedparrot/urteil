from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from edsl import Agent, Jobs, Results
from edsl.results import Result

from labeling.cli import main
from labeling.core import sha256_file


@pytest.fixture
def cli(capsys):
    def call(*args, error=None):
        status = main(list(args))
        payload = json.loads(capsys.readouterr().out)
        if error:
            assert status == 1, payload
            assert payload["errors"][0]["code"] == error, payload
        else:
            assert status == 0, payload
        return payload
    return call


@pytest.fixture
def project(tmp_path, monkeypatch, cli):
    monkeypatch.chdir(tmp_path)
    Path("input.csv").write_text("id,text\n1,alpha\n2,beta\n3,gamma\n")
    cli("init", ".", "--csv", "input.csv", "--id-column", "id", "--columns-used", "text")
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["model"] = {"name": "test", "temperature": 0}
    spec["questions"] = [{"name": "label", "type": "multiple_choice", "prompt": "Relevant?", "fields": ["text"], "options": ["Yes", "No"]}]
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    return tmp_path


def record_fixture(cli, plan, name):
    jobs = Jobs.load(plan["contract"]["jobs"])
    rows = [Result(agent=Agent(), scenario=s, model=m, iteration=0, survey=jobs.survey,
                   answer={q.question_name: "Yes" for q in jobs.survey.questions}) for s in jobs.scenarios for m in jobs.models]
    path = f"{name}.ep"
    Results(survey=jobs.survey, data=rows).git.save(path, message="Synthetic provenance fixture; no inference")
    return cli("record", "run", "--kind", plan["kind"], "--results", path, "--plan", plan["artifacts"]["plan"], "--label-source", name)


def variant(cli, name, prompt, reuse=False):
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["questions"][0]["prompt"] = prompt
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    cli("generate", "--job", name)
    if reuse:
        cli("sample", "--n", "1")
        record_fixture(cli, cli("plan", "sample", "--latest"), f"{name}_pilot")
        cli("approve", "sample")
    plan = cli("plan", "full", *(["--reuse-approved-sample"] if reuse else []))
    return record_fixture(cli, plan, name)


def test_derive_prompts_models_and_reused_pilot_from_archives(project, cli):
    variant(cli, "a", "Relevant?", reuse=True)
    variant(cli, "b", "Is it relevant?", reuse=True)
    # Current spec can change; archived artifacts are the source of truth.
    Path("labeling.yaml").write_text("questions: []\n")
    result = cli("metrics", "stability", "--question", "label", "--sources", "a,b")
    assert result["summary"]["n"] == 3
    assert result["summary"]["verification"] == {"a": "archived_jobs_and_results", "b": "archived_jobs_and_results"}
    metadata = result["summary"]["variant_metadata"]
    assert metadata[0]["prompt"] == "Relevant?"
    assert metadata[0]["model_parameters"]["temperature"] == 0
    assert len(metadata[0]["ancestry"]) == 2
    assert metadata[0]["rater_sha256"] == metadata[1]["rater_sha256"]


def test_declared_prompt_cannot_override_actual_job(project, cli):
    variant(cli, "a", "Relevant?")
    variant(cli, "b", "Is it relevant?")
    Path("variants.json").write_text(json.dumps([{"source": "a", "prompt": "Invented"}, {"source": "b"}]))
    cli("metrics", "stability", "--question", "label", "--variants", "variants.json", error="variant_declaration_mismatch")


def test_actual_temperature_difference_is_detected(project, cli):
    variant(cli, "a", "Relevant?")
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["model"]["temperature"] = 1
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    variant(cli, "b", "Is it relevant?")
    cli("metrics", "stability", "--question", "label", "--sources", "a,b", error="incomparable_variants")


def test_changed_text_with_same_ids_is_detected(project, cli):
    variant(cli, "a", "Relevant?")
    Path("input.csv").write_text("id,text\n1,a different item\n2,beta\n3,gamma\n")
    variant(cli, "b", "Is it relevant?")
    cli("metrics", "stability", "--question", "label", "--sources", "a,b", error="variant_scenario_mismatch")


def test_other_survey_questions_are_controls(project, cli):
    variant(cli, "a", "Relevant?")
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["questions"].append({"name": "extra", "type": "yes_no", "prompt": "Extra?", "fields": ["text"]})
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    variant(cli, "b", "Is it relevant?")
    cli("metrics", "stability", "--question", "label", "--sources", "a,b", error="incomparable_variants")


def test_normalized_labels_reconstructed_even_when_hash_is_updated(project, cli):
    a = variant(cli, "a", "Relevant?", reuse=True)
    variant(cli, "b", "Is it relevant?")
    run = Path(a["artifacts"]["run"])
    normalized = run / "normalized.csv"
    normalized.write_text(normalized.read_text().replace("Yes", "No"))
    manifest = json.loads((run / "manifest.json").read_text())
    manifest["normalized_sha256"] = sha256_file(normalized)
    (run / "manifest.json").write_text(json.dumps(manifest))
    cli("metrics", "stability", "--question", "label", "--sources", "a,b", error="invalid_variant_provenance")


def test_broken_job_never_silently_falls_back_to_declarations(project, cli):
    a = variant(cli, "a", "Relevant?")
    variant(cli, "b", "Is it relevant?")
    manifest = json.loads((Path(a["artifacts"]["run"]) / "manifest.json").read_text())
    Path(manifest["contract"]["jobs"]).write_text("corrupt")
    Path("variants.json").write_text(json.dumps([{"source": "a"}, {"source": "b"}]))
    cli("metrics", "stability", "--question", "label", "--variants", "variants.json", error="invalid_job_provenance")


def test_imported_labels_require_explicit_declarations(project, cli):
    for source in ("a", "b"):
        Path(f"{source}.csv").write_text("row_id,label\n1,Yes\n2,No\n")
        cli("labels", "import", source, f"{source}.csv")
    cli("metrics", "stability", "--question", "label", "--sources", "a,b", error="unverified_variant_source")
    Path("variants.json").write_text(json.dumps([
        {"source": source, "prompt": prompt, "model": "same", "options": ["Yes", "No"]}
        for source, prompt in [("a", "Relevant?"), ("b", "Is it relevant?")]]))
    result = cli("metrics", "stability", "--question", "label", "--variants", "variants.json")
    assert set(result["summary"]["verification"].values()) == {"caller_declared"}


def test_answer_order_can_change_without_changing_other_controls(project, cli):
    variant(cli, "a", "Relevant?")
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec["questions"][0]["options"] = ["No", "Yes"]
    Path("labeling.yaml").write_text(yaml.safe_dump(spec))
    variant(cli, "b", "Relevant?")
    result = cli("metrics", "stability", "--question", "label", "--sources", "a,b")
    assert result["summary"]["unanimity"] == 1
