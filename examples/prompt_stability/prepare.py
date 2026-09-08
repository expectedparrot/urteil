"""Prepare one frozen prompt pilot using Labeling; never execute inference."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
from pathlib import Path

import yaml

from labeling.cli import main
from labeling.core import sha256_file


def call(*args):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        status = main(list(args))
    result = json.loads(output.getvalue())
    if status:
        raise RuntimeError(result)
    return result


def prepare(variant_id, project, dataset):
    design = json.loads(Path(__file__).with_name("design.json").read_text())
    variant = next(v for v in design["variants"] if v["source"] == variant_id)
    if sha256_file(dataset) != design["dataset_sha256"]:
        raise ValueError("Dataset does not match the frozen 100-message experiment.")
    receipt = project / "experiment" / f"{variant_id}_pilot.json"
    if receipt.exists():
        raise ValueError(f"Pilot already prepared: {receipt}; use its saved plan.")
    if not (project / "labeling.yaml").exists():
        call("init", str(project), "--csv", str(dataset), "--id-column", "message_id", "--columns-used", "text", "--copy-csv")
    os.chdir(project)
    spec = yaml.safe_load(Path("labeling.yaml").read_text())
    spec.update({"task": {"name": "sms_prompt_stability", "description": "Classify SMS messages as unsolicited promotional spam or legitimate ham.",
                          "use_external_knowledge": False, "ambiguous_policy": "mark_unclear"},
                 "model": design["model"],
                 "questions": [{"name": design["question"], "type": "multiple_choice", "prompt": variant["prompt"],
                                "fields": design["fields"], "options": variant["options"]}],
                 "quality": {"sample_size": design["pilot_size"], "require_user_approval_before_full_run": True}})
    Path("labeling.yaml").write_text(yaml.safe_dump(spec, sort_keys=False))
    call("validate")
    call("next")
    call("generate", "--job", variant_id)
    call("next")
    call("sample", "--n", str(design["pilot_size"]), "--seed", str(design["seed"]))
    call("next")
    plan = call("plan", "sample", "--latest")
    call("next")
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(plan, indent=2) + "\n")
    print(json.dumps({"variant": variant_id, "plan": plan["artifacts"]["plan"],
                      "execute": plan["commands"][0], "record_after": plan["record_after"]}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--project", type=Path, default=Path(__file__).with_name("project"))
    parser.add_argument("--dataset", type=Path, default=Path(__file__).parent.parent / "sms_spam/data/sms100.csv")
    args = parser.parse_args()
    prepare(args.variant, args.project.resolve(), args.dataset.resolve())
