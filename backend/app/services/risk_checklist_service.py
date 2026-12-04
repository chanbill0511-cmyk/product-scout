"""上架前风险检查清单。

把风险扫描结果转为运营能执行的 checklist。它不是法律结论，只负责告诉用户
哪些项已通过、待确认、需复核或阻断，以及上架前要收集什么证据。
"""


def build_prelaunch_checklist(risk_payload: dict) -> dict:
    dimensions = risk_payload.get("dimensions") or {}
    design = risk_payload.get("design_patent") or {}
    missing_certs = risk_payload.get("missing_certs") or []
    warning_flags = risk_payload.get("warning_flags") or []
    category_context = risk_payload.get("category_context") or {}

    items = [
        _patent_item(risk_payload, dimensions.get("patent") or {}),
        _design_item(design),
        _trademark_item(dimensions.get("trademark") or {}),
        _compliance_item(dimensions.get("compliance") or {}, missing_certs),
        _platform_item(dimensions.get("platform") or {}, warning_flags),
        _supply_chain_item(dimensions.get("supply_chain") or {}),
        _documents_item(missing_certs, category_context),
    ]
    gate = _overall_gate(items)
    return {
        "gate": gate,
        "label": {
            "PASS": "可进入下一步验证",
            "NEEDS_REVIEW": "待确认后再上架",
            "BLOCKED": "阻断，不建议上架",
        }.get(gate, gate),
        "summary": _summary(gate, items),
        "items": items,
        "required_before_launch": [
            item["title"] for item in items
            if item["status"] in {"PENDING", "NEEDS_REVIEW", "BLOCKED"}
        ],
        "documents_to_collect": _documents_to_collect(missing_certs, design),
        "disclaimer": "该清单用于上架前排雷和资料准备，不构成法律意见或不侵权保证。",
    }


def _patent_item(payload: dict, dim: dict) -> dict:
    performed = bool(payload.get("patent_search_performed"))
    score = _score(dim)
    if not performed:
        return _item(
            "patent",
            "实用/发明专利检索",
            "PENDING",
            "未执行正式专利检索，不能作为放行依据。",
            ["执行 USPTO/Google Patents/目标市场专利检索", "高风险结构委托 FTO 复核"],
        )
    return _score_item("patent", "实用/发明专利检索", score, dim.get("detail", ""), ["保存检索记录和高相关专利比对结论"])


def _design_item(design: dict) -> dict:
    if not design:
        return _item(
            "design_patent",
            "外观专利/设计权粗筛",
            "PENDING",
            "未启用外观专利粗筛，产品外观仍待确认。",
            ["上传产品图或图片 URL", "执行外观专利粗筛并人工复核高相似候选"],
        )
    gate = design.get("risk_gate")
    if gate in {"BLOCKED", "HIGH_RISK"}:
        status = "BLOCKED" if gate == "BLOCKED" else "NEEDS_REVIEW"
    elif not design.get("search_executed"):
        status = "PENDING"
    else:
        status = "PASS" if gate == "PASS" else "NEEDS_REVIEW"
    return _item(
        "design_patent",
        "外观专利/设计权粗筛",
        status,
        f"{design.get('legal_status') or '待确认'}；风险分 {design.get('design_risk_score', 0)}。",
        (design.get("next_actions") or ["保存外观检索证据", "高相似候选交由律师复核"])[:4],
    )


def _trademark_item(dim: dict) -> dict:
    return _score_item("trademark", "商标词和品牌词检查", _score(dim), dim.get("detail", ""), ["检查标题、五点和图片中是否含品牌/认证/平台敏感词"])


def _compliance_item(dim: dict, missing_certs: list) -> dict:
    if missing_certs:
        cert_names = [c.get("id") or c.get("name") for c in missing_certs[:5] if isinstance(c, dict)]
        return _item(
            "compliance",
            "目标市场合规认证",
            "NEEDS_REVIEW",
            f"缺失或待确认认证：{'、'.join(cert_names) or len(missing_certs)}。",
            ["向供应商索要认证报告/证书编号", "确认认证覆盖产品型号和目标市场", "认证未确认前不要创建正式 Listing"],
        )
    return _score_item("compliance", "目标市场合规认证", _score(dim), dim.get("detail", ""), ["保存供应商认证文件和检测报告"])


def _platform_item(dim: dict, warning_flags: list) -> dict:
    status = "NEEDS_REVIEW" if warning_flags else _status_from_score(_score(dim))
    return _item(
        "platform",
        "亚马逊平台政策与敏感词",
        status,
        dim.get("detail") or ("存在警告标志：" + "、".join(warning_flags) if warning_flags else "未见明显平台风险"),
        ["检查类目准入、禁限售和敏感词", "避免未经证明的功效、医疗、安全绝对化宣称"],
    )


def _supply_chain_item(dim: dict) -> dict:
    return _score_item("supply_chain", "供应链与物流风险", _score(dim), dim.get("detail", ""), ["确认供应商资质、交期、质检标准和关税税率"])


def _documents_item(missing_certs: list, category_context: dict) -> dict:
    docs = ["供应商营业/工厂资质", "采购合同和发票", "产品图版本记录", "样品测试记录"]
    docs.extend([c.get("id") or c.get("name") for c in missing_certs if isinstance(c, dict)])
    if (category_context.get("risk_category") or "") in {"electronics", "toys", "baby", "health", "pet_supplies"}:
        docs.append("产品责任险/测试报告")
    return _item(
        "documents",
        "上架资料包",
        "NEEDS_REVIEW",
        "上架前需要把合规、供应商、图片和样品证据归档。",
        [f"收集：{doc}" for doc in _dedupe(docs)[:8]],
    )


def _score_item(key: str, title: str, score: float, detail: str, actions: list[str]) -> dict:
    return _item(key, title, _status_from_score(score), detail or f"风险分 {score}", actions)


def _item(key: str, title: str, status: str, detail: str, actions: list[str]) -> dict:
    return {
        "key": key,
        "title": title,
        "status": status,
        "detail": detail,
        "actions": actions,
    }


def _overall_gate(items: list[dict]) -> str:
    statuses = {item["status"] for item in items}
    if "BLOCKED" in statuses:
        return "BLOCKED"
    if statuses & {"PENDING", "NEEDS_REVIEW"}:
        return "NEEDS_REVIEW"
    return "PASS"


def _summary(gate: str, items: list[dict]) -> str:
    pending = sum(1 for item in items if item["status"] in {"PENDING", "NEEDS_REVIEW"})
    blocked = sum(1 for item in items if item["status"] == "BLOCKED")
    if blocked:
        return f"有 {blocked} 项阻断风险，停止推进并先做复核。"
    if pending:
        return f"有 {pending} 项上架前必须确认，未完成前不要放行。"
    return "核心风险项已完成初筛，可以进入样品和小批量验证。"


def _documents_to_collect(missing_certs: list, design: dict) -> list[str]:
    docs = ["供应商报价单", "样品确认记录", "产品图片版本记录", "质检标准"]
    docs.extend([c.get("name") or c.get("id") for c in missing_certs if isinstance(c, dict)])
    if design:
        docs.append("外观专利检索记录")
    return _dedupe(docs)


def _status_from_score(score: float) -> str:
    if score >= 80:
        return "BLOCKED"
    if score >= 45:
        return "NEEDS_REVIEW"
    return "PASS"


def _score(dim: dict) -> float:
    try:
        return float(dim.get("score", 0))
    except (TypeError, ValueError):
        return 0


def _dedupe(items: list) -> list:
    seen = set()
    result = []
    for item in items:
        if not item:
            continue
        value = str(item)
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
