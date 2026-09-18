from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .rubric import Rubric, Threshold


@dataclass(frozen=True)
class FeatureWeight:
    name: str
    weight: int
    intercept: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FeatureWeight":
        return cls(name=str(data["name"]), weight=int(data["weight"]), intercept=int(data.get("intercept", 0)))

    def to_dict(self) -> dict[str, Any]:
        data = {"name": self.name, "weight": self.weight}
        if self.intercept:
            data["intercept"] = self.intercept
        return data


@dataclass(frozen=True)
class AnswerPoints:
    question: str
    points: dict[str, int | float]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AnswerPoints":
        return cls(question=str(data["question"]), points={str(k): v for k, v in data.get("points", {}).items()})

    def to_dict(self) -> dict[str, Any]:
        return {"question": self.question, "points": self.points}


@dataclass(frozen=True)
class Scorecard:
    rubric: Rubric
    weights: list[FeatureWeight]
    thresholds: list[Threshold]
    answer_points: list[AnswerPoints] = field(default_factory=list)
    intercept: int = 0
    backend: str = "manual"
    metrics: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Scorecard":
        return cls(
            rubric=Rubric.from_dict(data["rubric"]),
            weights=[FeatureWeight.from_dict(item) for item in data.get("weights", [])],
            thresholds=[Threshold.from_dict(item) for item in data.get("thresholds", [])],
            answer_points=[AnswerPoints.from_dict(item) for item in data.get("answer_points", [])],
            intercept=int(data.get("intercept", 0)),
            backend=str(data.get("backend", "manual")),
            metrics=dict(data.get("metrics", {})),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "rubric": self.rubric.to_dict(),
            "weights": [weight.to_dict() for weight in self.weights],
            "thresholds": [threshold.to_dict() for threshold in self.thresholds],
            "answer_points": [item.to_dict() for item in self.answer_points],
            "intercept": self.intercept,
            "backend": self.backend,
            "metrics": self.metrics,
        }
