"""Offline finite-population Monte Carlo study with known reference labels."""
from __future__ import annotations

import math
import platform
import random
from pathlib import Path
from statistics import NormalDist, fmean, pstdev, stdev, variance

from .core import UrteilError, sha256_file, write_csv_rows, write_json
from .inference import corrected_mean

SCENARIOS = [
    {"name": "balanced_good", "prevalence": .5, "sensitivity": .95, "false_positive_rate": .05},
    {"name": "balanced_false_positives", "prevalence": .5, "sensitivity": .98, "false_positive_rate": .16},
    {"name": "balanced_false_negatives", "prevalence": .5, "sensitivity": .70, "false_positive_rate": .02},
    {"name": "rare_false_positives", "prevalence": .05, "sensitivity": .90, "false_positive_rate": .08},
    {"name": "uninformative", "prevalence": .5, "sensitivity": .50, "false_positive_rate": .50},
    {"name": "perfect", "prevalence": .5, "sensitivity": 1., "false_positive_rate": 0.},
]


def make_frame(population: int, scenario: dict, rng: random.Random) -> tuple[list[float], list[float]]:
    positives = set(rng.sample(range(population), round(population * scenario["prevalence"])))
    negatives = set(range(population)) - positives
    predictions = set(rng.sample(sorted(positives), round(len(positives) * scenario["sensitivity"])))
    predictions.update(rng.sample(sorted(negatives), round(len(negatives) * scenario["false_positive_rate"])))
    return [float(i in positives) for i in range(population)], [float(i in predictions) for i in range(population)]


def human_mean(reference: list[float], population: int, confidence: float) -> dict:
    n = len(reference)
    estimate = fmean(reference)
    census = n == population
    se = math.sqrt((1 - n / population) * variance(reference) / n) if not census else 0.
    normal_half = -NormalDist().inv_cdf((1 - confidence) / 2) * se
    half = 0. if census else math.sqrt(math.log(2 / (1 - confidence)) / (2 * n))
    return {"estimate": estimate, "standard_error": se,
            "interval": [max(0., estimate - half), min(1., estimate + half)],
            "normal_interval_approximate": [estimate - normal_half, estimate + normal_half] if census or se > 0 else None}


def summarize_draws(draws: list[dict], truth: float) -> dict:
    errors = [d["estimate"] - truth for d in draws]
    result = {"replicates": len(draws), "truth": truth, "mean_estimate": fmean(d["estimate"] for d in draws),
              "bias": fmean(errors), "bias_mcse": stdev(errors) / math.sqrt(len(errors)),
              "rmse": math.sqrt(fmean(e * e for e in errors)), "empirical_sd": pstdev(errors)}
    ses = [d["standard_error"] for d in draws if d["standard_error"] is not None]
    result["mean_estimated_se"] = fmean(ses) if ses else None
    for key, name in [("interval", "conservative"), ("normal_interval_approximate", "normal")]:
        intervals = [d[key] for d in draws if d[key] is not None]
        coverage = fmean(lo - 1e-12 <= truth <= hi + 1e-12 for lo, hi in intervals) if intervals else None
        result.update({f"{name}_available": len(intervals), f"{name}_availability": len(intervals) / len(draws),
                       f"{name}_coverage_when_available": coverage,
                       f"{name}_coverage_mcse": math.sqrt(coverage * (1 - coverage) / len(intervals)) if intervals else None,
                       f"{name}_mean_width": fmean(hi - lo for lo, hi in intervals) if intervals else None})
    return result


def simulation_study(population=1000, sample_sizes=(10, 25, 50, 100, 250, 500, 1000), replicates=1000, seed=1729,
                     confidence=.95) -> tuple[list[dict], list[dict], list[dict]]:
    if population < 20 or replicates < 2 or not sample_sizes or len(set(sample_sizes)) != len(sample_sizes):
        raise UrteilError("invalid_simulation_design", "Require N >= 20, at least two replicates, and distinct sample sizes.")
    if any(not 2 <= n <= population for n in sample_sizes) or not 0 < confidence < 1:
        raise UrteilError("invalid_simulation_design", "Sample sizes must be in [2,N], with 0 < confidence < 1.")
    summaries, frames, frame_metadata = [], [], []
    for index, scenario in enumerate(SCENARIOS):
        reference, predictions = make_frame(population, scenario, random.Random(seed + index * 100003))
        truth, model_mean = fmean(reference), fmean(predictions)
        frames.extend({"scenario": scenario["name"], "row_id": i, "reference": int(y), "prediction": int(p)}
                      for i, (y, p) in enumerate(zip(reference, predictions)))
        residuals = [y - p for y, p in zip(reference, predictions)]
        frame_metadata.append({**scenario, "realized_prevalence": truth, "model_mean": model_mean,
                               "accuracy": fmean(y == p for y, p in zip(reference, predictions)),
                               "reference_variance": variance(reference), "residual_variance": variance(residuals)})
        for n in sample_sizes:
            # A cell-specific stream makes results independent of the order in
            # which sample sizes are requested; both methods share each draw.
            rng = random.Random(f"{seed}:{scenario['name']}:{n}")
            draws = {name: [] for name in ("model_only", "human_only", "corrected")}
            for _ in range(replicates):
                sample = rng.sample(range(population), n)
                y = [reference[i] for i in sample]
                p = [predictions[i] for i in sample]
                draws["model_only"].append({"estimate": model_mean, "standard_error": None,
                                             "interval": None, "normal_interval_approximate": None})
                draws["human_only"].append(human_mean(y, population, confidence))
                draws["corrected"].append(corrected_mean(predictions, p, y, 0, 1, confidence))
            for method, results in draws.items():
                analytical_variance = (1 - n / population) * (variance(residuals) if method == "corrected" else variance(reference)) / n
                summaries.append({"scenario": scenario["name"], "population_size": population, "sample_size": n,
                                  "method": method, "confidence": confidence,
                                  "analytical_design_bias": model_mean - truth if method == "model_only" else 0.,
                                  "analytical_design_se": 0. if method == "model_only" else math.sqrt(analytical_variance),
                                  **summarize_draws(results, truth)})
    return summaries, frames, frame_metadata


def command_simulate(args) -> dict:
    output = Path(args.output_dir).expanduser().resolve()
    if output.exists() or Path(args.output_dir).is_symlink():
        raise UrteilError("simulation_output_exists", "Use a new simulation output directory; existing artifacts are preserved.")
    if any(marker in output.parts for marker in (".urteil", ".labeling")):
        raise UrteilError("protected_output", "Offline simulation studies cannot write inside an audit store.")
    try:
        sizes = tuple(int(value.strip()) for value in args.sample_sizes.split(","))
    except ValueError as exc:
        raise UrteilError("invalid_simulation_design", "Use comma-separated integer sample sizes.") from exc
    summaries, frames, metadata = simulation_study(args.population_size, sizes, args.replicates, args.seed, args.confidence)
    output.mkdir(parents=True, exist_ok=False)
    write_csv_rows(output / "summary.csv", list(summaries[0]), summaries)
    write_csv_rows(output / "frames.csv", list(frames[0]), frames)
    methods = {
        "target": "Fixed synthetic finite populations; variation comes from repeated SRS validation draws.",
        "frame_design": "Exact class/error counts rounded to nearest integer; frame identities randomized once per scenario.",
        "paired_comparison": "Human-only and corrected methods use the same selected IDs in every replicate.",
        "intervals": "95% by default. Hoeffding bounds for binary references or bounded residuals; normal intervals are approximations.",
        "missing_intervals": "Zero-variance noncensus normal intervals are unavailable. Coverage is conditional on availability; report both.",
        "model_only": "No reference correction and no confidence interval; repeated draws do not make a fixed model estimate unbiased.",
        "monte_carlo": "Bias MCSE is sample SD of errors / sqrt(R). Coverage MCSE uses only available intervals. Zero estimated MCSE is not proof of exact coverage.",
        "limits": "Synthetic reference labels are known truth by construction. This study does not validate human judgment or deployment performance.",
    }
    write_json(output / "design.json", {"seed": args.seed, "population_size": args.population_size, "sample_sizes": sizes,
                                        "replicates": args.replicates, "confidence": args.confidence,
                                        "scenarios": metadata, "methods": methods})
    write_json(output / "manifest.json", {"python_version": platform.python_version(), "model_execution": False,
                                          "simulation_source_sha256": sha256_file(Path(__file__)),
                                          "inference_source_sha256": sha256_file(Path(__file__).with_name("inference.py")),
                                          "files": {p.name: sha256_file(p) for p in sorted(output.iterdir())}})
    return {"ok": True, "command": "simulate", "created": [str(output)],
            "artifacts": {"summary": str(output / "summary.csv"), "design": str(output / "design.json"),
                          "frames": str(output / "frames.csv"), "manifest": str(output / "manifest.json")},
            "cells": len(summaries), "replicates_per_cell": args.replicates,
            "warnings": ["Monte Carlo summaries are conditional on the fixed synthetic frames; inspect interval availability with coverage."]}
