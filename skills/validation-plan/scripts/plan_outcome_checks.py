from plan_primitives import (
    ALLOWED_DIRECTIONS,
    ALLOWED_EVAL_TYPES,
    ALLOWED_OWNER_CONFIRM,
    CONCRETE_SIGNAL_PATTERN,
    HOLLOW_FAILURE_PATTERNS,
    INSTRUMENTATION_PATTERNS,
    OUTPUT_AS_OUTCOME_PATTERNS,
    QUANTITATIVE_THRESHOLD_PATTERN,
    STOP_OR_PIVOT_PATTERNS,
    VAGUE_CLAIM_PATTERNS,
    add_error,
    format_num,
    has_placeholder,
    in_allowed,
    is_finite_number,
    is_nonempty_str,
    strip_negated_stop_phrases,
    valid_id,
)


def validate_hypotheses(plan, guardrail_ids, errors):
    hypotheses = plan.get("hypotheses")
    valid_metric_refs = {"primary"} | guardrail_ids
    seen_hyp_ids = set()
    if not isinstance(hypotheses, list) or len(hypotheses) == 0:
        add_error(errors, "MISSING_HYPOTHESES", "hypotheses", "At least one hypothesis is required.")
        return

    for idx, hyp in enumerate(hypotheses):
        hprefix = f"hypotheses[{idx}]"
        if not isinstance(hyp, dict):
            add_error(errors, "MISSING_HYPOTHESES", hprefix, "Hypothesis must be an object.")
            continue
        hid = hyp.get("id")
        if not valid_id(hid):
            add_error(errors, "INVALID_ID", f"{hprefix}.id", "Hypothesis id must match ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$.")
        elif hid in seen_hyp_ids:
            add_error(errors, "INVALID_ID", f"{hprefix}.id", f"Duplicate hypothesis id '{hid}'.")
        else:
            seen_hyp_ids.add(hid)
        for req in ("claim", "falsified_when", "priority_reason", "metric_ref"):
            if not is_nonempty_str(hyp.get(req)) or has_placeholder(hyp.get(req)):
                add_error(
                    errors,
                    "MISSING_HYPOTHESES",
                    f"{hprefix}.{req}",
                    f"Missing or placeholder value in {hprefix}.{req}.",
                )
        mref = hyp.get("metric_ref")
        if is_nonempty_str(mref) and mref not in valid_metric_refs:
            add_error(
                errors,
                "MISSING_HYPOTHESES",
                f"{hprefix}.metric_ref",
                f"metric_ref '{mref}' must be 'primary' or a declared guardrail id ({sorted(guardrail_ids)}).",
            )
        claim = hyp.get("claim")
        falsified = hyp.get("falsified_when")
        if is_nonempty_str(claim) and any(p.search(claim.strip()) for p in OUTPUT_AS_OUTCOME_PATTERNS):
            add_error(
                errors,
                "VAGUE_OR_OUTPUT_HYPOTHESIS",
                f"{hprefix}.claim",
                "Hypothesis treats shipping/delivery output as validation success.",
            )
        if is_nonempty_str(falsified) and not CONCRETE_SIGNAL_PATTERN.search(falsified):
            add_error(
                errors,
                "VAGUE_OR_OUTPUT_HYPOTHESIS",
                f"{hprefix}.falsified_when",
                "falsified_when must state a concrete numeric threshold or observable refutation signal.",
            )
        if is_nonempty_str(claim) and any(p.search(claim) for p in VAGUE_CLAIM_PATTERNS):
            if not CONCRETE_SIGNAL_PATTERN.search(claim):
                add_error(
                    errors,
                    "VAGUE_OR_OUTPUT_HYPOTHESIS",
                    f"{hprefix}.claim",
                    "Claim uses vague buzzwords without measurable directional or numeric prediction.",
                )


def validate_verdict_rules(plan, errors):
    verdict = plan.get("verdict_rules")
    if not isinstance(verdict, dict):
        add_error(errors, "MISSING_OUTCOME_BRANCH", "verdict_rules", "verdict_rules must be an object.")
        return

    eval_type = verdict.get("evaluation_type")
    if not in_allowed(eval_type, ALLOWED_EVAL_TYPES):
        add_error(
            errors,
            "SCHEMA_ERROR",
            "verdict_rules.evaluation_type",
            f"evaluation_type must be one of {sorted(ALLOWED_EVAL_TYPES)}.",
        )
    inc = verdict.get("inconclusive")
    if not isinstance(inc, dict):
        add_error(errors, "MISSING_OUTCOME_BRANCH", "verdict_rules.inconclusive", "inconclusive object is required.")
    else:
        msr = inc.get("min_sample_rule")
        if not is_nonempty_str(msr) or has_placeholder(msr) or not CONCRETE_SIGNAL_PATTERN.search(msr):
            add_error(
                errors,
                "MISSING_OUTCOME_BRANCH",
                "verdict_rules.inconclusive.min_sample_rule",
                "inconclusive.min_sample_rule must specify a concrete numeric or coverage threshold.",
            )

    nth = verdict.get("numeric_thresholds")
    if eval_type == "quantitative":
        for forbidden in ("success", "failure"):
            bobj = verdict.get(forbidden)
            if isinstance(bobj, dict) and bobj.get("condition") not in (None, ""):
                add_error(
                    errors,
                    "DUPLICATE_VERDICT_RULE",
                    f"verdict_rules.{forbidden}.condition",
                    "Quantitative mode derives verdict rules solely from numeric_thresholds; omit hand-written condition.",
                )
        if isinstance(inc, dict) and inc.get("condition") not in (None, ""):
            add_error(
                errors,
                "DUPLICATE_VERDICT_RULE",
                "verdict_rules.inconclusive.condition",
                "Quantitative mode derives inconclusive rules solely from min_sample_rule and numeric_thresholds; omit hand-written condition.",
            )
        if not isinstance(nth, dict):
            add_error(
                errors,
                "MISSING_OUTCOME_BRANCH",
                "verdict_rules.numeric_thresholds",
                "Quantitative plans must supply numeric_thresholds as the sole executable verdict source.",
            )
        else:
            direction = nth.get("direction")
            unit = nth.get("unit")
            if not in_allowed(direction, ALLOWED_DIRECTIONS):
                add_error(
                    errors,
                    "SCHEMA_ERROR",
                    "verdict_rules.numeric_thresholds.direction",
                    f"direction must be one of {sorted(ALLOWED_DIRECTIONS)}.",
                )
            if not is_nonempty_str(unit) or has_placeholder(unit):
                add_error(errors, "SCHEMA_ERROR", "verdict_rules.numeric_thresholds.unit", "unit is required.")
            gray_flag = inc.get("gray_zone_covered") if isinstance(inc, dict) else False
            if direction == "higher_is_better":
                smin = nth.get("success_min")
                fmax = nth.get("failure_max")
                if not is_finite_number(smin) or not is_finite_number(fmax):
                    add_error(
                        errors,
                        "SCHEMA_ERROR",
                        "verdict_rules.numeric_thresholds",
                        "higher_is_better requires finite numeric success_min and failure_max.",
                    )
                elif float(fmax) > float(smin):
                    add_error(
                        errors,
                        "VERDICT_THRESHOLD_OVERLAP",
                        "verdict_rules.numeric_thresholds",
                        f"failure_max ({fmax}) exceeds success_min ({smin}).",
                    )
                elif float(fmax) < float(smin) and gray_flag is not True:
                    add_error(
                        errors,
                        "VERDICT_THRESHOLD_GAP",
                        "verdict_rules.inconclusive.gray_zone_covered",
                        f"Gray zone ({format_num(fmax)}, {format_num(smin)}) requires gray_zone_covered=true.",
                    )
            elif direction == "lower_is_better":
                smax = nth.get("success_max")
                fmin = nth.get("failure_min")
                if not is_finite_number(smax) or not is_finite_number(fmin):
                    add_error(
                        errors,
                        "SCHEMA_ERROR",
                        "verdict_rules.numeric_thresholds",
                        "lower_is_better requires finite numeric success_max and failure_min.",
                    )
                elif float(smax) > float(fmin):
                    add_error(
                        errors,
                        "VERDICT_THRESHOLD_OVERLAP",
                        "verdict_rules.numeric_thresholds",
                        f"success_max ({smax}) exceeds failure_min ({fmin}).",
                    )
                elif float(smax) < float(fmin) and gray_flag is not True:
                    add_error(
                        errors,
                        "VERDICT_THRESHOLD_GAP",
                        "verdict_rules.inconclusive.gray_zone_covered",
                        f"Gray zone ({format_num(smax)}, {format_num(fmin)}) requires gray_zone_covered=true.",
                    )
    elif eval_type == "qualitative":
        if nth is not None:
            add_error(
                errors,
                "DUPLICATE_VERDICT_RULE",
                "verdict_rules.numeric_thresholds",
                "Qualitative mode must omit numeric_thresholds.",
            )
        for branch in ("success", "failure", "inconclusive"):
            bobj = verdict.get(branch)
            cond = bobj.get("condition") if isinstance(bobj, dict) else None
            if not is_nonempty_str(cond) or has_placeholder(cond):
                add_error(
                    errors,
                    "MISSING_OUTCOME_BRANCH",
                    f"verdict_rules.{branch}.condition",
                    f"Qualitative mode requires non-placeholder condition for '{branch}'.",
                )
            elif branch in {"success", "failure"} and QUANTITATIVE_THRESHOLD_PATTERN.search(cond):
                add_error(
                    errors,
                    "QUANTITATIVE_RULE_IN_QUALITATIVE_MODE",
                    f"verdict_rules.{branch}.condition",
                    "Numeric threshold comparator found in qualitative condition; use evaluation_type='quantitative' with numeric_thresholds.",
                )


def validate_actions_and_gaps(plan, evidence, primary_source_is_gap, errors, warnings):
    actions = plan.get("actions_by_outcome")
    owner_confirm_status = None
    if not isinstance(actions, dict):
        add_error(errors, "MISSING_OUTCOME_ACTION", "actions_by_outcome", "actions_by_outcome must be an object.")
    else:
        for branch in ("success", "failure", "inconclusive"):
            aobj = actions.get(branch)
            if not isinstance(aobj, dict):
                add_error(
                    errors,
                    "MISSING_OUTCOME_ACTION",
                    f"actions_by_outcome.{branch}",
                    f"Missing action object for '{branch}'.",
                )
                continue
            for req in ("action", "actor", "trigger_timing"):
                if not is_nonempty_str(aobj.get(req)) or has_placeholder(aobj.get(req)):
                    add_error(
                        errors,
                        "MISSING_OUTCOME_ACTION",
                        f"actions_by_outcome.{branch}.{req}",
                        f"Missing or placeholder value in actions_by_outcome.{branch}.{req}.",
                    )
        fail_act = actions.get("failure")
        if isinstance(fail_act, dict):
            wec = fail_act.get("will_execute_check")
            if not isinstance(wec, dict):
                add_error(
                    errors,
                    "HOLLOW_FAILURE_ACTION",
                    "actions_by_outcome.failure.will_execute_check",
                    "Failure action requires will_execute_check object.",
                )
            else:
                for req in ("sunk_cost_or_resistance", "concrete_stop_or_pivot", "reallocated_to"):
                    if not is_nonempty_str(wec.get(req)) or has_placeholder(wec.get(req)):
                        add_error(
                            errors,
                            "HOLLOW_FAILURE_ACTION",
                            f"actions_by_outcome.failure.will_execute_check.{req}",
                            f"Missing or placeholder value in will_execute_check.{req}.",
                        )
                ocs = wec.get("owner_confirmation_status")
                oce = wec.get("owner_confirmation_evidence")
                if not in_allowed(ocs, ALLOWED_OWNER_CONFIRM):
                    add_error(
                        errors,
                        "HOLLOW_FAILURE_ACTION",
                        "actions_by_outcome.failure.will_execute_check.owner_confirmation_status",
                        f"owner_confirmation_status must be one of {sorted(ALLOWED_OWNER_CONFIRM)}.",
                    )
                else:
                    owner_confirm_status = ocs
                    if ocs == "confirmed":
                        if not is_nonempty_str(oce) or has_placeholder(oce):
                            add_error(
                                errors,
                                "UNPROVEN_OWNER_SIGNOFF",
                                "actions_by_outcome.failure.will_execute_check.owner_confirmation_evidence",
                                "owner_confirmation_status='confirmed' requires non-placeholder owner_confirmation_evidence.",
                            )
                    else:
                        if oce not in (None, ""):
                            add_error(
                                errors,
                                "UNPROVEN_OWNER_SIGNOFF",
                                "actions_by_outcome.failure.will_execute_check.owner_confirmation_evidence",
                                "owner_confirmation_status='pending_owner' must omit owner_confirmation_evidence.",
                            )
                        warnings.append(
                            {
                                "code": "OWNER_SIGNOFF_PENDING",
                                "field": "actions_by_outcome.failure.will_execute_check.owner_confirmation_status",
                                "message": "Failure stop-action has not yet been confirmed by owner_role.",
                            }
                        )
            act_text = fail_act.get("action") if is_nonempty_str(fail_act.get("action")) else ""
            stop_text = wec.get("concrete_stop_or_pivot") if isinstance(wec, dict) and is_nonempty_str(wec.get("concrete_stop_or_pivot")) else ""
            cleaned_act = strip_negated_stop_phrases(act_text)
            cleaned_stop = strip_negated_stop_phrases(stop_text)
            has_hollow = any(p.search(act_text) for p in HOLLOW_FAILURE_PATTERNS)
            has_stop_in_act = any(p.search(cleaned_act) for p in STOP_OR_PIVOT_PATTERNS)
            has_stop_in_wec = any(p.search(cleaned_stop) for p in STOP_OR_PIVOT_PATTERNS)
            if act_text and not has_stop_in_act:
                add_error(
                    errors,
                    "HOLLOW_FAILURE_ACTION",
                    "actions_by_outcome.failure.action",
                    "Failure action must contain an unnegated stop, cancel, freeze, rollback, or resource pivot verb.",
                )
            elif stop_text and not has_stop_in_wec:
                add_error(
                    errors,
                    "HOLLOW_FAILURE_ACTION",
                    "actions_by_outcome.failure.will_execute_check.concrete_stop_or_pivot",
                    "concrete_stop_or_pivot must state an unnegated concrete stop or pivot.",
                )
            elif has_hollow and not (has_stop_in_act and has_stop_in_wec):
                add_error(
                    errors,
                    "HOLLOW_FAILURE_ACTION",
                    "actions_by_outcome.failure.action",
                    "Failure action uses hollow wording without concrete stop or pivot.",
                )

    if primary_source_is_gap:
        gate_text = evidence.get("instrumentation_gate") if isinstance(evidence, dict) and is_nonempty_str(evidence.get("instrumentation_gate")) else ""
        inc_action_text = (
            actions.get("inconclusive", {}).get("action", "")
            if isinstance(actions, dict) and isinstance(actions.get("inconclusive"), dict) and is_nonempty_str(actions.get("inconclusive", {}).get("action"))
            else ""
        )
        gate_valid = bool(gate_text) and not has_placeholder(gate_text) and bool(INSTRUMENTATION_PATTERNS[0].search(gate_text))
        inc_valid = bool(inc_action_text) and bool(INSTRUMENTATION_PATTERNS[0].search(inc_action_text))
        if not (gate_valid and inc_valid):
            add_error(
                errors,
                "UNMEASURABLE_PRIMARY_SOURCE",
                "evidence_plan.instrumentation_gate",
                "Primary metric source has status='gap'; both instrumentation_gate and actions_by_outcome.inconclusive.action must gate on completing instrumentation/telemetry first.",
            )

    return owner_confirm_status
