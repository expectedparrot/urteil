"""Design-based means for a fixed frame and simple random validation sample."""
from __future__ import annotations

import math
from statistics import NormalDist, fmean, variance

from .core import LabelingError


def corrected_mean(predictions: list[float], sampled_predictions: list[float], reference: list[float],
                   lower: float, upper: float, confidence: float = 0.95) -> dict:
    """Generalized difference estimator; predictions must precede SRS selection.

    The caller verifies sample membership and complete response. The interval
    uses Hoeffding's without-replacement bound on bounded residuals. A normal
    interval using estimated design variance is also returned as an approximation.
    """
    n, population = len(reference), len(predictions)
    if not 1 <= n <= population or len(sampled_predictions) != n:
        raise LabelingError("invalid_validation_size", "Require 1 <= n <= N and aligned validation labels.")
    if not all(math.isfinite(v) for v in [lower, upper, confidence]) or not lower < upper or not 0 < confidence < 1:
        raise LabelingError("invalid_inference_bounds", "Require finite lower < upper and 0 < confidence < 1.")
    if not math.isfinite(upper - lower):
        raise LabelingError("invalid_inference_bounds", "The outcome range must be finite.")
    if any(not math.isfinite(v) or not lower <= v <= upper for v in predictions + sampled_predictions + reference):
        raise LabelingError("invalid_numeric_label", "Every prediction and reference must be finite and within the declared bounds.")
    if n == 1 and n != population:
        raise LabelingError("insufficient_validation", "At least two validation labels are required unless the frame has one row.")
    residuals = [y - p for y, p in zip(reference, sampled_predictions)]
    model_mean, correction = fmean(predictions), fmean(residuals)
    estimate = model_mean + correction
    census = n == population
    if census:
        # Avoid cancellation when large predictions are fully replaced by small
        # reference values; the census identity is the reference mean exactly.
        estimate = fmean(reference)
    se = math.sqrt((1 - n / population) * variance(residuals) / n) if not census else 0.0
    normal_half = -NormalDist().inv_cdf((1 - confidence) / 2) * se
    # Residuals lie in [lower-upper, upper-lower]. Hoeffding's bound applies
    # to SRS without replacement too; no estimated variance is needed.
    half = 0.0 if census else (upper - lower) * math.sqrt(2 * math.log(2 / (1 - confidence)) / n)
    warnings = []
    if not census and n < 30:
        warnings.append("Small validation sample: the normal approximation may be unreliable; use the conservative interval.")
    if not census and se == 0:
        warnings.append("Zero observed residual variance does not establish zero population error; the normal interval is unavailable.")
    if not lower <= estimate <= upper:
        warnings.append("The untruncated unbiased estimate is outside the outcome bounds; it has not been clipped.")
    # Intersect the confidence set with the known parameter space. An empty
    # intersection is represented explicitly, not disguised as an endpoint.
    interval = [max(lower, estimate - half), min(upper, estimate + half)]
    if interval[0] > interval[1]:
        interval = None
        warnings.append("The bounded confidence set is empty for this sample.")
    return {
        "method": "srs_generalized_difference", "target": "finite_frame_mean",
        "population_size": population, "validation_size": n, "inclusion_probability": n / population,
        "model_mean": model_mean, "reference_sample_mean": fmean(reference),
        "correction": correction, "estimate": estimate, "standard_error": se,
        "confidence": confidence, "interval": interval,
        "interval_method": "census" if census else "hoeffding_without_replacement",
        "normal_interval_approximate": [estimate - normal_half, estimate + normal_half] if census or se > 0 else None,
        "bounds": [lower, upper], "warnings": warnings,
        "assumptions": [
            "Fixed finite frame and predictions frozen before simple random sampling without replacement.",
            "Every selected item has an independent-of-model human reference under a fixed rubric.",
            "Outcome bounds apply to all frame items; no prompt tuning, selective response, or optional stopping on these labels.",
            "Intervals cover sampling error relative to reference judgments, not human error or transport to another population.",
        ],
    }
