from __future__ import annotations

from .model import Scorecard


def scoring_rule_markdown(scorecard: Scorecard) -> str:
    lines = [
        f"# {scorecard.rubric.domain.title()} Scoring Rule",
        "",
        f"Outcome: `{scorecard.rubric.outcome}`",
        f"Model backend: `{scorecard.backend}`",
        "",
        "## Score Dimensions",
        "",
        "| Dimension | Question | Weight |",
        "| --- | --- | ---: |",
    ]
    question_by_name = {question.name: question for question in scorecard.rubric.questions}
    for feature in scorecard.weights:
        question = question_by_name.get(feature.name)
        text = question.text if question else feature.name
        lines.append(f"| `{feature.name}` | {text} | {feature.weight:+d} |")
    if scorecard.answer_points:
        lines.extend(["", "## Answer Points", "", "| Question | Answer | Points |", "| --- | --- | ---: |"])
        for item in scorecard.answer_points:
            for answer, points in item.points.items():
                lines.append(f"| `{item.question}` | `{answer}` | {points:+} |")
    example_lines = criterion_examples(scorecard)
    if example_lines:
        lines.extend(["", "## Criterion Examples", "", *example_lines])
    lines.extend(["", "## Rule", ""])
    if scorecard.intercept:
        lines.append(f"Start with `{scorecard.intercept}` points.")
    else:
        lines.append("Start with `0` points.")
    if scorecard.answer_points:
        lines.append("Add configured answer points; for dimensions without a point map, multiply the value by its weight.")
    else:
        lines.append("Add each selected dimension's value multiplied by its weight.")
    lines.extend(["", "```text", plain_rule(scorecard), "```", "", "## Classification Bands", ""])
    if not scorecard.thresholds:
        lines.append("- `negative`: no classification thresholds are defined")
    else:
        for threshold in sorted(scorecard.thresholds, key=lambda item: item.minimum_score):
            lines.append(f"- `{threshold.label}`: score >= {threshold.minimum_score}")
        lines.append("- `negative`: score below the first threshold")
    if scorecard.metrics:
        lines.extend(["", "## Fit Summary", ""])
        for key, value in sorted(scorecard.metrics.items()):
            lines.append(f"- `{key}`: {value}")
    return "\n".join(lines) + "\n"


def plain_rule(scorecard: Scorecard) -> str:
    pieces = []
    if scorecard.intercept:
        pieces.append(str(scorecard.intercept))
    mapped = {item.question for item in scorecard.answer_points}
    for feature in scorecard.weights:
        if feature.weight == 0 or feature.name in mapped:
            continue
        pieces.append(f"{feature.weight:+d} * {feature.name}")
    for item in scorecard.answer_points:
        pieces.append(f"+ points[{item.question}]")
    return "score = " + (" ".join(pieces) if pieces else "0")


def criterion_examples(scorecard: Scorecard) -> list[str]:
    lines: list[str] = []
    for question in scorecard.rubric.questions:
        if not question.examples:
            continue
        lines.append(f"### `{question.name}`")
        for example in question.examples:
            rationale = f" - {example.rationale}" if example.rationale else ""
            lines.append(f"- answer `{example.answer}` scores `{example.score}`{rationale}")
        lines.append("")
    if lines and lines[-1] == "":
        lines.pop()
    return lines
