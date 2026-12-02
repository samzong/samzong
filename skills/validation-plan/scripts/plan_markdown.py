import re

from plan_primitives import describe_numeric_rules, is_nonempty_str


def sanitize_md_inline(value):
    return re.sub(r"\s*\r?\n\s*", " ", str(value)).strip()


def escape_md_cell(value):
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("|", "\\|").replace("\n", "<br>")
    return text


def format_inline_code(value):
    text = sanitize_md_inline(value)
    runs = re.findall(r"`+", text)
    fence = "`" * (max((len(r) for r in runs), default=0) + 1)
    if text.startswith("`") or text.endswith("`"):
        text = f" {text} "
    return f"{fence}{text}{fence}"


def format_code_block(value, lang="text"):
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    runs = re.findall(r"`+", text)
    fence = "`" * max(3, max((len(r) for r in runs), default=0) + 1)
    return [f"{fence}{lang}", text, fence]


def render_markdown(plan):
    lines = []
    lines.append(f"# 假设验证计划：{sanitize_md_inline(plan['project'])}")
    lines.append("")
    lines.append(f"- 评估时间：`{plan['evaluated_at']}`")
    lines.append(f"- 模式：`{plan['mode']}` · 来源：`{plan['work_item_source']}`")
    if is_nonempty_str(plan.get("card_reference")):
        lines.append(f"- 背景卡引用：{sanitize_md_inline(plan['card_reference'])}")
    lines.append(f"- 截止日期：`{plan['deadline']['date']}`（`{plan['deadline']['timezone']}`）")
    lines.append("")

    candidates = plan.get("candidates")
    if isinstance(candidates, list) and candidates:
        lines.append("## 一、候选工作盘点与唯一选题（每人只做一份）")
        lines.append("")
        lines.append("| 候选事项 | 类型 | 决定待定 | 错了影响 | 证据薄弱 | 选中 | 理由 |")
        lines.append("|---|---|---|---|---|---|---|")
        for c in candidates:
            mark = "入选主计划" if c.get("selected") else "未选"
            open_mark = "是" if c.get("decision_open") else "否"
            lines.append(
                f"| {escape_md_cell(c['title'])} | `{c['category']}` | {open_mark} | `{c['impact_level']}` | `{c['evidence_weakness']}` | {mark} | {escape_md_cell(c['rationale'])} |"
            )
        lines.append("")

    d = plan["decision"]
    lines.append("## 二、支持的决定与可逆性")
    lines.append("")
    lines.append(f"- **目标决定**：{sanitize_md_inline(d['statement'])}")
    lines.append(f"- **拍板角色**：{sanitize_md_inline(d['owner_role'])}")
    lines.append(f"- **门类型**：`{d['door_type']}`")
    lines.append(f"- **撤回代价**：{sanitize_md_inline(d['reversal_cost'])}")
    lines.append("")

    lines.append("## 三、已验证事实与待检查的判断")
    lines.append("")
    if plan["verified_facts"]:
        lines.append("### 已验证现状事实")
        lines.append("")
        for item in plan["verified_facts"]:
            lines.append(f"- {sanitize_md_inline(item['fact'])}（来源：{format_inline_code(item['source'])}）")
        lines.append("")
    lines.append("### 要检查的核心假设")
    lines.append("")
    for hyp in plan["hypotheses"]:
        lines.append(f"- **{hyp['id']}**（绑定指标：`{hyp['metric_ref']}`）：{sanitize_md_inline(hyp['claim'])}")
        lines.append(f"  - 推翻条件：{sanitize_md_inline(hyp['falsified_when'])}")
        lines.append(f"  - 优先级依据：{sanitize_md_inline(hyp['priority_reason'])}")
    lines.append("")

    ev = plan["evidence_plan"]
    lines.append("## 四、取证方案与幸存者偏差检查")
    lines.append("")
    lines.append(f"- **对比方法**：`{ev['method']}` — {sanitize_md_inline(ev['why_this_method'])}")
    lines.append(f"- **同条件基线**：{sanitize_md_inline(ev['comparison_baseline'])}")
    lines.append(f"- **瓦尔德样本缺口检查**：{sanitize_md_inline(ev['missing_population_bias'])}")
    if is_nonempty_str(ev.get("instrumentation_gate")):
        lines.append(f"- **前置埋点门禁**：{sanitize_md_inline(ev['instrumentation_gate'])}")
    lines.append("")
    lines.append("| ID | 数据源 | 状态 | 取数口径 |")
    lines.append("|---|---|---|---|")
    multiline_queries = []
    for src in ev["data_sources"]:
        q = src["query_or_probe"]
        if "\n" in q or len(q) > 90:
            multiline_queries.append((src["id"], src["name"], q))
            q_cell = f"见下方 `{escape_md_cell(src['id'])}` 代码块"
        else:
            q_cell = format_inline_code(escape_md_cell(q))
        lines.append(f"| `{escape_md_cell(src['id'])}` | {escape_md_cell(src['name'])} | `{src['status']}` | {q_cell} |")
    lines.append("")
    for sid, sname, q in multiline_queries:
        lines.append(f"### 取数口径 `{sid}`（{sanitize_md_inline(sname)}）")
        lines.append("")
        lines.extend(format_code_block(q, "text"))
        lines.append("")

    pm = plan["metrics"]["primary"]
    lines.append("## 五、指标定义（分子 / 分母 / 时间窗口 / 人群）与护栏")
    lines.append("")
    lines.append(f"### 主指标：{sanitize_md_inline(pm['name'])}")
    lines.append("")
    lines.append(f"- **分子**：{sanitize_md_inline(pm['numerator'])}")
    lines.append(f"- **分母**：{sanitize_md_inline(pm['denominator'])}")
    lines.append(f"- **时间窗口**：{sanitize_md_inline(pm['time_window'])}")
    lines.append(f"- **人群与范围**：{sanitize_md_inline(pm['population'])}")
    lines.append(f"- **公式**：{format_inline_code(pm['formula'])}")
    lines.append(f"- **绑定数据源 ID**：`{pm['source_ref']}`")
    bnote = (
        f"（{sanitize_md_inline(pm['baseline_value'])}；{sanitize_md_inline(pm['baseline_evidence'])}）"
        if pm["baseline_status"] == "measured"
        else "（未连线上实测，待按只读口径补齐）"
    )
    lines.append(f"- **当前基线状态**：`{pm['baseline_status']}`{bnote}")
    lines.append("")
    lines.append("### 护栏指标")
    lines.append("")
    lines.append("| ID | 护栏指标 | 分子 | 分母 | 时间窗口 | 人群 | 破线红线 |")
    lines.append("|---|---|---|---|---|---|---|")
    for g in plan["metrics"]["guardrails"]:
        lines.append(
            f"| `{escape_md_cell(g['id'])}` | {escape_md_cell(g['name'])} | {escape_md_cell(g['numerator'])} | {escape_md_cell(g['denominator'])} | {escape_md_cell(g['time_window'])} | {escape_md_cell(g['population'])} | {escape_md_cell(g['breach_threshold'])} |"
        )
    lines.append("")

    vr = plan["verdict_rules"]
    ao = plan["actions_by_outcome"]
    lines.append("## 六、成败判定线与每种结果后的动作")
    lines.append("")
    lines.append(f"- **判定类型**：`{vr['evaluation_type']}`")
    lines.append(f"- **前置样本与归因门槛**：{sanitize_md_inline(vr['inconclusive']['min_sample_rule'])}")
    derived = (
        describe_numeric_rules(vr["numeric_thresholds"], sanitize_md_inline(vr["inconclusive"]["min_sample_rule"]))
        if vr["evaluation_type"] == "quantitative"
        else {k: vr[k]["condition"] for k in ("success", "failure", "inconclusive")}
    )
    lines.append("")
    lines.append("| 判定结果 | 单一判定规则 | 执行动作 | 执行人 | 触发时点 |")
    lines.append("|---|---|---|---|---|")
    for key, label in (("success", "成功线"), ("failure", "失败线"), ("inconclusive", "信息不足")):
        lines.append(
            f"| {label} | {escape_md_cell(derived[key])} | {escape_md_cell(ao[key]['action'])} | {escape_md_cell(ao[key]['actor'])} | {escape_md_cell(ao[key]['trigger_timing'])} |"
        )
    lines.append("")
    wec = ao["failure"]["will_execute_check"]
    confirm_detail = (
        f"，凭据={sanitize_md_inline(wec['owner_confirmation_evidence'])}"
        if wec["owner_confirmation_status"] == "confirmed"
        else ""
    )
    lines.append(
        f"- **失败线真执行核查（拍板人确认：`{wec['owner_confirmation_status']}`{confirm_detail}）**：阻力={sanitize_md_inline(wec['sunk_cost_or_resistance'])}；止损动作={sanitize_md_inline(wec['concrete_stop_or_pivot'])}；释放资源去向={sanitize_md_inline(wec['reallocated_to'])}"
    )
    lines.append(f"- **到期 Study 复盘问题（`{plan['deadline']['date']}`）**：{sanitize_md_inline(plan['deadline']['study_review_question'])}")
    lines.append("")

    sc = plan["self_check"]
    lines.append("## 七、完成之后四问自查")
    lines.append("")
    questions = [
        ("falsifiable", "每条假设都能被一个具体的结果推翻吗？"),
        ("metric_four_parts", "指标的分子、分母、时间窗口、人群都写清了吗？"),
        ("three_outcomes_complete", "成功线、失败线、信息不足，三种情况都写了吗？"),
        ("failure_action_credible", "结果低于失败线，你真的会照写下的去做吗？"),
    ]
    for key, label in questions:
        status = "通过" if sc.get(key) else "未通过"
        suffix = "（待拍板人确认）" if key == "failure_action_credible" and wec["owner_confirmation_status"] == "pending_owner" else ""
        lines.append(f"- **[{status}{suffix}] {label}** {sanitize_md_inline(sc['notes'].get(key, ''))}")
    lines.append("")
    return "\n".join(lines)
