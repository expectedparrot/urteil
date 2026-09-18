from __future__ import annotations

import csv
import random
from pathlib import Path

from .io import write_json
from .rubric import CriterionExample, OptionSpec, QuestionSpec, Rubric, Threshold

STARTUP_FEATURES = [
    "founder_market_fit",
    "technical_moat",
    "customer_pain",
    "traction_quality",
    "market_size",
    "sales_efficiency",
    "gross_margin_potential",
    "regulatory_risk",
    "capital_intensity",
    "competitive_crowding",
]


def startup_investment_rubric() -> Rubric:
    return Rubric(
        domain="startup investment opportunities",
        outcome="invest",
        questions=[
            QuestionSpec(
                name="founder_market_fit",
                text="Do the founders have unusually strong founder-market fit?",
                kind="yes_no",
                options=[OptionSpec("No", 0), OptionSpec("Yes", 1)],
                examples=[
                    CriterionExample(0, 0, "Founders are tourists in the customer segment."),
                    CriterionExample(1, 1, "Founders previously worked inside the target workflow."),
                ],
            ),
            QuestionSpec(
                name="technical_moat",
                text="Is there a defensible technical or data moat?",
                kind="yes_no",
                options=[OptionSpec("No", 0), OptionSpec("Yes", 1)],
                examples=[
                    CriterionExample(0, 0, "Commodity workflow with easy replication."),
                    CriterionExample(1, 1, "Proprietary data loop or hard technical edge."),
                ],
            ),
            QuestionSpec(
                name="customer_pain",
                text="How acute is the customer pain?",
                kind="linear_scale",
                min_value=0,
                max_value=4,
                labels={0: "Weak", 2: "Moderate", 4: "Hair-on-fire"},
                examples=[
                    CriterionExample(0, 0, "Nice-to-have workflow improvement."),
                    CriterionExample(4, 4, "Customer loses money every week the problem remains unsolved."),
                ],
            ),
            QuestionSpec(
                name="traction_quality",
                text="How strong is the evidence of real traction?",
                kind="linear_scale",
                min_value=0,
                max_value=4,
                labels={0: "None", 2: "Promising", 4: "Compelling"},
                examples=[
                    CriterionExample(0, 0, "No users, pilots, or paid commitments."),
                    CriterionExample(4, 4, "Repeat paid usage with strong retention or expansion."),
                ],
            ),
            QuestionSpec(
                name="market_size",
                text="How large is the plausible venture-scale market?",
                kind="linear_scale",
                min_value=0,
                max_value=4,
                labels={0: "Niche", 2: "Meaningful", 4: "Very large"},
                examples=[
                    CriterionExample(0, 0, "Market too small for venture-scale outcome."),
                    CriterionExample(4, 4, "Clear path to a very large market."),
                ],
            ),
            QuestionSpec(
                name="sales_efficiency",
                text="How efficient and repeatable does the sales motion look?",
                kind="linear_scale",
                min_value=0,
                max_value=4,
                labels={0: "Unclear", 2: "Some signal", 4: "Highly repeatable"},
                examples=[
                    CriterionExample(0, 0, "Every sale depends on founder heroics."),
                    CriterionExample(4, 4, "Repeatable acquisition channel with short cycle."),
                ],
            ),
            QuestionSpec(
                name="gross_margin_potential",
                text="How attractive is the long-run gross margin profile?",
                kind="linear_scale",
                min_value=0,
                max_value=4,
                labels={0: "Poor", 2: "Acceptable", 4: "Excellent"},
                examples=[
                    CriterionExample(0, 0, "Heavy service delivery or low software leverage."),
                    CriterionExample(4, 4, "High-margin software or data product economics."),
                ],
            ),
            QuestionSpec(
                name="regulatory_risk",
                text="How severe is regulatory or compliance risk?",
                kind="linear_scale",
                min_value=0,
                max_value=4,
                labels={0: "Low", 2: "Manageable", 4: "Severe"},
                examples=[
                    CriterionExample(0, 0, "No unusual licensing, privacy, or approval burden."),
                    CriterionExample(4, 4, "Business depends on uncertain regulatory approval."),
                ],
            ),
            QuestionSpec(
                name="capital_intensity",
                text="How capital intensive is the path to scale?",
                kind="linear_scale",
                min_value=0,
                max_value=4,
                labels={0: "Low", 2: "Moderate", 4: "Very high"},
                examples=[
                    CriterionExample(0, 0, "Can reach next milestone with modest software spend."),
                    CriterionExample(4, 4, "Requires large hardware, inventory, or infrastructure buildout."),
                ],
            ),
            QuestionSpec(
                name="competitive_crowding",
                text="How crowded is the competitive field?",
                kind="linear_scale",
                min_value=0,
                max_value=4,
                labels={0: "Open", 2: "Competitive", 4: "Crowded"},
                examples=[
                    CriterionExample(0, 0, "Few credible competitors pursuing the segment."),
                    CriterionExample(4, 4, "Many well-funded competitors with similar positioning."),
                ],
            ),
        ],
        thresholds=[Threshold("investigate", 8), Threshold("invest", 16)],
        notes="Synthetic venture-screening rubric. Higher values are better except the three risk dimensions, which should learn negative weights.",
    )


def write_startup_example(output_dir: Path, rows: int = 240, seed: int = 7) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    rubric = startup_investment_rubric()
    rubric_path = output_dir / "rubric.json"
    csv_path = output_dir / "synthetic_startups.csv"
    sample_csv_path = output_dir / "sample_startups.csv"
    answers_path = output_dir / "sample_answers.json"
    write_json(rubric_path, rubric.to_dict())
    write_json(
        answers_path,
        {
            "founder_market_fit": 1,
            "technical_moat": 1,
            "customer_pain": 4,
            "traction_quality": 3,
            "market_size": 4,
            "sales_efficiency": 3,
            "gross_margin_potential": 3,
            "regulatory_risk": 1,
            "capital_intensity": 1,
            "competitive_crowding": 2,
        },
    )
    records = synthetic_startup_rows(rows=rows, seed=seed)
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[*STARTUP_FEATURES, "invest"])
        writer.writeheader()
        writer.writerows(records)
    with sample_csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[*STARTUP_FEATURES, "invest"])
        writer.writeheader()
        writer.writerows(records[:5])
    return {
        "rubric": str(rubric_path),
        "training_csv": str(csv_path),
        "sample_scenarios": str(sample_csv_path),
        "sample_answers": str(answers_path),
    }


def synthetic_startup_rows(rows: int, seed: int) -> list[dict[str, int]]:
    rng = random.Random(seed)
    records: list[dict[str, int]] = []
    for _ in range(rows):
        founder_market_fit = int(rng.random() < 0.42)
        technical_moat = int(rng.random() < 0.35)
        customer_pain = weighted_scale(rng, [0.08, 0.18, 0.30, 0.28, 0.16])
        traction_quality = weighted_scale(rng, [0.18, 0.24, 0.26, 0.22, 0.10])
        market_size = weighted_scale(rng, [0.10, 0.18, 0.30, 0.25, 0.17])
        sales_efficiency = weighted_scale(rng, [0.16, 0.26, 0.28, 0.20, 0.10])
        gross_margin_potential = weighted_scale(rng, [0.08, 0.17, 0.30, 0.27, 0.18])
        regulatory_risk = weighted_scale(rng, [0.25, 0.28, 0.24, 0.15, 0.08])
        capital_intensity = weighted_scale(rng, [0.18, 0.26, 0.28, 0.18, 0.10])
        competitive_crowding = weighted_scale(rng, [0.12, 0.22, 0.30, 0.23, 0.13])
        latent_score = (
            5 * founder_market_fit
            + 4 * technical_moat
            + 2 * customer_pain
            + 3 * traction_quality
            + 2 * market_size
            + 2 * sales_efficiency
            + gross_margin_potential
            - 3 * regulatory_risk
            - 2 * capital_intensity
            - competitive_crowding
            + rng.gauss(0, 2.5)
        )
        records.append(
            {
                "founder_market_fit": founder_market_fit,
                "technical_moat": technical_moat,
                "customer_pain": customer_pain,
                "traction_quality": traction_quality,
                "market_size": market_size,
                "sales_efficiency": sales_efficiency,
                "gross_margin_potential": gross_margin_potential,
                "regulatory_risk": regulatory_risk,
                "capital_intensity": capital_intensity,
                "competitive_crowding": competitive_crowding,
                "invest": int(latent_score >= 15),
            }
        )
    return records


def weighted_scale(rng: random.Random, probabilities: list[float]) -> int:
    draw = rng.random()
    cumulative = 0.0
    for value, probability in enumerate(probabilities):
        cumulative += probability
        if draw <= cumulative:
            return value
    return len(probabilities) - 1
