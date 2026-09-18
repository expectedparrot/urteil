from __future__ import annotations

import re
from importlib import resources

DOCS: dict[str, dict] = {
    "rename": {
        "title": "Labeling is now Urteil",
        "summary": "New package and CLI names, legacy project support, Python aliases, and release order.",
        "file": "rename.md",
    },
    "scoring": {
        "title": "Rubrics and Scorecards (formerly Rudin)",
        "summary": "Create codebooks, collect criterion ratings, fit or define scorecards, and score saved labels.",
        "file": "scoring.md",
    },
    "simulation": {
        "title": "Offline Estimator Simulation Study",
        "summary": "Compare bias, precision, interval coverage, and Monte Carlo uncertainty with known synthetic truth.",
        "file": "simulation.md",
    },
    "validation": {
        "title": "Human Validation, Prompt Sensitivity, and Corrected Estimates",
        "summary": "Blinded probability samples, annotation provenance, prompt variants, and finite-population inference.",
        "file": "validation.md",
    },
    "literature": {
        "title": "Research on LLM Annotation",
        "summary": "Selected readings on annotation quality, measurement error, prompt stability, and independent human validation.",
        "file": "literature.md",
    },
    "manual": {
        "title": "The Mathematics of Urteil",
        "summary": "Build the PDF manual: measurement, sampling, metrics, agreement, uncertainty, and cost.",
        "file": "manual.md",
    },
    "exports": {
        "title": "Exporting Labeled Data",
        "summary": "Join labels to original rows, inspect coverage, and preserve source columns.",
        "file": "exports.md",
    },
    "metrics": {
        "title": "Classification Metrics",
        "summary": "Per-class and multiclass scores, undefined-score policies, and evaluation coverage.",
        "file": "metrics.md",
    },
    "overview": {
        "title": "Package Overview",
        "summary": "What urteil does, when to use it, core concepts, and output format.",
        "file": "overview.md",
    },
    "getting-started": {
        "title": "Getting Started",
        "summary": "Complete walkthrough: init, edit spec, generate, sample, run, export.",
        "file": "getting-started.md",
    },
    "workflow": {
        "title": "Urteil Workflow",
        "summary": "Phase-by-phase guide from project creation through final export.",
        "file": "workflow.md",
    },
    "data-model": {
        "title": "Data Model",
        "summary": "urteil.yaml structure, .urteil/ layout, and label file formats.",
        "file": "data-model.md",
    },
    "troubleshooting": {
        "title": "Troubleshooting",
        "summary": "Common errors, their codes, and recovery commands.",
        "file": "troubleshooting.md",
    },
}


def load_doc(topic: str) -> str:
    meta = DOCS[topic]
    pkg = resources.files("urteil").joinpath("docs_content")
    return pkg.joinpath(meta["file"]).read_text(encoding="utf-8")


def search_docs(query: str) -> list[dict]:
    terms = re.findall(r"[A-Za-z0-9_-]+", query.lower())
    results = []
    for topic, meta in DOCS.items():
        text = load_doc(topic)
        haystack = f"{topic} {meta['title']} {meta['summary']} {text}".lower()
        score = sum(haystack.count(t) for t in terms)
        if score > 0:
            snippet = ""
            for term in terms:
                idx = haystack.find(term)
                if idx >= 0:
                    start = max(0, idx - 90)
                    end = min(len(text), idx + 200)
                    snippet = text[start:end].strip()
                    break
            results.append({**meta, "topic": topic, "score": score, "snippet": snippet})
    return sorted(results, key=lambda r: r["score"], reverse=True)
