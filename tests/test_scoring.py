from __future__ import annotations

import json
from pathlib import Path

from urteil.scoring.cli import main
from urteil.scoring.export import (
    classification_expression,
    edsl_python,
    edsl_scenarios_ep,
    edsl_survey_ep,
    score_expression,
    survey_spec,
)
from urteil.scoring.model import AnswerPoints, FeatureWeight, Scorecard
from urteil.scoring.rubric import OptionSpec, QuestionSpec, Rubric, Threshold
from urteil.scoring.scoring import classify, score_answers


def sample_scorecard() -> Scorecard:
    rubric = Rubric(
        domain="proposal",
        outcome="fund",
        questions=[
            QuestionSpec(name="clear_problem", text="Clear problem?", kind="yes_no"),
            QuestionSpec(name="quality", text="Quality?", kind="linear_scale", min_value=0, max_value=4),
        ],
        thresholds=[Threshold("review", 3), Threshold("fund", 6)],
    )
    return Scorecard(
        rubric=rubric,
        weights=[FeatureWeight("clear_problem", 2), FeatureWeight("quality", 1)],
        thresholds=rubric.thresholds,
    )


def test_scores_and_classifies_threshold_bands() -> None:
    card = sample_scorecard()
    assert score_answers(card, {"clear_problem": "yes", "quality": 4}) == 6
    assert classify(card, {"clear_problem": "yes", "quality": 4}) == "fund"
    assert classify(card, {"clear_problem": "no", "quality": 3}) == "review"


def test_exports_compute_questions() -> None:
    card = sample_scorecard()
    spec = survey_spec(card)
    assert spec["questions"][-2]["name"] == "rudin_score"
    assert spec["questions"][-1]["name"] == "rudin_classification"
    assert "clear_problem.answer" in score_expression(card)
    assert classification_expression(card).startswith("'fund' if")
    assert "QuestionCompute" in edsl_python(card)


def test_cli_draft_and_score(tmp_path: Path) -> None:
    rubric_path = tmp_path / "rubric.json"
    humanize_path = tmp_path / "creator.json"
    assert main(["draft", "loan review", "--output", str(rubric_path), "--humanize-output", str(humanize_path)]) == 0
    assert rubric_path.exists()
    assert humanize_path.exists()

    card = sample_scorecard()
    card_path = tmp_path / "scorecard.json"
    answers_path = tmp_path / "answers.json"
    card_path.write_text(json.dumps(card.to_dict()), encoding="utf-8")
    answers_path.write_text('{"clear_problem": true, "quality": 4}', encoding="utf-8")
    output_path = tmp_path / "sample_score.json"
    assert main(["score", str(card_path), str(answers_path), "--output", str(output_path)]) == 0
    assert json.loads(output_path.read_text(encoding="utf-8"))["classification"] == "fund"


def test_cli_builds_rubric_one_question_at_a_time(tmp_path: Path) -> None:
    rubric_path = tmp_path / "startup_rubric.json"
    assert main(["rubric", "create", "startup investment", "--outcome", "invest", "--output", str(rubric_path)]) == 0
    assert main([
        "question",
        "add",
        str(rubric_path),
        "founder_market_fit",
        "--text",
        "Do the founders have unusually strong founder-market fit?",
        "--kind",
        "yes_no",
    ]) == 0
    assert main([
        "question",
        "add",
        str(rubric_path),
        "traction_quality",
        "--text",
        "How strong is the evidence of real traction?",
        "--kind",
        "linear_scale",
        "--min-value",
        "0",
        "--max-value",
        "4",
        "--label",
        "0=None",
        "--label",
        "4=Compelling",
        "--example",
        "0=0::No traction at all",
        "--example",
        "4=4::Repeat paid usage",
    ]) == 0
    assert main([
        "criterion",
        "example",
        "add",
        str(rubric_path),
        "founder_market_fit",
        "--answer",
        "1",
        "--score",
        "1",
        "--rationale",
        "Worked in the target market for years",
    ]) == 0
    assert main(["threshold", "add", str(rubric_path), "investigate", "--minimum-score", "8"]) == 0

    rubric = json.loads(rubric_path.read_text(encoding="utf-8"))
    assert [question["name"] for question in rubric["questions"]] == ["founder_market_fit", "traction_quality"]
    assert rubric["questions"][0]["options"] == [{"label": "No", "value": 0}, {"label": "Yes", "value": 1}]
    assert rubric["questions"][0]["examples"] == [
        {"answer": 1, "score": 1, "rationale": "Worked in the target market for years"}
    ]
    assert rubric["questions"][1]["examples"][1]["rationale"] == "Repeat paid usage"
    assert rubric["thresholds"] == [{"label": "investigate", "minimum_score": 8}]


def test_cli_startup_example_and_present(tmp_path: Path) -> None:
    example_dir = tmp_path / "startup"
    assert main(["example", "startup-investment", "--output-dir", str(example_dir), "--rows", "12"]) == 0
    assert (example_dir / "rubric.json").exists()
    assert (example_dir / "synthetic_startups.csv").exists()
    report_path = tmp_path / "rule.md"
    card = sample_scorecard()
    card_path = tmp_path / "scorecard.json"
    card_path.write_text(json.dumps(card.to_dict()), encoding="utf-8")
    assert main(["present", str(card_path), "--output", str(report_path)]) == 0
    assert "Scoring Rule" in report_path.read_text(encoding="utf-8")


def test_cli_export_job_and_visualize(tmp_path: Path) -> None:
    card = sample_scorecard()
    card_path = tmp_path / "scorecard.json"
    scenarios_path = tmp_path / "scenarios.csv"
    job_path = tmp_path / "scoring_job.py"
    viz_dir = tmp_path / "viz"
    card_path.write_text(json.dumps(card.to_dict()), encoding="utf-8")
    scenarios_path.write_text("clear_problem,quality,fund\n1,4,1\n0,1,0\n", encoding="utf-8")

    assert main(["export-job", str(card_path), str(scenarios_path), "--output", str(job_path)]) == 0
    job_text = job_path.read_text(encoding="utf-8")
    assert "ScenarioList.from_source" in job_text
    assert "jobs = survey.by(scenarios)" in job_text
    assert "clear_problem | int" in job_text

    assert main(["visualize", str(card_path), str(scenarios_path), "--output-dir", str(viz_dir)]) == 0
    assert (viz_dir / "weights.svg").exists()


def test_manual_scorecard_supports_answer_points_and_ep_exports(tmp_path: Path) -> None:
    rubric = Rubric(
        domain="vendor review",
        outcome="approve",
        questions=[
            QuestionSpec(
                name="integration",
                text="Which integration tier is supported?",
                kind="multiple_choice",
                options=[OptionSpec("None", "none"), OptionSpec("Basic", "basic"), OptionSpec("Deep", "deep")],
            ),
            QuestionSpec(
                name="risks",
                text="Which risks are present?",
                kind="checkbox",
                options=[OptionSpec("Security", "security"), OptionSpec("Legal", "legal")],
            ),
        ],
        thresholds=[Threshold("approve", 4)],
    )
    card = Scorecard(
        rubric=rubric,
        weights=[],
        thresholds=rubric.thresholds,
        answer_points=[
            AnswerPoints("integration", {"none": 0, "basic": 2, "deep": 5}),
            AnswerPoints("risks", {"security": -3, "legal": -2}),
        ],
    )
    assert score_answers(card, {"integration": "deep", "risks": ["security"]}) == 2

    rubric_path = tmp_path / "rubric.json"
    card_path = tmp_path / "scorecard.json"
    scenarios_path = tmp_path / "scenarios.csv"
    survey_path = tmp_path / "survey.ep"
    scenario_ep_path = tmp_path / "example_scenarios.ep"
    rubric_path.write_text(json.dumps(rubric.to_dict()), encoding="utf-8")
    scenarios_path.write_text("integration,risks,approve\ndeep,security,1\nbasic,,0\n", encoding="utf-8")

    assert main([
        "scorecard",
        "create",
        str(rubric_path),
        "--output",
        str(card_path),
        "--point",
        "integration.none=0",
        "--point",
        "integration.basic=2",
        "--point",
        "integration.deep=5",
        "--point",
        "risks.security=-3",
    ]) == 0
    manual = Scorecard.from_dict(json.loads(card_path.read_text(encoding="utf-8")))
    assert manual.answer_points[0].points["deep"] == 5

    assert main(["export-survey", str(card_path), "--output", str(survey_path), "--format", "ep"]) == 0
    assert main(["export-scenarios", str(scenarios_path), "--output", str(scenario_ep_path)]) == 0
    from edsl import ScenarioList, Survey
    survey = Survey.load(str(survey_path)).to_dict()
    scenarios = ScenarioList.load(str(scenario_ep_path)).to_dict()
    assert survey["questions"][0]["question_name"] == "rudin_score"
    assert "points.get(integration | string, 0)" in survey["questions"][0]["question_text"]
    assert scenarios["edsl_class_name"] == "ScenarioList"
    assert edsl_survey_ep(manual)["questions"][0]["question_type"] == "compute"
    assert edsl_scenarios_ep(scenarios_path)["scenarios"][0]["integration"] == "deep"
