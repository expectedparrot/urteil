from __future__ import annotations

from typing import Any

from .model import Scorecard


def score_answers(scorecard: Scorecard, answers: dict[str, Any]) -> int:
    total = scorecard.intercept
    answer_points = {item.question: item.points for item in scorecard.answer_points}
    for question, points in answer_points.items():
        total += score_answer_points(points, answers.get(question, 0))
    for feature in scorecard.weights:
        if feature.name in answer_points:
            continue
        total += feature.weight * int(coerce_feature_value(answers.get(feature.name, 0)))
    return total


def classify(scorecard: Scorecard, answers: dict[str, Any]) -> str:
    score = score_answers(scorecard, answers)
    label = "negative"
    for threshold in sorted(scorecard.thresholds, key=lambda item: item.minimum_score):
        if score >= threshold.minimum_score:
            label = threshold.label
    return label


def coerce_feature_value(value: Any) -> int | float:
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, list):
        return len(value)
    text = str(value).strip().lower()
    if text in {"yes", "true", "y"}:
        return 1
    if text in {"no", "false", "n", ""}:
        return 0
    try:
        return int(text)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            return 1


def score_answer_points(points: dict[str, int | float], value: Any) -> int | float:
    if isinstance(value, list):
        return sum(points.get(str(item), 0) for item in value)
    return points.get(str(value), 0)
