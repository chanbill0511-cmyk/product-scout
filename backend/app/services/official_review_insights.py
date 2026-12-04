"""Build evidence-linked official insights and a limited cloud hypothesis input."""

import asyncio
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
import json
import re
from unicodedata import normalize

import httpx
from pydantic import BaseModel, Field

from app.integrations.ai_provider import DeepSeekProvider
from app.services.amazon_market_research_service import digest

NAMESPACE = "official_review_cloud_insights"
VERSION = 3
# These are application-defined dimensions and tests. Amazon topic labels are
# matched locally; the model only receives these dimensions and anonymous cues.
DIMENSIONS = {
    "fit": ("尺寸与适配", r"size|dimension|fit|width|compact|capacity", "把实物放入格间，实测净宽、深度和拿取余量。"),
    "organization": ("收纳与取用", r"organizing|organization|storage|compartment|accessibility", "按日常使用方式摆放同一批物品，核对分类和取用是否方便。"),
    "care": ("清洁与维护", r"clean|wash|drain|sanita|hygiene", "装满后按正常步骤拆洗，记录拆卸、积水和复装表现。"),
    "dispensing": ("分配与出液", r"dispens|leak|pump", "先核对样品是否有对应配件，再验证卡顿、滴漏和拆洗。"),
    "setup": ("安装与组装", r"assembl|install|instruction|setup", "按随箱说明完成首次组装，记录卡点和缺件。"),
    "durability": ("稳定性与耐用性", r"stabil|unstable|durab|sturdy|strength|rust|build quality", "在空载和常用负载下试放，检查晃动、变形与表面变化。"),
    "appearance": ("外观与材质", r"material|plastic|color|appearance|design|look|finish", "在自然光下将样品与主图、材质说明逐项对照。"),
    "expectation": ("宣传与实物", r"advertis|description|actual|expectation|mislead", "逐项核对详情页承诺、实物配置和尺寸。"),
    "packaging": ("包装与配件", r"packag|missing|damag|broken|accessor", "按装箱清单核对配件、保护结构和外观损伤。"),
    "charging": ("充电与理线", r"charg|cable|wire", "先核对变体是否具备理线或充电相关结构，再带实际线材测适配。"),
}
HYPOTHESES = {
    "fit": "总尺寸与实际可用空间可能不同，装入常用物品后的拿取余量也可能不足。",
    "care": "清洁所需的准备步骤、可拆程度或积水位置可能影响实际体验。",
    "dispensing": "若样品带相关配件，装载条件或机构阻力可能影响操作。",
    "setup": "装配方向、零件匹配或说明图示可能增加首次操作难度。",
    "durability": "受力点、底座或使用表面不同，可能导致稳定性表现不同。",
    "appearance": "页面图示与不同光线下的实物观感可能存在差异。",
    "expectation": "详情页对适配范围、材质或配件的表达可能让人形成不同预期。",
    "packaging": "异常可能来自装箱漏项或保护不足，需要开箱核验。",
    "charging": "是否支持取决于产品配置和线材尺寸，先核对样品结构。",
}
STAGES = {"setup": "安装与首次使用", "organization": "日常收纳", "care": "清洁维护",
          "packaging": "收货与开箱", "durability": "稳定性使用检查"}


def _kind(topic):
    return next((key for key, (_, pattern, _) in DIMENSIONS.items() if re.search(pattern, topic, re.I)), None)


def actions_for(row):
    return DIMENSIONS[row["dimension"]][2] if row.get("dimension") else "用实物核对该主题在当前商品上的具体表现。"


def decorate(rows):
    for row in rows:
        row["dimension"] = _kind(row["topic"]) or next((kind for label in row.get("subtopics", []) if (kind := _kind(label))), None)
        observed = row["mentions"]
        row["evidence_level"] = ("historical" if row["historical"] else "unknown" if observed is None
                                 else "limited" if observed <= 2 else "observed")


def _mentions(row):
    return f"{row['mentions']} 次提及" if row["mentions"] is not None else "提及量未返回"


def _decision_patterns(rows, disagreements):
    strengths = {}
    for row in sorted(rows, key=lambda item: -(item["mentions"] or 0)):
        if row["sentiment"] == "positive" and row["evidence_level"] == "observed":
            strengths.setdefault(row["dimension"], row)
    combined = []
    organization, care = strengths.get("organization"), strengths.get("care")
    fit = next((pair for pair in disagreements if pair["positive"]["dimension"] == "fit"
                and pair["positive"]["evidence_level"] == "observed"), None)
    if organization and fit:
        positive, negative = fit["positive"], fit["negative"]
        combined.append({
            "title": "保留分类收纳，把尺寸适配列为样品放行条件",
            "observation": f"{organization['label']}有 {_mentions(organization)}；{positive['label']}正向 {_mentions(positive)}，"
                           f"负向 {_mentions(negative)}。正负反馈并存，适用边界需要结合实物验证。",
            "hypothesis": "固定分格可能兼顾台面秩序和快速取用，但在窄台面或放入偏宽的物品时，格位与取用空间可能相互挤占。",
            "action": "在正常与偏窄的台面上试摆同一组常用物品。分别记录产品外廓、格内净尺寸及取出物品所需空间。",
            "decision": "目标物件能稳定放入且取出时无需挪动邻格，才将对应适配范围写入页面；否则先改格位或收窄适配承诺。",
            "status": "先验适配", "refs": [organization["id"], positive["id"], negative["id"]],
        })
    if organization and care:
        combined.append({
            "title": "验证日常好取用能否延续到满载后的清洁",
            "observation": f"{organization['label']}和{care['label']}分别有 {_mentions(organization)}和 {_mentions(care)}。"
                           "两组记录分别支持取用和维护，无法据此判断二者是否出自同一批买家。",
            "hypothesis": "隔间有助于分类，但接缝、积水或难以复装的部位可能增加满载后的维护成本。",
            "action": "用同一批物品连续完成收纳、取用、拆洗、沥干和复装，记录积水点、难触达处及必须清空的格位。",
            "decision": "保留能维持取用顺序的结构；若清洗必须腾空全部格位，优先验证局部拆洗或更易触达的结构。",
            "status": "保留并验证", "refs": [organization["id"], care["id"]],
        })
    expectation = next((row for row in rows if row["dimension"] == "expectation"
                        and row["sentiment"] == "negative" and not row["historical"]
                        and (row["mentions"] or 0) > 0), None)
    if fit and expectation:
        size = fit["negative"]
        combined.append({
            "title": "区分实物适配缺口和详情页预期偏差",
            "observation": f"{size['label']}负向 {_mentions(size)}，{expectation['label']}负向 {_mentions(expectation)}。"
                           "两条主题无法说明同一买家遇到了两种问题。",
            "hypothesis": "即使样品能容纳常规物品，示意比例或只标外廓尺寸也可能让用户高估格内空间。",
            "action": "让试用者先按页面说明预测哪些物品能放入，再用实物试装并记录预期与结果不一致的部位。",
            "decision": "若实物符合目标规格但预测有偏差，补格内尺寸和适配示例；若目标物品实际放不进，先调整结构或限定适配范围。",
            "status": "分辨结构与页面问题", "refs": [size["id"], expectation["id"]],
        })
    return combined


def deeper_findings(positives, negatives, disagreements, rows):
    needs = [row for row in negatives if not row["historical"]]
    active_strengths = [row for row in positives if row["evidence_level"] == "observed"]
    issues_by_dimension = {}
    for row in needs:
        issues_by_dimension.setdefault(row["dimension"] or row["id"], []).append(row)
    issues = []
    for related in issues_by_dimension.values():
        row = related[0]
        observation = "；".join(f"{item['label']}：{_mentions(item)}" for item in related)
        supported = any(item["evidence_level"] == "observed" for item in related)
        issues.append({"title": DIMENSIONS[row["dimension"]][0] if row["dimension"] else row["label"],
                       "observation": observation,
                       "hypothesis": HYPOTHESES.get(row["dimension"], ""),
                       "action": actions_for(row), "refs": [item["id"] for item in related],
                       "status": "优先核对" if supported else "线索有限"})
    contexts = [
        {"title": STAGES[row["dimension"]], "observation": f"「{row['label']}」可以作为这一环节的检查线索。",
         "action": actions_for(row), "refs": [row["id"]], "status": "按主题推导的核验情境"}
        for row in [*active_strengths, *needs] if row["dimension"] in STAGES
    ]
    by_stage = {}
    for row in contexts:
        by_stage.setdefault(row["title"], row)
    combined = _decision_patterns(rows, disagreements)
    if not combined and active_strengths and disagreements:
        strength, pair = active_strengths[0], disagreements[0]
        combined.append({"title": f"保留{strength['label']}体验，先核对{pair['positive']['label']}",
                         "observation": "前一项有主要正向信号，后一项在正负反馈中均有记录。",
                         "action": actions_for(pair["negative"]), "status": "选品建议",
                         "refs": list(dict.fromkeys([strength["id"], pair["positive"]["id"], pair["negative"]["id"]]))})
    elif not combined and active_strengths and len(active_strengths) > 1:
        a, b = active_strengths[:2]
        combined.append({"title": f"同时核对{a['label']}和{b['label']}体验",
                         "observation": "两项分别出现在商品正向主题中。",
                         "action": "用同一件样品分别完成两项体验检查。", "status": "选品建议", "refs": [a["id"], b["id"]]})
    return {"issues": issues[:4], "contexts": list(by_stage.values())[:5], "combined": combined}


_EXPERIENCE_TAGS = tuple((label, re.compile(pattern, re.I)) for label, pattern in (
    ("拉出或取用", r"\b(?:pull(?:ed|ing)?|slide(?:s|d)?|take out)\b"),
    ("限位或脱落", r"\b(?:stopper|fell|falls?|falling|tip(?:ped)? over|drop(?:ped)?)\b"),
    ("粘贴或固定", r"\b(?:adhesive|tape|stick(?:y|ing)?|mount(?:ed|ing)?)\b"),
    ("带纹理表面", r"\b(?:textured?|rough)\b"),
    ("遇水或潮湿", r"\b(?:wet|moist|damp)\b"),
    ("承载或负重", r"\b(?:heavy|weight|load(?:ed|ing)?|full)\b"),
))


def cloud_input(report, *, legacy=False, version=None, include_context=True):
    """Allowlisted, locally synthesized cues. Never copy official rows or metrics."""
    groups = []
    rows = [*report["strengths"], *report["pain_points"]] if legacy else sorted(
        report["topics"], key=lambda row: (row["evidence_level"] != "observed", -(row["mentions"] or 0)))
    for row in rows:
        if row["historical"] or not row["dimension"]:
            continue
        cue = ("保留体验" if row["sentiment"] == "positive" else "验样观察") if legacy else {
            ("positive", True): "有正向体验依据", ("negative", True): "有负向反馈依据",
            ("positive", False): "初步正向线索", ("negative", False): "低样本负向线索",
        }[(row["sentiment"], row["evidence_level"] == "observed")]
        groups.append((row["dimension"], cue, [row["id"]]))
    for pair in report["disagreements"][:3]:
        dimension = pair["positive"]["dimension"]
        if dimension:
            cue = "同类反馈有分歧"
            if not legacy and pair["negative"]["evidence_level"] != "observed":
                cue = "有正负反馈，负向依据有限"
            groups.insert(0, (dimension, cue, [pair["positive"]["id"], pair["negative"]["id"]]))
    if not legacy and (version or VERSION) >= 3:
        # Keep negative evidence available for the cause section when positive themes dominate by volume.
        groups.sort(key=lambda item: item[1] not in _NEGATIVE_CUES)
    refs, signals, used = {}, [], set()
    topics = {row["id"]: row for row in rows} if not legacy and include_context and (version or VERSION) >= 3 else {}
    for dimension, cue, ids in groups:
        if (dimension, cue) in used:
            continue
        if not legacy and len(signals) == 15:
            break
        token = f"S{len(signals) + 1}"
        used.add((dimension, cue))
        signals.append({"id": token, "dimension": DIMENSIONS[dimension][0], "cue": cue})
        refs[token] = list(ids)
    for signal in signals if topics else ():
        texts = [clip["text"] for ref in refs[signal["id"]] for source in topics.get(ref, {}).get("sources", ())
                 if not source.get("historical") for clip in source.get("review_snippets", ())]
        context = [label for label, pattern in _EXPERIENCE_TAGS if any(pattern.search(text) for text in texts)]
        if context:
            signal["experience_tags"] = context
    payload = {"signals": signals}
    if not legacy:
        product = report.get("product") or {}
        description = " ".join(product.get(key) or "" for key in ("title", "class_name"))
        if re.search(r"\b(toothbrush holder|bathroom (counter )?organi[sz]er)", description, re.I):
            payload["context"] = "浴室台面收纳"
        elif (version or VERSION) >= 3 and re.search(r"\bshower cadd(?:y|ies)\b", description, re.I):
            payload["context"] = "淋浴墙面收纳"
    return payload, refs


class CloudOutput(BaseModel):
    findings: list[object] = Field(min_length=1, max_length=12)


_SECTION_KINDS = {"causes": "原因假设", "scenarios": "使用情境", "synthesis": "设计取舍"}
_NEGATIVE_CUES = {"有负向反馈依据", "低样本负向线索", "同类反馈有分歧", "有正负反馈，负向依据有限"}


class OfficialCloudError(Exception):
    def __init__(self, code: str, status: int = 502, *, rejections=None):
        self.code = code
        self.status = status
        self.rejections = rejections or {}
        super().__init__(code)


def cloud_identity(report, config, *, legacy=False, version=None, include_context=True):
    payload, _ = cloud_input(report, legacy=legacy, version=version, include_context=include_context)
    return digest([1 if legacy else version or VERSION, report["report_id"], config.model, config.api_base, payload])


def read_cloud(db, report, config, *, include_legacy=True):
    with db.read() as tx:
        row = tx.get(NAMESPACE, cloud_identity(report, config))
        if row:
            return row.payload
        if include_legacy:
            previous_context = tx.get(NAMESPACE, cloud_identity(report, config, include_context=False))
            if previous_context:
                return previous_context.payload
            previous = tx.get(NAMESPACE, cloud_identity(report, config, version=2))
            if previous:
                return previous.payload
            old = tx.get(NAMESPACE, cloud_identity(report, config, legacy=True))
            return {**old.payload, "version": 1} if old else None
        return None


async def _call_cloud(config, payload, refs):
    provider = DeepSeekProvider(replace(config, max_tokens=4200, temperature=0.2))
    prompt = (
        "你是选品研究员。根据匿名体验线索，用简体中文分别分析三个章节。每章一到两条，每字段尽量一句话；"
        "证据不足则返回空数组。experience_tags 是固定词表的观察方向，不表示标签之间必然存在因果。反馈排行、提及量等统计由本机计算。"
        "causes 分析常见差评问题和可能原因：只从负向或正负分歧线索出发，写出问题、可能触发的条件和复现办法。"
        "scenarios 分析待核验的使用情境：scenario 写具体环境或使用环节，task 写用户此时要完成的操作与目标，"
        "再写可能受影响的体验和验样动作。情境是用于验证的推演，不能声称已识别买家群体或某场景的频率。"
        "synthesis 给出综合洞察：必须引用两个不同维度，说明保留什么、两者怎么相互影响、优先验证什么，"
        "decision 写清哪种验样结果意味着保留、改规格或改说明。三个章节不要复述同一条判断。"
        "每项 support 只填写已提供的编号。标题、观察、可能原因、情境和任务使用定性文字。"
        "action 或 decision 可提出有单位的待执行测试条件。任何字段都不编造商品规格、评论原文、销量、评分或统计。"
        '仅返回 JSON：{"causes":[{"title":"待复现的问题","observation":"反馈线索","hypothesis":"触发条件与原因",'
        '"action":"如何复现","support":["S2"]}],"scenarios":[{"title":"待验证的场景","scenario":"环境或环节",'
        '"task":"用户要完成的任务","action":"如何模拟","support":["S1"]}],"synthesis":[{"title":"设计取舍",'
        '"observation":"两个体验的关联","action":"优先验样","decision":"不同结果如何决策","support":["S1","S2"]}]}。'
    )
    try:
        text = await provider.chat(
            [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}], prompt,
            json_output=True, raise_http_errors=True,
        )
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        code, response_status = {
            400: ("CLOUD_MODEL_REQUEST_REJECTED", 502),
            401: ("CLOUD_KEY_REJECTED", 502), 403: ("CLOUD_KEY_REJECTED", 502),
            402: ("CLOUD_BALANCE_REQUIRED", 402), 404: ("CLOUD_MODEL_REQUEST_REJECTED", 502),
            429: ("CLOUD_RATE_LIMITED", 429),
        }.get(status, ("CLOUD_PROVIDER_ERROR", 502))
        raise OfficialCloudError(code, response_status) from None
    except httpx.TimeoutException:
        raise OfficialCloudError("CLOUD_PROVIDER_TIMEOUT", 504) from None
    except httpx.HTTPError:
        raise OfficialCloudError("CLOUD_PROVIDER_CONNECTION_FAILED") from None
    except (ValueError, KeyError, TypeError, IndexError):
        raise OfficialCloudError("CLOUD_RESPONSE_UNREADABLE") from None

    if not isinstance(text, str) or not text.strip():
        raise OfficialCloudError("CLOUD_RESPONSE_EMPTY")
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text, flags=re.I)
    try:
        result = json.loads(text)
    except ValueError:
        raise OfficialCloudError("CLOUD_RESPONSE_UNREADABLE") from None
    return _validate_cloud_sections(result, payload, refs)


_FINDING_TEXT = ("title", "observation", "hypothesis", "action", "decision")
_FIELD_MAX = dict(zip(_FINDING_TEXT, (80, 240, 320, 360, 320))) | {"scenario": 160, "task": 180}
_CLOUD_KINDS = ("设计取舍", "原因假设", "使用情境")
_LIST_MARKER = re.compile(r"^[ \t]*(?:(?:\d{1,2})[.、)）．:：]|[（(]\d{1,2}[）)])[ \t]*(?!\d)", re.M)
_HAS_NUMBER = re.compile(r"\d|[%％]|百分之|[一二三四五六七八九十两半]+成(?:的|以上|以下|左右|买家|用户|$)")
_STATS_OR_SPEC = re.compile(
    r"销量|销售额|购买量|购买率|评论数|评价数|提及量|评分|均星|星级|占比|"
    r"百分比|退货率|发生率|故障率|通过率|标称|额定|认证|承重上限|最大承重|可承重|能承重|"
    r"(?:官方|厂商|商家|卖家)(?:称|确认|给出)|(?:评论|评价|买家|用户)(?:显示|称|提到|反馈|报告|表示)|实测(?:证实|显示|表明)"
)
_TEST_CONTEXT = re.compile(
    r"测试|试验|验样|核验|验证|试装|对照|观察|测量|实测|记录|计时|静置|等待|"
    r"固化|晾干|加载|挂载|悬挂|挂上|承载|置于|放入|放置|装入|重复|循环|检查|施加|"
    r"模拟|调到|调至|维持|保持|抽取|比较"
)
_TEST_QUANTITY = re.compile(
    r"(?<![a-z0-9.])\d+(?:\.\d+)?(?:\s*[-–~～至]\s*\d+(?:\.\d+)?)?\s*"
    r"(?:小时|分钟|秒钟|毫秒|秒|天|周|次|轮|组|件|套|遍|档|毫米|厘米|米|千克|公斤|克|磅|"
    r"盎司|升|毫升|摄氏度|度|°\s*[CF]?|mm|cm|kg|lbs?|oz|ml|ms|min|sec|hr|"
    r"g|m|h|s|l|N)(?![a-z0-9])",
    re.I,
)


def _numeric_rejection(key, value):
    has_test_parameters = False
    for clause in re.split(r"[。；;！!?？\n]", normalize("NFKC", value)):
        if not _HAS_NUMBER.search(clause):
            continue
        if key not in {"action", "decision"} or _STATS_OR_SPEC.search(clause) or re.search(r"%|百分之", clause):
            return "numeric_claim", False
        if not _TEST_CONTEXT.search(clause) or _HAS_NUMBER.search(_TEST_QUANTITY.sub("", clause)):
            return "invalid_test_parameter", False
        has_test_parameters = True
    return None, has_test_parameters


def _finding_text(key, raw):
    if isinstance(raw, list) and 0 < len(raw) <= 6 and all(isinstance(item, str) for item in raw):
        raw = "\n".join(raw)
    if not isinstance(raw, str):
        return "", "field_shape", False
    text = _LIST_MARKER.sub("", raw).strip()
    minimum = 2 if key == "title" else 6
    if len(text) > _FIELD_MAX[key] or len(re.sub(r"\W", "", text)) < minimum:
        return "", "field_shape", False
    reason, has_parameters = _numeric_rejection(key, text)
    return ("", reason, False) if reason else (text, None, has_parameters)


def _support_tokens(value):
    entries = [value] if isinstance(value, str) else value
    if not isinstance(entries, list) or not entries:
        return []
    keys = []
    for entry in entries:
        if not isinstance(entry, str):
            return None
        cleaned = normalize("NFKC", entry).upper()
        # Accept formatting variants only. Never infer the topic from prose.
        parts = re.split(r"[\s,、;，；\[\]()]+", cleaned.strip())
        if any(not re.fullmatch(r"S[1-9]\d*", part) for part in parts if part):
            return None
        keys.extend(part for part in parts if part)
    return list(dict.fromkeys(keys))


def _validate_cloud_findings(result, payload, refs, *, section=None):
    findings, rejected, omitted = [], Counter(), Counter()
    dimensions = {entry["id"]: entry["dimension"] for entry in payload["signals"]}
    cross_dimension = len(set(dimensions.values())) >= 2
    seen_contents = set()
    for raw in result.findings:
        if not isinstance(raw, dict):
            rejected["field_shape"] += 1
            continue
        support = _support_tokens(raw.get("support"))
        if support == []:
            rejected["missing_reference"] += 1
            continue
        if not support or not set(support) <= refs.keys():
            rejected["unknown_reference"] += 1
            continue
        if len(support) > 5:
            rejected["field_shape"] += 1
            continue
        kind = _SECTION_KINDS[section] if section else raw.get("kind")
        if section == "causes" and not any(
            entry["id"] in support and entry["cue"] in _NEGATIVE_CUES for entry in payload["signals"]
        ):
            rejected["negative_reference_required"] += 1
            continue
        if kind == "设计取舍" and len({dimensions[key] for key in support}) < 2:
            rejected["tradeoff_dimensions"] += 1
            continue

        fields, failures, field_contents = {}, {}, set()
        has_test_parameters = False
        keys = ("action", "decision", "hypothesis", "observation", "title")
        if section == "scenarios":
            keys += ("scenario", "task")
        for key in keys:
            if section and key not in raw and key not in {"title", "scenario", "task"}:
                fields[key] = ""
                continue
            value, reason, parameters = _finding_text(key, raw.get(key))
            if reason:
                failures[key] = reason
            elif key != "title":
                content = re.sub(r"\W", "", value)
                if content in field_contents:
                    failures[key] = "duplicate"
                    value = ""
                else:
                    field_contents.add(content)
            fields[key] = value
            has_test_parameters |= bool(value and parameters)
        required = {"causes": ("hypothesis",), "scenarios": ("scenario", "task"), "synthesis": ("decision",)}.get(section, ())
        if any(not fields[key] for key in required):
            rejected["section_context_incomplete"] += 1
            continue
        if not any(fields[key] for key in ("action", "hypothesis", "decision")):
            rejected["no_usable_analysis"] += 1
            continue
        fingerprint = frozenset(field_contents)
        if fingerprint in seen_contents:
            rejected["duplicate"] += 1
            continue
        seen_contents.add(fingerprint)

        if kind not in _CLOUD_KINDS:
            failures["kind"] = "field_shape"
            kind = "核验建议"
        if not fields["title"]:
            fields["title"] = f"{dimensions[support[0]]}待核对"
        omitted.update(failures.values())
        findings.append({"kind": kind, **fields,
                         **({"proposed_test_parameters": True} if has_test_parameters else {}),
                         "refs": list(dict.fromkeys(row for key in support for row in refs[key]))})
    findings.sort(key=lambda entry: entry["kind"] != "设计取舍")
    if not findings and not section:
        raise OfficialCloudError("CLOUD_EVIDENCE_INSUFFICIENT", rejections=dict(rejected))
    partial = bool(omitted) or len(findings) < len(result.findings) or (
        cross_dimension and (len(findings) < 2 or findings[0]["kind"] != "设计取舍")
    )
    return findings[:8], partial, dict(rejected), dict(omitted)


def _validate_cloud_sections(raw, payload, refs):
    if not isinstance(raw, dict) or not any(name in raw for name in _SECTION_KINDS):
        raise OfficialCloudError("CLOUD_RESPONSE_UNREADABLE")
    sections, rejected, omitted = {}, Counter(), Counter()
    for name in _SECTION_KINDS:
        rows = raw.get(name, [])
        if not isinstance(rows, list):
            rejected["field_shape"] += 1
            sections[name] = []
            continue
        section, _, failures, omissions = _validate_cloud_findings(
            CloudOutput(findings=rows[:6]), payload, refs, section=name,
        ) if rows else ([], False, {}, {})
        sections[name] = section[:2]
        rejected.update(failures)
        omitted.update(omissions)
    if not any(sections.values()):
        raise OfficialCloudError("CLOUD_EVIDENCE_INSUFFICIENT", rejections=dict(rejected))
    signals = payload["signals"]
    applicable = {"scenarios"}
    if any(entry["cue"] in _NEGATIVE_CUES for entry in signals):
        applicable.add("causes")
    if len({entry["dimension"] for entry in signals}) >= 2:
        applicable.add("synthesis")
    partial = bool(rejected or omitted or any(not sections[name] for name in applicable))
    return sections, partial, dict(rejected), dict(omitted)


_inflight = {}


async def generate_cloud(db, report, config, still_current):
    old = read_cloud(db, report, config, include_legacy=False)
    if old:
        return old
    identity = cloud_identity(report, config)
    async def execute():
        payload, refs = cloud_input(report)
        sections, partial, rejections, omissions = await _call_cloud(config, payload, refs)
        still_current()
        stamp = datetime.now(timezone.utc).isoformat()
        value = {"version": VERSION, "model": config.model, "generated_at": stamp, "sections": sections,
                 "has_experience_tags": any(signal.get("experience_tags") for signal in payload["signals"]),
                 "findings": [item for name in ("synthesis", "causes", "scenarios") for item in sections[name]],
                 "partial": partial, "rejections": rejections, "omissions": omissions}
        with db.write() as tx:
            row = tx.get(NAMESPACE, identity)
            if row:
                return row.payload
            tx.insert(NAMESPACE, identity, value, created_at=stamp)
        return value

    key = (db.path.resolve(), identity)
    task = _inflight.get(key)
    if task is None:
        task = asyncio.create_task(execute())
        _inflight[key] = task
        task.add_done_callback(lambda _: _inflight.pop(key, None))
    result = await asyncio.shield(task)
    still_current()
    return result
