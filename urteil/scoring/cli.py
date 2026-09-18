from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .examples import write_startup_example
from .export import (
    edsl_json,
    edsl_python,
    edsl_scenarios_ep,
    edsl_scoring_job_json,
    edsl_scoring_job_python,
    survey_spec,
)
from .fit import fit_scorecard
from .humanize import rubric_to_creator_payload
from .io import read_json, write_json
from .model import AnswerPoints, FeatureWeight, Scorecard
from .report import scoring_rule_markdown
from .rubric import CriterionExample, OptionSpec, QuestionSpec, Rubric, Threshold
from .scoring import classify, score_answers
from .visualize import write_visualizations


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="urteil scoring")
    return configure_parser(parser)


def configure_parser(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument("--version", action="store_true")
    sub = parser.add_subparsers(dest="command")

    rubric = sub.add_parser("rubric")
    rubric_sub = rubric.add_subparsers(dest="rubric_command", required=True)
    rubric_create = rubric_sub.add_parser("create")
    rubric_create.add_argument("domain")
    rubric_create.add_argument("--outcome", default="target")
    rubric_create.add_argument("--output", "-o", type=Path, default=Path("rubric.json"))
    rubric_create.add_argument("--notes")
    rubric_show = rubric_sub.add_parser("show")
    rubric_show.add_argument("rubric", type=Path)

    question = sub.add_parser("question")
    question_sub = question.add_subparsers(dest="question_command", required=True)
    question_add = question_sub.add_parser("add")
    question_add.add_argument("rubric", type=Path)
    question_add.add_argument("name")
    question_add.add_argument("--text", required=True)
    question_add.add_argument("--kind", choices=["yes_no", "linear_scale", "checkbox", "multiple_choice"], required=True)
    question_add.add_argument("--option", action="append", default=[], help="Option as label=value. Repeat for checkbox or multiple_choice.")
    question_add.add_argument("--min-value", type=int)
    question_add.add_argument("--max-value", type=int)
    question_add.add_argument("--label", action="append", default=[], help="Scale label as value=label. Repeat as needed.")
    question_add.add_argument("--example", action="append", default=[], help="Calibration example as answer=score or answer=score::rationale.")

    criterion = sub.add_parser("criterion")
    criterion_sub = criterion.add_subparsers(dest="criterion_command", required=True)
    criterion_example = criterion_sub.add_parser("example")
    criterion_example_sub = criterion_example.add_subparsers(dest="criterion_example_command", required=True)
    criterion_example_add = criterion_example_sub.add_parser("add")
    criterion_example_add.add_argument("rubric", type=Path)
    criterion_example_add.add_argument("question_name")
    criterion_example_add.add_argument("--answer", required=True)
    criterion_example_add.add_argument("--score", type=float, required=True)
    criterion_example_add.add_argument("--rationale")

    threshold = sub.add_parser("threshold")
    threshold_sub = threshold.add_subparsers(dest="threshold_command", required=True)
    threshold_add = threshold_sub.add_parser("add")
    threshold_add.add_argument("rubric", type=Path)
    threshold_add.add_argument("label")
    threshold_add.add_argument("--minimum-score", type=float, required=True)

    scorecard = sub.add_parser("scorecard")
    scorecard_sub = scorecard.add_subparsers(dest="scorecard_command", required=True)
    scorecard_create = scorecard_sub.add_parser("create")
    scorecard_create.add_argument("rubric", type=Path)
    scorecard_create.add_argument("--output", "-o", type=Path, default=Path("scorecard.json"))
    scorecard_create.add_argument("--intercept", type=int, default=0)
    scorecard_create.add_argument("--weight", action="append", default=[], help="Manual question weight as question=points.")
    scorecard_create.add_argument("--point", action="append", default=[], help="Manual answer points as question.answer=points. Repeat for multiple-choice or checkbox options.")

    draft = sub.add_parser("draft")
    draft.add_argument("domain")
    draft.add_argument("--outcome", default="target")
    draft.add_argument("--output", "-o", type=Path, default=Path("rubric.json"))
    draft.add_argument("--humanize-output", type=Path)

    fit = sub.add_parser("fit")
    fit.add_argument("rubric", type=Path)
    fit.add_argument("training_csv", type=Path)
    fit.add_argument("--target", required=True)
    fit.add_argument("--output", "-o", type=Path, default=Path("scorecard.json"))
    fit.add_argument("--backend", choices=["auto", "imodels", "sklearn"], default="auto")
    fit.add_argument("--max-points", type=int, default=10)

    export = sub.add_parser("export-survey")
    export.add_argument("scorecard", type=Path)
    export.add_argument("--output", "-o", type=Path, default=Path("survey.ep"))
    export.add_argument("--format", choices=["ep", "spec", "edsl-py", "edsl-json"], default="ep")
    export.add_argument("--mode", choices=["scoring", "respondent"], default="scoring", help="For .ep export, scoring reads scenario fields; respondent asks rubric questions first.")

    export_scenarios = sub.add_parser("export-scenarios")
    export_scenarios.add_argument("scenarios", type=Path)
    export_scenarios.add_argument("--output", "-o", type=Path, default=Path("example_scenarios.ep"))

    export_job = sub.add_parser("export-job")
    export_job.add_argument("scorecard", type=Path)
    export_job.add_argument("scenarios", type=Path)
    export_job.add_argument("--output", "-o", type=Path, required=True)
    export_job.add_argument("--format", choices=["edsl-py", "edsl-json"], default="edsl-py")

    score = sub.add_parser("score")
    score.add_argument("scorecard", type=Path)
    score.add_argument("answers", type=Path)
    score.add_argument("--output", "-o", type=Path)

    present = sub.add_parser("present")
    present.add_argument("scorecard", type=Path)
    present.add_argument("--output", "-o", type=Path)

    visualize = sub.add_parser("visualize")
    visualize.add_argument("scorecard", type=Path)
    visualize.add_argument("training_csv", type=Path)
    visualize.add_argument("--output-dir", "-o", type=Path, default=Path("docs/assets/startup-investment"))

    example = sub.add_parser("example")
    example_sub = example.add_subparsers(dest="example_command", required=True)
    startup = example_sub.add_parser("startup-investment")
    startup.add_argument("--output-dir", "-o", type=Path, default=Path("examples/startup-investment"))
    startup.add_argument("--rows", type=int, default=240)
    startup.add_argument("--seed", type=int, default=7)

    docs = sub.add_parser("docs", help="Build the worked LaTeX manual")
    docs_sub = docs.add_subparsers(dest="docs_command", required=True)
    manual = docs_sub.add_parser("manual")
    manual.add_argument("--output-dir", "-o", type=Path, default=Path("build/manual"))
    manual.add_argument("--pdf", action="store_true", help="Compile with pdflatex")
    manual.add_argument("--without-fit", action="store_true", help="Run only dependency-free examples")

    sub.add_parser("version")
    configure = sub.add_parser("configure", help="Use a rubric as the current Urteil codebook.")
    configure.add_argument("rubric", type=Path)
    configure.add_argument("--fields", required=True, help="Comma-separated item columns shown to raters.")
    apply = sub.add_parser("apply", help="Score a saved label source without model inference.")
    apply.add_argument("scorecard", type=Path)
    apply.add_argument("--source", required=True)
    apply.add_argument("--output", type=Path)
    apply.add_argument("--replace-output", action="store_true")
    return parser


def register_cli(sub) -> None:
    parser = sub.add_parser("scoring", help="Rubrics, scorecards, fitted rules, and scoring saved labels.")
    configure_parser(parser)
    parser.set_defaults(func=command_scoring)


def command_scoring(args: argparse.Namespace) -> dict:
    from ..core import UrteilError
    from .integration import apply_source, configure_project, protect_paths

    try:
        if args.command == "configure":
            return configure_project(args)
        if args.command == "apply":
            return apply_source(args)
        protect_paths(args)
        data = dispatch(args)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise UrteilError("invalid_scoring_input", str(exc)) from exc
    except ImportError as exc:
        raise UrteilError("missing_scoring_dependency", str(exc),
                            hint="Install urteil[modeling] for fitting.") from exc
    return {"ok": True, "command": "scoring " + str(args.command), "data": data, "warnings": []}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = command_scoring(args)
        data = result.get("data", result)
        sys.stdout.write(json.dumps({"status": "ok", "data": data}, indent=2, sort_keys=True) + "\n")
        return 0
    except Exception as exc:
        sys.stdout.write(json.dumps({"status": "error", "error": {"message": str(exc)}}, indent=2) + "\n")
        return 1


def dispatch(args: argparse.Namespace) -> dict:
    if args.version or args.command == "version":
        return {"version": __version__}
    if args.command == "docs" and args.docs_command == "manual":
        from .manual import build_manual

        return build_manual(args.output_dir, pdf=args.pdf, with_fit=not args.without_fit)
    if args.command == "rubric" and args.rubric_command == "create":
        rubric = Rubric(domain=args.domain, outcome=args.outcome, questions=[], thresholds=[], notes=args.notes)
        write_json(args.output, rubric.to_dict())
        return {"rubric": str(args.output), "domain": rubric.domain, "outcome": rubric.outcome, "questions": 0}
    if args.command == "rubric" and args.rubric_command == "show":
        rubric = Rubric.from_dict(read_json(args.rubric))
        return rubric.to_dict()
    if args.command == "question" and args.question_command == "add":
        rubric = Rubric.from_dict(read_json(args.rubric))
        question = build_question(args)
        if any(existing.name == question.name for existing in rubric.questions):
            raise ValueError(f"question already exists: {question.name}")
        updated = Rubric(
            domain=rubric.domain,
            outcome=rubric.outcome,
            questions=[*rubric.questions, question],
            thresholds=rubric.thresholds,
            notes=rubric.notes,
        )
        write_json(args.rubric, updated.to_dict())
        return {"rubric": str(args.rubric), "question_count": len(updated.questions), "question": question.to_dict()}
    if args.command == "criterion" and args.criterion_command == "example" and args.criterion_example_command == "add":
        rubric = Rubric.from_dict(read_json(args.rubric))
        example = CriterionExample(coerce_option_value(args.answer), numeric_score(args.score), args.rationale)
        questions = []
        found = False
        for question in rubric.questions:
            if question.name == args.question_name:
                found = True
                question = QuestionSpec(
                    name=question.name,
                    text=question.text,
                    kind=question.kind,
                    options=question.options,
                    min_value=question.min_value,
                    max_value=question.max_value,
                    labels=question.labels,
                    examples=[*question.examples, example],
                )
            questions.append(question)
        if not found:
            raise ValueError(f"unknown question: {args.question_name}")
        updated = Rubric(
            domain=rubric.domain,
            outcome=rubric.outcome,
            questions=questions,
            thresholds=rubric.thresholds,
            notes=rubric.notes,
        )
        write_json(args.rubric, updated.to_dict())
        return {
            "rubric": str(args.rubric),
            "question": args.question_name,
            "example_count": len([q for q in questions if q.name == args.question_name][0].examples),
            "example": example.to_dict(),
        }
    if args.command == "threshold" and args.threshold_command == "add":
        rubric = Rubric.from_dict(read_json(args.rubric))
        threshold = Threshold(args.label, int(args.minimum_score) if args.minimum_score.is_integer() else args.minimum_score)
        updated = Rubric(
            domain=rubric.domain,
            outcome=rubric.outcome,
            questions=rubric.questions,
            thresholds=[*rubric.thresholds, threshold],
            notes=rubric.notes,
        )
        write_json(args.rubric, updated.to_dict())
        return {"rubric": str(args.rubric), "threshold_count": len(updated.thresholds), "threshold": threshold.to_dict()}
    if args.command == "scorecard" and args.scorecard_command == "create":
        rubric = Rubric.from_dict(read_json(args.rubric))
        weights = parse_weights(args.weight)
        answer_points = parse_points(args.point)
        unknown = {item.name for item in weights} | {item.question for item in answer_points}
        known = {question.name for question in rubric.questions}
        missing = sorted(unknown - known)
        if missing:
            raise ValueError("unknown question(s): " + ", ".join(missing))
        scorecard = Scorecard(
            rubric=rubric,
            weights=weights,
            thresholds=rubric.thresholds,
            answer_points=answer_points,
            intercept=args.intercept,
            backend="manual",
            metrics={"manual_weights": len(weights), "manual_answer_point_maps": len(answer_points)},
        )
        write_json(args.output, scorecard.to_dict())
        return {"scorecard": str(args.output), "weights": len(weights), "answer_point_maps": len(answer_points)}
    if args.command == "draft":
        rubric = Rubric.draft(args.domain, args.outcome)
        write_json(args.output, rubric.to_dict())
        data = {"rubric": str(args.output)}
        if args.humanize_output:
            write_json(args.humanize_output, rubric_to_creator_payload(rubric))
            data["humanize_survey"] = str(args.humanize_output)
        return data
    if args.command == "fit":
        rubric = Rubric.from_dict(read_json(args.rubric))
        scorecard = fit_scorecard(
            rubric,
            args.training_csv,
            target=args.target,
            backend=args.backend,
            max_points=args.max_points,
        )
        write_json(args.output, scorecard.to_dict())
        return {"scorecard": str(args.output), "backend": scorecard.backend, "metrics": scorecard.metrics}
    if args.command == "export-survey":
        scorecard = Scorecard.from_dict(read_json(args.scorecard))
        if args.format == "spec":
            write_json(args.output, survey_spec(scorecard))
        elif args.format == "ep":
            from .export import build_edsl_survey

            build_edsl_survey(scorecard, mode=args.mode).git.save(str(args.output), message="Export scoring survey")
        elif args.format == "edsl-json":
            write_json(args.output, edsl_json(scorecard))
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(edsl_python(scorecard), encoding="utf-8")
        return {"survey": str(args.output), "format": args.format}
    if args.command == "export-scenarios":
        from edsl import ScenarioList

        ScenarioList.from_dict(edsl_scenarios_ep(args.scenarios)).git.save(str(args.output), message="Export scoring scenarios")
        return {"scenarios": str(args.output), "source": str(args.scenarios), "format": "ep"}
    if args.command == "export-job":
        scorecard = Scorecard.from_dict(read_json(args.scorecard))
        if args.format == "edsl-json":
            write_json(args.output, edsl_scoring_job_json(scorecard, str(args.scenarios)))
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(edsl_scoring_job_python(scorecard, str(args.scenarios)), encoding="utf-8")
        return {"job": str(args.output), "format": args.format, "scenarios": str(args.scenarios)}
    if args.command == "score":
        scorecard = Scorecard.from_dict(read_json(args.scorecard))
        answers = read_json(args.answers)
        data = {"score": score_answers(scorecard, answers), "classification": classify(scorecard, answers)}
        if args.output:
            write_json(args.output, data)
            data["output"] = str(args.output)
        return data
    if args.command == "present":
        scorecard = Scorecard.from_dict(read_json(args.scorecard))
        markdown = scoring_rule_markdown(scorecard)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(markdown, encoding="utf-8")
            return {"report": str(args.output)}
        return {"markdown": markdown}
    if args.command == "visualize":
        scorecard = Scorecard.from_dict(read_json(args.scorecard))
        return write_visualizations(scorecard, args.training_csv, args.output_dir)
    if args.command == "example" and args.example_command == "startup-investment":
        return write_startup_example(args.output_dir, rows=args.rows, seed=args.seed)
    raise ValueError("missing command")


def build_question(args: argparse.Namespace) -> QuestionSpec:
    options = parse_options(args.option)
    labels = parse_labels(args.label)
    examples = parse_examples(args.example)
    if args.kind == "yes_no" and not options:
        options = [OptionSpec("No", 0), OptionSpec("Yes", 1)]
    if args.kind == "linear_scale":
        min_value = 0 if args.min_value is None else args.min_value
        max_value = 4 if args.max_value is None else args.max_value
        if min_value > max_value:
            raise ValueError("--min-value cannot exceed --max-value")
        return QuestionSpec(
            name=args.name,
            text=args.text,
            kind=args.kind,
            min_value=min_value,
            max_value=max_value,
            labels=labels,
            examples=examples,
        )
    if args.kind in {"checkbox", "multiple_choice"} and not options:
        raise ValueError(f"{args.kind} questions require at least one --option label=value")
    return QuestionSpec(name=args.name, text=args.text, kind=args.kind, options=options, examples=examples)


def parse_options(values: list[str]) -> list[OptionSpec]:
    options = []
    for value in values:
        label, raw = split_assignment(value, "--option")
        options.append(OptionSpec(label, coerce_option_value(raw)))
    return options


def parse_labels(values: list[str]) -> dict[int, str]:
    labels = {}
    for value in values:
        raw_key, label = split_assignment(value, "--label")
        labels[int(raw_key)] = label
    return labels


def parse_examples(values: list[str]) -> list[CriterionExample]:
    examples = []
    for value in values:
        assignment, sep, rationale = value.partition("::")
        raw_answer, raw_score = split_assignment(assignment, "--example")
        examples.append(
            CriterionExample(
                answer=coerce_option_value(raw_answer),
                score=numeric_score(float(raw_score)),
                rationale=rationale if sep else None,
            )
        )
    return examples


def parse_weights(values: list[str]) -> list[FeatureWeight]:
    weights = []
    for value in values:
        name, raw_weight = split_assignment(value, "--weight")
        weights.append(FeatureWeight(name=name, weight=int(float(raw_weight))))
    return weights


def parse_points(values: list[str]) -> list[AnswerPoints]:
    grouped: dict[str, dict[str, int | float]] = {}
    for value in values:
        left, raw_points = split_assignment(value, "--point")
        if "." not in left:
            raise ValueError(f"--point expects question.answer=points, got {value!r}")
        question, raw_answer = left.split(".", 1)
        grouped.setdefault(question, {})[str(coerce_option_value(raw_answer))] = numeric_score(float(raw_points))
    return [AnswerPoints(question=question, points=points) for question, points in grouped.items()]


def split_assignment(value: str, flag: str) -> tuple[str, str]:
    if "=" not in value:
        raise ValueError(f"{flag} expects key=value, got {value!r}")
    left, right = value.split("=", 1)
    if not left or not right:
        raise ValueError(f"{flag} expects non-empty key=value, got {value!r}")
    return left, right


def coerce_option_value(value: str) -> int | float | str:
    try:
        return int(value)
    except ValueError:
        try:
            return float(value)
        except ValueError:
            return value


def numeric_score(value: float) -> int | float:
    return int(value) if value.is_integer() else value


if __name__ == "__main__":
    raise SystemExit(main())
