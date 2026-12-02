import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import validate_plan


def make_valid_plan():
    return {
        "project": "Acme API Gateway",
        "evaluated_at": "2026-12-01",
        "mode": "project_scan",
        "work_item_source": "real_work",
        "candidates": [
            {
                "id": "cache-affinity-investment",
                "title": "客户侧缓存诊断视图与上游亲和路由投入",
                "category": "resource_allocation",
                "decision_open": True,
                "impact_level": "high",
                "evidence_weakness": "high",
                "selected": True,
                "rationale": "刚上线内部统计表，尚未证实低命中空间与路由收益。",
            },
            {
                "id": "release-gate-cleanup",
                "title": "发版门禁确定性修复",
                "category": "engineering_ops",
                "decision_open": False,
                "impact_level": "high",
                "evidence_weakness": "low",
                "selected": False,
                "rationale": "确定性工程交付，不是待验证业务假设。",
            },
        ],
        "decision": {
            "statement": "决定是否投入 2-3 人周研发客户侧缓存诊断视图与多部署亲和路由。",
            "owner_role": "产品与研发负责人",
            "door_type": "mixed",
            "reversal_cost": "内部路由权重属双向门可回退；公开客户 API 契约属单向门，上线后需长期兼容。",
        },
        "verified_facts": [
            {
                "fact": "cache_usage_daily 按 UTC 天、组织、客户端与模型汇总输入与缓存读取 token。",
                "source": "db/schema/usage.sql:10-45",
            }
        ],
        "hypotheses": [
            {
                "id": "H1",
                "claim": "活跃编码组织在支持缓存模型上的组织级缓存读取率中位数低于 35%。",
                "falsified_when": "14 个完整 UTC 日内达标活跃组织的缓存读取率中位数 >= 50%。",
                "priority_reason": "若中位数已达 50% 以上，则无需投入 2-3 人周建设客户诊断视图与粘性路由。",
                "metric_ref": "primary",
            }
        ],
        "evidence_plan": {
            "method": "cohort_comparison",
            "why_this_method": "先零开发核查现有生产分布，避免在未证实痛点前投入前端与路由改造。",
            "comparison_baseline": "同 14 个完整 UTC 日内按组织等权统计中位数与 P25/P75，避免大客户主导大盘均值。",
            "missing_population_bias": "未携带显式客户端标头的直连流量会落入 unknown，只看已标记流量会漏掉沉默大盘，因此须单列 unknown 占比并设 50% 门禁。",
            "data_sources": [
                {
                    "id": "cache_daily",
                    "name": "cache_usage_daily 只读聚合表",
                    "status": "unverified_live",
                    "query_or_probe": "SELECT org_id, SUM(cache_read_tokens), SUM(input_tokens)\nFROM cache_usage_daily\nWHERE note <> '```injected```'\nGROUP BY org_id;",
                }
            ],
        },
        "metrics": {
            "primary": {
                "name": "活跃编码组织级缓存读取率中位数",
                "numerator": "单组织窗口内 status='success' 且已识别客户端的 SUM(cache_read_tokens)",
                "denominator": "同一组织同一筛选条件下的 SUM(input_tokens)",
                "time_window": "新归因表生效后连续 14 个完整 UTC 自然日",
                "population": "未删除、排除内部测试账号且窗口内 input_tokens >= 100000、requests >= 20 的生产组织",
                "formula": "median_org(SUM(cache_read_tokens) / SUM(input_tokens))",
                "source_ref": "cache_daily",
                "baseline_status": "unverified",
            },
            "guardrails": [
                {
                    "id": "g_error_rate",
                    "name": "编码端点请求错误率",
                    "numerator": "同人群同端点 status='error' 的 SUM(requests)",
                    "denominator": "同人群同端点全部状态的 SUM(requests)",
                    "time_window": "同主指标 14 个完整 UTC 自然日",
                    "population": "与主指标完全一致的活跃生产组织",
                    "breach_threshold": "相对基线上升 > 0.5 pp 即判破线",
                }
            ],
        },
        "verdict_rules": {
            "evaluation_type": "quantitative",
            "numeric_thresholds": {
                "direction": "lower_is_better",
                "unit": "pct",
                "success_max": 35,
                "failure_min": 50,
            },
            "inconclusive": {
                "min_sample_rule": "达标活跃组织 >= 20 家，且编码端点 unknown 输入 token 占比 <= 50%。",
                "gray_zone_covered": True,
            },
        },
        "actions_by_outcome": {
            "success": {
                "action": "批准立项排期：先落地可逆路由配置，再评审客户侧诊断界面。",
                "actor": "产品与研发负责人",
                "trigger_timing": "2026-12-15 复盘完成次日",
            },
            "failure": {
                "action": "终止客户侧缓存诊断视图与粘性路由立项，仅保留内部运维只读页，把 2-3 人周排期改投核心稳定性缺陷。",
                "actor": "产品与研发负责人",
                "trigger_timing": "2026-12-15 复盘会当场锁定",
                "will_execute_check": {
                    "sunk_cost_or_resistance": "刚上线内部统计表，团队容易因惯性顺手堆前端。",
                    "concrete_stop_or_pivot": "冻结客户侧开发，不新增公开 API 字段与路由状态机。",
                    "reallocated_to": "下一版本发布阻塞项与核心稳定性修复。",
                    "owner_confirmation_status": "pending_owner",
                },
            },
            "inconclusive": {
                "action": "禁止宣布成败与改线；若 unknown > 50% 仅投入 <= 1 人日补齐客户端默认标头并顺延 14 天；若落入灰区则抽查最低 5 家组织。",
                "actor": "CLI 与网关维护者",
                "trigger_timing": "2026-12-15 复盘后 48 小时内",
            },
        },
        "deadline": {
            "date": "2026-12-15",
            "timezone": "UTC",
            "study_review_question": "若实测偏离预测，先核对表生效日期、客户端标头覆盖率与大客户集中度，再归因路由机制。",
        },
        "self_check": {
            "falsifiable": True,
            "metric_four_parts": True,
            "three_outcomes_complete": True,
            "failure_action_credible": True,
            "notes": {
                "falsifiable": "中位数 >= 50% 直接推翻 H1。",
                "metric_four_parts": "主指标与护栏均具备四要素及去噪门槛。",
                "three_outcomes_complete": "由 numeric_thresholds 推导：<=35 成功，>=50 失败，(35,50) 与低样本均为信息不足。",
                "failure_action_credible": "未对外承诺客户侧页面，终止投入直接释放排期，待拍板人最终确认。",
            },
        },
    }


class ValidatePlanTests(unittest.TestCase):
    def test_valid_plan_passes_evaluates_and_renders_with_safe_fence(self):
        plan = make_valid_plan()
        res = validate_plan.validate_plan(plan)
        self.assertTrue(res["valid"], res["errors"])
        self.assertFalse(res["owner_signoff_confirmed"])
        self.assertEqual([w["code"] for w in res["warnings"]], ["OWNER_SIGNOFF_PENDING"])

        nth = plan["verdict_rules"]["numeric_thresholds"]
        self.assertEqual(validate_plan.evaluate_numeric_verdict(nth, 30, True, False), "success")
        self.assertEqual(validate_plan.evaluate_numeric_verdict(nth, 35, True, False), "success")
        self.assertEqual(validate_plan.evaluate_numeric_verdict(nth, 42, True, False), "inconclusive")
        self.assertEqual(validate_plan.evaluate_numeric_verdict(nth, 50, True, False), "failure")
        self.assertEqual(validate_plan.evaluate_numeric_verdict(nth, 20, False, False), "inconclusive")
        self.assertEqual(validate_plan.evaluate_numeric_verdict(nth, 20, True, True), "failure")
        with self.assertRaises(ValueError):
            validate_plan.evaluate_numeric_verdict(nth, float("nan"), True, False)

        md = validate_plan.render_markdown(plan)
        self.assertIn("<= 35 pct", md)
        self.assertIn(">= 50 pct", md)
        self.assertIn("````text", md)

    def test_quantitative_rejects_competing_text_conditions(self):
        plan = make_valid_plan()
        plan["verdict_rules"]["success"] = {"condition": "读取率 >= 50% 且差异 >= 8pp"}
        res = validate_plan.validate_plan(plan)
        self.assertFalse(res["valid"])
        self.assertIn("DUPLICATE_VERDICT_RULE", {e["code"] for e in res["errors"]})

    def test_qualitative_cannot_bypass_numeric_checks(self):
        for s_cond, f_cond in (
            ("读取率 <= 45%", "读取率 >= 40%"),
            ("over 10 customers commit to purchase", "under 20 customers commit to purchase"),
            ("读取率 40 以上", "读取率四成以下"),
        ):
            plan = make_valid_plan()
            plan["verdict_rules"] = {
                "evaluation_type": "qualitative",
                "success": {"condition": s_cond},
                "failure": {"condition": f_cond},
                "inconclusive": {
                    "condition": "样本不足",
                    "min_sample_rule": "达标组织 >= 20 家",
                },
            }
            res = validate_plan.validate_plan(plan)
            self.assertFalse(res["valid"], (s_cond, f_cond))
            self.assertIn("QUANTITATIVE_RULE_IN_QUALITATIVE_MODE", {e["code"] for e in res["errors"]})

    def test_confirmed_owner_signoff_requires_evidence(self):
        plan = make_valid_plan()
        plan["actions_by_outcome"]["failure"]["will_execute_check"]["owner_confirmation_status"] = "confirmed"
        res = validate_plan.validate_plan(plan)
        self.assertFalse(res["valid"])
        self.assertIn("UNPROVEN_OWNER_SIGNOFF", {e["code"] for e in res["errors"]})

        plan["actions_by_outcome"]["failure"]["will_execute_check"]["owner_confirmation_evidence"] = "2026-12-01 评审会拍板人确认"
        res2 = validate_plan.validate_plan(plan)
        self.assertTrue(res2["valid"], res2["errors"])
        self.assertTrue(res2["owner_signoff_confirmed"])

    def test_self_check_false_blocks_validity(self):
        plan = make_valid_plan()
        plan["self_check"]["falsifiable"] = False
        res = validate_plan.validate_plan(plan)
        self.assertFalse(res["valid"])
        self.assertIn("SELF_CHECK_UNRESOLVED", {e["code"] for e in res["errors"]})

    def test_id_charset_pipe_and_newline_rejected(self):
        plan = make_valid_plan()
        plan["evidence_plan"]["data_sources"][0]["id"] = "cache|daily"
        plan["metrics"]["primary"]["source_ref"] = "cache|daily"
        plan["hypotheses"][0]["id"] = "H1\n"
        res = validate_plan.validate_plan(plan)
        self.assertFalse(res["valid"])
        id_errors = [e for e in res["errors"] if e["code"] == "INVALID_ID"]
        self.assertEqual(len(id_errors), 2)

    def test_single_named_candidate_and_course_card_allowed(self):
        plan = make_valid_plan()
        plan["work_item_source"] = "course_card"
        plan["card_reference"] = "IDP 课程背景卡 B：区域续费试点"
        plan["candidates"] = [plan["candidates"][0]]
        plan["verified_facts"] = []
        res = validate_plan.validate_plan(plan)
        self.assertTrue(res["valid"], res["errors"])

    def test_unrelated_ready_source_cannot_mask_primary_gap(self):
        plan = make_valid_plan()
        plan["evidence_plan"]["data_sources"][0]["status"] = "gap"
        plan["evidence_plan"]["data_sources"].append(
            {
                "id": "unrelated_log",
                "name": "无关错误日志",
                "status": "ready",
                "query_or_probe": "SELECT count(*) FROM error_logs;",
            }
        )
        plan["actions_by_outcome"]["inconclusive"]["action"] = "顺延两周继续查看"
        res = validate_plan.validate_plan(plan)
        self.assertFalse(res["valid"])
        self.assertIn("UNMEASURABLE_PRIMARY_SOURCE", {e["code"] for e in res["errors"]})

    def test_negated_stop_defer_and_bare_digits_rejected(self):
        plan = make_valid_plan()
        plan["hypotheses"][0]["falsified_when"] = "2026 年用户反馈不好"
        plan["actions_by_outcome"]["failure"]["action"] = "Defer the decision and monitor longer."
        plan["actions_by_outcome"]["failure"]["will_execute_check"]["concrete_stop_or_pivot"] = "先不冻结开发"
        res = validate_plan.validate_plan(plan)
        codes = {e["code"] for e in res["errors"]}
        self.assertIn("VAGUE_OR_OUTPUT_HYPOTHESIS", codes)
        self.assertIn("HOLLOW_FAILURE_ACTION", codes)

    def test_invalid_types_timezone_case_and_cli_nan_rejected(self):
        plan = make_valid_plan()
        plan["deadline"]["timezone"] = "utc"
        res = validate_plan.validate_plan(plan)
        self.assertFalse(res["valid"])
        self.assertIn("INVALID_DEADLINE", {e["code"] for e in res["errors"]})

        plan_ok = make_valid_plan()
        with tempfile.TemporaryDirectory() as tmp:
            p_json = Path(tmp) / "plan.json"
            p_md = Path(tmp) / "plan.md"
            p_json.write_text(json.dumps(plan_ok, ensure_ascii=False), encoding="utf-8")
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc = validate_plan.main(["evaluate", str(p_json), "--value", "nan", "--sample-ok"])
            self.assertEqual(rc, 1)

            eval_buf = io.StringIO()
            with contextlib.redirect_stdout(eval_buf):
                rc_ok = validate_plan.main(["evaluate", str(p_json), "--value", "42", "--sample-ok"])
            self.assertEqual(rc_ok, 0)
            self.assertEqual(json.loads(eval_buf.getvalue())["outcome"], "inconclusive")

            self.assertEqual(validate_plan.main(["render-md", str(p_json), "--output", str(p_md)]), 0)
            self.assertIn("假设验证计划：Acme API Gateway", p_md.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
