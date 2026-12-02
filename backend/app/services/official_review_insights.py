"""Build evidence-linked official insights and a limited cloud hypothesis input."""

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.integrations.ai_provider import DeepSeekProvider
from app.services.amazon_market_research_service import digest

NAMESPACE = "official_review_cloud_insights"
VERSION = 1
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


def deeper_findings(positives, negatives, disagreements):
    needs = [row for row in negatives if not row["historical"]]
    active_strengths = [row for row in positives if row["evidence_level"] == "observed"]
    issues = [
        {"title": row["label"], "observation": "官方记录了此负向主题。",
         "hypothesis": HYPOTHESES.get(row["dimension"], ""),
         "action": actions_for(row), "refs": [row["id"]],
         "status": "优先核对" if row["evidence_level"] == "observed" else "线索有限"}
        for row in needs[:4]
    ]
    contexts = [
        {"title": STAGES[row["dimension"]], "observation": f"「{row['label']}」可以作为这一环节的检查线索。",
         "action": actions_for(row), "refs": [row["id"]], "status": "按主题推导的核验情境"}
        for row in [*active_strengths, *needs] if row["dimension"] in STAGES
    ]
    by_stage = {}
    for row in contexts:
        by_stage.setdefault(row["title"], row)
    combined = []
    if active_strengths and disagreements:
        strength, pair = active_strengths[0], disagreements[0]
        combined.append({"title": f"保留{strength['label']}体验，先核对{pair['positive']['label']}",
                         "observation": "前一项有主要正向信号，后一项在正负反馈中均有记录。",
                         "action": actions_for(pair["negative"]), "status": "选品建议",
                         "refs": list(dict.fromkeys([strength["id"], pair["positive"]["id"], pair["negative"]["id"]]))})
    elif active_strengths and len(active_strengths) > 1:
        a, b = active_strengths[:2]
        combined.append({"title": f"同时核对{a['label']}和{b['label']}体验",
                         "observation": "两项分别出现在商品正向主题中。",
                         "action": "用同一件样品分别完成两项体验检查。", "status": "选品建议", "refs": [a["id"], b["id"]]})
    return {"issues": issues, "contexts": list(by_stage.values())[:5], "combined": combined}


def cloud_input(report):
    """Allowlisted, locally synthesized cues. Never copy official rows or metrics."""
    groups = []
    for row in [*report["strengths"], *report["pain_points"]]:
        if row["historical"] or not row["dimension"]:
            continue
        groups.append((row["dimension"], "保留体验" if row["sentiment"] == "positive" else "验样观察", [row["id"]]))
    for pair in report["disagreements"][:3]:
        dimension = pair["positive"]["dimension"]
        if dimension:
            groups.insert(0, (dimension, "同类反馈有分歧", [pair["positive"]["id"], pair["negative"]["id"]]))
    refs, signals, used = {}, [], set()
    for dimension, cue, ids in groups:
        if (dimension, cue) in used:
            continue
        used.add((dimension, cue))
        token = f"S{len(signals) + 1}"
        signals.append({"id": token, "dimension": DIMENSIONS[dimension][0], "cue": cue})
        refs[token] = ids
    return {"signals": signals}, refs


class CloudFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["验样方法", "可能原因", "综合建议"]
    title: str = Field(min_length=1, max_length=60)
    hypothesis: str = Field(default="", max_length=160)
    action: str = Field(min_length=1, max_length=220)
    support: list[str] = Field(min_length=1, max_length=5)


class CloudOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[CloudFinding] = Field(min_length=1, max_length=8)


def cloud_identity(report, config):
    payload, _ = cloud_input(report)
    return digest([VERSION, report["report_id"], config.model, config.api_base, payload])


def read_cloud(db, report, config):
    with db.read() as tx:
        row = tx.get(NAMESPACE, cloud_identity(report, config))
        return row.payload if row else None


async def _call_cloud(config, payload, refs):
    provider = DeepSeekProvider(replace(config, max_tokens=1800, temperature=0.2))
    text = await provider.chat(
        [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        "你收到的是本地筛选出的通用商品体验线索。按线索给中文样品核验方案。"
        "原因必须写成可核验的假设，优先解释如何实际测试。不要推断人群、商品事实、频率、评分、数值、退货率或编造引语。"
        "每项引用一个或多个输入 id。仅返回 JSON "
        '{"findings":[{"kind":"验样方法","title":"标题","hypothesis":"待验证假设","action":"操作方法","support":["S1"]}]}。',
        json_output=True,
    )
    result = CloudOutput.model_validate_json(text)
    findings = []
    for item in result.findings:
        if not set(item.support) <= refs.keys() or re.search(r"\d|[%％“”]", item.title + item.hypothesis + item.action):
            raise ValueError("Invalid cloud insight")
        if not item.title.strip() or not item.action.strip():
            raise ValueError("Missing cloud insight")
        findings.append({**item.model_dump(exclude={"support"}),
                         "refs": list(dict.fromkeys(row for key in item.support for row in refs[key]))})
    return findings


_inflight = {}


async def generate_cloud(db, report, config, still_current):
    old = read_cloud(db, report, config)
    if old:
        return old
    identity = cloud_identity(report, config)
    async def execute():
        payload, refs = cloud_input(report)
        findings = await _call_cloud(config, payload, refs)
        still_current()
        stamp = datetime.now(timezone.utc).isoformat()
        value = {"model": config.model, "generated_at": stamp, "findings": findings}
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
