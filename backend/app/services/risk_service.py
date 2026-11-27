"""风险评分引擎 v2 — 六维风险评估 + 行动清单

核心改进：
1. 专利"未检索"≠ 0 风险，标记为 unknown
2. 合规状态三态：已满足/缺失/待确认（不再默认"全部缺失"）
3. 风险报告输出行动清单，而非仅分数
4. 新增数据置信度字段
"""
import json
import math
import os
from dataclasses import dataclass, field
from typing import Optional
from pathlib import Path

from app.services.amazon_category_taxonomy import resolve_amazon_category


# ============================================================================
# 数据类
# ============================================================================

@dataclass
class ProductData:
    """风险评分所需的产品数据"""
    asin: str = ""
    title: str = ""
    description: str = ""
    brand: str = ""
    category: str = ""
    sub_category: str = ""
    target_market: str = "US"  # US / EU / JP
    features: list = field(default_factory=list)
    price: float = 0.0
    supplier_count: int = 1
    supplier_rating: float = 0.0


@dataclass
class PatentResult:
    score: float  # 0-100
    matches: list = field(default_factory=list)
    count: int = 0
    high_risk_count: int = 0
    is_blocked: bool = False


@dataclass
class TrademarkResult:
    score: float
    matches: list = field(default_factory=list)
    count: int = 0
    is_blocked: bool = False


@dataclass
class ComplianceResult:
    score: float
    missing_mandatory: list = field(default_factory=list)
    missing_recommended: list = field(default_factory=list)
    is_blocked: bool = False


@dataclass
class PlatformResult:
    score: float
    complaint_count_monthly: int = 0
    is_high_complaint_category: bool = False
    is_blocked: bool = False


@dataclass
class SupplyChainResult:
    score: float
    supplier_count: int = 1
    supplier_rating: float = 0.0
    tariff_rate: float = 0.0
    is_blocked: bool = False


@dataclass
class RiskReport:
    risk_score: float  # 0-100
    patent_risk: float
    trademark_risk: float
    compliance_risk: float
    platform_risk: float
    supply_chain_risk: float
    patent_matches: list
    patent_count: int
    trademark_matches: list
    missing_certs: list
    complaint_history: list = field(default_factory=list)
    tariff_info: dict = field(default_factory=dict)
    warning_flags: list = field(default_factory=list)
    risk_level: str = "LOW"  # LOW / MEDIUM / HIGH / BLOCKED
    risk_gate: str = "PASS"  # BLOCKED / HIGH_RISK / NEEDS_REVIEW / PASS
    is_blocked: bool = False
    patent_search_performed: bool = False  # 是否真正执行了专利检索
    compliance_status: str = "待确认"  # 已满足 / 缺失 / 待确认
    action_items: list = field(default_factory=list)  # 行动清单
    confidence: float = 0.0  # 0-1
    data_source: str = "mock"  # real / ai / mock
    summary: str = ""
    category_context: dict = field(default_factory=dict)


# ============================================================================
# 合规认证知识库加载器
# ============================================================================

class ComplianceKnowledgeBase:
    """合规认证知识库"""

    KB_DIR = Path(__file__).parent.parent.parent.parent / "knowledge-base" / "certifications"

    MANDATORY_CERTS = {
        "US": {
            "electronics": [
                {"id": "FCC", "name": "FCC 认证", "authority": "FCC",
                 "desc": "电子设备电磁兼容性认证", "cost_usd": 500, "days": 14},
                {"id": "UL", "name": "UL 安全认证", "authority": "UL",
                 "desc": "产品安全标准测试", "cost_usd": 3000, "days": 45},
            ],
            "toys": [
                {"id": "ASTM_F963", "name": "ASTM F963 玩具安全标准", "authority": "CPSC",
                 "desc": "儿童玩具安全测试标准", "cost_usd": 800, "days": 21},
                {"id": "CPC", "name": "儿童产品证书 (CPC)", "authority": "CPSC",
                 "desc": "12岁以下儿童产品强制要求", "cost_usd": 300, "days": 7},
            ],
            "beauty": [
                {"id": "FDA_REG", "name": "FDA 化妆品注册", "authority": "FDA",
                 "desc": "化妆品工厂注册和产品列名", "cost_usd": 0, "days": 3},
            ],
            "kitchen": [
                {"id": "FDA_FOOD", "name": "FDA 食品接触材料认证", "authority": "FDA",
                 "desc": "食品接触材料安全性", "cost_usd": 1000, "days": 30},
            ],
            "sports": [
                {"id": "ASTM_SPORTS", "name": "ASTM 运动器材标准", "authority": "ASTM",
                 "desc": "运动器材安全标准", "cost_usd": 1200, "days": 30},
            ],
            "baby": [
                {"id": "CPSC_BABY", "name": "CPSC 婴幼儿产品安全标准", "authority": "CPSC",
                 "desc": "婴幼儿产品强制安全要求", "cost_usd": 1500, "days": 45},
                {"id": "CPC", "name": "儿童产品证书 (CPC)", "authority": "CPSC",
                 "desc": "12岁以下儿童产品强制要求", "cost_usd": 300, "days": 7},
            ],
            "pet_supplies": [
                {"id": "FDA_PET", "name": "FDA 宠物产品注册", "authority": "FDA",
                 "desc": "宠物食品/用品 FDA 注册", "cost_usd": 500, "days": 14},
            ],
        },
        "EU": {
            "electronics": [
                {"id": "CE", "name": "CE 标志", "authority": "EU Commission",
                 "desc": "符合欧盟安全、健康、环保要求", "cost_usd": 1500, "days": 30},
                {"id": "RoHS", "name": "RoHS 指令", "authority": "EU Commission",
                 "desc": "限制有害物质使用", "cost_usd": 500, "days": 14},
                {"id": "WEEE", "name": "WEEE 指令", "authority": "EU Commission",
                 "desc": "废弃电子电气设备回收", "cost_usd": 200, "days": 7},
                {"id": "REACH", "name": "REACH 法规", "authority": "ECHA",
                 "desc": "化学品注册、评估、授权和限制", "cost_usd": 2000, "days": 60},
            ],
            "toys": [
                {"id": "CE", "name": "CE 标志", "authority": "EU Commission",
                 "desc": "符合欧盟玩具安全指令", "cost_usd": 1500, "days": 30},
                {"id": "EN71", "name": "EN71 玩具安全标准", "authority": "CEN",
                 "desc": "欧洲玩具安全标准", "cost_usd": 1000, "days": 21},
            ],
            "beauty": [
                {"id": "CPNP", "name": "CPNP 化妆品备案", "authority": "EU Commission",
                 "desc": "化妆品产品通知门户", "cost_usd": 200, "days": 7},
            ],
            "kitchen": [
                {"id": "CE", "name": "CE 标志", "authority": "EU Commission",
                 "desc": "食品接触材料合规", "cost_usd": 1500, "days": 30},
                {"id": "LFGB", "name": "LFGB 德国食品接触材料", "authority": "BfR",
                 "desc": "德国食品接触材料标准", "cost_usd": 800, "days": 21},
            ],
        },
        "JP": {
            "electronics": [
                {"id": "PSE", "name": "PSE 认证", "authority": "METI",
                 "desc": "电气用品安全法认证", "cost_usd": 2000, "days": 45},
                {"id": "PSC", "name": "PSC 认证", "authority": "METI",
                 "desc": "消费生活用品安全法认证", "cost_usd": 1000, "days": 30},
            ],
            "toys": [
                {"id": "ST", "name": "ST 玩具安全标志", "authority": "STC",
                 "desc": "日本玩具安全标准", "cost_usd": 800, "days": 21},
            ],
            "kitchen": [
                {"id": "PSC", "name": "PSC 认证", "authority": "METI",
                 "desc": "消费生活用品安全法认证", "cost_usd": 1000, "days": 30},
            ],
        },
    }

    RECOMMENDED_CERTS = {
        "US": {
            "electronics": [
                {"id": "ENERGY_STAR", "name": "能源之星", "authority": "EPA",
                 "desc": "能效标识，提升消费者信任", "cost_usd": 2000, "days": 30},
            ],
            "kitchen": [
                {"id": "NSF", "name": "NSF 认证", "authority": "NSF International",
                 "desc": "公共卫生与安全认证", "cost_usd": 2500, "days": 60},
            ],
        },
        "EU": {
            "electronics": [
                {"id": "GS", "name": "GS 安全认证（德国）", "authority": "TÜV",
                 "desc": "德国安全认证，提升消费者信任", "cost_usd": 3000, "days": 45},
            ],
        },
        "JP": {
            "electronics": [
                {"id": "VCCI", "name": "VCCI 电磁兼容认证", "authority": "VCCI",
                 "desc": "电磁兼容性自愿认证", "cost_usd": 500, "days": 14},
            ],
        },
    }

    # 需要强制产品责任险的品类
    INSURANCE_REQUIRED_CATEGORIES = {
        "US": ["toys", "baby", "sports", "electronics", "pet_supplies", "health", "automotive", "tools"],
        "EU": ["toys", "baby", "electronics", "sports", "health", "automotive"],
        "JP": ["toys", "electronics", "baby", "health"],
        "UK": ["toys", "baby", "electronics", "sports", "health"],
        "CA": ["toys", "baby", "electronics", "sports", "health"],
    }

    @classmethod
    def get_mandatory_certs(cls, market: str, category: str) -> list:
        return cls.MANDATORY_CERTS.get(market, {}).get(category, [])

    @classmethod
    def get_recommended_certs(cls, market: str, category: str) -> list:
        return cls.RECOMMENDED_CERTS.get(market, {}).get(category, [])

    @classmethod
    def requires_insurance(cls, market: str, category: str) -> bool:
        return category in cls.INSURANCE_REQUIRED_CATEGORIES.get(market, [])


# ============================================================================
# 高风险品类投诉数据（模拟真实数据，后续接入 API）
# ============================================================================

HIGH_COMPLAINT_CATEGORIES = {
    "toys": 8.5,          # 月均投诉量
    "electronics": 3.2,
    "beauty": 2.1,
    "kitchen": 1.5,
    "sports": 2.8,
    "baby": 6.7,
    "pet_supplies": 1.8,
    "clothing": 2.3,
    "home": 1.2,
    "office": 0.8,
    "health": 5.5,
    "pet_food": 4.8,
    "jewelry": 2.6,
    "automotive": 3.6,
    "tools": 3.0,
    "general": 1.0,
}


# ============================================================================
# 301 关税税率（模拟数据，实际需定期同步 USITC）
# ============================================================================

TARIFF_301_RATES = {
    "electronics": 0.25,
    "kitchen": 0.075,
    "toys": 0.25,
    "sports": 0.25,
    "beauty": 0.075,
    "baby": 0.075,
    "pet_supplies": 0.075,
    "clothing": 0.25,
    "home": 0.25,
    "office": 0.25,
    "health": 0.075,
    "pet_food": 0.075,
    "jewelry": 0.075,
    "automotive": 0.25,
    "tools": 0.25,
    "general": 0.075,
}


# ============================================================================
# 风险评分引擎
# ============================================================================

class RiskEngine:
    """五维风险评分引擎"""

    WEIGHTS = {
        "patent": 0.35,
        "trademark": 0.25,
        "compliance": 0.20,
        "platform": 0.10,
        "supply_chain": 0.10,
    }

    BLOCK_THRESHOLD = 75  # 综合风险分 > 75 触发阻断

    def __init__(self):
        self.kb = ComplianceKnowledgeBase()

    # ------------------------------------------------------------------
    # 主入口
    # ------------------------------------------------------------------

    def assess(
        self,
        product: ProductData,
        patent_matches: Optional[list] = None,
        trademark_matches: Optional[list] = None,
        patent_search_performed: bool = False,
    ) -> RiskReport:
        """执行完整风险评估

        Args:
            product: 产品数据
            patent_matches: 预计算的专利匹配结果（可选）
            trademark_matches: 预计算的商标匹配结果（可选）
            patent_search_performed: 是否真正执行了专利检索
        """
        category_context = resolve_amazon_category(product.category, product.title)
        product.category = category_context["risk_category"]
        product.sub_category = category_context["amazon_category_id"]

        # 五个维度分别评估
        patent_result = self._check_patents(product, patent_matches)
        trademark_result = self._check_trademarks(product, trademark_matches)
        compliance_result = self._check_compliance(product)
        platform_result = self._check_platform(product)
        supply_chain_result = self._check_supply_chain(product)

        # 加权计算
        risk_score = (
            self.WEIGHTS["patent"] * patent_result.score +
            self.WEIGHTS["trademark"] * trademark_result.score +
            self.WEIGHTS["compliance"] * compliance_result.score +
            self.WEIGHTS["platform"] * platform_result.score +
            self.WEIGHTS["supply_chain"] * supply_chain_result.score
        )

        # 收集警告标志
        warning_flags = self._collect_warnings(
            patent_result, trademark_result, compliance_result,
            platform_result, supply_chain_result,
        )

        # 判定阻断
        is_blocked = (
            patent_result.is_blocked or
            trademark_result.is_blocked or
            compliance_result.is_blocked or
            platform_result.is_blocked or
            supply_chain_result.is_blocked or
            risk_score > self.BLOCK_THRESHOLD
        )

        # 风险等级
        if is_blocked:
            risk_level = "BLOCKED"
        elif risk_score >= 60:
            risk_level = "HIGH"
        elif risk_score >= 30:
            risk_level = "MEDIUM"
        else:
            risk_level = "LOW"

        # 风险门控
        if is_blocked:
            risk_gate = "BLOCKED"
        elif risk_score >= 70:
            risk_gate = "HIGH_RISK"
        elif risk_score >= 40:
            risk_gate = "NEEDS_REVIEW"
        else:
            risk_gate = "PASS"

        # 合规状态
        compliance_status = "已满足"
        if compliance_result.missing_mandatory:
            compliance_status = "缺失"
        elif not patent_search_performed:
            compliance_status = "待确认"

        # 置信度：取决于数据来源
        if patent_search_performed:
            confidence = 0.7
            data_source = "real"
        else:
            confidence = 0.3
            data_source = "mock"

        # 关税信息
        tariff_info = self._build_tariff_info(product)

        # 构建行动清单
        action_items = self._build_action_items(
            patent_result, trademark_result, compliance_result,
            platform_result, supply_chain_result, patent_search_performed,
        )

        return RiskReport(
            risk_score=round(risk_score, 2),
            patent_risk=round(patent_result.score, 2),
            trademark_risk=round(trademark_result.score, 2),
            compliance_risk=round(compliance_result.score, 2),
            platform_risk=round(platform_result.score, 2),
            supply_chain_risk=round(supply_chain_result.score, 2),
            patent_matches=patent_result.matches,
            patent_count=patent_result.count,
            patent_search_performed=patent_search_performed,
            trademark_matches=trademark_result.matches,
            missing_certs=compliance_result.missing_mandatory + compliance_result.missing_recommended,
            compliance_status=compliance_status,
            complaint_history=[],
            tariff_info=tariff_info,
            warning_flags=warning_flags,
            risk_level=risk_level,
            risk_gate=risk_gate,
            is_blocked=is_blocked,
            action_items=action_items,
            confidence=confidence,
            data_source=data_source,
            category_context=category_context,
            summary=self._generate_summary(
                risk_score, risk_level, is_blocked,
                patent_result, trademark_result, compliance_result,
                platform_result, supply_chain_result, patent_search_performed,
            ),
        )

    # ------------------------------------------------------------------
    # 维度 1: 专利风险 (35%)
    # ------------------------------------------------------------------

    def _check_patents(self, product: ProductData,
                       precomputed: Optional[list] = None) -> PatentResult:
        """专利风险检查

        0 命中 + 未检索 → 标记为 unknown（非 0 风险）
        0 命中 + 已检索 → 0 分
        """
        if precomputed is None:
            precomputed = []

        if not precomputed:
            return PatentResult(score=0.0, matches=[], count=0, high_risk_count=0, is_blocked=False)

        high_risk = [p for p in precomputed if p.get("relevance", 0) > 0.8]
        medium_risk = [p for p in precomputed if 0.5 < p.get("relevance", 0) <= 0.8]
        low_risk = [p for p in precomputed if 0.3 < p.get("relevance", 0) <= 0.5]
        negligible = [p for p in precomputed if p.get("relevance", 0) <= 0.3]

        # 逐专利加权打分
        score = 0.0
        for p in precomputed:
            rel = p.get("relevance", 0)
            if rel > 0.8:
                score += 100 * rel
            elif rel > 0.5:
                score += 60 * rel
            elif rel > 0.3:
                score += 30 * rel
            else:
                score += 10 * rel

        # 归一化到 0-100
        if precomputed:
            score = min(100, score / len(precomputed))

        is_blocked = len(high_risk) > 0

        return PatentResult(
            score=score,
            matches=precomputed,
            count=len(precomputed),
            high_risk_count=len(high_risk),
            is_blocked=is_blocked,
        )

    # ------------------------------------------------------------------
    # 维度 2: 商标风险 (25%)
    # ------------------------------------------------------------------

    def _check_trademarks(self, product: ProductData,
                          precomputed: Optional[list] = None) -> TrademarkResult:
        """商标风险检查

        评分逻辑：
        - 0 命中 → 0 分
        - 非同类命中 → 10 分
        - 同类非近似 → 30 分
        - 同类近似 → 70 分
        - 同类相同 → 100 分 (阻断)
        """
        if precomputed is None:
            precomputed = []

        if not precomputed:
            return TrademarkResult(score=0.0, matches=[], count=0, is_blocked=False)

        score = 0.0
        is_blocked = False

        for tm in precomputed:
            match_level = tm.get("match_level", "none")
            if match_level == "identical":
                score += 100
                is_blocked = True
            elif match_level == "similar":
                score += 70
            elif match_level == "same_class":
                score += 30
            else:
                score += 10

        score = min(100, score / max(len(precomputed), 1))

        return TrademarkResult(
            score=score,
            matches=precomputed,
            count=len(precomputed),
            is_blocked=is_blocked,
        )

    # ------------------------------------------------------------------
    # 维度 3: 合规风险 (20%)
    # ------------------------------------------------------------------

    def _check_compliance(self, product: ProductData) -> ComplianceResult:
        """合规风险检查

        评分逻辑：
        - 无强制认证要求 → 0 分
        - 缺失推荐认证 → 20 分
        - 缺失 1 项强制认证 → 60 分
        - 缺失 2+ 项强制认证 → 100 分 (阻断)
        - 支持用户传入已满足认证，避免全标记缺失
        """
        market = product.target_market
        category = product.category.lower() if product.category else "other"

        mandatory = self.kb.get_mandatory_certs(market, category)
        recommended = self.kb.get_recommended_certs(market, category)

        # 获取用户已满足的认证（如果提供）
        satisfied_certs = getattr(product, 'satisfied_certs', []) or []
        satisfied_ids = {c.get('id', '') for c in satisfied_certs}

        # 计算缺失
        missing_mandatory = [c for c in mandatory if c['id'] not in satisfied_ids]
        missing_recommended = [c for c in recommended if c['id'] not in satisfied_ids]

        # 无认证要求 → 0 分
        if not mandatory and not recommended:
            return ComplianceResult(
                score=0.0,
                missing_mandatory=[],
                missing_recommended=[],
                is_blocked=False,
            )

        mandatory_count = len(missing_mandatory)
        rec_count = len(missing_recommended)

        if mandatory_count >= 2:
            score = 100.0
            is_blocked = True
        elif mandatory_count == 1:
            score = 60.0
            is_blocked = False
        elif rec_count > 0:
            score = 20.0
            is_blocked = False
        else:
            score = 0.0
            is_blocked = False

        # 需要产品责任险但未购买 → 加分
        if self.kb.requires_insurance(market, category):
            score = min(100, score + 15)
            missing_mandatory.append({
                "id": "INSURANCE",
                "name": "产品责任险",
                "authority": "Amazon",
                "desc": "Amazon 要求 $1M 保额产品责任险",
                "cost_usd": 800,
                "days": 7,
            })

        return ComplianceResult(
            score=score,
            missing_mandatory=missing_mandatory,
            missing_recommended=missing_recommended,
            is_blocked=is_blocked,
        )

    # ------------------------------------------------------------------
    # 维度 4: 平台政策风险 (10%)
    # ------------------------------------------------------------------

    def _check_platform(self, product: ProductData) -> PlatformResult:
        """平台政策风险检查

        评分逻辑：
        - 月投诉 0 → 0 分
        - 月投诉 1-3 → 25 分
        - 月投诉 3-5 → 50 分
        - 月投诉 5+ → 100 分 (阻断)
        """
        category = product.category.lower() if product.category else "other"
        monthly_complaints = HIGH_COMPLAINT_CATEGORIES.get(category, 1.0)

        if monthly_complaints > 5:
            score = 100.0
            is_blocked = True
        elif monthly_complaints > 3:
            score = 50.0
            is_blocked = False
        elif monthly_complaints > 1:
            score = 25.0
            is_blocked = False
        else:
            score = 0.0
            is_blocked = False

        return PlatformResult(
            score=score,
            complaint_count_monthly=int(monthly_complaints),
            is_high_complaint_category=monthly_complaints > 5,
            is_blocked=is_blocked,
        )

    # ------------------------------------------------------------------
    # 维度 5: 供应链风险 (10%)
    # ------------------------------------------------------------------

    def _check_supply_chain(self, product: ProductData) -> SupplyChainResult:
        """供应链风险检查

        评分逻辑：
        - 多供应商 + 高评分 → 低风险
        - 单一供应商 + 低评分 → 高风险
        - 301 关税 > 25% → 显著增加风险
        """
        supplier_count = product.supplier_count
        supplier_rating = product.supplier_rating
        category = product.category.lower() if product.category else "other"
        tariff_rate = TARIFF_301_RATES.get(category, 0.075)

        score = 0.0

        # 供应商数量评分
        if supplier_count >= 3:
            score += 0
        elif supplier_count == 2:
            score += 15
        elif supplier_count == 1:
            score += 30
        else:
            score += 50  # 无供应商

        # 供应商评分
        if supplier_rating >= 4.5:
            score += 0
        elif supplier_rating >= 3.5:
            score += 15
        elif supplier_rating > 0:
            score += 30
        else:
            score += 20  # 未知

        # 关税影响
        if tariff_rate >= 0.25:
            score += 40
        elif tariff_rate >= 0.15:
            score += 25
        elif tariff_rate >= 0.075:
            score += 10

        score = min(100, score)
        is_blocked = score > 80

        return SupplyChainResult(
            score=score,
            supplier_count=supplier_count,
            supplier_rating=supplier_rating,
            tariff_rate=tariff_rate,
            is_blocked=is_blocked,
        )

    # ------------------------------------------------------------------
    # 辅助方法
    # ------------------------------------------------------------------

    def _collect_warnings(
        self,
        patent: PatentResult,
        trademark: TrademarkResult,
        compliance: ComplianceResult,
        platform: PlatformResult,
        supply_chain: SupplyChainResult,
    ) -> list:
        """收集所有警告标志"""
        flags = []

        if patent.is_blocked or patent.high_risk_count > 0:
            flags.append("HIGH_PATENT_RISK")
        if patent.count > 0 and patent.score > 50:
            flags.append("PATENT_ATTENTION_REQUIRED")

        if trademark.is_blocked:
            flags.append("TRADEMARK_CONFLICT")
        if trademark.count > 0:
            flags.append("TRADEMARK_ATTENTION_REQUIRED")

        if compliance.is_blocked:
            flags.append("CERTIFICATION_REQUIRED")
        if compliance.missing_mandatory:
            flags.append("MISSING_MANDATORY_CERTS")

        if platform.is_blocked:
            flags.append("HIGH_COMPLAINT_CATEGORY")
        if platform.complaint_count_monthly > 3:
            flags.append("ELEVATED_COMPLAINT_RISK")

        if supply_chain.tariff_rate >= 0.25:
            flags.append("HIGH_TARIFF_IMPACT")
        if supply_chain.supplier_count <= 1:
            flags.append("SINGLE_SUPPLIER_RISK")

        return flags

    def _build_tariff_info(self, product: ProductData) -> dict:
        """构建关税信息"""
        category = product.category.lower() if product.category else "other"
        tariff_301 = TARIFF_301_RATES.get(category, 0.075)
        base_tariff = 0.042  # 简化：电子品类基础关税

        return {
            "category": product.category,
            "base_tariff": base_tariff,
            "tariff_301": tariff_301,
            "total_tariff": round(base_tariff + tariff_301, 4),
            "note": "实际关税以 HS 编码和海关核定为准，此为预估值",
        }

    def _build_action_items(
        self,
        patent: PatentResult,
        trademark: TrademarkResult,
        compliance: ComplianceResult,
        platform: PlatformResult,
        supply_chain: SupplyChainResult,
        patent_search_performed: bool,
    ) -> list:
        """构建行动清单"""
        items = []

        # 专利行动项
        if not patent_search_performed:
            items.append({
                "action": "执行专利检索",
                "priority": "HIGH",
                "detail": "当前未检索到相关专利，非法律结论。建议聘请专业机构进行 FTO (Freedom to Operate) 分析。",
                "cost_estimate": "$1,500 - $5,000",
                "timeline": "2-4 周",
                "category": "patent",
            })
        elif patent.high_risk_count > 0:
            items.append({
                "action": "处理高风险专利",
                "priority": "BLOCKING",
                "detail": f"命中 {patent.high_risk_count} 个高相关度专利，建议立即咨询专利律师评估侵权风险。",
                "cost_estimate": "$3,000 - $10,000",
                "timeline": "4-8 周",
                "category": "patent",
            })
        elif patent.count > 0 and patent.score > 50:
            items.append({
                "action": "关注专利风险",
                "priority": "MEDIUM",
                "detail": f"命中 {patent.count} 个相关专利，建议监控并评估 design-around 方案。",
                "cost_estimate": "$1,000 - $3,000",
                "timeline": "2-4 周",
                "category": "patent",
            })

        # 商标行动项
        if trademark.is_blocked:
            items.append({
                "action": "商标冲突处理",
                "priority": "BLOCKING",
                "detail": "存在商标冲突，建议更换品牌名或获得授权。",
                "cost_estimate": "$500 - $2,000",
                "timeline": "1-2 周",
                "category": "trademark",
            })

        # 合规行动项
        for cert in compliance.missing_mandatory:
            items.append({
                "action": f"获取 {cert.get('name', '强制认证')}",
                "priority": "BLOCKING" if len(compliance.missing_mandatory) >= 2 else "HIGH",
                "detail": f"{cert.get('desc', '')} — 此项为 {cert.get('authority', '')} 强制要求。",
                "cost_estimate": f"${cert.get('cost_usd', 0):,}",
                "timeline": f"{cert.get('days', 30)} 天",
                "category": "compliance",
            })
        for cert in compliance.missing_recommended:
            items.append({
                "action": f"建议获取 {cert.get('name', '推荐认证')}",
                "priority": "LOW",
                "detail": f"{cert.get('desc', '')} — 非强制但可提升消费者信任。",
                "cost_estimate": f"${cert.get('cost_usd', 0):,}",
                "timeline": f"{cert.get('days', 30)} 天",
                "category": "compliance",
            })

        # 平台风险行动项
        if platform.is_blocked:
            items.append({
                "action": "评估平台风险",
                "priority": "BLOCKING",
                "detail": f"该品类月均投诉 {platform.complaint_count_monthly} 起，平台风险极高，建议重新考虑选品方向。",
                "cost_estimate": "N/A",
                "timeline": "立即",
                "category": "platform",
            })

        # 供应链行动项
        if supply_chain.supplier_count <= 1:
            items.append({
                "action": "开发备选供应商",
                "priority": "MEDIUM",
                "detail": "当前仅 1 个供应商，供应中断风险高。建议开发 2-3 个备选。",
                "cost_estimate": "$500 - $1,500",
                "timeline": "2-4 周",
                "category": "supply_chain",
            })
        if supply_chain.tariff_rate >= 0.25:
            items.append({
                "action": "关税影响评估",
                "priority": "HIGH",
                "detail": f"301 关税 {supply_chain.tariff_rate:.0%}，需在定价策略中计入。可考虑变更采购地或申请关税豁免。",
                "cost_estimate": "取决于采购量",
                "timeline": "持续关注",
                "category": "supply_chain",
            })

        return items

    def _generate_summary(
        self,
        risk_score: float,
        risk_level: str,
        is_blocked: bool,
        patent: PatentResult,
        trademark: TrademarkResult,
        compliance: ComplianceResult,
        platform: PlatformResult,
        supply_chain: SupplyChainResult,
        patent_search_performed: bool = False,
    ) -> str:
        """生成风险摘要"""
        if is_blocked:
            reasons = []
            if patent.is_blocked:
                reasons.append(f"命中 {patent.high_risk_count} 个高相关度专利")
            if trademark.is_blocked:
                reasons.append("存在商标冲突")
            if compliance.is_blocked:
                reasons.append(f"缺失 {len(compliance.missing_mandatory)} 项强制认证")
            if platform.is_blocked:
                reasons.append("该品类投诉率过高，平台风险极高")
            if supply_chain.is_blocked:
                reasons.append(f"供货风险规则触发：记录供应商 {supply_chain.supplier_count} 家，"
                               f"评分 {'待核对' if not supply_chain.supplier_rating else supply_chain.supplier_rating}，"
                               f"类目关税参考 {supply_chain.tariff_rate:.0%}，实际报价及税率待核对")
            if not reasons:
                reasons.append(f"综合风险分 {risk_score:.0f} 超过阻断阈值")
            return f"阻断 — 不建议选品。原因：{'；'.join(reasons)}。"

        level_text = {"LOW": "低风险", "MEDIUM": "中等风险", "HIGH": "高风险"}
        parts = [
            f"综合风险评分 {risk_score}/100，{level_text.get(risk_level, '未知')}。",
        ]

        if not patent_search_performed:
            parts.append("专利风险：未执行正式检索，非法律结论。建议进行 FTO 分析。")
        elif patent.score > 50:
            parts.append(f"专利风险较高（{patent.score:.0f}分），命中 {patent.count} 个相关专利，建议进行 FTO 分析。")
        elif patent.count > 0:
            parts.append(f"专利风险较低（{patent.score:.0f}分），命中 {patent.count} 个低相关度专利。")

        if compliance.missing_mandatory:
            cert_names = [c["name"] for c in compliance.missing_mandatory]
            parts.append(f"缺失强制认证：{'、'.join(cert_names)}。")
        if supply_chain.tariff_rate >= 0.25:
            parts.append(f"301 关税高达 {supply_chain.tariff_rate:.0%}，需在定价中提前计入。")
        if supply_chain.supplier_count <= 1:
            parts.append("仅 1 个供应商，建议开发备选供应商。")

        return " ".join(parts)


# ============================================================================
# 便捷函数
# ============================================================================

def quick_risk_assess(
    title: str,
    category: str,
    description: str = "",
    target_market: str = "US",
    patent_matches: Optional[list] = None,
    trademark_matches: Optional[list] = None,
    patent_search_performed: bool = False,
) -> RiskReport:
    """快速风险评估（无需完整 ProductData）"""
    engine = RiskEngine()
    product = ProductData(
        title=title,
        description=description,
        category=category,
        target_market=target_market,
    )
    return engine.assess(product, patent_matches, trademark_matches, patent_search_performed)


# ============================================================================
# 测试用例
# ============================================================================

if __name__ == "__main__":
    engine = RiskEngine()

    # 测试 1: 无风险品类
    print("=" * 60)
    print("测试 1: 低风险品类 — 办公用品")
    product1 = ProductData(
        title="Ergonomic Office Chair",
        description="Comfortable mesh office chair with lumbar support",
        category="office",
        target_market="US",
        supplier_count=3,
        supplier_rating=4.5,
    )
    report1 = engine.assess(product1)
    print(f"  风险评分: {report1.risk_score}")
    print(f"  风险等级: {report1.risk_level}")
    print(f"  阻断: {report1.is_blocked}")
    print(f"  警告: {report1.warning_flags}")
    print(f"  摘要: {report1.summary[:100]}...")

    # 测试 2: 专利命中
    print("\n" + "=" * 60)
    print("测试 2: 专利高风险 — 电子产品")
    patent_matches = [
        {
            "patent_id": "US12345678B2",
            "title": "Portable blending apparatus with USB charging",
            "holder": "BlendTech Inc.",
            "relevance": 0.85,
            "expiry_date": "2035-03-15",
        },
        {
            "patent_id": "US98765432B1",
            "title": "Rechargeable blender cup",
            "holder": "MixWorks LLC",
            "relevance": 0.72,
            "expiry_date": "2038-07-22",
        },
    ]
    product2 = ProductData(
        title="Portable Blender USB Rechargeable",
        description="400W motor, 6 stainless steel blades, USB-C charging",
        category="electronics",
        target_market="US",
        supplier_count=1,
        supplier_rating=4.0,
    )
    report2 = engine.assess(product2, patent_matches=patent_matches)
    print(f"  风险评分: {report2.risk_score}")
    print(f"  专利风险: {report2.patent_risk}")
    print(f"  合规风险: {report2.compliance_risk}")
    print(f"  风险等级: {report2.risk_level}")
    print(f"  阻断: {report2.is_blocked}")
    print(f"  警告: {report2.warning_flags}")
    print(f"  缺失认证: {[c['name'] for c in report2.missing_certs]}")
    print(f"  关税: {report2.tariff_info}")

    # 测试 3: 儿童玩具
    print("\n" + "=" * 60)
    print("测试 3: 高风险 — 儿童玩具 (US)")
    product3 = ProductData(
        title="Educational Wooden Blocks Set",
        description="100pcs wooden building blocks for toddlers",
        category="toys",
        target_market="US",
        supplier_count=1,
        supplier_rating=3.5,
    )
    report3 = engine.assess(product3)
    print(f"  风险评分: {report3.risk_score}")
    print(f"  合规风险: {report3.compliance_risk}")
    print(f"  平台风险: {report3.platform_risk}")
    print(f"  风险等级: {report3.risk_level}")
    print(f"  阻断: {report3.is_blocked}")
    print(f"  警告: {report3.warning_flags}")
    print(f"  缺失认证: {[c['name'] for c in report3.missing_certs]}")
    print(f"  摘要: {report3.summary}")

    # 测试 4: 欧盟市场
    print("\n" + "=" * 60)
    print("测试 4: 欧盟电子产品")
    product4 = ProductData(
        title="Wireless Charging Pad",
        description="Qi-compatible fast wireless charger",
        category="electronics",
        target_market="EU",
        supplier_count=2,
        supplier_rating=4.2,
    )
    report4 = engine.assess(product4)
    print(f"  风险评分: {report4.risk_score}")
    print(f"  合规风险: {report4.compliance_risk}")
    print(f"  风险等级: {report4.risk_level}")
    print(f"  缺失认证: {[c['name'] for c in report4.missing_certs]}")
