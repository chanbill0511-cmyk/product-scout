"""AI 顾问服务 — 多模型支持"""
from typing import AsyncGenerator, Optional
from app.integrations.ai_provider import AIProvider, MODEL_PRESETS, MODEL_GROUPS


class AdvisorService:
    """AI 选品顾问 — 支持多模型切换"""

    def __init__(self):
        self.provider = AIProvider()

    def switch_model(self, model_name: str, api_key: str = ""):
        """切换 AI 模型"""
        self.provider.switch_model(model_name, api_key)

    @staticmethod
    def get_available_models() -> dict:
        return AIProvider.get_available_models()

    async def analyze_product(
        self, product_data: dict, market_data: dict = None, risk_data: dict = None
    ) -> str:
        prompt = self._build_analysis_prompt(product_data, market_data, risk_data)
        return await self.provider.chat([{"role": "user", "content": prompt}])

    async def stream_analyze(
        self, product_data: dict, market_data: dict = None, risk_data: dict = None
    ) -> AsyncGenerator[str, None]:
        prompt = self._build_analysis_prompt(product_data, market_data, risk_data)
        async for chunk in self.provider.stream_chat([{"role": "user", "content": prompt}]):
            yield chunk

    async def stream_chat(self, messages: list) -> AsyncGenerator[str, None]:
        async for chunk in self.provider.stream_chat(messages):
            yield chunk

    async def compare_products(self, products: list) -> str:
        prompt = "请对比分析以下产品，给出选品建议：\n\n" + "\n\n---\n\n".join(
            f"产品 {i+1}: {p.get('title','N/A')}\n价格: ${p.get('price','N/A')}\n"
            f"评分: {p.get('rating','N/A')} | 评论: {p.get('review_count','N/A')} | BSR: {p.get('bsr_rank','N/A')}"
            for i, p in enumerate(products)
        )
        return await self.provider.chat([{"role": "user", "content": prompt}])

    def _build_analysis_prompt(self, product: dict, market: dict = None, risk: dict = None) -> str:
        return f"""## 当前分析产品
- 名称: {product.get('title','N/A')}
- 品牌: {product.get('brand','N/A')}
- 类别: {product.get('category','N/A')}
- 售价: ${product.get('price','N/A')}
- 评分: {product.get('rating','N/A')} ({product.get('review_count','N/A')}评论)
- BSR: #{product.get('bsr_rank','N/A')}

## 市场数据
{market or '暂无'}

## 风险数据
{risk or '暂无'}

## 分析要求
按以下格式输出：

### 市场概览
[简要概述]

### 综合评分
[分数/100] - [等级 S/A/B/C/D]

### 维度分析
| 维度 | 评分 | 分析 |
|------|------|------|
| 市场需求 | X/100 | ... |
| 竞争度 | X/100 | ... |
| 利润空间 | X/100 | ... |
| 趋势 | X/100 | ... |
| 进入壁垒 | X/100 | ... |

### 风险提示
[风险项列表，含等级和建议]

### 行动建议
1. [具体可执行建议]
2. [具体可执行建议]"""