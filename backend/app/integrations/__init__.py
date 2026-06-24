"""Claude API 集成"""
from anthropic import AsyncAnthropic
from app.config import settings

SYSTEM_PROMPT = """你是一位资深的跨境电商选品专家，专注于亚马逊平台，拥有 10 年运营经验。

你的核心能力：
1. 市场分析：评估品类市场规模、增长趋势、季节性、利润空间
2. 竞争分析：评估竞品数量、质量、定价策略、差异化机会
3. 风险识别：识别专利、商标、合规、平台政策风险
4. 供应链建议：评估成本结构、推荐供应商策略

分析原则：
- 基于数据，不做主观臆断
- 明确标注每个结论的置信度
- 对风险项给出明确的等级和规避建议
- 给出可执行的具体操作建议
- 使用中文回复，保持专业但易懂
- 使用 Markdown 格式输出
"""


class ClaudeClient:
    def __init__(self):
        self.client = AsyncAnthropic(api_key=settings.CLAUDE_API_KEY) if settings.CLAUDE_API_KEY else None
        self.model = "claude-sonnet-4-20250514"

    async def chat(self, messages: list, system_prompt: str = None) -> str:
        """单次对话"""
        if not self.client:
            return self._mock_response(messages)

        response = await self.client.messages.create(
            model=self.model,
            max_tokens=4096,
            system=system_prompt or SYSTEM_PROMPT,
            messages=messages,
        )
        return response.content[0].text

    async def stream_chat(self, messages: list, system_prompt: str = None):
        """流式对话"""
        if not self.client:
            yield self._mock_response(messages)
            return

        async with self.client.messages.stream(
            model=self.model,
            max_tokens=4096,
            system=system_prompt or SYSTEM_PROMPT,
            messages=messages,
        ) as stream:
            async for text in stream.text_stream:
                yield text

    async def analyze_product(self, product_data: dict, market_data: dict = None, risk_data: dict = None) -> str:
        """综合选品分析"""
        prompt = self._build_analysis_prompt(product_data, market_data, risk_data)
        messages = [{"role": "user", "content": prompt}]
        return await self.chat(messages)

    def _build_analysis_prompt(self, product: dict, market: dict = None, risk: dict = None) -> str:
        return f"""## 当前分析产品

- 名称: {product.get('title', 'N/A')}
- 品牌: {product.get('brand', 'N/A')}
- 类别: {product.get('category', 'N/A')}
- 售价: ${product.get('price', 'N/A')}
- 评分: {product.get('rating', 'N/A')}
- 评论数: {product.get('review_count', 'N/A')}
- BSR 排名: {product.get('bsr_rank', 'N/A')}

## 市场数据
{market or '暂无市场数据'}

## 风险数据
{risk or '暂无风险数据'}

## 分析要求
请按以下格式输出分析结果：

### 市场概览
[简要概述市场状况]

### 综合评分
[分数/100] - [等级]

### 维度分析
| 维度 | 评分 | 分析 |
|------|------|------|
| 市场需求 | X/100 | ... |
| 竞争度 | X/100 | ... |
| 利润空间 | X/100 | ... |
| 趋势 | X/100 | ... |
| 进入壁垒 | X/100 | ... |

### 风险提示
[风险项列表]

### 行动建议
1. [具体建议]
2. [具体建议]"""

    def _mock_response(self, messages: list) -> str:
        """无 API Key 时的模拟响应"""
        return """## 市场概览

基于当前数据分析，该品类市场活跃度中等，建议进一步观察趋势数据后做决策。

## 综合评分

**72/100** — B 级

## 维度分析

| 维度 | 评分 | 分析 |
|------|------|------|
| 市场需求 | 75/100 | 搜索量适中，BSR 表现稳定 |
| 竞争度 | 60/100 | 竞品数量中等，存在差异化空间 |
| 利润空间 | 80/100 | 预估利润率 30%+，成本结构健康 |
| 趋势 | 70/100 | 呈上升趋势，无明显季节性波动 |
| 进入壁垒 | 65/100 | 认证门槛适中，专利风险可控 |

## 风险提示

- 建议进行专利检索，确保不侵犯现有专利
- 需确认目标市场的强制认证要求
- 关注 301 关税对利润的影响

## 行动建议

1. 委托专业机构进行 FTO 专利分析
2. 确认目标市场认证要求并预留预算
3. 开发 2-3 个备选供应商以降低供应链风险
4. 建议定价 $25-35 区间，预留 15% 广告预算

> 注意：当前为离线分析模式，连接 Claude API 后可获得更精准的实时分析。"""