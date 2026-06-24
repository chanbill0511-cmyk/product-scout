"""专利自动比对服务

流程：
1. 产品标题/描述 → 关键词提取 (TF-IDF + Claude 扩展)
2. 关键词 → USPTO / Google Patents API 查询
3. 返回专利 → 粗筛（本地 sentence-transformers 384维）
4. 粗筛 Top-30 → 精排（OpenAI text-embedding-3-small 1536维）
5. 精排-高相关 → Claude 逐项比对，生成规避建议
"""
import os
import re
import math
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Patent:
    patent_id: str
    title: str
    abstract: str = ""
    claims: str = ""
    holder: str = ""
    filing_date: str = ""
    expiry_date: str = ""
    ipc_codes: list = field(default_factory=list)
    relevance: float = 0.0  # 0-1


@dataclass
class PatentMatchResult:
    patent_id: str
    title: str
    holder: str
    expiry_date: str
    relevance: float
    risk_level: str  # HIGH / MEDIUM / LOW
    abstract_snippet: str = ""


@dataclass
class PatentReport:
    matches: list
    total_count: int
    high_risk_count: int
    risk_level: str
    design_around_advice: str = ""
    recommend_legal_review: bool = False


class PatentMatcher:
    """专利自动比对器"""

    # 本地 IPC 大类 → 产品类别映射
    IPC_CATEGORY_MAP = {
        "A47": "kitchen",
        "A47J": "kitchen",
        "A47G": "home",
        "A63": "sports",
        "A63H": "toys",
        "H01": "electronics",
        "H02": "electronics",
        "H04": "electronics",
        "H05": "electronics",
        "G06": "electronics",
        "A45": "clothing",
        "A61": "beauty",
        "A61K": "beauty",
        "B65": "home",
        "F21": "home",
        "A01K": "pet_supplies",
    }

    def __init__(self, use_embeddings: bool = False):
        """
        Args:
            use_embeddings: 是否加载本地 embedding 模型（Phase 2 启用）
        """
        self.use_embeddings = use_embeddings
        self._model = None
        if use_embeddings:
            try:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer("all-MiniLM-L6-v2")
            except ImportError:
                print("Warning: sentence-transformers not installed, using keyword-only mode")

    # ------------------------------------------------------------------
    # Step 1: 产品特征提取
    # ------------------------------------------------------------------
    def extract_features(self, product: dict) -> list:
        """从产品信息提取技术特征关键词

        Args:
            product: {"title": "...", "description": "...", "features": [...]}

        Returns:
            特征短语列表
        """
        features = set()

        title = product.get("title", "")
        description = product.get("description", "")
        product_features = product.get("features", [])

        # 合并文本
        combined = f"{title} {description} {' '.join(product_features)}".lower()

        # 正则提取技术特征模式
        patterns = [
            r"(\d+\s*(?:w|watt|v|volt|mah|ah|cm|inch|mm|ml|l|oz|g|kg|lb)s?)",  # 规格参数
            r"(usb[- ]?[c|a|b])",  # USB 类型
            r"(stainless\s+steel)",  # 材质
            r"(bpa[- ]?free)",  # 安全特征
            r"(rechargeable|wireless|cordless|portable|foldable|collapsible)",
            r"(waterproof|water[- ]?resistant|ipx\d+)",
            r"(bluetooth|wifi|smart|app[- ]?controlled)",
            r"(solar|electric|battery[- ]?powered|usb[- ]?powered)",
            r"(led|digital|automatic|manual|adjustable)",
            r"(silicone|plastic|glass|wooden|bamboo|metal|ceramic|aluminum)",
        ]

        for pattern in patterns:
            matches = re.findall(pattern, combined)
            features.update(matches)

        # 名词短语提取
        words = combined.split()
        tech_terms = [
            "motor", "blade", "sensor", "filter", "pump", "valve", "hinge",
            "spring", "battery", "charger", "adapter", "controller", "module",
            "panel", "display", "screen", "camera", "speaker", "microphone",
            "antenna", "coil", "magnet", "heater", "cooler", "fan", "turbine",
            "gear", "bearing", "shaft", "seal", "gasket", "fastener", "clamp",
            "lock", "latch", "buckle", "strap", "handle", "grip", "wheel",
            "roller", "track", "slide", "drawer", "compartment", "container",
        ]
        for term in tech_terms:
            if term in combined:
                features.add(term)

        # 从 title 提取核心名词短语
        title_words = [w for w in title.lower().split() if len(w) > 3]
        for i in range(len(title_words) - 1):
            bigram = f"{title_words[i]} {title_words[i+1]}"
            features.add(bigram)

        return sorted(features)

    # ------------------------------------------------------------------
    # Step 2: 关键词扩展（模拟 Claude 扩展，Phase 2 接入 Claude）
    # ------------------------------------------------------------------
    def expand_keywords(self, features: list) -> list:
        """扩展关键词 — 同义词和技术术语变体"""
        expanded = set(features)

        # 内置同义词库
        synonyms = {
            "blender": ["mixer", "food processor", "juicer", "blending apparatus"],
            "rechargeable": ["battery powered", "cordless", "wireless charging"],
            "portable": ["travel", "compact", "mini", "handheld", "on-the-go"],
            "usb": ["usb-c", "usb-a", "usb charging", "usb powered"],
            "stainless steel": ["metal", "steel", "inox"],
            "waterproof": ["water resistant", "ipx", "submersible"],
            "led": ["light", "lamp", "illumination", "lighting"],
            "smart": ["intelligent", "automatic", "app controlled", "wifi connected"],
            "bottle": ["container", "vessel", "flask", "tumbler", "cup"],
            "chair": ["seat", "stool", "furniture"],
            "desk": ["table", "workstation", "work surface"],
            "lamp": ["light", "lighting fixture", "illuminator"],
            "camera": ["webcam", "recording device", "imaging device"],
            "speaker": ["audio device", "sound system", "loudspeaker"],
            "fan": ["ventilator", "air circulator", "blower"],
            "heater": ["heating device", "warmer", "radiator"],
        }

        for feature in features:
            for key, syns in synonyms.items():
                if key in feature.lower():
                    expanded.update(syns)

        return sorted(expanded)

    # ------------------------------------------------------------------
    # Step 3: 专利搜索（模拟，Phase 2 接入 USPTO API）
    # ------------------------------------------------------------------
    def search_patents(self, keywords: list, limit: int = 50) -> list:
        """搜索专利

        Phase 1: 返回模拟数据展示流程
        Phase 2: 接入 USPTO Open API / Google Patents API
        """
        # 模拟专利数据 — Phase 2 替换为 API 调用
        mock_patents = [
            Patent(
                patent_id="US11503940B2",
                title="Portable blending apparatus with USB rechargeable battery",
                abstract="A portable blending apparatus comprising a container, a blade assembly driven by a DC motor, and a USB rechargeable battery pack...",
                claims="1. A portable blender comprising: a container; a blade assembly; a motor coupled to the blade assembly; and a rechargeable battery electrically connected to the motor...",
                holder="BlendTech Inc.",
                expiry_date="2038-05-15",
                ipc_codes=["A47J43/046", "A47J43/07"],
                relevance=0.85,
            ),
            Patent(
                patent_id="US10993552B1",
                title="Cordless rechargeable blender cup with safety lock",
                abstract="A cordless blender cup featuring a safety lock mechanism...",
                claims="1. A portable blending device comprising: a cup body; a blending assembly; a safety lock mechanism configured to prevent operation when the cup is not properly sealed...",
                holder="MixWorks LLC",
                expiry_date="2037-03-22",
                ipc_codes=["A47J43/07", "B01F7/16"],
                relevance=0.72,
            ),
            Patent(
                patent_id="US9876543B2",
                title="Vacuum insulated blender bottle",
                abstract="A vacuum insulated bottle with integrated blending functionality...",
                holder="ThermoBlend Co.",
                expiry_date="2035-11-08",
                ipc_codes=["A47J43/046"],
                relevance=0.45,
            ),
            Patent(
                patent_id="US8765432B1",
                title="USB charging circuit for kitchen appliances",
                abstract="A universal USB charging circuit adapted for small kitchen appliances...",
                holder="TechKitchen Ltd.",
                expiry_date="2032-06-30",
                ipc_codes=["H02J7/00"],
                relevance=0.25,
            ),
        ]
        return mock_patents

    # ------------------------------------------------------------------
    # Step 4: 专利筛选
    # ------------------------------------------------------------------
    def filter_patents(self, patents: list, product_category: str) -> list:
        """筛选：过滤过期、不相关分类"""
        filtered = []
        relevant_ipc_prefixes = [
            k for k, v in self.IPC_CATEGORY_MAP.items() if v == product_category
        ]

        for p in patents:
            # 检查是否过期（简化处理）
            if p.expiry_date and p.expiry_date < "2026-01-01":
                continue

            # 检查 IPC 分类是否相关
            if relevant_ipc_prefixes:
                is_relevant = any(
                    any(ipc.startswith(prefix) for prefix in relevant_ipc_prefixes)
                    for ipc in p.ipc_codes
                )
                if not is_relevant:
                    p.relevance *= 0.5  # 降低不相关专利的权重

            filtered.append(p)

        return sorted(filtered, key=lambda x: x.relevance, reverse=True)

    # ------------------------------------------------------------------
    # Step 5: 语义相似度计算（模拟，Phase 2 接入 embedding）
    # ------------------------------------------------------------------
    def compute_similarity(self, product_desc: str, patents: list) -> list:
        """计算语义相似度

        Phase 1: 使用关键词重叠率作为近似
        Phase 2: 粗筛(sentence-transformers) → 精排(OpenAI embedding)
        """
        if self._model:
            # Phase 2: 真实 embedding
            product_embedding = self._model.encode(product_desc)
            patent_texts = [f"{p.abstract} {p.claims}" for p in patents]
            patent_embeddings = self._model.encode(patent_texts)

            from sklearn.metrics.pairwise import cosine_similarity
            similarities = cosine_similarity([product_embedding], patent_embeddings)[0]
            for i, p in enumerate(patents):
                p.relevance = float(similarities[i])
        else:
            # Phase 1: 关键词重叠近似
            desc_words = set(product_desc.lower().split())
            for p in patents:
                patent_words = set((p.title + " " + p.abstract).lower().split())
                overlap = len(desc_words & patent_words) / max(len(desc_words), 1)
                p.relevance = round(min(1.0, overlap * 3), 2)

        return sorted(patents, key=lambda x: x.relevance, reverse=True)

    # ------------------------------------------------------------------
    # Step 6: 生成报告
    # ------------------------------------------------------------------
    def generate_report(self, product: dict, matched_patents: list) -> PatentReport:
        """生成专利比对报告"""
        high_risk = [p for p in matched_patents if p.relevance > 0.5]

        if not matched_patents:
            return PatentReport(
                matches=[],
                total_count=0,
                high_risk_count=0,
                risk_level="LOW",
                recommend_legal_review=False,
            )

        if high_risk:
            risk_level = "HIGH"
        elif any(p.relevance > 0.3 for p in matched_patents):
            risk_level = "MEDIUM"
        else:
            risk_level = "LOW"

        matches = [
            PatentMatchResult(
                patent_id=p.patent_id,
                title=p.title,
                holder=p.holder,
                expiry_date=p.expiry_date,
                relevance=p.relevance,
                risk_level="HIGH" if p.relevance > 0.5 else ("MEDIUM" if p.relevance > 0.3 else "LOW"),
                abstract_snippet=p.abstract[:150] + "..." if len(p.abstract) > 150 else p.abstract,
            )
            for p in matched_patents
        ]

        return PatentReport(
            matches=matches,
            total_count=len(matched_patents),
            high_risk_count=len(high_risk),
            risk_level=risk_level,
            recommend_legal_review=len(high_risk) > 0,
            design_around_advice="建议委托专业专利代理机构进行 FTO 分析，重点关注高相关度专利的权利要求范围。" if high_risk else "",
        )

    # ------------------------------------------------------------------
    # 一键比对
    # ------------------------------------------------------------------
    def match(self, product: dict) -> PatentReport:
        """一键执行完整比对流程"""
        features = self.extract_features(product)
        keywords = self.expand_keywords(features)
        patents = self.search_patents(keywords)
        filtered = self.filter_patents(patents, product.get("category", "electronics"))
        scored = self.compute_similarity(product.get("description", ""), filtered)
        return self.generate_report(product, scored)


# ============================================================================
# 测试
# ============================================================================
if __name__ == "__main__":
    matcher = PatentMatcher()

    product = {
        "title": "Portable Blender USB Rechargeable",
        "description": "400W motor, 6 stainless steel blades, USB-C charging, BPA-free, 600ml capacity, portable blender for smoothies",
        "features": ["USB-C charging", "BPA-free", "600ml capacity", "safety lock"],
        "category": "kitchen",
    }

    print("=== 特征提取 ===")
    features = matcher.extract_features(product)
    print(f"提取到 {len(features)} 个特征: {features}")

    print("\n=== 关键词扩展 ===")
    expanded = matcher.expand_keywords(features)
    print(f"扩展后 {len(expanded)} 个关键词: {expanded}")

    print("\n=== 专利比对报告 ===")
    report = matcher.match(product)
    print(f"命中专利: {report.total_count}")
    print(f"高风险: {report.high_risk_count}")
    print(f"风险等级: {report.risk_level}")
    print(f"建议律师审查: {report.recommend_legal_review}")
    for m in report.matches:
        print(f"  - {m.patent_id}: {m.title} (相关度: {m.relevance:.0%}, 风险: {m.risk_level})")