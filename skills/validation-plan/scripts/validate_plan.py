import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from plan_markdown import render_markdown
from plan_outcome_checks import (
    validate_actions_and_gaps,
    validate_hypotheses,
    validate_verdict_rules,
)
from plan_primitives import (
    add_error,
    describe_numeric_rules,
    evaluate_numeric_verdict,
    has_placeholder,
    is_finite_number,
    is_nonempty_str,
    parse_iso_date,
    valid_timezone,
)
from plan_scope_checks import (
    validate_decision_and_facts,
    validate_evidence_and_metrics,
    validate_header_and_candidates,
)


def validate_deadline(plan, eval_date, errors):
    deadline = plan.get("deadline")
    if not isinstance(deadline, dict):
        add_error(errors, "INVALID_DEADLINE", "deadline", "deadline must be an object.")
        return

    dead_date = parse_iso_date(deadline.get("date"))
    if dead_date is None:
        add_error(errors, "INVALID_DEADLINE", "deadline.date", "deadline.date must be valid YYYY-MM-DD.")
    elif eval_date is not None and dead_date < eval_date:
        add_error(
            errors,
            "INVALID_DEADLINE",
            "deadline.date",
            f"deadline.date ({dead_date}) cannot be earlier than evaluated_at ({eval_date}).",
        )
    if not valid_timezone(deadline.get("timezone")):
        add_error(
            errors,
            "INVALID_DEADLINE",
            "deadline.timezone",
            "deadline.timezone must be a valid case-sensitive IANA timezone or UTC/GMT fixed offset.",
        )
    if not is_nonempty_str(deadline.get("study_review_question")) or has_placeholder(deadline.get("study_review_question")):
        add_error(
            errors,
            "INVALID_DEADLINE",
            "deadline.study_review_question",
            "deadline.study_review_question is required for PDSA Study review.",
        )


def finalize_gates_and_self_check(plan, errors):
    error_codes = {e["code"] for e in errors}
    gate_results = {
        "falsifiable": not bool(error_codes & {"MISSING_HYPOTHESES", "VAGUE_OR_OUTPUT_HYPOTHESIS"}),
        "metric_four_parts": not bool(
            error_codes
            & {
                "METRIC_FOUR_PARTS_INCOMPLETE",
                "MISSING_GUARDRAIL",
                "UNPROVEN_MEASURED_BASELINE",
                "CONFLICTING_BASELINE_STATUS",
                "UNKNOWN_METRIC_SOURCE_REF",
            }
        ),
        "three_outcomes_complete": not bool(
            error_codes
            & {
                "MISSING_OUTCOME_BRANCH",
                "DUPLICATE_VERDICT_RULE",
                "QUANTITATIVE_RULE_IN_QUALITATIVE_MODE",
                "VERDICT_THRESHOLD_OVERLAP",
                "VERDICT_THRESHOLD_GAP",
            }
        ),
        "failure_action_credible": not bool(
            error_codes & {"MISSING_OUTCOME_ACTION", "HOLLOW_FAILURE_ACTION", "UNPROVEN_OWNER_SIGNOFF"}
        ),
    }

    self_check = plan.get("self_check")
    if not isinstance(self_check, dict):
        add_error(errors, "MISSING_SELF_CHECK", "self_check", "self_check must be an object.")
    else:
        notes = self_check.get("notes")
        if not isinstance(notes, dict):
            add_error(errors, "MISSING_SELF_CHECK", "self_check.notes", "self_check.notes must be an object.")
            notes = {}
        for gkey, gate_ok in gate_results.items():
            val = self_check.get(gkey)
            if not isinstance(val, bool):
                add_error(errors, "MISSING_SELF_CHECK", f"self_check.{gkey}", f"self_check.{gkey} must be boolean.")
            elif val is True and not gate_ok:
                add_error(
                    errors,
                    "SELF_CHECK_MISMATCH",
                    f"self_check.{gkey}",
                    f"self_check.{gkey} claims true while mechanical check failed.",
                )
            elif val is False:
                add_error(
                    errors,
                    "SELF_CHECK_UNRESOLVED",
                    f"self_check.{gkey}",
                    f"self_check.{gkey} is false; resolve before delivery.",
                )
            if not is_nonempty_str(notes.get(gkey)) or has_placeholder(notes.get(gkey)):
                add_error(
                    errors,
                    "MISSING_SELF_CHECK",
                    f"self_check.notes.{gkey}",
                    f"self_check.notes.{gkey} requires concrete reasoning.",
                )

    return gate_results


def validate_plan(plan):
    errors = []
    warnings = []

    if not isinstance(plan, dict):
        add_error(errors, "SCHEMA_ERROR", "$", "Top-level plan must be a JSON object.")
        return {
            "valid": False,
            "owner_signoff_confirmed": False,
            "error_count": len(errors),
            "warning_count": 0,
            "gates": {
                "falsifiable": False,
                "metric_four_parts": False,
                "three_outcomes_complete": False,
                "failure_action_credible": False,
            },
            "errors": errors,
            "warnings": warnings,
        }

    eval_date, _, work_source = validate_header_and_candidates(plan, errors)
    validate_decision_and_facts(plan, work_source, errors)
    evidence, primary_source_is_gap, guardrail_ids = validate_evidence_and_metrics(plan, errors)
    validate_hypotheses(plan, guardrail_ids, errors)
    validate_verdict_rules(plan, errors)
    owner_confirm_status = validate_actions_and_gaps(plan, evidence, primary_source_is_gap, errors, warnings)
    validate_deadline(plan, eval_date, errors)
    gate_results = finalize_gates_and_self_check(plan, errors)

    return {
        "valid": len(errors) == 0,
        "owner_signoff_confirmed": owner_confirm_status == "confirmed",
        "error_count": len(errors),
        "warning_count": len(warnings),
        "gates": gate_results,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="validate_plan.py")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("plan_path")
    p_val.add_argument("--format", choices=("text", "json"), default="text")

    p_ren = sub.add_parser("render-md")
    p_ren.add_argument("plan_path")
    p_ren.add_argument("--output", default=None)

    p_eval = sub.add_parser("evaluate")
    p_eval.add_argument("plan_path")
    p_eval.add_argument("--value", type=float, required=True)
    sample_group = p_eval.add_mutually_exclusive_group(required=True)
    sample_group.add_argument("--sample-ok", dest="sample_ok", action="store_true")
    sample_group.add_argument("--sample-fail", dest="sample_ok", action="store_false")
    p_eval.add_argument("--guardrail-breached", action="store_true", default=False)

    args = parser.parse_args(argv)
    path = Path(args.plan_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        err = {
            "valid": False,
            "error_count": 1,
            "warning_count": 0,
            "errors": [{"code": "READ_ERROR", "field": "$", "message": str(exc)}],
            "warnings": [],
        }
        if args.command == "validate" and args.format == "json":
            print(json.dumps(err, ensure_ascii=False, indent=2, allow_nan=False))
        else:
            print(f"READ_ERROR: {exc}", file=sys.stderr)
        return 1

    result = validate_plan(data)
    if args.command == "validate":
        if args.format == "json":
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        else:
            status = "PASS" if result["valid"] else "FAIL"
            print(f"Validation: {status} (errors={result['error_count']}, warnings={result['warning_count']})")
            for item in result["errors"]:
                print(f"  [ERROR] {item['code']} ({item['field']}): {item['message']}")
            for item in result["warnings"]:
                print(f"  [WARN]  {item['code']} ({item['field']}): {item['message']}")
        return 0 if result["valid"] else 1

    if not result["valid"]:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), file=sys.stderr)
        return 1

    if args.command == "evaluate":
        nth = data["verdict_rules"].get("numeric_thresholds")
        if not isinstance(nth, dict):
            print("EVALUATE_ERROR: plan has no numeric_thresholds.", file=sys.stderr)
            return 1
        if not is_finite_number(args.value):
            print("EVALUATE_ERROR: --value must be a finite number.", file=sys.stderr)
            return 1
        outcome = evaluate_numeric_verdict(
            nth,
            args.value,
            sample_ok=args.sample_ok,
            guardrail_breached=args.guardrail_breached,
        )
        out = {
            "outcome": outcome,
            "observed_value": args.value,
            "unit": nth["unit"],
            "sample_ok": args.sample_ok,
            "guardrail_breached": args.guardrail_breached,
            "action": data["actions_by_outcome"][outcome],
        }
        print(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False))
        return 0

    rendered = render_markdown(data)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
