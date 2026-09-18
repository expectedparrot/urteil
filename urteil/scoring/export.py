from __future__ import annotations

import csv
from pathlib import Path

from .model import Scorecard
from .rubric import QuestionSpec, criterion_prompt


def survey_spec(scorecard: Scorecard) -> dict:
    questions = [question_to_spec(question) for question in scorecard.rubric.questions]
    questions.append(score_compute_spec(scorecard))
    questions.append(classification_compute_spec(scorecard))
    return {
        "domain": scorecard.rubric.domain,
        "outcome": scorecard.rubric.outcome,
        "questions": questions,
    }


def question_to_spec(question: QuestionSpec) -> dict:
    data = question.to_dict()
    if question.kind == "yes_no":
        data["edsl_type"] = "QuestionMultipleChoice"
        data.setdefault("options", [{"label": "No", "value": 0}, {"label": "Yes", "value": 1}])
    elif question.kind == "linear_scale":
        data["edsl_type"] = "QuestionLinearScale"
    elif question.kind == "checkbox":
        data["edsl_type"] = "QuestionCheckBox"
    elif question.kind == "multiple_choice":
        data["edsl_type"] = "QuestionMultipleChoice"
    return data


def score_expression(scorecard: Scorecard) -> str:
    terms = [str(scorecard.intercept)] if scorecard.intercept else []
    answer_points = {item.question: item.points for item in scorecard.answer_points}
    for question, points in answer_points.items():
        mapping = {str(k): v for k, v in points.items()}
        terms.append(f"score_points({question}.answer, {mapping!r})")
    for feature in scorecard.weights:
        if feature.name in answer_points:
            continue
        terms.append(f"({feature.weight} * ({feature.name}.answer | int))")
    return " + ".join(terms) if terms else "0"


def scenario_score_expression(scorecard: Scorecard) -> str:
    terms = [str(scorecard.intercept)] if scorecard.intercept else []
    answer_points = {item.question: item.points for item in scorecard.answer_points}
    for question, points in answer_points.items():
        mapping = {str(k): v for k, v in points.items()}
        terms.append(f"score_points({question}, {mapping!r})")
    for feature in scorecard.weights:
        if feature.name in answer_points:
            continue
        terms.append(f"({feature.weight} * ({feature.name} | int))")
    return " + ".join(terms) if terms else "0"


def score_compute_spec(scorecard: Scorecard) -> dict:
    return {
        "name": "rudin_score",
        "kind": "compute",
        "edsl_type": "QuestionCompute",
        "text": score_template(scorecard, scenario=False),
    }


def classification_expression(scorecard: Scorecard) -> str:
    score = "rudin_score.answer"
    thresholds = sorted(scorecard.thresholds, key=lambda item: item.minimum_score)
    if not thresholds:
        return "'negative'"
    expression = "'negative'"
    for threshold in thresholds:
        expression = f"'{threshold.label}' if ({score}) >= {threshold.minimum_score} else ({expression})"
    return expression


def scenario_classification_expression(scorecard: Scorecard) -> str:
    score = "rudin_score.answer"
    thresholds = sorted(scorecard.thresholds, key=lambda item: item.minimum_score)
    if not thresholds:
        return "'negative'"
    expression = "'negative'"
    for threshold in thresholds:
        expression = f"'{threshold.label}' if ({score}) >= {threshold.minimum_score} else ({expression})"
    return expression


def classification_compute_spec(scorecard: Scorecard) -> dict:
    return {
        "name": "rudin_classification",
        "kind": "compute",
        "edsl_type": "QuestionCompute",
        "text": classification_template(scorecard, scenario=False),
    }


def edsl_python(scorecard: Scorecard) -> str:
    lines = [
        "from edsl import Survey, QuestionCheckBox, QuestionCompute, QuestionLinearScale, QuestionMultipleChoice",
        "",
        "questions = []",
    ]
    for question in scorecard.rubric.questions:
        lines.extend(question_python(question))
    lines.append(
        "questions.append(QuestionCompute(question_name='rudin_score', question_text="
        + repr(score_template(scorecard, scenario=False))
        + "))"
    )
    lines.append(
        "questions.append(QuestionCompute(question_name='rudin_classification', question_text="
        + repr(classification_template(scorecard, scenario=False))
        + "))"
    )
    lines.append("")
    lines.append("survey = Survey(questions=questions)")
    return "\n".join(lines) + "\n"


def edsl_scoring_job_python(scorecard: Scorecard, scenarios_path: str) -> str:
    score_text = score_template(scorecard, scenario=True)
    classification_text = classification_template(scorecard, scenario=True)
    lines = [
        "from edsl import QuestionCompute, Survey",
        "from edsl.scenarios import ScenarioList",
        "",
        f"scenarios = ScenarioList.from_source('csv', {scenarios_path!r})",
        "survey = Survey(questions=[",
        f"    QuestionCompute(question_name='rudin_score', question_text={score_text!r}),",
        f"    QuestionCompute(question_name='rudin_classification', question_text={classification_text!r}),",
        "])",
        "jobs = survey.by(scenarios)",
        "",
        "if __name__ == '__main__':",
        "    results = jobs.run(disable_remote_inference=True, disable_remote_cache=True)",
        "    dataset = results.select('answer.rudin_score', 'answer.rudin_classification')",
        "    print(dataset.to_dicts())",
    ]
    return "\n".join(lines) + "\n"


def edsl_scoring_job_json(scorecard: Scorecard, scenarios_path: str) -> dict:
    namespace: dict[str, object] = {}
    exec(edsl_scoring_job_python(scorecard, scenarios_path), namespace)
    jobs = namespace["jobs"]
    return jobs.to_dict()  # type: ignore[attr-defined]


def edsl_survey_ep(scorecard: Scorecard, mode: str = "scoring") -> dict:
    survey = build_edsl_survey(scorecard, mode=mode)
    return survey.to_dict()  # type: ignore[attr-defined]


def edsl_scenarios_ep(scenarios_path: Path) -> dict:
    from edsl import Scenario, ScenarioList

    with scenarios_path.open("r", encoding="utf-8", newline="") as f:
        rows = [coerce_row(row) for row in csv.DictReader(f)]
    return ScenarioList([Scenario(row) for row in rows]).to_dict()


def build_edsl_survey(scorecard: Scorecard, mode: str = "scoring"):
    from edsl import QuestionCheckBox, QuestionCompute, QuestionLinearScale, QuestionMultipleChoice, Survey

    questions = []
    if mode not in {"scoring", "respondent"}:
        raise ValueError("mode must be 'scoring' or 'respondent'")
    if mode == "respondent":
        for question in scorecard.rubric.questions:
            if question.kind == "yes_no":
                questions.append(QuestionMultipleChoice(question_name=question.name, question_text=criterion_prompt(question), question_options=[0, 1]))
            elif question.kind == "linear_scale":
                min_value = 0 if question.min_value is None else question.min_value
                max_value = 4 if question.max_value is None else question.max_value
                questions.append(
                    QuestionLinearScale(
                        question_name=question.name,
                        question_text=criterion_prompt(question),
                        question_options=list(range(min_value, max_value + 1)),
                        option_labels=question.labels,
                    )
                )
            elif question.kind == "checkbox":
                questions.append(
                    QuestionCheckBox(
                        question_name=question.name,
                        question_text=criterion_prompt(question),
                        question_options=[option.value for option in question.options],
                    )
                )
            else:
                questions.append(
                    QuestionMultipleChoice(
                        question_name=question.name,
                        question_text=criterion_prompt(question),
                        question_options=[option.value for option in question.options],
                    )
                )
    questions.append(QuestionCompute(question_name="rudin_score", question_text=score_template(scorecard, scenario=mode == "scoring")))
    questions.append(QuestionCompute(question_name="rudin_classification", question_text=classification_template(scorecard, scenario=mode == "scoring")))
    return Survey(questions=questions)


def score_template(scorecard: Scorecard, scenario: bool) -> str:
    return score_setup_template(scorecard, scenario) + "\n{% set computed_score = ns.score %}{{ computed_score }}"


def score_setup_template(scorecard: Scorecard, scenario: bool) -> str:
    lines = [f"{{% set ns = namespace(score={scorecard.intercept}) %}}"]
    answer_points = {item.question: item.points for item in scorecard.answer_points}
    for item in scorecard.answer_points:
        source = item.question if scenario else f"{item.question}.answer"
        lines.extend(answer_points_block(source, item.points))
    for feature in scorecard.weights:
        if feature.name in answer_points:
            continue
        source = feature.name if scenario else f"{feature.name}.answer"
        lines.append(f"{{% set ns.score = ns.score + ({feature.weight} * ({source} | int)) %}}")
    return "\n".join(lines)


def classification_template(scorecard: Scorecard, scenario: bool) -> str:
    lines = [score_setup_template(scorecard, scenario), "{% set label = namespace(value='negative') %}"]
    thresholds = sorted(scorecard.thresholds, key=lambda item: item.minimum_score, reverse=True)
    if not thresholds:
        return "\n".join(lines + ["{% set computed_label = label.value %}{{ computed_label }}"])
    for idx, threshold in enumerate(thresholds):
        tag = "if" if idx == 0 else "elif"
        lines.append(f"{{% {tag} ns.score >= {threshold.minimum_score} %}}")
        lines.append(f"{{% set label.value = {threshold.label!r} %}}")
    lines.append("{% endif %}")
    lines.append("{% set computed_label = label.value %}{{ computed_label }}")
    return "\n".join(lines)


def answer_points_block(source: str, points: dict[str, int | float]) -> list[str]:
    mapping = {str(k): v for k, v in points.items()}
    return [
        f"{{% set points = {mapping!r} %}}",
        f"{{% if {source} is sequence and {source} is not string %}}",
        f"{{% for item in {source} %}}",
        "{% set ns.score = ns.score + points.get(item | string, 0) %}",
        "{% endfor %}",
        "{% else %}",
        f"{{% set ns.score = ns.score + points.get({source} | string, 0) %}}",
        "{% endif %}",
    ]


def coerce_row(row: dict[str, str]) -> dict[str, object]:
    return {key: coerce_scalar(value) for key, value in row.items()}


def coerce_scalar(value: str) -> object:
    try:
        return int(value)
    except ValueError:
        try:
            return float(value)
        except ValueError:
            return value


def question_python(question: QuestionSpec) -> list[str]:
    if question.kind == "yes_no":
        return [
            "questions.append(QuestionMultipleChoice("
            f"question_name={question.name!r}, question_text={criterion_prompt(question)!r}, "
            "question_options=[0, 1]))"
        ]
    if question.kind == "linear_scale":
        min_value = 0 if question.min_value is None else question.min_value
        max_value = 4 if question.max_value is None else question.max_value
        options = list(range(min_value, max_value + 1))
        return [
            "questions.append(QuestionLinearScale("
            f"question_name={question.name!r}, question_text={criterion_prompt(question)!r}, "
            f"question_options={options!r}, option_labels={question.labels!r}))"
        ]
    if question.kind == "checkbox":
        values = [option.value for option in question.options]
        return [
            "questions.append(QuestionCheckBox("
            f"question_name={question.name!r}, question_text={criterion_prompt(question)!r}, "
            f"question_options={values!r}))"
        ]
    values = [option.value for option in question.options]
    return [
        "questions.append(QuestionMultipleChoice("
        f"question_name={question.name!r}, question_text={criterion_prompt(question)!r}, "
        f"question_options={values!r}))"
    ]


def edsl_json(scorecard: Scorecard) -> dict:
    namespace: dict[str, object] = {}
    exec(edsl_python(scorecard), namespace)
    survey = namespace["survey"]
    return survey.to_dict()  # type: ignore[attr-defined]
