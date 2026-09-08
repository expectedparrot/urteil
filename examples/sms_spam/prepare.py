"""Download a pinned UCI corpus and select a reproducible balanced subset."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

URL = "https://archive.ics.uci.edu/static/public/228/sms+spam+collection.zip"
SHA256 = "1587ea43e58e82b14ff1f5425c88e17f8496bfcdb67a583dbff9eefaf9963ce3"


def prepare(archive: bytes, per_class: int, seed: int):
    if hashlib.sha256(archive).hexdigest() != SHA256:
        raise ValueError("The UCI archive checksum changed; review the source before using it.")
    if per_class <= 0:
        raise ValueError("--per-class must be positive.")
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        lines = files.read("SMSSpamCollection").decode("utf-8").splitlines()
    rows = []
    for index, line in enumerate(lines, 1):
        label, text = line.split("\t", 1)
        if label not in {"ham", "spam"}:
            raise ValueError(f"Unexpected label at source line {index}.")
        rows.append({"message_id": f"sms_{index:05d}", "text": text, "gold_label": label})
    rng = random.Random(seed)
    selected = []
    for label in ("ham", "spam"):
        candidates = [row for row in rows if row["gold_label"] == label]
        if per_class > len(candidates):
            raise ValueError(f"Requested more {label} messages than the corpus contains.")
        selected.extend(rng.sample(candidates, per_class))
    selected.sort(key=lambda row: row["message_id"])
    metadata = {
        "dataset": "UCI SMS Spam Collection", "url": URL, "archive_sha256": SHA256,
        "citation": "Almeida, T. & Hidalgo, J. (2011). SMS Spam Collection. UCI Machine Learning Repository. https://doi.org/10.24432/C5CC84",
        "license": "CC BY 4.0 (UCI dataset page)",
        "source_rows": len(rows), "source_label_counts": dict(Counter(row["gold_label"] for row in rows)),
        "selection": "Sample independently within each class; retain original line numbers as IDs and restore source order.",
        "seed": seed, "per_class": per_class, "selected_rows": len(selected),
        "selected_ids": [row["message_id"] for row in selected],
        "purpose": "Balanced workflow acceptance fixture, not an estimate of natural class prevalence or deployment accuracy.",
    }
    return selected, metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use an already downloaded official ZIP.")
    parser.add_argument("--output", type=Path, default=Path("data/sms100.csv"))
    parser.add_argument("--per-class", type=int, default=50)
    parser.add_argument("--seed", type=int, default=1729)
    args = parser.parse_args()
    metadata_path = args.output.with_suffix(".metadata.json")
    if args.output.exists() or metadata_path.exists():
        parser.error("Choose new output paths; existing data and provenance will not be overwritten.")
    if args.archive:
        archive = args.archive.read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=30) as response:
            archive = response.read()
    rows, metadata = prepare(archive, args.per_class, args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=["message_id", "text", "gold_label"])
        writer.writeheader()
        writer.writerows(rows)
    metadata["csv_sha256"] = hashlib.sha256(args.output.read_bytes()).hexdigest()
    with metadata_path.open("x", encoding="utf-8") as output:
        json.dump(metadata, output, indent=2)
        output.write("\n")
    print(json.dumps({"csv": str(args.output), "metadata": str(metadata_path), "rows": len(rows)}, indent=2))


if __name__ == "__main__":
    main()
