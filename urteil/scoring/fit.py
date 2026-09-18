from __future__ import annotations

import csv
import warnings
from pathlib import Path
from typing import Any

from .model import FeatureWeight, Scorecard
from .rubric import Rubric, Threshold
from .scoring import coerce_feature_value


def fit_scorecard(
    rubric: Rubric,
    csv_path: Path,
    target: str,
    backend: str = "auto",
    max_points: int = 10,
) -> Scorecard:
    rows = read_csv_rows(csv_path)
    if not rows:
        raise ValueError("training CSV has no rows")
    feature_names = [question.name for question in rubric.questions]
    X = [[coerce_feature_value(row.get(name, 0)) for name in feature_names] for row in rows]
    y = [int(coerce_feature_value(row[target])) for row in rows]
    chosen_backend, coefficients, intercept, metrics = fit_coefficients(X, y, backend)
    weights = integerize(feature_names, coefficients, max_points=max_points)
    integer_intercept = int(round(intercept))
    thresholds = rubric.thresholds or [Threshold("positive", 0)]
    metrics["rows"] = len(rows)
    metrics["features"] = len(feature_names)
    return Scorecard(
        rubric=rubric,
        weights=weights,
        thresholds=thresholds,
        intercept=integer_intercept,
        backend=chosen_backend,
        metrics=metrics,
    )


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def fit_coefficients(X: list[list[Any]], y: list[int], backend: str) -> tuple[str, list[float], float, dict[str, Any]]:
    if backend in {"auto", "imodels"}:
        try:
            return fit_imodels(X, y)
        except Exception as exc:
            if backend == "imodels":
                raise
            fallback_note = str(exc)
        else:
            fallback_note = ""
    else:
        fallback_note = ""
    chosen, coefs, intercept, metrics = fit_sklearn(X, y)
    if fallback_note:
        metrics["fallback_reason"] = fallback_note
    return chosen, coefs, intercept, metrics


def fit_imodels(X: list[list[Any]], y: list[int]) -> tuple[str, list[float], float, dict[str, Any]]:
    from imodels import SLIMClassifier

    model = SLIMClassifier()
    model.fit(X, y)
    coefs = getattr(model, "coef_", None)
    if coefs is None:
        raise ValueError("SLIMClassifier did not expose coef_")
    coefficients = list(coefs[0] if hasattr(coefs[0], "__iter__") else coefs)
    intercept = getattr(model, "intercept_", 0)
    if hasattr(intercept, "__iter__"):
        intercept = list(intercept)[0]
    return "imodels.SLIMClassifier", [float(item) for item in coefficients], float(intercept), {}


def fit_sklearn(X: list[list[Any]], y: list[int]) -> tuple[str, list[float], float, dict[str, Any]]:
    from sklearn.linear_model import LogisticRegression

    model = LogisticRegression(penalty="l1", solver="liblinear", C=0.5)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=FutureWarning, module="sklearn")
        warnings.filterwarnings("ignore", message="Inconsistent values:*", module="sklearn")
        model.fit(X, y)
    accuracy = float(model.score(X, y))
    return (
        "sklearn.LogisticRegression.l1",
        [float(item) for item in model.coef_[0]],
        float(model.intercept_[0]),
        {"training_accuracy": accuracy},
    )


def integerize(feature_names: list[str], coefficients: list[float], max_points: int) -> list[FeatureWeight]:
    max_abs = max([abs(value) for value in coefficients] + [0])
    if max_abs == 0:
        return [FeatureWeight(name=name, weight=0) for name in feature_names]
    weights: list[FeatureWeight] = []
    for name, coefficient in zip(feature_names, coefficients, strict=True):
        weight = int(round((coefficient / max_abs) * max_points))
        weights.append(FeatureWeight(name=name, weight=weight))
    return weights
