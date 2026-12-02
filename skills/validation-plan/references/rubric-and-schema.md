# Rubric, Schema, and Scenario Reference

本文件是 `validation-plan` 的唯一契约规范源，定义 `plan.json` 结构、单一判定源分区算法、校验错误码、课程替代情境与低样本验证法则。

## `plan.json` Schema

| 字段 | 类型 | 约束 |
|---|---|---|
| `project` | `string` | 非空项目名或业务名 |
| `evaluated_at` | `string` | `YYYY-MM-DD` 或带明确时区偏移/`Z` 的 ISO-8601 时间戳（禁止无时区时间与周历格式） |
| `mode` | `string` | `"project_scan"` 或 `"audit"` |
| `work_item_source` | `string` | `"real_work"`（真实手头工作）、`"course_card"`（课程给定背景卡）或 `"practice_card"`（自建练习情境，非课程原卡） |
| `card_reference` | `string` | 当 `work_item_source` 为 `"course_card"` 或 `"practice_card"` 时必填，记录卡片编号/来源或完整题干 |
| `candidates` | `array` | `project_scan` 模式下必填且至少 1 项（盘点多事项时推荐 2–5 项，用户已点名或用背景卡时允许仅 1 项）；`audit` 模式下可省略。只要提供该数组，就必须恰好 1 项 `selected: true`，且该项 `decision_open: true`、`category != "engineering_ops"` |
| `decision` | `object` | `statement`、`owner_role`、`door_type`（`"one_way"` / `"two_way"` / `"mixed"`）、`reversal_cost` |
| `verified_facts` | `array` | `real_work` 模式下至少 1 项，每项含非占位 `fact` 与 `source`；`course_card` / `practice_card` 模式下允许为空数组或填写卡片给定前提 |
| `hypotheses` | `array` | 至少 1 项，每项含合法 `id`、`claim`、`falsified_when`、`priority_reason`、`metric_ref`（`"primary"` 或护栏 `id`） |
| `evidence_plan` | `object` | `method`、`why_this_method`、`comparison_baseline`、`missing_population_bias`、`data_sources`；可选 `instrumentation_gate` |
| `metrics` | `object` | `primary` 与非空 `guardrails` 数组 |
| `verdict_rules` | `object` | `evaluation_type`（`"quantitative"` / `"qualitative"`）与对应单一判定规则 |
| `actions_by_outcome` | `object` | `success`、`failure`、`inconclusive` 三条执行动作 |
| `deadline` | `object` | `date`（`YYYY-MM-DD`，不得早于 `evaluated_at` 日期）、`timezone`（区分大小写的合法 IANA 时区或 `UTC`/`GMT` 固定偏移）、`study_review_question` |
| `self_check` | `object` | 四问布尔值与对应 `notes` |

### 嵌套字段细则

- **标识符约束**：所有 `candidates[].id`、`data_sources[].id`、`guardrails[].id`、`hypotheses[].id` 必须匹配 `^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$` 且在各自列表内唯一。
- `candidates[]`：`id`、`title`、`category`（`"product_launch"` 产品立项 / `"marketing"` 营销活动 / `"regional_ops"` 区域经营 / `"resource_allocation"` 管理岗资源投入 / `"engineering_ops"` 工程运维排除对照项，禁止设为 `selected: true`）、`decision_open`（boolean）、`impact_level` / `evidence_weakness`（`"high"` / `"medium"` / `"low"`）、`selected`（boolean）、`rationale`（string）。
- `evidence_plan`：
  - `method`：`"ab_test"` / `"cohort_comparison"` / `"pilot_concierge"` / `"field_observation"` / `"historical_backtest"`。
  - `missing_population_bias`：非空 `string`，不少于 12 字符，不得以否认偏差套话开头（如“无明显偏差”“没有偏差”“no bias”）。
  - `data_sources[]`：每项含唯一合法 `id`、`name`、`status`（`"ready"` / `"gap"` / `"unverified_live"`）、非占位 `query_or_probe`。
  - `instrumentation_gate`：可选非空 `string`；当主指标 `metrics.primary.source_ref` 引用的数据源 `status == "gap"` 时必填，且须与 `actions_by_outcome.inconclusive.action` 同时写明先补埋点/归因（不得被无关 `ready` 数据源掩盖）。
- `metrics.primary`：`name`、`numerator`、`denominator`、`time_window`、`population`（禁止无界全称如“全体用户”“全部注册用户”“全平台流量”）、`formula`、`source_ref`（精确匹配 `evidence_plan.data_sources[].id`）、`baseline_status`（`"measured"` / `"unverified"`）。
  - `baseline_status == "measured"`：必填非占位 `baseline_value`（非空字符串或有限数字）与 `baseline_evidence`（非空字符串）。
  - `baseline_status == "unverified"`：禁止携带 `baseline_value` 或 `baseline_evidence`。
- `metrics.guardrails[]`：每项含唯一合法 `id`、`name`、`numerator`、`denominator`、`time_window`、`population`、含具体量化或可观测判据的 `breach_threshold`。
- `verdict_rules`（**单一可执行判定源**）：
  - `evaluation_type == "quantitative"`（量化计划）：
    - 必填 `numeric_thresholds`（单变量主指标分区；本工具当前不支持未纳入 `evaluate` 的隐式多变量并列条件，次要诊断信号应放入护栏或到期 `Study` 复盘，不得塞进手写成功/失败条件）：
      - `direction`：`"higher_is_better"` 或 `"lower_is_better"`
      - `unit`：非空单位（如 `"pct"`、`"pp"`、`"ratio"`、`"count"`、`"ms"`、`"usd"`）
      - `higher_is_better`：有限数值 `success_min`、`failure_max`（`failure_max <= success_min`）。判定顺序：① 任一护栏破线 → `failure`；② 未过样本/归因门槛 → `inconclusive`；③ `v >= success_min` → `success`；④ `failure_max == success_min` 时 `v < failure_max` → `failure`，`failure_max < success_min` 时 `v <= failure_max` → `failure` 且 `failure_max < v < success_min` → `inconclusive`（灰区）。
      - `lower_is_better`：有限数值 `success_max`、`failure_min`（`success_max <= failure_min`）。判定顺序同上，`v <= success_max` → `success`；`success_max == failure_min` 时 `v > failure_min` → `failure`，`success_max < failure_min` 时 `v >= failure_min` → `failure` 且 `success_max < v < failure_min` → `inconclusive`（灰区）。
    - 必填 `inconclusive: { "min_sample_rule": string, "gray_zone_covered": boolean }`（存在灰区时 `gray_zone_covered` 必须为 `true`；`min_sample_rule` 须含具体量化门槛）。
    - **禁止**在 `quantitative` 模式下另写 `success.condition`、`failure.condition` 或 `inconclusive.condition`（避免两套规则漂移或夹带未执行条件）；`render-md` 与 `evaluate` 100% 由 `numeric_thresholds` + `min_sample_rule` + 护栏自动推导。
  - `evaluation_type == "qualitative"`（仅限纯定性行为门槛）：
    - 禁止提供 `numeric_thresholds`。
    - 必填 `success.condition`、`failure.condition`、`inconclusive.condition` 与 `inconclusive.min_sample_rule`。
    - 若 `success.condition` 或 `failure.condition` 包含数值比较阈值（如 `>= 40%`、`<= 35%`、`高于 10 pp`），直接报 `QUANTITATIVE_RULE_IN_QUALITATIVE_MODE`，防止借 `qualitative` 绕过数值校验。
- `actions_by_outcome`：
  - `success` / `inconclusive`：`{ "action": string, "actor": string, "trigger_timing": string }`
  - `failure`：除上述三项外，必填 `will_execute_check: { "sunk_cost_or_resistance": string, "concrete_stop_or_pivot": string, "reallocated_to": string, "owner_confirmation_status": "confirmed" | "pending_owner" }`。
    - `owner_confirmation_status == "confirmed"` 时必填非占位 `owner_confirmation_evidence`（记录确认人、时间与渠道）；为 `"pending_owner"` 时禁止填写该字段并输出 `OWNER_SIGNOFF_PENDING` 警告。
    - 动作须含未被否定的明确止损/转向动词（中英均支持，如停止/终止/取消/砍掉/冻结/回退/下线/不立项/不投入/放弃/转向/改投/stop/cancel/freeze/rollback/revert/kill/halt/pivot/drop/reallocate，不含拖延词 `defer`），并拒绝否定写法（如“不停止”“先不取消”“是否停止”“do not stop”）。
- `self_check`：四个布尔项 `falsifiable`、`metric_four_parts`、`three_outcomes_complete`、`failure_action_credible` 及同名 4 条非空 `notes`。任意一项为 `false` 直接报 `SELF_CHECK_UNRESOLVED` 阻断通过。

## 校验错误码对照

| 错误码 | 触发条件 | 修正方式 |
|---|---|---|
| `SCHEMA_ERROR` | JSON 非对象、字段缺失或类型错误 | 按上表补齐字段并修正类型 |
| `INVALID_ID` | `id` 含非法字符或重复 | 改为唯一 `^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$` |
| `MISSING_CARD_REFERENCE` | `work_item_source` 为背景卡但缺 `card_reference` | 补充课程卡编号/原文或练习卡说明 |
| `NO_SELECTED_WORK_ITEM` | `candidates` 中无 `selected: true` | 明确锁定 1 项主工作 |
| `MULTIPLE_SELECTED_WORK_ITEMS` | `candidates` 中选中超过 1 项 | 仅保留 1 项 `selected: true` |
| `CLOSED_DECISION_SELECTED` | 选中项 `decision_open` 为 `false` | 改选尚未锁死的真实待定决定 |
| `EXCLUDED_CATEGORY_SELECTED` | 选中项 `category` 为 `engineering_ops` | 改选真实业务/资源投入类决定 |
| `MISSING_DECISION_FIELDS` | `decision` 缺字段或 `door_type` 非法 | 补全目标决定、角色、门类型与撤回代价 |
| `MISSING_VERIFIED_FACTS` | `real_work` 模式下缺出处事实，或事实含占位词 | 补齐带路径或数据出处的现状事实 |
| `MISSING_HYPOTHESES` | 缺假设或 `metric_ref` 未指向主指标/护栏 | 拆出假设并绑定具体指标 |
| `VAGUE_OR_OUTPUT_HYPOTHESIS` | 假设为空话、把交付产出当结果，或 `falsified_when` 无具体可观测判据 | 改写为可被具体数值或行为反例推翻的预测 |
| `INVALID_EVIDENCE_METHOD` | `evidence_plan.method` 非法 | 改为允许的对照或试点枚举值 |
| `MISSING_EVIDENCE_FIELDS` | 缺对比基线或数据源字段含占位词 | 补齐数据源与具体查询口径 |
| `MISSING_POPULATION_BIAS_CHECK` | `missing_population_bias` 缺失、过短或以否认偏差套话开头 | 写明样本缺了哪类人群及处理方式 |
| `UNKNOWN_METRIC_SOURCE_REF` | `metrics.primary.source_ref` 未匹配任何 `data_sources[].id` | 将 `source_ref` 设为对应主数据源的 `id` |
| `UNMEASURABLE_PRIMARY_SOURCE` | 主指标绑定的数据源为 `gap`，但缺有效 `instrumentation_gate` 或 `inconclusive` 未先要求补埋点 | 补充埋点门禁并在信息不足动作中写明先补埋点 |
| `METRIC_FOUR_PARTS_INCOMPLETE` | 指标缺四要素、含占位词、人群无界或护栏阈值无具体判据 | 补全四要素、限定人群边界并写实破线数值 |
| `UNPROVEN_MEASURED_BASELINE` | `baseline_status == "measured"` 但缺有效值或出处 | 补齐实测值与快照出处，或改标 `unverified` |
| `CONFLICTING_BASELINE_STATUS` | `baseline_status == "unverified"` 却携带了数值或出处 | 删去未证实数值，或核实后改标 `measured` |
| `MISSING_GUARDRAIL` | 缺少护栏指标 | 至少添加 1 条护栏指标 |
| `MISSING_OUTCOME_BRANCH` | 缺三态、`min_sample_rule` 无具体门槛，或量化计划缺 `numeric_thresholds` | 补齐完整单一判定源配置 |
| `DUPLICATE_VERDICT_RULE` | `quantitative` 模式下另写了手写 `condition`，或 `qualitative` 模式下携带了 `numeric_thresholds` | 删除冲突字段，确保每种模式只有一套权威判定源 |
| `QUANTITATIVE_RULE_IN_QUALITATIVE_MODE` | `qualitative` 模式的成功/失败条件中写了数值比较阈值 | 改用 `quantitative` 并声明 `numeric_thresholds` |
| `VERDICT_THRESHOLD_OVERLAP` | 成功与失败数值区间重叠 | 调整阈值使两者严格互斥 |
| `VERDICT_THRESHOLD_GAP` | 存在数值灰区但未置 `gray_zone_covered: true` | 设 `gray_zone_covered: true` 让灰区统一归入信息不足 |
| `MISSING_OUTCOME_ACTION` | 任一结果分支缺动作、责任人或时点 | 补齐三种结果的执行人、动作与触发时点 |
| `HOLLOW_FAILURE_ACTION` | 失败动作缺 `will_execute_check`、含空话无止损，或止损动词被否定 | 写明未被否定的停止/回退/转向动作与资源去向 |
| `UNPROVEN_OWNER_SIGNOFF` | `owner_confirmation_status == "confirmed"` 缺 `owner_confirmation_evidence`，或 `"pending_owner"` 夹带凭据 | 按实际状态补齐确认凭据或改回 `pending_owner` |
| `INVALID_DEADLINE` | 截止日期非法、早于 `evaluated_at` 或时区非法 | 修正日期与区分大小写的标准时区标识 |
| `MISSING_SELF_CHECK` | 四问布尔值或 `notes` 缺失 | 补全四问判定与理由 |
| `SELF_CHECK_MISMATCH` | 某条自查填 `true` 但对应机械门禁失败 | 修掉根因错误后重跑 |
| `SELF_CHECK_UNRESOLVED` | 任一条自查为 `false` | 解决未过项直到四问全部满足再交付 |

## 手头工作不合适时的替代规则

1. **优先课程原卡（`work_item_source: "course_card"`）**：如果是课程作业且手头没有合适的待定决定，先请用户提供课程官方背景卡原文，并把卡号/原题写入 `card_reference`。
2. **仅作练习兜底（`work_item_source: "practice_card"`）**：若用户没有课程卡、仅需练习方法，明确标为 `practice_card` 后从以下四类挑 1 项（不能冒充课程原卡）：
   - **产品立项**：新增客户自助功能前，先验证核心痛点真实存在且值得多周投入。
   - **营销活动**：投放渠道或定价促销前，先验证带来的是真实留存/付费增量而非存量搬家。
   - **区域经营**：进入新区域或行业前，先验证获客成本、合规前提与交付人效。
   - **管理岗资源投入**：把 2–4 人周资源投向方向 A 或 B 前，先用最小窗口检验 A 的最脆前提。

## 低样本 / B2B 非 A/B 场景对照法则

对象仅 5–30 家企业客户或 Partner、无法随机拆半时，不强上随机 A/B：

- **方法**：用 `pilot_concierge`（人工脚手架先跑通 3–5 家）或 `cohort_comparison`（按组织等权统计中位数与 P25/P75，防单一大客户扭曲）。
- **信号**：取真实生产调用、留存或上线排期承诺等可行动行为指标，不取访谈口头好评。
- **信息不足线**：预先写死最低活跃组织数与最低归因覆盖率；未达标只补覆盖，不判方向成败。
