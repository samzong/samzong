from plan_primitives import (
    ALLOWED_BASELINE_STATUS,
    ALLOWED_CATEGORIES,
    ALLOWED_DOORS,
    ALLOWED_LEVELS,
    ALLOWED_METHODS,
    ALLOWED_MODES,
    ALLOWED_SOURCE_STATUS,
    ALLOWED_WORK_SOURCES,
    CONCRETE_SIGNAL_PATTERN,
    DISMISSIVE_BIAS_PATTERNS,
    add_error,
    check_metric_four_parts,
    has_placeholder,
    in_allowed,
    is_finite_number,
    is_nonempty_str,
    parse_evaluated_at_date,
    valid_id,
)

REQUIRED_TOP_FIELDS = [
    "project",
    "evaluated_at",
    "mode",
    "work_item_source",
    "decision",
    "verified_facts",
    "hypotheses",
    "evidence_plan",
    "metrics",
    "verdict_rules",
    "actions_by_outcome",
    "deadline",
    "self_check",
]


def validate_header_and_candidates(plan, errors):
    for key in REQUIRED_TOP_FIELDS:
        if key not in plan:
            add_error(errors, "SCHEMA_ERROR", key, f"Missing required top-level field '{key}'.")

    if not is_nonempty_str(plan.get("project")) or has_placeholder(plan.get("project")):
        add_error(errors, "SCHEMA_ERROR", "project", "Field 'project' must be a non-empty string.")
    eval_date = parse_evaluated_at_date(plan.get("evaluated_at"))
    if eval_date is None:
        add_error(
            errors,
            "SCHEMA_ERROR",
            "evaluated_at",
            "Field 'evaluated_at' must be YYYY-MM-DD or timezone-aware ISO-8601 timestamp.",
        )
    mode = plan.get("mode")
    if not in_allowed(mode, ALLOWED_MODES):
        add_error(errors, "SCHEMA_ERROR", "mode", f"Field 'mode' must be one of {sorted(ALLOWED_MODES)}.")

    work_source = plan.get("work_item_source")
    if not in_allowed(work_source, ALLOWED_WORK_SOURCES):
        add_error(
            errors,
            "SCHEMA_ERROR",
            "work_item_source",
            f"Field 'work_item_source' must be one of {sorted(ALLOWED_WORK_SOURCES)}.",
        )
    elif work_source in {"course_card", "practice_card"}:
        if not is_nonempty_str(plan.get("card_reference")) or has_placeholder(plan.get("card_reference")):
            add_error(
                errors,
                "MISSING_CARD_REFERENCE",
                "card_reference",
                "course_card and practice_card require non-empty card_reference.",
            )

    candidates = plan.get("candidates")
    if mode == "project_scan" or candidates is not None:
        if not isinstance(candidates, list) or len(candidates) == 0:
            add_error(errors, "NO_SELECTED_WORK_ITEM", "candidates", "candidates must be a non-empty list.")
        else:
            selected_items = []
            seen_cand_ids = set()
            for idx, item in enumerate(candidates):
                cprefix = f"candidates[{idx}]"
                if not isinstance(item, dict):
                    add_error(errors, "SCHEMA_ERROR", cprefix, "Candidate must be an object.")
                    continue
                cid = item.get("id")
                if not valid_id(cid):
                    add_error(errors, "INVALID_ID", f"{cprefix}.id", "Candidate id must match ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$.")
                elif cid in seen_cand_ids:
                    add_error(errors, "INVALID_ID", f"{cprefix}.id", f"Duplicate candidate id '{cid}'.")
                else:
                    seen_cand_ids.add(cid)
                for req in ("title", "rationale"):
                    if not is_nonempty_str(item.get(req)) or has_placeholder(item.get(req)):
                        add_error(errors, "SCHEMA_ERROR", f"{cprefix}.{req}", f"Missing or placeholder '{req}'.")
                if not in_allowed(item.get("category"), ALLOWED_CATEGORIES):
                    add_error(
                        errors,
                        "SCHEMA_ERROR",
                        f"{cprefix}.category",
                        f"Category must be one of {sorted(ALLOWED_CATEGORIES)}.",
                    )
                if not isinstance(item.get("decision_open"), bool):
                    add_error(errors, "SCHEMA_ERROR", f"{cprefix}.decision_open", "Must be boolean.")
                if not in_allowed(item.get("impact_level"), ALLOWED_LEVELS):
                    add_error(errors, "SCHEMA_ERROR", f"{cprefix}.impact_level", "Must be high/medium/low.")
                if not in_allowed(item.get("evidence_weakness"), ALLOWED_LEVELS):
                    add_error(errors, "SCHEMA_ERROR", f"{cprefix}.evidence_weakness", "Must be high/medium/low.")
                if not isinstance(item.get("selected"), bool):
                    add_error(errors, "SCHEMA_ERROR", f"{cprefix}.selected", "Must be boolean.")
                elif item.get("selected"):
                    selected_items.append((idx, item))
            if len(selected_items) == 0:
                add_error(errors, "NO_SELECTED_WORK_ITEM", "candidates", "Exactly one candidate must have selected=true.")
            elif len(selected_items) > 1:
                add_error(
                    errors,
                    "MULTIPLE_SELECTED_WORK_ITEMS",
                    "candidates",
                    f"Expected 1 selected candidate, found {len(selected_items)}.",
                )
            else:
                sel_idx, sel_item = selected_items[0]
                if sel_item.get("decision_open") is False:
                    add_error(
                        errors,
                        "CLOSED_DECISION_SELECTED",
                        f"candidates[{sel_idx}]",
                        "Selected work item has decision_open=false.",
                    )
                if sel_item.get("category") == "engineering_ops":
                    add_error(
                        errors,
                        "EXCLUDED_CATEGORY_SELECTED",
                        f"candidates[{sel_idx}].category",
                        "engineering_ops is reserved for excluded non-hypothesis controls and cannot be selected.",
                    )

    return eval_date, mode, work_source


def validate_decision_and_facts(plan, work_source, errors):
    decision = plan.get("decision")
    if not isinstance(decision, dict):
        add_error(errors, "MISSING_DECISION_FIELDS", "decision", "Field 'decision' must be an object.")
    else:
        for req in ("statement", "owner_role", "reversal_cost"):
            if not is_nonempty_str(decision.get(req)) or has_placeholder(decision.get(req)):
                add_error(
                    errors,
                    "MISSING_DECISION_FIELDS",
                    f"decision.{req}",
                    f"Missing or placeholder value in decision.{req}.",
                )
        if not in_allowed(decision.get("door_type"), ALLOWED_DOORS):
            add_error(
                errors,
                "MISSING_DECISION_FIELDS",
                "decision.door_type",
                f"door_type must be one of {sorted(ALLOWED_DOORS)}.",
            )

    verified_facts = plan.get("verified_facts")
    if not isinstance(verified_facts, list):
        add_error(errors, "MISSING_VERIFIED_FACTS", "verified_facts", "verified_facts must be a list.")
    else:
        if work_source == "real_work" and len(verified_facts) == 0:
            add_error(
                errors,
                "MISSING_VERIFIED_FACTS",
                "verified_facts",
                "real_work plans require at least one sourced verified fact.",
            )
        for idx, entry in enumerate(verified_facts):
            if (
                not isinstance(entry, dict)
                or not is_nonempty_str(entry.get("fact"))
                or has_placeholder(entry.get("fact"))
                or not is_nonempty_str(entry.get("source"))
                or has_placeholder(entry.get("source"))
            ):
                add_error(
                    errors,
                    "MISSING_VERIFIED_FACTS",
                    f"verified_facts[{idx}]",
                    "Each verified fact requires non-placeholder 'fact' and 'source'.",
                )


def validate_evidence_and_metrics(plan, errors):
    evidence = plan.get("evidence_plan")
    source_status_by_id = {}
    if not isinstance(evidence, dict):
        add_error(errors, "MISSING_EVIDENCE_FIELDS", "evidence_plan", "evidence_plan must be an object.")
    else:
        if not in_allowed(evidence.get("method"), ALLOWED_METHODS):
            add_error(
                errors,
                "INVALID_EVIDENCE_METHOD",
                "evidence_plan.method",
                f"method must be one of {sorted(ALLOWED_METHODS)}.",
            )
        for req in ("why_this_method", "comparison_baseline"):
            if not is_nonempty_str(evidence.get(req)) or has_placeholder(evidence.get(req)):
                add_error(
                    errors,
                    "MISSING_EVIDENCE_FIELDS",
                    f"evidence_plan.{req}",
                    f"Missing or placeholder value in evidence_plan.{req}.",
                )
        bias = evidence.get("missing_population_bias")
        if (
            not is_nonempty_str(bias)
            or has_placeholder(bias)
            or len(bias.strip()) < 12
            or any(p.search(bias.strip()) for p in DISMISSIVE_BIAS_PATTERNS)
        ):
            add_error(
                errors,
                "MISSING_POPULATION_BIAS_CHECK",
                "evidence_plan.missing_population_bias",
                "Must explicitly analyze which missing, churned, or unattributed population could bias evidence.",
            )
        sources = evidence.get("data_sources")
        if not isinstance(sources, list) or len(sources) == 0:
            add_error(
                errors,
                "MISSING_EVIDENCE_FIELDS",
                "evidence_plan.data_sources",
                "At least one data source is required.",
            )
        else:
            for idx, src in enumerate(sources):
                sprefix = f"evidence_plan.data_sources[{idx}]"
                if not isinstance(src, dict):
                    add_error(errors, "MISSING_EVIDENCE_FIELDS", sprefix, "Data source must be an object.")
                    continue
                sid = src.get("id")
                if not valid_id(sid):
                    add_error(errors, "INVALID_ID", f"{sprefix}.id", "Data source id must match ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$.")
                elif sid in source_status_by_id:
                    add_error(errors, "INVALID_ID", f"{sprefix}.id", f"Duplicate data source id '{sid}'.")
                if (
                    not is_nonempty_str(src.get("name"))
                    or has_placeholder(src.get("name"))
                    or not is_nonempty_str(src.get("query_or_probe"))
                    or has_placeholder(src.get("query_or_probe"))
                ):
                    add_error(
                        errors,
                        "MISSING_EVIDENCE_FIELDS",
                        sprefix,
                        "Data source requires non-placeholder 'name' and 'query_or_probe'.",
                    )
                status = src.get("status")
                if not in_allowed(status, ALLOWED_SOURCE_STATUS):
                    add_error(
                        errors,
                        "MISSING_EVIDENCE_FIELDS",
                        f"{sprefix}.status",
                        f"status must be one of {sorted(ALLOWED_SOURCE_STATUS)}.",
                    )
                elif valid_id(sid) and sid not in source_status_by_id:
                    source_status_by_id[sid] = status

    metrics = plan.get("metrics")
    primary_source_is_gap = False
    guardrail_ids = set()
    if not isinstance(metrics, dict):
        add_error(errors, "METRIC_FOUR_PARTS_INCOMPLETE", "metrics", "metrics must be an object.")
    else:
        primary = metrics.get("primary")
        check_metric_four_parts(primary, "metrics.primary", errors)
        if isinstance(primary, dict):
            if not is_nonempty_str(primary.get("formula")) or has_placeholder(primary.get("formula")):
                add_error(
                    errors,
                    "METRIC_FOUR_PARTS_INCOMPLETE",
                    "metrics.primary.formula",
                    "Missing or placeholder value in metrics.primary.formula.",
                )
            src_ref = primary.get("source_ref")
            if not valid_id(src_ref):
                add_error(
                    errors,
                    "UNKNOWN_METRIC_SOURCE_REF",
                    "metrics.primary.source_ref",
                    "metrics.primary.source_ref must be a valid data source id.",
                )
            elif source_status_by_id and src_ref not in source_status_by_id:
                add_error(
                    errors,
                    "UNKNOWN_METRIC_SOURCE_REF",
                    "metrics.primary.source_ref",
                    f"metrics.primary.source_ref '{src_ref}' does not match any evidence_plan.data_sources[].id.",
                )
            elif source_status_by_id.get(src_ref) == "gap":
                primary_source_is_gap = True

            bstatus = primary.get("baseline_status")
            if not in_allowed(bstatus, ALLOWED_BASELINE_STATUS):
                add_error(
                    errors,
                    "METRIC_FOUR_PARTS_INCOMPLETE",
                    "metrics.primary.baseline_status",
                    f"baseline_status must be one of {sorted(ALLOWED_BASELINE_STATUS)}.",
                )
            elif bstatus == "measured":
                bval = primary.get("baseline_value")
                bevid = primary.get("baseline_evidence")
                bval_ok = (is_nonempty_str(bval) and not has_placeholder(bval)) or is_finite_number(bval)
                bevid_ok = is_nonempty_str(bevid) and not has_placeholder(bevid)
                if not bval_ok:
                    add_error(
                        errors,
                        "UNPROVEN_MEASURED_BASELINE",
                        "metrics.primary.baseline_value",
                        "Measured baseline requires non-placeholder string or finite number baseline_value.",
                    )
                if not bevid_ok:
                    add_error(
                        errors,
                        "UNPROVEN_MEASURED_BASELINE",
                        "metrics.primary.baseline_evidence",
                        "Measured baseline requires non-placeholder baseline_evidence.",
                    )
            elif bstatus == "unverified":
                if primary.get("baseline_value") not in (None, "") or primary.get("baseline_evidence") not in (None, ""):
                    add_error(
                        errors,
                        "CONFLICTING_BASELINE_STATUS",
                        "metrics.primary.baseline_status",
                        "unverified baseline must omit baseline_value and baseline_evidence.",
                    )

        guardrails = metrics.get("guardrails")
        if not isinstance(guardrails, list) or len(guardrails) == 0:
            add_error(
                errors,
                "MISSING_GUARDRAIL",
                "metrics.guardrails",
                "At least one guardrail metric is required.",
            )
        else:
            for idx, guard in enumerate(guardrails):
                gprefix = f"metrics.guardrails[{idx}]"
                check_metric_four_parts(guard, gprefix, errors)
                if isinstance(guard, dict):
                    gid = guard.get("id")
                    if not valid_id(gid):
                        add_error(errors, "INVALID_ID", f"{gprefix}.id", "Guardrail id must match ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$.")
                    elif gid in guardrail_ids:
                        add_error(errors, "INVALID_ID", f"{gprefix}.id", f"Duplicate guardrail id '{gid}'.")
                    else:
                        guardrail_ids.add(gid)
                    bt = guard.get("breach_threshold")
                    if not is_nonempty_str(bt) or has_placeholder(bt) or not CONCRETE_SIGNAL_PATTERN.search(bt):
                        add_error(
                            errors,
                            "METRIC_FOUR_PARTS_INCOMPLETE",
                            f"{gprefix}.breach_threshold",
                            "Guardrail breach_threshold must state a concrete numeric or observable breach trigger.",
                        )

    return evidence, primary_source_is_gap, guardrail_ids
