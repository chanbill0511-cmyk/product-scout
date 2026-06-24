"""AI 数据增强服务 — 用 DeepSeek 等 AI 模型生成实时市场洞察

当 SP-API 和 Google Trends 不可用时，使用 AI 模型的知识库提供:
1. 产品市场分析 — 市场规模、竞争格局、定价策略
2. 关键词研究 — 搜索量估算、CPC、机会评分
3. 趋势分析 — 品类趋势、季节性、增长预测
4. 竞品洞察 — 差异化建议、进入壁垒

数据来源标记为 "ai" 以区别于 "real" 和 "mock"。
"""
import json
import logging
from typing import Optional, Dict, Any, List
from app.integrations.ai_provider import AIProvider, OpenAICompatibleProvider, ModelConfig

logger = logging.getLogger(__name__)


class AIEnrichmentService:
    """AI 数据增强服务"""

    # 产品分析 System Prompt
    PRODUCT_ANALYSIS_PROMPT = """你是一位资深亚马逊选品分析师。你需要基于产品关键词，提供专业的市场分析数据。

分析规则：
1. 所有数据必须是基于你知识库的合理估算，不要编造离谱的数字
2. 如果无法确定，给出范围值而非精确值
3. 用 JSON 格式返回，不要有任何额外文字
4. 所有金额单位默认为美元(USD)
5. 只返回 JSON，不要用 markdown 代码块包裹"""

    # 关键词研究 System Prompt
    KEYWORD_RESEARCH_PROMPT = """你是一位亚马逊关键词研究专家。你需要基于关键词，提供搜索引擎数据估算。

分析规则：
1. 搜索量基于亚马逊美国站月均搜索量估算
2. CPC 基于亚马逊广告平台平均出价估算
3. 竞争度基于卖家数量和市场饱和度估算
4. 用 JSON 格式返回，不要有任何额外文字
5. 只返回 JSON，不要用 markdown 代码块包裹"""

    def __init__(self):
        self._provider: Optional[AIProvider] = None
        self._model_name = "deepseek-chat"

    def _get_provider(self) -> Optional[AIProvider]:
        """获取 AI Provider，自动检测已配置的 API Key"""
        if self._provider is not None:
            return self._provider

        # 尝试加载 DeepSeek API Key
        from app.integrations.ai_provider import _load_api_key_from_settings
        api_key = _load_api_key_from_settings("deepseek")
        if not api_key:
            import os
            api_key = os.getenv("DEEPSEEK_API_KEY", "")

        if api_key:
            self._provider = AIProvider(model_name=self._model_name, api_key=api_key)
            logger.info("AI 数据增强服务已初始化 (DeepSeek)")
        else:
            logger.warning("AI 数据增强服务未配置 API Key，将跳过 AI 数据源")
        return self._provider

    async def analyze_product_market(self, keyword: str, category: str = "") -> dict:
        """分析产品市场 — 返回市场规模、竞争、定价等数据"""
        provider = self._get_provider()
        if not provider or not provider._provider:
            return {}

        category_hint = f"，产品类别: {category}" if category else ""
        prompt = f"""分析亚马逊美国站关键词 "{keyword}"{category_hint} 的市场数据，返回以下 JSON：

{{
    "market_size": "市场总规模（如 '中型市场，月搜索量约5-10万'）",
    "avg_price": 平均售价(美元数字),
    "price_range": "价格区间（如 '$15-$45'）",
    "competition_level": "竞争等级（低/中/高/激烈）",
    "competitor_count": 主要竞品数量(整数),
    "top_brands": ["前3个主要品牌"],
    "avg_rating": 平均评分(0-5),
    "avg_reviews": 平均评论数(整数),
    "profit_margin_estimate": "估算利润率（如 '25-35%'）",
    "entry_barrier": "进入壁垒（低/中/高）",
    "seasonality": "季节性（如 'Q4旺季，3-5月淡季'）",
    "growth_trend": "增长趋势（上升/稳定/下降）",
    "opportunity_score": 机会评分(0-100),
    "risks": ["主要风险点列表"],
    "recommendations": ["3条具体选品建议"],
    "data_confidence": "数据置信度（高/中/低，基于AI知识库估算）"
}}"""

        try:
            result = await provider.chat(
                [{"role": "user", "content": prompt}],
                system_prompt=self.PRODUCT_ANALYSIS_PROMPT,
            )
            return self._parse_json(result, keyword)
        except Exception as e:
            logger.warning(f"AI 市场分析失败 {keyword}: {e}")
            return {}

    async def research_keyword(self, keyword: str) -> dict:
        """关键词研究 — 返回搜索量、CPC、竞争度等数据"""
        provider = self._get_provider()
        if not provider or not provider._provider:
            return {}

        prompt = f"""分析亚马逊美国站关键词 "{keyword}" 的数据，返回以下 JSON：

{{
    "keyword": "{keyword}",
    "monthly_search_volume": 月搜索量(整数),
    "search_volume_trend": "搜索趋势（上升/稳定/下降）",
    "cpc": 平均每次点击成本(美元),
    "cpc_range": "CPC 范围（如 '$0.50-$2.00'）",
    "competition_index": 竞争指数(0-100),
    "competition_level": "竞争等级（低/中/高/激烈）",
    "opportunity_score": 机会评分(0-100),
    "relevance": "与选品相关性（高/中/低）",
    "seasonality": "季节性描述",
    "related_keywords": ["5个相关长尾关键词"],
    "top_products": [
        {{
            "asin": "B0开头的亚马逊真实ASIN，如不确定则留空字符串",
            "title": "该产品在亚马逊上的真实标题",
            "price": 当前售价(美元),
            "rating": 当前评分(0-5),
            "reviews": 当前评论数(整数)
        }}
    ],
    "conversion_rate_estimate": "估算转化率（如 '8-12%'）",
    "data_confidence": "高/中/低（基于你对这个品类的了解程度）"
}}

重要：top_products 请列出该关键词下亚马逊美国站当前最热销的 5 款产品。
- asin: 如果你知道该产品的真实 ASIN，请填写；不确定则留空 ""
- title: 必须接近真实产品标题，包含品牌名和型号
- price/rating/reviews: 基于你对该品类当前市场状况的了解，给出合理估算
- 按销量从高到低排序

数据时效说明：这些数据来自 AI 知识库估算，并非实时爬取，仅供参考。"""

        try:
            result = await provider.chat(
                [{"role": "user", "content": prompt}],
                system_prompt=self.KEYWORD_RESEARCH_PROMPT,
            )
            return self._parse_json(result, keyword)
        except Exception as e:
            logger.warning(f"AI 关键词研究失败 {keyword}: {e}")
            return {}

    async def analyze_trends(self, keyword: str, days: int = 30) -> dict:
        """趋势分析 — 返回品类趋势、季节性、增长预测"""
        provider = self._get_provider()
        if not provider or not provider._provider:
            return {}

        prompt = f"""分析亚马逊美国站关键词 "{keyword}" 在最近{days}天的趋势数据，返回以下 JSON：

{{
    "keyword": "{keyword}",
    "current_trend": "当前趋势（上升/稳定/下降）",
    "trend_strength": "趋势强度（0-100）",
    "is_seasonal": 是否有季节性(true/false),
    "peak_season": "旺季月份（如 '11-12月'）",
    "year_over_year_growth": "同比增长率估算（如 '+15%'）",
    "trend_data_points": [
        {{"date": "YYYY-MM-DD", "value": 热度值(0-100)}} 等14个数据点
    ],
    "related_trending_topics": ["3个相关热门话题"],
    "market_sentiment": "市场情绪（积极/中性/消极）",
    "data_confidence": "数据置信度（高/中/低）"
}}

注意：trend_data_points 生成最近14天的14个数据点，从{(days-13)}天前到今天，模拟真实趋势曲线。"""

        try:
            result = await provider.chat(
                [{"role": "user", "content": prompt}],
                system_prompt=self.PRODUCT_ANALYSIS_PROMPT,
            )
            return self._parse_json(result, keyword)
        except Exception as e:
            logger.warning(f"AI 趋势分析失败 {keyword}: {e}")
            return {}

    async def compare_products(self, asins: list, products: list = None) -> dict:
        """产品对比分析"""
        provider = self._get_provider()
        if not provider or not provider._provider:
            return {}

        product_desc = ""
        if products:
            for p in products:
                product_desc += f"- {p.get('asin', '')}: {p.get('title', '')}, ${p.get('price', '')}, 评分{p.get('rating', '')}\n"

        prompt = f"""对比分析以下亚马逊产品，给出选品建议：

{product_desc}

返回以下 JSON：
{{
    "winner": "最佳产品 ASIN",
    "winner_reason": "推荐理由",
    "comparison_table": [
        {{
            "asin": "ASIN",
            "strengths": ["优势"],
            "weaknesses": ["劣势"],
            "competitive_advantage": "竞争优势分析",
            "recommendation": "是否推荐及理由"
        }}
    ],
    "market_insight": "该品类的市场洞察",
    "differentiation_opportunity": "差异化机会",
    "data_confidence": "数据置信度"
}}"""

        try:
            result = await provider.chat(
                [{"role": "user", "content": prompt}],
                system_prompt=self.PRODUCT_ANALYSIS_PROMPT,
            )
            return self._parse_json(result, "comparison")
        except Exception as e:
            logger.warning(f"AI 产品对比失败: {e}")
            return {}

    def _parse_json(self, text: str, fallback_key: str = "") -> dict:
        """解析 AI 返回的 JSON"""
        if not text:
            return {}

        # 尝试直接解析
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 尝试提取 markdown 代码块中的 JSON
        import re
        match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass

        # 尝试提取 {...} 块
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass

        logger.warning(f"AI 返回 JSON 解析失败: {text[:200]}...")
        return {}


# 全局单例
ai_enrichment = AIEnrichmentService()