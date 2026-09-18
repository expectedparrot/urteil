from __future__ import annotations

import csv
import html
import math
from pathlib import Path

from .model import Scorecard
from .scoring import score_answers


def write_visualizations(scorecard: Scorecard, training_csv: Path, output_dir: Path) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    rows = read_rows(training_csv)
    scored_rows = [(row, score_answers(scorecard, row), int(row.get(scorecard.rubric.outcome, row.get("invest", 0)))) for row in rows]
    paths = {
        "weights": output_dir / "weights.svg",
        "score_distribution": output_dir / "score_distribution.svg",
        "correlations": output_dir / "feature_correlations.svg",
    }
    paths["weights"].write_text(weights_svg(scorecard), encoding="utf-8")
    paths["score_distribution"].write_text(score_distribution_svg(scored_rows), encoding="utf-8")
    paths["correlations"].write_text(correlation_svg(rows, [q.name for q in scorecard.rubric.questions]), encoding="utf-8")
    return {key: str(path) for key, path in paths.items()}


def read_rows(path: Path) -> list[dict[str, int]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return [{key: int(float(value)) for key, value in row.items()} for row in csv.DictReader(f)]


def weights_svg(scorecard: Scorecard) -> str:
    width = 920
    row_h = 34
    center = 480
    max_bar = 320
    height = 70 + row_h * len(scorecard.weights)
    max_abs = max((abs(item.weight) for item in scorecard.weights), default=0) or 1
    parts = svg_header(width, height)
    parts.append(text(24, 34, "Learned score weights", size=22, weight=700))
    parts.append(line(center, 52, center, height - 20, "#aeb7c2"))
    for idx, feature in enumerate(scorecard.weights):
        y = 72 + idx * row_h
        bar = int((abs(feature.weight) / max_abs) * max_bar)
        color = "#1f7a45" if feature.weight > 0 else "#9f2f2f" if feature.weight < 0 else "#7c8794"
        parts.append(text(24, y + 18, feature.name, size=13))
        if feature.weight >= 0:
            parts.append(rect(center, y, bar, 22, color))
            parts.append(text(center + bar + 8, y + 16, f"+{feature.weight}" if feature.weight else "0", size=13, weight=700))
        else:
            parts.append(rect(center - bar, y, bar, 22, color))
            parts.append(text(center - bar - 34, y + 16, str(feature.weight), size=13, weight=700))
    return "\n".join(parts + ["</svg>\n"])


def score_distribution_svg(scored_rows: list[tuple[dict[str, int], int, int]]) -> str:
    width, height = 920, 360
    plot_x, plot_y, plot_w, plot_h = 70, 55, 790, 245
    scores = [score for _, score, _ in scored_rows]
    min_score = min(scores)
    max_score = max(scores)
    bucket_count = 18
    bucket_width = (max_score - min_score + 1) / bucket_count
    buckets = {(i, label): 0 for i in range(bucket_count) for label in (0, 1)}
    for _, score, label in scored_rows:
        idx = min(bucket_count - 1, int((score - min_score) / bucket_width))
        buckets[(idx, label)] += 1
    max_count = max(buckets.values()) or 1
    parts = svg_header(width, height)
    parts.append(text(24, 34, "Score distribution by synthetic invest label", size=22, weight=700))
    parts.append(line(plot_x, plot_y + plot_h, plot_x + plot_w, plot_y + plot_h, "#87909c"))
    for idx in range(bucket_count):
        x = plot_x + idx * (plot_w / bucket_count)
        bar_w = plot_w / bucket_count - 4
        bottom = plot_y + plot_h
        h0 = int((buckets[(idx, 0)] / max_count) * (plot_h - 12))
        h1 = int((buckets[(idx, 1)] / max_count) * (plot_h - 12))
        parts.append(rect(int(x), bottom - h0, int(bar_w / 2), h0, "#9f2f2f"))
        parts.append(rect(int(x + bar_w / 2), bottom - h1, int(bar_w / 2), h1, "#1f7a45"))
    parts.append(text(70, 330, f"min score: {min_score}", size=12))
    parts.append(text(390, 330, "red = not invest, green = invest", size=12))
    parts.append(text(760, 330, f"max score: {max_score}", size=12))
    return "\n".join(parts + ["</svg>\n"])


def correlation_svg(rows: list[dict[str, int]], feature_names: list[str]) -> str:
    cell = 62
    label_w = 210
    top = 58
    width = label_w + cell * len(feature_names) + 30
    height = top + cell * len(feature_names) + 230
    parts = svg_header(width, height)
    parts.append(text(24, 34, "Feature correlation heatmap", size=22, weight=700))
    short = [short_name(name) for name in feature_names]
    for i, name in enumerate(short):
        parts.append(text(label_w + i * cell + 8, top - 12, name, size=10))
        parts.append(text(14, top + i * cell + 35, feature_names[i], size=11))
    for row_idx, a in enumerate(feature_names):
        for col_idx, b in enumerate(feature_names):
            corr = correlation([row[a] for row in rows], [row[b] for row in rows])
            parts.append(rect(label_w + col_idx * cell, top + row_idx * cell, cell - 2, cell - 2, corr_color(corr)))
            parts.append(text(label_w + col_idx * cell + 12, top + row_idx * cell + 36, f"{corr:.2f}", size=11))
    parts.append(text(24, height - 32, "Darker green = positive correlation; darker red = negative correlation.", size=12))
    return "\n".join(parts + ["</svg>\n"])


def correlation(xs: list[int], ys: list[int]) -> float:
    x_bar = sum(xs) / len(xs)
    y_bar = sum(ys) / len(ys)
    numerator = sum((x - x_bar) * (y - y_bar) for x, y in zip(xs, ys, strict=True))
    x_den = math.sqrt(sum((x - x_bar) ** 2 for x in xs))
    y_den = math.sqrt(sum((y - y_bar) ** 2 for y in ys))
    if x_den == 0 or y_den == 0:
        return 0.0
    return numerator / (x_den * y_den)


def corr_color(value: float) -> str:
    value = max(-1.0, min(1.0, value))
    if value >= 0:
        light = int(245 - 105 * value)
        return f"rgb({light},{245 - int(70 * value)},{238 - int(110 * value)})"
    value = abs(value)
    return f"rgb({245 - int(60 * value)},{235 - int(130 * value)},{235 - int(130 * value)})"


def short_name(name: str) -> str:
    return "".join(part[:2] for part in name.split("_"))[:8]


def svg_header(width: int, height: int) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]


def rect(x: int, y: int, width: int, height: int, fill: str) -> str:
    return f'<rect x="{x}" y="{y}" width="{width}" height="{height}" fill="{fill}" rx="3"/>'


def line(x1: int, y1: int, x2: int, y2: int, stroke: str) -> str:
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{stroke}" stroke-width="1"/>'


def text(x: int, y: int, value: str, size: int = 14, weight: int = 400) -> str:
    return (
        f'<text x="{x}" y="{y}" fill="#20242a" font-family="system-ui, -apple-system, Segoe UI, sans-serif" '
        f'font-size="{size}" font-weight="{weight}">{html.escape(value)}</text>'
    )
