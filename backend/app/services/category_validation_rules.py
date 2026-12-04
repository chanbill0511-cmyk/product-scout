"""类目默认验证清单 v1.0

为每个类目/选品标签自动生成验证任务，降低漏项风险。

每条规则包含:
  - trigger_tags: 触发选品标签
  - required_checks: 必须验证项
  - pass_criteria: 通过标准
  - fail_action: 不通过时的动作
  - priority: BLOCKING / HIGH / MEDIUM

验收标准:
  - 每个机会详情都有"下一步验证清单"
  - 清单按类目自动变化
  - 缺关键验证时不能放行 STRONG_BUY
"""


# ── 标签 → 验证规则 ──────────────────────────────────────────────
VALIDATION_RULES: dict[str, dict] = {

    # ── 食品接触 ──
    "food_contact": {
        "trigger_tags": ["food_contact"],
        "label": "食品接触材料与安全",
        "label_zh": "食品接触合规",
        "priority": "BLOCKING",
        "checks": [
            {
                "check_id": "food_contact_fda_lfgb",
                "action": "确认 FDA 食品接触合规",
                "detail": "美国市场需 FDA 21 CFR 食品接触材料声明；欧盟需 LFGB/EC 1935/2004",
                "pass_criteria": "供应商提供 FDA 合规声明或第三方测试报告",
                "fail_action": "不能放行 STRONG_BUY。需等待合规文件。",
                "cost_estimate": "$300-800",
                "timeline": "1-2 周",
                "priority": "BLOCKING",
            },
            {
                "check_id": "food_contact_material_declaration",
                "action": "获取材质声明",
                "detail": "确认 BPA-free、食品级 PP/硅胶/不锈钢等材质声明",
                "pass_criteria": "材质声明中无禁用物质",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$0-100",
                "timeline": "3-5 天",
                "priority": "HIGH",
            },
            {
                "check_id": "food_contact_supplier_report",
                "action": "获取供应商测试报告",
                "detail": "要求供应商提供第三方实验室的迁移测试/感官测试报告",
                "pass_criteria": "测试报告结论为通过",
                "fail_action": "标记 NEEDS_REVIEW，不能给 BUY",
                "cost_estimate": "$0（供应商提供）",
                "timeline": "1-2 周",
                "priority": "HIGH",
            },
        ],
    },

    # ── 儿童用品 ──
    "children": {
        "trigger_tags": ["children", "baby", "high_safety"],
        "label": "儿童用品安全合规",
        "label_zh": "儿童安全",
        "priority": "BLOCKING",
        "checks": [
            {
                "check_id": "children_cpsia",
                "action": "确认 CPSIA 合规",
                "detail": "美国市场所有儿童产品需符合 CPSIA，包括铅含量、邻苯二甲酸酯限制",
                "pass_criteria": "产品通过 CPSIA 要求的第三方测试",
                "fail_action": "不能放行 STRONG_BUY。必需 CPSIA。",
                "cost_estimate": "$500-2000",
                "timeline": "4-8 周",
                "priority": "BLOCKING",
            },
            {
                "check_id": "children_cpc",
                "action": "获取 Children's Product Certificate (CPC)",
                "detail": "所有儿童产品进口美国必须有 CPC 证书",
                "pass_criteria": "持有有效的 CPC 证书",
                "fail_action": "不能放行 STRONG_BUY",
                "cost_estimate": "包含在上述测试费用",
                "timeline": "与测试同步",
                "priority": "BLOCKING",
            },
            {
                "check_id": "children_age_grading",
                "action": "确认适用年龄分级",
                "detail": "明确产品适用年龄段（如 0-3 岁需满足更严格的 choking hazard 要求）",
                "pass_criteria": "年龄分级明确，测试标准与年龄段对应",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$0",
                "timeline": "设计阶段确认",
                "priority": "HIGH",
            },
            {
                "check_id": "children_choking_hazard",
                "action": "小零件窒息风险评估",
                "detail": "对于 3 岁以下儿童产品，确认无小零件窒息风险或已做 warning label",
                "pass_criteria": "通过小零件测试或已加警告标签",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$200-500",
                "timeline": "1-2 周",
                "priority": "HIGH",
            },
        ],
    },

    # ── 电池 ──
    "battery": {
        "trigger_tags": ["battery"],
        "label": "电池运输与安全",
        "label_zh": "电池合规",
        "priority": "BLOCKING",
        "checks": [
            {
                "check_id": "battery_un383",
                "action": "UN38.3 测试报告",
                "detail": "锂电池运输必须通过 UN38.3 测试（T1-T8 八项测试）",
                "pass_criteria": "持有 UN38.3 测试摘要报告",
                "fail_action": "不能放行 STRONG_BUY。无法运输。",
                "cost_estimate": "$1000-3000",
                "timeline": "4-8 周",
                "priority": "BLOCKING",
            },
            {
                "check_id": "battery_msds",
                "action": "获取 MSDS (SDS) 安全数据表",
                "detail": "电池产品需要 MSDS 供运输和仓储使用",
                "pass_criteria": "持有有效 MSDS",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$0（供应商提供）",
                "timeline": "3-5 天",
                "priority": "HIGH",
            },
            {
                "check_id": "battery_fcc",
                "action": "FCC 认证",
                "detail": "含无线功能的电池产品需要 FCC 认证",
                "pass_criteria": "通过 FCC Part 15 测试",
                "fail_action": "不能放行 STRONG_BUY",
                "cost_estimate": "$1500-5000",
                "timeline": "4-8 周",
                "priority": "BLOCKING",
            },
            {
                "check_id": "battery_transport_restrictions",
                "action": "确认运输限制",
                "detail": "确认锂含量/瓦时是否在运输限制内，FBA 是否接受",
                "pass_criteria": "产品参数在 FBA 危险品政策允许范围内",
                "fail_action": "标记 NEEDS_REVIEW，评估 FBM 是否可行",
                "cost_estimate": "$0",
                "timeline": "1-3 天",
                "priority": "HIGH",
            },
        ],
    },

    # ── 大件物流 ──
    "oversize": {
        "trigger_tags": ["oversize", "logistics"],
        "label": "大件物流验证",
        "label_zh": "大件物流",
        "priority": "HIGH",
        "checks": [
            {
                "check_id": "oversize_fba_dimensions",
                "action": "核实 FBA 大件尺寸分级",
                "detail": "确认产品包装尺寸落在哪个 FBA 尺寸分段（Small/Large Oversize/Special Oversize）",
                "pass_criteria": "产品不在 Special Oversize 或已确认可以 FBM",
                "fail_action": "Special Oversize 时标记 NEEDS_REVIEW，评估 FBM 可行性",
                "cost_estimate": "$0",
                "timeline": "1-2 天",
                "priority": "BLOCKING",
            },
            {
                "check_id": "oversize_storage_cost",
                "action": "核算大件仓储费",
                "detail": "按 FBA 费率表核算月度仓储费 + 长期仓储费（如适用）",
                "pass_criteria": "仓储费占售价比例 < 8%",
                "fail_action": "仓储费过高时标记 NEEDS_REVIEW",
                "cost_estimate": "$0",
                "timeline": "1-2 天",
                "priority": "HIGH",
            },
            {
                "check_id": "oversize_return_cost",
                "action": "核算退货成本",
                "detail": "大件退货 FBA 处理费 + 不可再售率预估",
                "pass_criteria": "预留退货缓冲利润 >= 5% 售价",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$0",
                "timeline": "1-2 天",
                "priority": "HIGH",
            },
            {
                "check_id": "oversize_damage_rate",
                "action": "评估破损率",
                "detail": "调研同类大件产品的退货/破损率数据",
                "pass_criteria": "预估破损率 < 3%",
                "fail_action": "破损率过高时增加破损缓冲成本",
                "cost_estimate": "$0",
                "timeline": "2-3 天",
                "priority": "MEDIUM",
            },
        ],
    },

    # ── 电子/小电器 ──
    "electronics_safety": {
        "trigger_tags": ["certification", "electronics", "appliance", "fcc"],
        "label": "电子产品安全合规",
        "label_zh": "电子安全",
        "priority": "HIGH",
        "checks": [
            {
                "check_id": "electronics_fcc_ul_etl",
                "action": "FCC / UL / ETL 认证",
                "detail": "电子产品美国市场需 FCC 认证；涉及安全需 UL/ETL 列名",
                "pass_criteria": "FCC 已取得；如有安全相关需 UL/ETL",
                "fail_action": "缺 FCC 不能放行 STRONG_BUY",
                "cost_estimate": "$2000-8000 (UL)",
                "timeline": "4-12 周",
                "priority": "BLOCKING",
            },
            {
                "check_id": "electronics_ce_rohs",
                "action": "CE / RoHS (欧洲市场)",
                "detail": "如同时做欧洲市场，需 CE 标志 + RoHS 合规",
                "pass_criteria": "CE + RoHS 已取得或已规划",
                "fail_action": "欧洲市场无法销售",
                "cost_estimate": "$1000-3000",
                "timeline": "2-4 周",
                "priority": "HIGH",
            },
        ],
    },

    # ── 美妆/护肤品 ──
    "beauty_compliance": {
        "trigger_tags": ["claims_sensitive", "ingredient", "beauty", "high_compliance"],
        "label": "美妆品合规验证",
        "label_zh": "美妆合规",
        "priority": "HIGH",
        "checks": [
            {
                "check_id": "beauty_fda_registration",
                "action": "确认 FDA 化妆品注册要求",
                "detail": "美国 MoCRA 法案要求化妆品设施注册和产品列名",
                "pass_criteria": "已完成或已规划 FDA 注册",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$200-500",
                "timeline": "1-2 周",
                "priority": "HIGH",
            },
            {
                "check_id": "beauty_claims_verification",
                "action": "功效宣称审查",
                "detail": "确认产品宣称不超出化妆品定义范围（否则需按药品申报）",
                "pass_criteria": "所有宣称均为化妆品级别，无治疗性宣称",
                "fail_action": "存在治疗性宣称时需重新评估或修改宣称",
                "cost_estimate": "$500-2000 (律师审核)",
                "timeline": "1-2 周",
                "priority": "HIGH",
            },
            {
                "check_id": "beauty_ingredient_review",
                "action": "成分合规审查",
                "detail": "确认所有成分在美国市场允许使用",
                "pass_criteria": "无禁用/限制成分",
                "fail_action": "标记 NEEDS_REVIEW，评估成分替换",
                "cost_estimate": "$300-800",
                "timeline": "1-2 周",
                "priority": "HIGH",
            },
        ],
    },

    # ── 膳食补充剂 / 食品 ──
    "ingestible": {
        "trigger_tags": ["ingestible", "high_compliance"],
        "label": "入口品类合规",
        "label_zh": "入口合规",
        "priority": "BLOCKING",
        "checks": [
            {
                "check_id": "ingestible_fda_registration",
                "action": "FDA 设施注册/产品列名",
                "detail": "食品需 FDA 食品设施注册；膳食补充剂需额外产品列名",
                "pass_criteria": "已完成 FDA 注册",
                "fail_action": "不能放行 STRONG_BUY。无 FDA 注册不能销售。",
                "cost_estimate": "$300-800",
                "timeline": "2-4 周",
                "priority": "BLOCKING",
            },
            {
                "check_id": "ingestible_label_compliance",
                "action": "标签合规审核",
                "detail": "确认 Nutrition Facts / Supplement Facts 标签合规",
                "pass_criteria": "标签经专业审核通过",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$300-1000",
                "timeline": "1-2 周",
                "priority": "HIGH",
            },
            {
                "check_id": "ingestible_ingredient_review",
                "action": "成分安全审查",
                "detail": "确认所有成分 GRAS 或 FDA 批准",
                "pass_criteria": "无禁用成分",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$500-1500",
                "timeline": "1-2 周",
                "priority": "HIGH",
            },
        ],
    },

    # ── 衣物/纺织品 ──
    "textile_compliance": {
        "trigger_tags": ["textile", "clothing", "fashion"],
        "label": "纺织品合规",
        "label_zh": "纺织合规",
        "priority": "MEDIUM",
        "checks": [
            {
                "check_id": "textile_flammability",
                "action": "阻燃测试",
                "detail": "美国 CPSC 要求某些纺织品进行阻燃测试",
                "pass_criteria": "通过 16 CFR 1610 阻燃测试",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$200-500",
                "timeline": "1-2 周",
                "priority": "HIGH",
            },
            {
                "check_id": "textile_care_label",
                "action": "护理标签合规",
                "detail": "FTC 要求所有服装带有可读的 care label",
                "pass_criteria": "care label 符合 FTC 要求",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$0",
                "timeline": "生产时处理",
                "priority": "MEDIUM",
            },
        ],
    },

    # ── 珠宝首饰 ──
    "jewelry_compliance": {
        "trigger_tags": ["jewelry", "material", "claims_sensitive"],
        "label": "珠宝合规",
        "label_zh": "珠宝合规",
        "priority": "HIGH",
        "checks": [
            {
                "check_id": "jewelry_lead_test",
                "action": "铅含量测试",
                "detail": "CPSIA 对儿童珠宝有严格铅含量限制，成人珠宝也有州法要求（CA Prop 65）",
                "pass_criteria": "通过 CPSIA 铅含量测试",
                "fail_action": "标记 NEEDS_REVIEW，儿童珠宝缺测试不能销售",
                "cost_estimate": "$200-500",
                "timeline": "1-2 周",
                "priority": "BLOCKING",
            },
            {
                "check_id": "jewelry_metal_claims",
                "action": "金属成分宣称验证",
                "detail": "如果宣称含贵金属/宝石，需提供检测报告",
                "pass_criteria": "检测报告与宣称一致",
                "fail_action": "标记 NEEDS_REVIEW",
                "cost_estimate": "$100-300",
                "timeline": "3-5 天",
                "priority": "MEDIUM",
            },
        ],
    },

    # ── 宠物食品 ──
    "pet_food_compliance": {
        "trigger_tags": ["pet", "ingestible", "high_compliance"],
        "label": "宠物食品合规",
        "label_zh": "宠物食品合规",
        "priority": "BLOCKING",
        "checks": [
            {
                "check_id": "pet_food_fda_affco",
                "action": "确认 FDA / AAFCO 合规",
                "detail": "美国宠物食品需符合 FDA 和 AAFCO 营养标准",
                "pass_criteria": "产品符合 AAFCO 营养标准，FDA 注册完成",
                "fail_action": "不能放行 STRONG_BUY",
                "cost_estimate": "$500-2000",
                "timeline": "4-8 周",
                "priority": "BLOCKING",
            },
        ],
    },

    # ── 汽车配件 ──
    "automotive_compliance": {
        "trigger_tags": ["fitment", "model_variant", "liability"],
        "label": "汽车配件验证",
        "label_zh": "汽配验证",
        "priority": "HIGH",
        "checks": [
            {
                "check_id": "automotive_fitment",
                "action": "车型适配验证",
                "detail": "确认产品适用的车型/年份列表准确",
                "pass_criteria": "有完整的 fitment 数据，与竞品一致",
                "fail_action": "标记 NEEDS_REVIEW，fitment 错误导致高退货",
                "cost_estimate": "$0",
                "timeline": "1-2 天",
                "priority": "HIGH",
            },
            {
                "check_id": "automotive_liability_insurance",
                "action": "产品责任险评估",
                "detail": "安全相关部件（刹车、转向等）考虑产品责任险",
                "pass_criteria": "已有责任险或明确不需要",
                "fail_action": "安全部件无保险 → 不建议进入",
                "cost_estimate": "$2000-5000/年",
                "timeline": "1-2 周",
                "priority": "BLOCKING",
            },
        ],
    },

    # ── 医疗用品 ──
    "medical_compliance": {
        "trigger_tags": ["medical", "high_compliance", "restricted"],
        "label": "医疗用品合规",
        "label_zh": "医疗合规",
        "priority": "BLOCKING",
        "checks": [
            {
                "check_id": "medical_fda_class",
                "action": "确认 FDA 医疗器械分类",
                "detail": "确认产品属于 Class I/II/III 哪一类，是否需要 510(k)/PMA",
                "pass_criteria": "已确认分类并制定注册计划",
                "fail_action": "不能放行 STRONG_BUY。Class II+ 需提前规划注册。",
                "cost_estimate": "$3000-15000+",
                "timeline": "3-12 个月",
                "priority": "BLOCKING",
            },
            {
                "check_id": "medical_gmp",
                "action": "GMP / QSR 合规确认",
                "detail": "制造商需符合 FDA 21 CFR 820 质量管理体系要求",
                "pass_criteria": "工厂通过 FDA 审核或 ISO 13485 认证",
                "fail_action": "不能放行 STRONG_BUY",
                "cost_estimate": "视工厂现状",
                "timeline": "3-6 个月",
                "priority": "BLOCKING",
            },
        ],
    },
}


# ── 主 API ────────────────────────────────────────────────────────


def get_validation_rules(category_id: str, tags: list[str]) -> list[dict]:
    """根据类目 ID 和标签返回默认验证清单。

    按触发标签匹配，合并所有匹配的规则，按 BLOCKING > HIGH > MEDIUM 排序。
    """
    tag_set = set(tags or [])
    matched_rules: dict[str, dict] = {}
    for rule_key, rule_def in VALIDATION_RULES.items():
        rule_tags = set(rule_def.get("trigger_tags", []))
        if rule_tags & tag_set:
            if rule_key not in matched_rules:
                matched_rules[rule_key] = rule_def

    result: list[dict] = []
    for rule_key, rule_def in sorted(matched_rules.items(), key=_sort_key):
        for check in rule_def.get("checks", []):
            result.append({
                "rule_group": rule_key,
                "rule_label": rule_def.get("label", ""),
                "rule_label_zh": rule_def.get("label_zh", ""),
                "rule_priority": rule_def.get("priority", "MEDIUM"),
                **check,
            })

    # 如果没有标签匹配，返回通用检查
    if not result:
        result.append(_generic_check())

    return result


def _sort_key(item: tuple[str, dict]) -> int:
    priority = item[1].get("priority", "MEDIUM")
    return {"BLOCKING": 0, "HIGH": 1, "MEDIUM": 2}.get(priority, 3)


def _generic_check() -> dict:
    return {
        "rule_group": "general",
        "rule_label": "通用验证",
        "rule_label_zh": "通用验证",
        "rule_priority": "MEDIUM",
        "check_id": "general_supplier_verification",
        "action": "供应商资质验证",
        "detail": "确认供应商有合法经营资质和出口经验",
        "pass_criteria": "供应商营业执照 + 出口资质齐全",
        "fail_action": "标记 NEEDS_REVIEW",
        "cost_estimate": "$0",
        "timeline": "1-3 天",
        "priority": "MEDIUM",
    }


def get_blocking_validation_count(validation_checks: list[dict]) -> int:
    """统计 BLOCKING 级别的验证项数量。用于评估是否可以放行 STRONG_BUY。"""
    return sum(1 for c in validation_checks if c.get("priority") == "BLOCKING")


def has_missing_blocking_checks(validation_checks: list[dict], completed_checks: set = None) -> bool:
    """检查是否有未完成的 BLOCKING 级别验证。"""
    completed = completed_checks or set()
    for c in validation_checks:
        if c.get("priority") == "BLOCKING" and c.get("check_id") not in completed:
            return True
    return False


def summary_for_frontend(category: str, tags: list[str]) -> dict:
    """生成前端展示用的验证清单摘要。"""
    rules = get_validation_rules(category, tags)
    by_priority = {"BLOCKING": [], "HIGH": [], "MEDIUM": []}
    for r in rules:
        p = r.get("priority", "MEDIUM")
        by_priority.setdefault(p, []).append(r)

    return {
        "total_checks": len(rules),
        "blocking_count": len(by_priority.get("BLOCKING", [])),
        "high_count": len(by_priority.get("HIGH", [])),
        "medium_count": len(by_priority.get("MEDIUM", [])),
        "checks": rules,
        "can_strong_buy": len(by_priority.get("BLOCKING", [])) == 0,
        "summary": _summary_text(by_priority),
    }


def _summary_text(by_priority: dict) -> str:
    parts = []
    if by_priority.get("BLOCKING"):
        count = len(by_priority["BLOCKING"])
        parts.append(f"{count} 项强制验证（全部通过才能 STRONG_BUY）")
    if by_priority.get("HIGH"):
        count = len(by_priority["HIGH"])
        parts.append(f"{count} 项高优先级验证")
    return "; ".join(parts) or "无需特殊验证"
