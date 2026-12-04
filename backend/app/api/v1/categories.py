"""统一 Amazon 品类接口。"""
from fastapi import APIRouter, Query

from app.schemas.common import APIResponse, now_iso
from app.services.amazon_category_taxonomy import category_tree_options, flatten_category_options
from app.services.category_profile_service import get_category_profile, get_category_profile_summary

router = APIRouter()


@router.get("/amazon")
async def get_amazon_categories():
    return APIResponse(
        data={
            "categories": flatten_category_options(),
            "tree": category_tree_options(),
            "selection_dimensions": [
                {"id": "food_contact", "label": "食品接触", "label_en": "Food Contact"},
                {"id": "repeat_purchase", "label": "复购属性", "label_en": "Repeat Purchase"},
                {"id": "high_compliance", "label": "高合规", "label_en": "High Compliance"},
                {"id": "certification", "label": "认证要求", "label_en": "Certification"},
                {"id": "seasonal", "label": "季节性", "label_en": "Seasonal"},
                {"id": "oversize", "label": "大件物流", "label_en": "Oversize Logistics"},
                {"id": "size_variant", "label": "尺码变体", "label_en": "Size Variants"},
                {"id": "design", "label": "设计差异化", "label_en": "Design Differentiation"},
                {"id": "low_risk", "label": "低准入风险", "label_en": "Lower Entry Risk"},
                {"id": "supply_rich", "label": "供应丰富", "label_en": "Rich Supply"},
            ],
        },
        source="real",
        data_timestamp=now_iso(),
    )


@router.get("/profile")
async def get_category_profile_endpoint(
    category: str = Query(..., description="类目 ID 或名称"),
    title: str = Query(default="", description="产品标题（辅助匹配）"),
    format: str = Query(default="full", description="输出格式: full | summary"),
):
    """获取类目经营画像。

    返回类目路径、风险画像、成本画像、供应链画像、运营复杂度、默认验证清单。

    示例:
      - /api/v1/categories/profile?category=kitchen_dining → FDA/LFGB 食品接触提醒
      - /api/v1/categories/profile?category=baby → CPSIA/儿童安全提醒
      - /api/v1/categories/profile?category=electronics → FCC/UL/电池运输提醒
      - /api/v1/categories/profile?category=furniture → 大件物流、退货、仓储提醒
    """
    if not category or not category.strip():
        return APIResponse(
            success=False,
            message="请提供 category 参数",
            data={},
            data_timestamp=now_iso(),
        )

    if format == "summary":
        data = get_category_profile_summary(category, title)
    else:
        data = get_category_profile(category, title)

    return APIResponse(
        data=data,
        source="real",
        data_timestamp=now_iso(),
    )
