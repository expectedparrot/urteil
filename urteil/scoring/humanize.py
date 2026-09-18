from __future__ import annotations

from .rubric import Rubric, slugify


def rubric_creator_survey(domain: str, outcome: str = "target") -> dict:
    prefix = slugify(domain)
    return {
        "name": f"{prefix}_rubric_creator",
        "purpose": "Elicit a transparent scoring rubric from a domain expert.",
        "questions": [
            {
                "name": "decision_context",
                "kind": "free_text",
                "text": f"What decision or classification should the {domain} score support?",
            },
            {
                "name": "positive_outcome",
                "kind": "free_text",
                "text": f"What exactly counts as a positive {outcome} outcome?",
            },
            {
                "name": "observable_signals",
                "kind": "list",
                "text": "List observable yes/no, scale, or checkbox signals a reviewer could answer reliably.",
            },
            {
                "name": "must_have_constraints",
                "kind": "list",
                "text": "List any fairness, policy, monotonicity, or domain constraints the score must respect.",
            },
            {
                "name": "classification_thresholds",
                "kind": "list",
                "text": "List useful classification bands and the practical meaning of each band.",
            },
        ],
        "humanize_schema": {
            "survey": {
                "title": f"{domain.title()} Rubric Creator",
                "description": "Answer as the rubric owner. Prefer observable signals over vague impressions.",
            }
        },
    }


def rubric_to_creator_payload(rubric: Rubric) -> dict:
    payload = rubric_creator_survey(rubric.domain, rubric.outcome)
    payload["draft_rubric"] = rubric.to_dict()
    return payload
