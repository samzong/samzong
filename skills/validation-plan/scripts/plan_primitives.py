import datetime
import math
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

ALLOWED_MODES = {"project_scan", "audit"}
ALLOWED_WORK_SOURCES = {"real_work", "course_card", "practice_card"}
ALLOWED_CATEGORIES = {
    "product_launch",
    "marketing",
    "regional_ops",
    "resource_allocation",
    "engineering_ops",
}
ALLOWED_LEVELS = {"high", "medium", "low"}
ALLOWED_DOORS = {"one_way", "two_way", "mixed"}
ALLOWED_METHODS = {
    "ab_test",
    "cohort_comparison",
    "pilot_concierge",
    "field_observation",
    "historical_backtest",
}
ALLOWED_SOURCE_STATUS = {"ready", "gap", "unverified_live"}
ALLOWED_BASELINE_STATUS = {"measured", "unverified"}
ALLOWED_EVAL_TYPES = {"quantitative", "qualitative"}
ALLOWED_DIRECTIONS = {"higher_is_better", "lower_is_better"}
ALLOWED_OWNER_CONFIRM = {"confirmed", "pending_owner"}

ID_PATTERN = re.compile(r"\A[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}\Z")
PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"(待定(?![价义])|待补|待确认|再议|未定(?![价义])|暂缺)"),
]
STANDALONE_PLACEHOLDER_PATTERNS = [
    re.compile(r"^(略|无|暂无|N/?A|none|null|-)$", re.IGNORECASE),
]
UNBOUNDED_POPULATION_PATTERNS = [
    re.compile(r"^(全体|所有|全量|全部|全平台)(注册|活跃)?(用户|客户|组织|租户|流量|请求)$"),
    re.compile(r"^(all\s+(registered\s+)?(users|customers|orgs|organizations|requests|traffic)|everyone)$", re.IGNORECASE),
]
DISMISSIVE_BIAS_PATTERNS = [
    re.compile(r"^(无明显偏差|没有明显偏差|没有偏差|无偏差|不存在偏差|不存在幸存者偏差|没有幸存者偏差|暂无偏差|无样本偏差|不会有偏差)"),
    re.compile(r"^(no\s+(obvious\s+)?(survivorship\s+)?bias|none)\b", re.IGNORECASE),
]
VAGUE_CLAIM_PATTERNS = [
    re.compile(r"(提升体验|优化体验|改善体验|增强品牌|加强品牌|优化效果|提高满意度|做得更好|客户会喜欢|用户会喜欢|觉得.{0,6}有用)"),
]
OUTPUT_AS_OUTCOME_PATTERNS = [
    re.compile(r"(上线|发布|开发完成|交付).{0,12}(即成功|就算成功|即为成功|代表成功)"),
    re.compile(r"^(在)?([\d一二两三四五六七八九十]+\s*(天|周|月)内)?(完成|开发|上线|发布).{1,24}(页|看板|功能|模块|页面|版本)[。！.]?$"),
]
QUANTITATIVE_THRESHOLD_PATTERN = re.compile(
    r"((>=|<=|>|<|≥|≤)\s*-?\d|\d+(\.\d+)?\s*(%|\bpp\b|个百分点|以上|以下|percent)|\b(over|under|above|below|more\s+than|less\s+than|fewer\s+than|at\s+least|at\s+most|no\s+more\s+than|no\s+less\s+than)\s+-?\d|(高于|低于|大于|小于|不低于|不高于|超过|超|不足|少于|多于|至少|不超过|达到|降至|升至)\s*[\d一二两三四五六七八九十]|[一二两三四五六七八九十]成(以上|以下))",
    re.IGNORECASE,
)
CONCRETE_SIGNAL_PATTERN = re.compile(
    r"((>=|<=|>|<|≥|≤)\s*-?\d|\d+(\.\d+)?\s*(%|\bpp\b|个百分点|倍|ms|s|小时|天|周|月|元|美元|家|次|人)|(高于|低于|超过|不足|少于|多于|至少|不超过|达到|降至|升至|提升|下降|减少|增加)\s*\d|破线|持平|无显著|零转化|零成交|拒绝|\b(zero|refuse|refuses|flat|breach|no\s+lift|no\s+increase|below\s+\d|above\s+\d|under\s+\d|over\s+\d)\b)",
    re.IGNORECASE,
)
NEGATED_STOP_PATTERNS = [
    re.compile(r"(不|不会|暂不|先不|并未|是否|决定是否)(停止|终止|取消|砍掉|冻结|回退|撤回|下线|放弃|转向)"),
    re.compile(r"\b(do\s+not|don't|will\s+not|won't|not|without|whether\s+to)\s+(stop|cancel|freeze|rollback|revert|halt|kill|pivot|drop)\b", re.IGNORECASE),
]
HOLLOW_FAILURE_PATTERNS = [
    re.compile(r"(继续观察|持续观察|再观察|再看看|继续优化|持续优化|进一步优化|加强宣传|加强宣导|继续推进)"),
    re.compile(r"\b(keep\s+watching|continue\s+monitoring|keep\s+optimizing|monitor\s+longer|defer\s+the\s+decision)\b", re.IGNORECASE),
]
STOP_OR_PIVOT_PATTERNS = [
    re.compile(r"(停止|终止|取消|砍掉|冻结|回退|撤回|下线|不立项|不投入|暂缓立项|放弃|转向|改投|释放.{0,8}排期|释放.{0,8}资源)"),
    re.compile(r"\b(stop|cancel|freeze|rollback|revert|kill|halt|pivot|reallocate|drop|do\s+not\s+build|do\s+not\s+invest)\b", re.IGNORECASE),
]
INSTRUMENTATION_PATTERNS = [
    re.compile(r"(埋点|归因|采集|上报|监控字段|日志链路|探针|instrumentation|telemetry|logging|tracking)", re.IGNORECASE),
]
FIXED_TZ_PATTERN = re.compile(r"^(UTC|GMT)([+-](0?\d|1[0-4])(:[0-5]\d)?)?$")
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_DATETIME_TZ_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$")
KNOWN_IANA_ZONES = available_timezones()


def is_nonempty_str(value):
    return isinstance(value, str) and len(value.strip()) > 0


def in_allowed(value, allowed):
    return isinstance(value, str) and value in allowed


def valid_id(value):
    return isinstance(value, str) and bool(ID_PATTERN.fullmatch(value))


def has_placeholder(text):
    if not is_nonempty_str(text):
        return True
    stripped = text.strip()
    if any(p.match(stripped) for p in STANDALONE_PLACEHOLDER_PATTERNS):
        return True
    return any(p.search(stripped) for p in PLACEHOLDER_PATTERNS)


def is_finite_number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def parse_iso_date(text):
    if not is_nonempty_str(text):
        return None
    stripped = text.strip()
    if not ISO_DATE_PATTERN.match(stripped):
        return None
    try:
        return datetime.date.fromisoformat(stripped)
    except ValueError:
        return None


def parse_evaluated_at_date(text):
    if not is_nonempty_str(text):
        return None
    stripped = text.strip()
    d = parse_iso_date(stripped)
    if d is not None:
        return d
    if not ISO_DATETIME_TZ_PATTERN.match(stripped):
        return None
    try:
        dt = datetime.datetime.fromisoformat(stripped.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return dt.date()
    except ValueError:
        return None


def valid_timezone(text):
    if not is_nonempty_str(text):
        return False
    stripped = text.strip()
    if FIXED_TZ_PATTERN.match(stripped):
        return True
    if KNOWN_IANA_ZONES:
        return stripped in KNOWN_IANA_ZONES
    try:
        ZoneInfo(stripped)
        return True
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return False


def format_num(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if float(value).is_integer():
        return str(int(value))
    return str(value)


def add_error(errors, code, field, message):
    errors.append({"code": code, "field": field, "message": message})


def check_metric_four_parts(metric, prefix, errors):
    if not isinstance(metric, dict):
        add_error(errors, "METRIC_FOUR_PARTS_INCOMPLETE", prefix, "Metric must be an object.")
        return
    for key in ("name", "numerator", "denominator", "time_window", "population"):
        val = metric.get(key)
        if not is_nonempty_str(val) or has_placeholder(val):
            add_error(
                errors,
                "METRIC_FOUR_PARTS_INCOMPLETE",
                f"{prefix}.{key}",
                f"Missing or placeholder value in {prefix}.{key}.",
            )
    pop = metric.get("population")
    if is_nonempty_str(pop) and any(p.match(pop.strip()) for p in UNBOUNDED_POPULATION_PATTERNS):
        add_error(
            errors,
            "METRIC_FOUR_PARTS_INCOMPLETE",
            f"{prefix}.population",
            "Population must specify cohort bounds instead of unbounded all-users wording.",
        )


def strip_negated_stop_phrases(text):
    cleaned = text
    for pat in NEGATED_STOP_PATTERNS:
        cleaned = pat.sub("", cleaned)
    return cleaned


def evaluate_numeric_verdict(nth, value, sample_ok=True, guardrail_breached=False):
    if not is_finite_number(value):
        raise ValueError("Observed value must be a finite number.")
    v = float(value)
    if guardrail_breached:
        return "failure"
    if not sample_ok:
        return "inconclusive"
    direction = nth["direction"]
    if direction == "higher_is_better":
        smin = float(nth["success_min"])
        fmax = float(nth["failure_max"])
        if v >= smin:
            return "success"
        if fmax == smin:
            return "failure"
        if v <= fmax:
            return "failure"
        return "inconclusive"
    smax = float(nth["success_max"])
    fmin = float(nth["failure_min"])
    if v <= smax:
        return "success"
    if smax == fmin:
        return "failure"
    if v >= fmin:
        return "failure"
    return "inconclusive"


def describe_numeric_rules(nth, min_sample_rule):
    unit = nth["unit"]
    if nth["direction"] == "higher_is_better":
        smin = format_num(nth["success_min"])
        fmax = format_num(nth["failure_max"])
        if float(nth["failure_max"]) == float(nth["success_min"]):
            return {
                "success": f"过前置门槛（{min_sample_rule}）且护栏未破线，主指标 >= {smin} {unit}",
                "failure": f"任一护栏破线，或过前置门槛后主指标 < {fmax} {unit}",
                "inconclusive": f"未过前置门槛（{min_sample_rule}）；无中间灰区",
            }
        return {
            "success": f"过前置门槛（{min_sample_rule}）且护栏未破线，主指标 >= {smin} {unit}",
            "failure": f"任一护栏破线，或过前置门槛后主指标 <= {fmax} {unit}",
            "inconclusive": f"未过前置门槛（{min_sample_rule}），或护栏未破线且主指标落入灰区 ({fmax}, {smin}) {unit}",
        }
    smax = format_num(nth["success_max"])
    fmin = format_num(nth["failure_min"])
    if float(nth["success_max"]) == float(nth["failure_min"]):
        return {
            "success": f"过前置门槛（{min_sample_rule}）且护栏未破线，主指标 <= {smax} {unit}",
            "failure": f"任一护栏破线，或过前置门槛后主指标 > {fmin} {unit}",
            "inconclusive": f"未过前置门槛（{min_sample_rule}）；无中间灰区",
        }
    return {
        "success": f"过前置门槛（{min_sample_rule}）且护栏未破线，主指标 <= {smax} {unit}",
        "failure": f"任一护栏破线，或过前置门槛后主指标 >= {fmin} {unit}",
        "inconclusive": f"未过前置门槛（{min_sample_rule}），或护栏未破线且主指标落入灰区 ({smax}, {fmin}) {unit}",
    }
