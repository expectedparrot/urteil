"""Descriptive sensitivity to declared prompt variants over matched items."""
from __future__ import annotations

import json
from collections import Counter
from itertools import combinations

from .core import (
    LabelingError,
    append_event,
    labeling_dir,
    now_id,
    parse_csv_list,
    project_root,
    read_json,
    rel,
    unique_path,
    update_latest,
    write_csv_rows,
    write_json,
)
from .sources import label_source_catalog, labels_for_source, load_all_normalized_labels
from .variant_provenance import resolve_variants


def command_stability(args) -> dict:
    root = project_root()
    if args.sources:
        design = [{"source": source} for source in parse_csv_list(args.sources)]
    else:
        design_path = root / args.variants
        if not design_path.is_file():
            raise LabelingError("missing_variants", "Provide a JSON list of prompt variants; see docs show validation.")
        design = read_json(design_path)
    if not isinstance(design, list) or len(design) < 2:
        raise LabelingError("invalid_variants", "Provide at least two variants with source, prompt, model, and options.")
    if any(not isinstance(v, dict) or not isinstance(v.get("source"), str) or not v["source"].strip() for v in design):
        raise LabelingError("invalid_variants", "Every variant needs a nonblank source ID.")
    if len({v["source"] for v in design}) != len(design):
        raise LabelingError("duplicate_variant_source", "Each prompt variant must use a distinct source.")
    design, provenance_warnings = resolve_variants(root, design, args.question, bool(args.sources))
    for variant in design:
        if (not isinstance(variant, dict) or any(not isinstance(variant.get(k), str) or not variant[k].strip()
                                                for k in ("source", "prompt", "model"))
                or not isinstance(variant.get("options"), list) or not variant["options"]
                or any(not isinstance(v, str) or not v.strip() for v in variant["options"])
                or len(set(variant["options"])) != len(variant["options"])):
            raise LabelingError("invalid_variants", "Each variant needs nonblank source, prompt, model and distinct string options.")
    sources = [v["source"] for v in design]
    if len(set(sources)) != len(sources):
        raise LabelingError("duplicate_variant_source", "Each prompt variant must use a distinct source; duplicate votes are not independent variants.")
    options = set(design[0]["options"])
    if len({v["model"] for v in design}) != 1 or any(set(v["options"]) != options for v in design):
        raise LabelingError("incomparable_variants", "Hold the model and label vocabulary fixed when evaluating prompt sensitivity.")
    if len({(v["prompt"], tuple(v["options"])) for v in design}) < 2:
        raise LabelingError("identical_variants", "Vary prompt wording or option order; identical prompts only test repeatability.")
    labels = load_all_normalized_labels(root)
    mapped = {source: labels_for_source(labels, source, args.question) for source in sources}
    if any(not values for values in mapped.values()):
        raise LabelingError("missing_variant_labels", "Every variant must have recorded labels for the selected question.")
    if any(value not in options for values in mapped.values() for value in values.values()):
        raise LabelingError("invalid_variant_labels", "Labels must match the common declared options exactly.")
    union = set.union(*(set(values) for values in mapped.values()))
    common = set.intersection(*(set(values) for values in mapped.values()))
    if not common:
        raise LabelingError("empty_stability_comparison", "No rows are labeled by every requested variant.")
    items = []
    for key in sorted(union):
        available = {source: mapped[source][key] for source in sources if key in mapped[source]}
        counts = Counter(available.values())
        complete = key in common
        pairs = sum(n * (n - 1) for n in counts.values()) / (len(sources) * (len(sources) - 1)) if complete else None
        items.append({"row_id": key[0], "question_name": args.question, "complete": complete,
                      "available_variants": len(available), "missing_sources": [s for s in sources if s not in available],
                      "labels": available, "unanimous": len(counts) == 1 if complete else None,
                      "variation_ratio": 1 - max(counts.values()) / len(sources) if complete else None,
                      "pairwise_agreement": pairs})
    complete_items = [item for item in items if item["complete"]]
    pairwise = [{"a": a, "b": b, "n": len(common),
                 "agreement": sum(mapped[a][key] == mapped[b][key] for key in common) / len(common)}
                for a, b in combinations(sources, 2)]
    warnings = ["Descriptive agreement is not accuracy. These diagnostics are not the published Prompt Stability Score (PSS).",
                "Semantic equivalence of prompt wording requires substantive review, even when archived controls are verified.",
                *provenance_warnings]
    if len(common) != len(union):
        warnings.append("Summary scores use only complete rows; missing variants can make this subset unrepresentative.")
    summary = {"kind": "prompt_stability", "question": args.question, "sources": sources,
               "n": len(common), "coverage": {"union_rows": len(union), "complete_rows": len(common),
                                               "incomplete_rows": len(union) - len(common),
                                               "per_source": {s: len(v) for s, v in mapped.items()}},
               "unanimity": sum(i["unanimous"] for i in complete_items) / len(common),
               "mean_variation_ratio": sum(i["variation_ratio"] for i in complete_items) / len(common),
               "mean_pairwise_agreement": sum(i["pairwise_agreement"] for i in complete_items) / len(common),
               "pairwise": pairwise, "warnings": warnings,
               "verification": {v["source"]: v["verification"] for v in design},
               "variant_metadata": [{k: value for k, value in v.items() if k != "scenarios_sha256"} for v in design],
               "source_provenance": [s for s in label_source_catalog(root, labels) if s["id"] in sources]}
    path = unique_path(labeling_dir(root) / "comparisons" / f"stability_{now_id()}")
    path.mkdir(parents=True, exist_ok=False)
    write_json(path / "summary.json", summary)
    write_json(path / "variants.json", design)
    write_csv_rows(path / "items.csv", list(items[0]),
                   [{**item, "labels": json.dumps(item["labels"], sort_keys=True),
                     "missing_sources": json.dumps(item["missing_sources"])} for item in items])
    update_latest(root, {"stability": rel(path, root)})
    append_event(root, {"command": "metrics stability", "stability": rel(path, root)})
    return {"ok": True, "command": "metrics stability", "summary": summary, "created": [rel(path, root)],
            "artifacts": {"stability": rel(path, root), "items": rel(path / "items.csv", root),
                          "summary": rel(path / "summary.json", root)}, "warnings": warnings}
