"""Export standalone vector figures from saved simulation summaries (requires matplotlib)."""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


def plot(summary: Path, output: Path):
    if output.exists():
        raise ValueError("Choose a new figure directory.")
    with summary.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    scenarios = [("balanced_false_positives", "Balanced: excess false positives"),
                 ("rare_false_positives", "Rare class: excess false positives")]
    methods = [("model_only", "Model only", "#666666"), ("human_only", "Human only", "#b45309"), ("corrected", "Corrected", "#0369a1")]
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False, "svg.fonttype": "none"})
    output.mkdir(parents=True)

    def series(scenario, method):
        selected = sorted([r for r in rows if r["scenario"] == scenario and r["method"] == method], key=lambda r: int(r["sample_size"]))
        return [int(r["sample_size"]) for r in selected], selected

    fig, axes = plt.subplots(1, 2, figsize=(10, 4.4), layout="constrained")
    for ax, (scenario, title) in zip(axes, scenarios):
        for method, label, color in methods:
            sizes, selected = series(scenario, method)
            ax.plot(sizes, [float(r["rmse"]) for r in selected], marker="o", label=label, color=color)
        ax.set(xscale="log", xlabel="Validation sample size", ylabel="RMSE (proportion units)", title=title, ylim=(0, None))
        ax.grid(alpha=.2)
        ax.legend(frameon=False)
    fig.suptitle("Correction reduces bias; its precision depends on residual errors")
    for extension in ("pdf", "svg"):
        fig.savefig(output / f"precision.{extension}")
    plt.close(fig)

    fig, axes = plt.subplots(2, 2, figsize=(10, 7), layout="constrained", sharex="col")
    for column, (scenario, title) in enumerate(scenarios):
        for method, label, color in methods[1:]:
            sizes, selected = series(scenario, method)
            coverage = [float(r["normal_coverage_when_available"]) if r["normal_coverage_when_available"] else float("nan") for r in selected]
            axes[0, column].plot(sizes, coverage, marker="o", label=label, color=color)
            axes[1, column].plot(sizes, [float(r["normal_availability"]) for r in selected], marker="o", color=color)
        axes[0, column].axhline(.95, color="#777777", linestyle="--", linewidth=1, label="Nominal 95%")
        axes[0, column].set(title=title, ylabel="Coverage when available", ylim=(0, 1.03))
        axes[0, column].legend(frameon=False)
        axes[1, column].set(xlabel="Validation sample size", ylabel="Fraction with a normal interval", ylim=(0, 1.03))
        for ax in axes[:, column]:
            ax.set_xscale("log")
            ax.grid(alpha=.2)
    fig.suptitle("Assess normal-interval coverage together with availability")
    for extension in ("pdf", "svg"):
        fig.savefig(output / f"normal_intervals.{extension}")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, default=Path(__file__).parent / "results/summary.csv")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    plot(args.summary, args.output_dir)
