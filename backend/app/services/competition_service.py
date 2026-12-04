"""竞争分析服务 v3 — 真实竞品列表驱动，AI 只负责解释

核心理念：
- 真实竞争分析必须基于 SERP Top N 竞品列表，不允许 AI 凭空生成竞品
- 所有指标从竞品列表中计算：HHI、Top10 评论占比、低评论首页比、Amazon 自营占比、价格离散度、评分缺口
- AI 仅负责解释和洞察，不参与原始指标生成
- 置信度取决于数据来源：真实列表 > 0.8，AI 估算 ≤ 0.5
"""
import math
import json
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class CompetitorInput:
    """用户提供的竞品数据（手动/CSV/SP-API）"""
    asin: str = ""
    title: str = ""
    brand: str = ""
    price: float = 0.0
    rating: float = 0.0
    review_count: int = 0
    bsr_rank: Optional[int] = None
    is_amazon_brand: bool = False
    is_fba: bool = True
    # 可选扩展字段
    seller_name: str = ""
    seller_type: str = ""  # 1P (Amazon自营) / 3P (第三方) / FBM
    seller_count: Optional[int] = None  # 卖家数量
    # v5.2 P3: 类目反哺字段
    category_path: str = ""    # 如 "Home & Kitchen > Kitchen & Dining"
    browse_node: str = ""      # Amazon Browse Node ID
    subcategory: str = ""      # 子类目名称


@dataclass
class CompetitorInfo:
    """内部竞品数据（兼容旧接口）"""
    asin: str
    title: str
    brand: str
    price: float
    rating: float
    review_count: int
    bsr_rank: Optional[int] = None
    is_amazon_brand: bool = False


@dataclass
class CompetitionReport:
    """竞争分析报告 v3"""
    total_competitors: int
    avg_price: float
    price_range: tuple  # (min, max)
    price_distribution: dict  # {range: count}
    avg_rating: float
    rating_distribution: dict  # {stars: count}
    review_distribution: dict  # 评论量分布

    # --- v3 新增真实指标 ---
    brand_hhi: float = 0.0  # 品牌集中度 HHI (0-10000)
    top3_review_share: float = 0.0  # Top3 评论占比 (0-1)，衡量头部集中度
    amazon_brand_share: float = 0.0  # Amazon 自营占比 (0-1)
    low_review_ratio: float = 0.0  # 低评论(<100)进入首页比例
    price_dispersion: float = 0.0  # 价格离散度 (CV)
    rating_gap: float = 0.0  # 评分缺口 (最高分 - 最低分)

    brand_concentration: float = 0.0  # 品牌分散度 (品牌数/竞品数)
    amazon_brand_count: int = 0
    market_dominance: str = ""  # FRAGMENTED / MODERATE / CONCENTRATED / DOMINATED
    entry_barrier: str = ""  # LOW / MEDIUM / HIGH
    opportunity_score: float = 0.0  # 0-100
    confidence: float = 0.0  # 0-1
    data_source: str = "mock"  # real / ai / mock

    # AI 解释
    ai_insights: str = ""  # AI 生成的市场洞察
    ai_intervention: str = ""  # AI 介入时机建议

    missing_fields: list = field(default_factory=list)
    entry_opportunity: str = ""  # 优 / 良 / 差
    avg_reviews: Optional[float] = None


class CompetitionService:
    """竞争分析服务 v3"""

    # ==========================================================================
    # 核心 API：基于真实竞品列表分析
    # ==========================================================================

    def analyze_competitors(
        self,
        keyword: str,
        competitors: List[CompetitorInput],
        top_n: int = 10,
    ) -> CompetitionReport:
        """基于真实竞品列表计算竞争指标

        Args:
            keyword: 搜索关键词
            competitors: 真实竞品列表（来自 SP-API / 手动录入 / CSV）
            top_n: 取前 N 个竞品分析

        Returns:
            CompetitionReport with real metrics, confidence ≥ 0.8
        """
        if not competitors:
            return self._empty_report(["无竞品数据"], "real")

        # 取 Top N
        top = sorted(competitors, key=lambda c: c.bsr_rank or 999999)[:top_n]

        # 转为内部格式
        comps = [
            CompetitorInfo(
                asin=c.asin,
                title=c.title,
                brand=c.brand,
                price=c.price,
                rating=c.rating,
                review_count=c.review_count,
                bsr_rank=c.bsr_rank,
                is_amazon_brand=c.is_amazon_brand,
            )
            for c in top
        ]

        report = self._calculate_metrics(comps, base_confidence=0.85, data_source="real")
        report.avg_reviews = round(sum(item.review_count for item in comps) / len(comps), 2)

        # 额外计算 v3 特有指标
        self._calc_real_metrics(report, comps)

        return report

    # ==========================================================================
    # 降级 API：AI 估算（不推荐，置信度低）
    # ==========================================================================

    async def analyze_by_keyword(self, keyword: str, top_n: int = 10) -> CompetitionReport:
        """AI 估算竞争结构（降级方案，置信度 ≤ 0.5）

        仅用于没有真实竞品数据时的粗略估算。
        AI 不生成竞品列表，仅估算聚合指标，置信度严格限制在 0.5。
        """
        missing = []
        try:
            from app.services.ai_enrichment import ai_enrichment
            ai_result = await ai_enrichment.analyze_product_market(keyword)
            if not ai_result:
                missing.append("AI 分析失败")
                return self._empty_report(missing, "ai")
        except Exception as e:
            missing.append(f"AI 调用异常: {str(e)}")
            return self._empty_report(missing, "ai")

        # 从 AI 提取聚合数据，不生成虚假竞品
        avg_price = self._parse_float(ai_result.get("avg_price"), 29.99)
        avg_rating = self._parse_float(ai_result.get("avg_rating"), 4.2)
        avg_reviews = self._parse_int(ai_result.get("avg_reviews"), 1000)
        top_brands = ai_result.get("top_brands", [])
        brand_count = max(1, len(top_brands))
        # 估算竞品数量
        est_competitors = ai_result.get("competitor_count", 10)
        if isinstance(est_competitors, str):
            try:
                est_competitors = int(est_competitors)
            except ValueError:
                est_competitors = 10
        # 估算 Amazon 自营数量
        est_amazon = ai_result.get("amazon_brand_count", 0) or 0

        # 构建基于 AI 估算的聚合报告
        report = CompetitionReport(
            total_competitors=est_competitors,
            avg_price=round(avg_price, 2),
            price_range=(avg_price * 0.7, avg_price * 1.3),
            price_distribution={
                "< $20": 0, "$20-40": est_competitors // 2, "$40-60": est_competitors // 3,
                "$60-100": est_competitors // 6, "$100+": est_competitors // 6,
            },
            avg_rating=round(avg_rating, 2),
            rating_distribution={
                "< 4.0": 0, "4.0-4.3": est_competitors // 3, "4.3-4.5": est_competitors // 3,
                "4.5-4.7": est_competitors // 6, "4.7+": est_competitors // 6,
            },
            review_distribution={
                "< 500": est_competitors // 4, "500-1000": est_competitors // 4,
                "1000-3000": est_competitors // 4, "3000-5000": est_competitors // 8,
                "5000+": est_competitors // 8,
            },
            brand_hhi=0.0,
            top3_review_share=0.0,
            amazon_brand_share=est_amazon / est_competitors if est_competitors > 0 else 0,
            low_review_ratio=0.0,
            price_dispersion=0.0,
            rating_gap=0.0,
            brand_concentration=brand_count / est_competitors if est_competitors > 0 else 0,
            amazon_brand_count=est_amazon,
            market_dominance=self._classify_market(est_competitors, brand_count / est_competitors, est_amazon),
            entry_barrier=self._classify_barrier(avg_reviews, est_amazon),
            opportunity_score=50.0,  # AI 估算不给高分
            confidence=0.45,  # AI 估算严格限制
            data_source="ai",
            ai_insights=f"基于 AI 对「{keyword}」市场的估算，实际数据可能存在偏差，建议获取真实 SERP 数据后重新分析。",
            missing_fields=missing,
            entry_opportunity="良",
        )
        return report

    # ==========================================================================
    # 指标计算
    # ==========================================================================

    def _calc_real_metrics(self, report: CompetitionReport, comps: List[CompetitorInfo]):
        """计算 v3 真实指标"""
        n = len(comps)
        if n == 0:
            return

        # --- 品牌 HHI (Herfindahl-Hirschman Index) ---
        brand_counts = {}
        for c in comps:
            brand = c.brand or "Unknown"
            brand_counts[brand] = brand_counts.get(brand, 0) + 1
        hhi = sum((cnt / n * 100) ** 2 for cnt in brand_counts.values())
        report.brand_hhi = round(hhi, 1)

        # --- Top3 评论占比 ---
        total_reviews = sum(c.review_count for c in comps)
        if total_reviews > 0:
            top3_reviews = sum(sorted([c.review_count for c in comps], reverse=True)[:3])
            report.top3_review_share = round(top3_reviews / total_reviews, 3)

        # --- Amazon 自营占比 ---
        amazon_count = sum(1 for c in comps if c.is_amazon_brand)
        report.amazon_brand_share = round(amazon_count / n, 3)

        # --- 低评论进入首页比例 ---
        low_review = sum(1 for c in comps if c.review_count < 100)
        report.low_review_ratio = round(low_review / n, 3)

        # --- 价格离散度 (Coefficient of Variation) ---
        prices = [c.price for c in comps if c.price > 0]
        if len(prices) > 1:
            mean = sum(prices) / len(prices)
            std = (sum((p - mean) ** 2 for p in prices) / len(prices)) ** 0.5
            report.price_dispersion = round(std / mean, 3) if mean > 0 else 0.0

        # --- 评分缺口 ---
        ratings = [c.rating for c in comps if c.rating > 0]
        if ratings:
            report.rating_gap = round(max(ratings) - min(ratings), 2)

        # --- 重新计算机会评分（基于真实数据） ---
        report.opportunity_score = self._calc_opportunity_v3(report, comps)

    def _calc_opportunity_v3(self, report: CompetitionReport, comps: List[CompetitorInfo]) -> float:
        """v3 机会评分 — 基于真实竞品指标

        评分维度：
        1. 品牌分散度 (HHI): HHI < 1000 加分, HHI > 2500 扣分
        2. 低评论首页比: 高比例说明新卖家有机会
        3. Amazon 自营占比: 越低越好
        4. 评分缺口: 缺口大说明有改善空间
        5. 价格离散度: 离散度高说明定价空间大
        """
        score = 50.0

        # 1. HHI (品牌集中度) — 权重 25
        hhi = report.brand_hhi
        if hhi < 1000:
            score += 25  # 高度分散，机会大
        elif hhi < 1500:
            score += 15
        elif hhi < 2500:
            score += 5
        elif hhi > 4000:
            score -= 15  # 高度集中，机会小

        # 2. 低评论首页比 — 权重 20
        if report.low_review_ratio >= 0.3:
            score += 20  # 30% 以上低评论产品在首页 → 新卖家有很大机会
        elif report.low_review_ratio >= 0.15:
            score += 12
        elif report.low_review_ratio >= 0.05:
            score += 5

        # 3. Amazon 自营占比 — 权重 15
        if report.amazon_brand_share == 0:
            score += 15
        elif report.amazon_brand_share <= 0.1:
            score += 10
        elif report.amazon_brand_share <= 0.2:
            score += 5
        elif report.amazon_brand_share > 0.4:
            score -= 10

        # 4. 评分缺口 — 权重 15
        if report.rating_gap >= 0.8:
            score += 15  # 评分差距大，有差异化空间
        elif report.rating_gap >= 0.4:
            score += 8
        elif report.rating_gap < 0.2 and report.avg_rating > 4.5:
            score -= 5  # 评分都很高且均匀，难以突破

        # 5. 价格离散度 — 权重 15
        if report.price_dispersion > 0.4:
            score += 15  # 价格离散大，定价空间大
        elif report.price_dispersion > 0.2:
            score += 8
        elif report.price_dispersion < 0.1:
            score -= 5  # 价格太统一，价格战风险

        # 6. Top3 评论集中度 — 权重 10
        if report.top3_review_share < 0.3:
            score += 10  # 评论不集中，头部不垄断
        elif report.top3_review_share > 0.7:
            score -= 10  # 评论高度集中，头部垄断严重

        return max(0, min(100, round(score, 1)))

    def _calculate_metrics(
        self, competitors: List[CompetitorInfo], base_confidence: float, data_source: str = "mock"
    ) -> CompetitionReport:
        """从竞品列表计算聚合指标"""
        if not competitors:
            return self._empty_report(["无竞品数据"], data_source)

        total = len(competitors)
        prices = [c.price for c in competitors if c.price > 0]
        ratings = [c.rating for c in competitors if c.rating > 0]
        reviews = [c.review_count for c in competitors]
        brands = set(c.brand for c in competitors)
        amazon_brands = sum(1 for c in competitors if c.is_amazon_brand)

        avg_price = sum(prices) / len(prices) if prices else 0
        avg_rating = sum(ratings) / len(ratings) if ratings else 0

        # 价格分布
        price_ranges = {"< $20": 0, "$20-40": 0, "$40-60": 0, "$60-100": 0, "$100+": 0}
        for p in prices:
            if p < 20:
                price_ranges["< $20"] += 1
            elif p < 40:
                price_ranges["$20-40"] += 1
            elif p < 60:
                price_ranges["$40-60"] += 1
            elif p < 100:
                price_ranges["$60-100"] += 1
            else:
                price_ranges["$100+"] += 1

        # 评分分布
        rating_dist = {"< 4.0": 0, "4.0-4.3": 0, "4.3-4.5": 0, "4.5-4.7": 0, "4.7+": 0}
        for r in ratings:
            if r < 4.0:
                rating_dist["< 4.0"] += 1
            elif r < 4.3:
                rating_dist["4.0-4.3"] += 1
            elif r < 4.5:
                rating_dist["4.3-4.5"] += 1
            elif r < 4.7:
                rating_dist["4.5-4.7"] += 1
            else:
                rating_dist["4.7+"] += 1

        # 评论量分布
        review_dist = {"< 500": 0, "500-1000": 0, "1000-3000": 0, "3000-5000": 0, "5000+": 0}
        for r in reviews:
            if r < 500:
                review_dist["< 500"] += 1
            elif r < 1000:
                review_dist["500-1000"] += 1
            elif r < 3000:
                review_dist["1000-3000"] += 1
            elif r < 5000:
                review_dist["3000-5000"] += 1
            else:
                review_dist["5000+"] += 1

        # 品牌分散度
        brand_concentration = len(brands) / total if total > 0 else 0

        # 市场格局
        market_dominance = self._classify_market(total, brand_concentration, amazon_brands)
        avg_reviews = sum(reviews) / len(reviews) if reviews else 0
        entry_barrier = self._classify_barrier(avg_reviews, amazon_brands)

        # 置信度
        confidence = min(0.95, base_confidence)

        return CompetitionReport(
            total_competitors=total,
            avg_price=round(avg_price, 2),
            price_range=(min(prices) if prices else 0, max(prices) if prices else 0),
            price_distribution=price_ranges,
            avg_rating=round(avg_rating, 2),
            rating_distribution=rating_dist,
            review_distribution=review_dist,
            brand_concentration=round(brand_concentration, 2),
            amazon_brand_count=amazon_brands,
            market_dominance=market_dominance,
            entry_barrier=entry_barrier,
            opportunity_score=0.0,  # 后续 _calc_real_metrics 填充
            confidence=confidence,
            data_source=data_source,
        )

    # ==========================================================================
    # 分类判断
    # ==========================================================================

    @staticmethod
    def _classify_market(total: int, brand_ratio: float, amazon_count: int) -> str:
        if total >= 8 and brand_ratio >= 0.5:
            return "FRAGMENTED"
        elif total >= 5 and brand_ratio >= 0.35:
            return "MODERATE"
        elif amazon_count >= 2:
            return "CONCENTRATED"
        else:
            return "DOMINATED"

    @staticmethod
    def _classify_barrier(avg_reviews: float, amazon_count: int) -> str:
        if avg_reviews > 5000 and amazon_count > 0:
            return "HIGH"
        elif avg_reviews > 2000:
            return "MEDIUM"
        else:
            return "LOW"

    # ==========================================================================
    # AI 解释层（仅基于已计算的指标生成洞察）
    # ==========================================================================

    async def generate_ai_insights(self, report: CompetitionReport, keyword: str) -> str:
        """让 AI 基于已计算的真实指标生成市场洞察（不参与指标计算）"""
        try:
            from app.services.ai_enrichment import ai_enrichment
            provider = ai_enrichment._get_provider()
            if not provider or not provider._provider:
                return ""

            prompt = f"""基于以下竞争分析指标，对「{keyword}」市场给出3-5条简要洞察：

竞品数量: {report.total_competitors}
品牌 HHI: {report.brand_hhi} (越低越分散)
品牌数/竞品数: {report.brand_concentration}
Amazon 自营占比: {report.amazon_brand_share}
低评论(<100)首页比: {report.low_review_ratio}
Top3 评论占比: {report.top3_review_share}
价格离散度: {report.price_dispersion}
评分缺口: {report.rating_gap}
平均价格: ${report.avg_price}
平均评分: {report.avg_rating}
市场格局: {report.market_dominance}
进入壁垒: {report.entry_barrier}
机会评分: {report.opportunity_score}

请用中文回答，每条不超过40字，直接输出要点，不要序号。"""
            result = await provider.chat(
                [{"role": "user", "content": prompt}],
                system_prompt="你是一位亚马逊市场分析专家，基于数据给出简洁的市场洞察。",
            )
            return result.strip() if result else ""
        except Exception:
            return ""

    # ==========================================================================
    # 兼容旧 API
    # ==========================================================================

    def analyze(self, category: str, target_price: float = 0) -> CompetitionReport:
        """兼容旧 API：按 category 使用 mock 数据"""
        from app.services.competition_service import _MOCK_COMPETITORS
        competitors = _MOCK_COMPETITORS.get(category.lower(), [])
        if not competitors:
            return self._empty_report(["无 mock 数据"], "mock")
        report = self._calculate_metrics(competitors, base_confidence=0.3, data_source="mock")
        self._calc_real_metrics(report, competitors)
        return report

    # ==========================================================================
    # 辅助
    # ==========================================================================

    def _empty_report(self, missing: list, source: str) -> CompetitionReport:
        return CompetitionReport(
            total_competitors=0,
            avg_price=0,
            price_range=(0, 0),
            price_distribution={},
            avg_rating=0,
            rating_distribution={},
            review_distribution={},
            brand_hhi=0,
            top3_review_share=0,
            amazon_brand_share=0,
            low_review_ratio=0,
            price_dispersion=0,
            rating_gap=0,
            brand_concentration=0,
            amazon_brand_count=0,
            market_dominance="FRAGMENTED",
            entry_barrier="LOW",
            opportunity_score=0,
            confidence=0,
            data_source=source,
            missing_fields=missing,
        )

    @staticmethod
    def _parse_float(val, default=0.0) -> float:
        if val is None:
            return default
        if isinstance(val, (int, float)):
            return float(val)
        try:
            return float(str(val).replace("$", "").replace(",", ""))
        except (ValueError, TypeError):
            return default

    @staticmethod
    def _parse_int(val, default=0) -> int:
        if val is None:
            return default
        if isinstance(val, int):
            return val
        try:
            return int(str(val).replace(",", ""))
        except (ValueError, TypeError):
            return default


# ============================================================================
# 旧 mock 数据保留用于兼容
# ============================================================================
_MOCK_COMPETITORS = {
    "kitchen": [
        CompetitorInfo("B01", "Premium Blender Pro", "BlendTech", 39.99, 4.5, 3200, 500, False),
        CompetitorInfo("B02", "Portable Blender Cup", "MixPro", 29.99, 4.3, 2500, 800, False),
        CompetitorInfo("B03", "Mini Blender USB", "BlendGo", 24.99, 4.2, 1800, 1200, False),
        CompetitorInfo("B04", "Amazon Basics Blender", "Amazon Basics", 22.99, 4.1, 4500, 300, True),
        CompetitorInfo("B05", "Ninja Blender Portable", "Ninja", 49.99, 4.7, 6200, 200, False),
        CompetitorInfo("B06", "Budget Blender Mini", "HomeChef", 19.99, 3.9, 900, 2500, False),
        CompetitorInfo("B07", "Pro Blender 500W", "ChefMaster", 59.99, 4.6, 1500, 600, False),
        CompetitorInfo("B08", "Travel Blender Kit", "TravelMix", 34.99, 4.4, 1100, 1500, False),
    ],
    "electronics": [
        CompetitorInfo("B11", "Wireless Earbuds Pro", "SoundMax", 49.99, 4.4, 5600, 300, False),
        CompetitorInfo("B12", "Budget Earbuds", "Amazon Basics", 19.99, 4.0, 8200, 100, True),
        CompetitorInfo("B13", "Premium ANC Earbuds", "AudioPro", 89.99, 4.6, 3200, 500, False),
        CompetitorInfo("B14", "Sport Earbuds IPX7", "FitSound", 39.99, 4.3, 2100, 800, False),
        CompetitorInfo("B15", "Mini Earbuds", "TinyPods", 29.99, 4.1, 1500, 1200, False),
        CompetitorInfo("B16", "Samsung Galaxy Buds", "Samsung", 99.99, 4.7, 12000, 150, False),
        CompetitorInfo("B17", "JBL Tune Earbuds", "JBL", 59.99, 4.5, 4500, 400, False),
        CompetitorInfo("B18", "Apple AirPods", "Apple", 129.99, 4.8, 25000, 50, False),
    ],
}