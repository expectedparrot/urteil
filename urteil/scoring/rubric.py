from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

QuestionKind = Literal["yes_no", "linear_scale", "checkbox", "multiple_choice"]


@dataclass(frozen=True)
class OptionSpec:
    label: str
    value: int | float | str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OptionSpec":
        return cls(label=str(data["label"]), value=data["value"])

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, "value": self.value}


@dataclass(frozen=True)
class CriterionExample:
    answer: int | float | str
    score: int | float
    rationale: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CriterionExample":
        return cls(answer=data["answer"], score=data["score"], rationale=data.get("rationale"))

    def to_dict(self) -> dict[str, Any]:
        data = {"answer": self.answer, "score": self.score}
        if self.rationale:
            data["rationale"] = self.rationale
        return data


@dataclass(frozen=True)
class QuestionSpec:
    name: str
    text: str
    kind: QuestionKind
    options: list[OptionSpec] = field(default_factory=list)
    min_value: int | None = None
    max_value: int | None = None
    labels: dict[int, str] = field(default_factory=dict)
    examples: list[CriterionExample] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QuestionSpec":
        return cls(
            name=str(data["name"]),
            text=str(data["text"]),
            kind=data["kind"],
            options=[OptionSpec.from_dict(item) for item in data.get("options", [])],
            min_value=data.get("min_value"),
            max_value=data.get("max_value"),
            labels={int(k): str(v) for k, v in data.get("labels", {}).items()},
            examples=[CriterionExample.from_dict(item) for item in data.get("examples", [])],
        )

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "text": self.text,
            "kind": self.kind,
        }
        if self.options:
            data["options"] = [option.to_dict() for option in self.options]
        if self.min_value is not None:
            data["min_value"] = self.min_value
        if self.max_value is not None:
            data["max_value"] = self.max_value
        if self.labels:
            data["labels"] = {str(k): v for k, v in self.labels.items()}
        if self.examples:
            data["examples"] = [example.to_dict() for example in self.examples]
        return data


@dataclass(frozen=True)
class Threshold:
    label: str
    minimum_score: int | float

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Threshold":
        return cls(label=str(data["label"]), minimum_score=data["minimum_score"])

    def to_dict(self) -> dict[str, Any]:
        return {"label": self.label, "minimum_score": self.minimum_score}


@dataclass(frozen=True)
class Rubric:
    domain: str
    outcome: str
    questions: list[QuestionSpec]
    thresholds: list[Threshold] = field(default_factory=list)
    notes: str | None = None

    @classmethod
    def draft(cls, domain: str, outcome: str = "target") -> "Rubric":
        prefix = slugify(domain)
        return cls(
            domain=domain,
            outcome=outcome,
            questions=[
                QuestionSpec(
                    name=f"{prefix}_core_signal",
                    text=f"Is there strong evidence for the core positive signal in {domain}?",
                    kind="yes_no",
                    options=[OptionSpec("No", 0), OptionSpec("Yes", 1)],
                ),
                QuestionSpec(
                    name=f"{prefix}_quality",
                    text=f"Rate the overall quality for {domain}.",
                    kind="linear_scale",
                    min_value=0,
                    max_value=4,
                    labels={0: "Poor", 2: "Mixed", 4: "Excellent"},
                ),
                QuestionSpec(
                    name=f"{prefix}_risk_flags",
                    text=f"Which risk flags apply for {domain}?",
                    kind="checkbox",
                    options=[
                        OptionSpec("Missing evidence", "missing_evidence"),
                        OptionSpec("Contradictory evidence", "contradictory_evidence"),
                        OptionSpec("High downside", "high_downside"),
                    ],
                ),
            ],
            thresholds=[Threshold("positive", 3)],
            notes="Replace draft questions with domain-specific observable signals before fitting.",
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Rubric":
        return cls(
            domain=str(data["domain"]),
            outcome=str(data.get("outcome", "target")),
            questions=[QuestionSpec.from_dict(item) for item in data.get("questions", [])],
            thresholds=[Threshold.from_dict(item) for item in data.get("thresholds", [])],
            notes=data.get("notes"),
        )

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "domain": self.domain,
            "outcome": self.outcome,
            "questions": [question.to_dict() for question in self.questions],
            "thresholds": [threshold.to_dict() for threshold in self.thresholds],
        }
        if self.notes:
            data["notes"] = self.notes
        return data


def slugify(value: str) -> str:
    chars = [char.lower() if char.isalnum() else "_" for char in value.strip()]
    slug = "_".join(part for part in "".join(chars).split("_") if part)
    if not slug:
        return "domain"
    if slug[0].isdigit():
        return f"domain_{slug}"
    return slug[:40]


def criterion_prompt(question: QuestionSpec) -> str:
    """Render the stored codebook exactly where the rater will see it."""
    lines = [question.text]
    if question.kind == "yes_no" and not question.options:
        lines.extend(["Answer 0: No", "Answer 1: Yes"])
    if question.options:
        lines.extend(f"Answer {option.value!r}: {option.label}" for option in question.options)
    if question.labels:
        lines.extend(f"Rating {value}: {label}" for value, label in sorted(question.labels.items()))
    if question.examples:
        lines.append("Scoring anchors:")
        lines.extend(f"Answer {example.answer!r} -> {example.score} points: {example.rationale or ''}"
                     for example in question.examples)
    return "\n".join(lines)
