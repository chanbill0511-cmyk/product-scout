"""全文搜索引擎 — SQLite FTS5 + Elasticsearch 双引擎

支持：
- SQLite FTS5：零依赖本地搜索（默认）
- Elasticsearch：生产级全文搜索（可选）
- 自动降级：ES 不可用时回退到 FTS5
- 模糊搜索、多字段搜索、中文分词、排序和分页
"""
import re
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import engine, Base
from app.config import settings


class SearchEngine:
    """全文搜索引擎 — 双引擎架构"""

    FTS_TABLE = "products_fts"

    def __init__(self):
        self._es_client = None
        self._es_available = None

    async def _get_es_client(self):
        """延迟初始化 ES 客户端"""
        if self._es_available is not None:
            return self._es_client if self._es_available else None

        es_url = settings.ELASTICSEARCH_URL
        if not es_url:
            self._es_available = False
            return None

        try:
            import httpx
            # 检查 ES 是否可用
            async with httpx.AsyncClient(timeout=3) as client:
                resp = await client.get(f"{es_url}/_cluster/health")
                if resp.status_code < 500:
                    self._es_available = True
                    self._es_client = es_url
                    return self._es_client
        except Exception:
            pass

        self._es_available = False
        return None

    async def init(self):
        """初始化搜索引擎"""
        # 初始化 FTS5
        async with engine.begin() as conn:
            await conn.execute(text(f"""
                CREATE VIRTUAL TABLE IF NOT EXISTS {self.FTS_TABLE} USING fts5(
                    product_id,
                    asin,
                    title,
                    brand,
                    category,
                    content='',
                    content_rowid='rowid',
                    tokenize='unicode61'
                )
            """))

        # 尝试初始化 ES 索引
        es = await self._get_es_client()
        if es:
            try:
                import httpx
                async with httpx.AsyncClient(timeout=10) as client:
                    # 创建索引（如果不存在）
                    await client.put(
                        f"{es}/products",
                        json={
                            "settings": {
                                "number_of_shards": 1,
                                "number_of_replicas": 0,
                                "analysis": {
                                    "analyzer": {
                                        "zh_ngram": {
                                            "type": "custom",
                                            "tokenizer": "standard",
                                            "filter": ["lowercase"],
                                        }
                                    }
                                },
                            },
                            "mappings": {
                                "properties": {
                                    "product_id": {"type": "keyword"},
                                    "asin": {"type": "keyword"},
                                    "title": {"type": "text", "analyzer": "standard"},
                                    "brand": {"type": "keyword"},
                                    "category": {"type": "keyword"},
                                    "price": {"type": "float"},
                                    "rating": {"type": "float"},
                                    "review_count": {"type": "integer"},
                                    "bsr_rank": {"type": "integer"},
                                    "composite_score": {"type": "float"},
                                    "risk_score": {"type": "float"},
                                    "tags": {"type": "keyword"},
                                    "created_at": {"type": "date"},
                                }
                            },
                        },
                    )
            except Exception:
                self._es_available = False

    async def index_product(
        self, product_id: str, asin: str, title: str, brand: str,
        category: str, price: float = None, rating: float = None,
        review_count: int = None, bsr_rank: int = None,
        composite_score: float = None, risk_score: float = None,
    ):
        """索引单个产品到 FTS5 + ES"""
        # 1. FTS5 索引
        async with engine.begin() as conn:
            await conn.execute(text(
                f"DELETE FROM {self.FTS_TABLE} WHERE product_id = :pid"
            ), {"pid": product_id})
            await conn.execute(text(f"""
                INSERT INTO {self.FTS_TABLE} (product_id, asin, title, brand, category)
                VALUES (:pid, :asin, :title, :brand, :category)
            """), {
                "pid": product_id, "asin": asin,
                "title": title, "brand": brand or "",
                "category": category or "",
            })

        # 2. ES 索引
        es = await self._get_es_client()
        if es:
            try:
                import httpx
                doc = {
                    "product_id": product_id, "asin": asin,
                    "title": title, "brand": brand or "",
                    "category": category or "",
                }
                if price is not None: doc["price"] = price
                if rating is not None: doc["rating"] = rating
                if review_count is not None: doc["review_count"] = review_count
                if bsr_rank is not None: doc["bsr_rank"] = bsr_rank
                if composite_score is not None: doc["composite_score"] = composite_score
                if risk_score is not None: doc["risk_score"] = risk_score

                async with httpx.AsyncClient(timeout=5) as client:
                    await client.put(
                        f"{es}/products/_doc/{product_id}",
                        json=doc,
                    )
            except Exception:
                pass

    async def search(
        self,
        query: str,
        category: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> dict:
        """全文搜索 — ES 优先，FTS5 降级"""
        es = await self._get_es_client()

        if es:
            try:
                return await self._search_es(query, category, page, page_size)
            except Exception:
                pass

        return await self._search_fts5(query, category, page, page_size)

    async def _search_es(
        self, query: str, category: str, page: int, page_size: int
    ) -> dict:
        """Elasticsearch 搜索"""
        import httpx

        must = [
            {
                "multi_match": {
                    "query": query,
                    "fields": ["title^3", "brand^2", "category^1.5", "asin"],
                    "type": "best_fields",
                    "fuzziness": "AUTO",
                }
            }
        ]
        if category:
            must.append({"term": {"category": category}})

        es_query = {
            "query": {"bool": {"must": must}},
            "from": (page - 1) * page_size,
            "size": page_size,
            "highlight": {
                "fields": {"title": {"fragment_size": 100, "number_of_fragments": 1}},
            },
        }

        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{self._es_client}/products/_search",
                json=es_query,
            )
            data = resp.json()

        hits = data.get("hits", {})
        total = hits.get("total", {}).get("value", 0)
        items = []
        for hit in hits.get("hits", []):
            source = hit["_source"]
            items.append({
                "id": source["product_id"],
                "asin": source.get("asin"),
                "title": source.get("title"),
                "brand": source.get("brand"),
                "category": source.get("category"),
                "score": hit.get("_score"),
                "highlight": hit.get("highlight", {}).get("title", [""])[0],
            })

        return {
            "ids": [item["id"] for item in items],
            "items": items,
            "total": total,
            "suggestions": [],
            "engine": "elasticsearch",
        }

    async def _search_fts5(
        self, query: str, category: str, page: int, page_size: int
    ) -> dict:
        """SQLite FTS5 搜索"""
        terms = self._parse_query(query)
        if not terms:
            return {"ids": [], "total": 0, "suggestions": [], "engine": "fts5"}

        fts_query = " OR ".join(f'"{t}"*' for t in terms)

        async with engine.begin() as conn:
            where_clause = ""
            params = {"query": fts_query, "limit": page_size, "offset": (page - 1) * page_size}
            if category:
                where_clause = "AND category = :category"
                params["category"] = category

            # 计数
            count_sql = f"""
                SELECT COUNT(*) FROM {self.FTS_TABLE}
                WHERE {self.FTS_TABLE} MATCH :query
                {where_clause}
            """
            result = await conn.execute(text(count_sql), params)
            total = result.scalar()

            # 搜索
            search_sql = f"""
                SELECT product_id, asin, title, rank
                FROM {self.FTS_TABLE}
                WHERE {self.FTS_TABLE} MATCH :query
                {where_clause}
                ORDER BY rank
                LIMIT :limit OFFSET :offset
            """
            result = await conn.execute(text(search_sql), params)
            rows = result.fetchall()

            ids = [row[0] for row in rows]
            suggestions = self._get_suggestions(query, terms)

        return {"ids": ids, "total": total, "suggestions": suggestions, "engine": "fts5"}

    def _parse_query(self, query: str) -> list[str]:
        """解析搜索词，支持中文 N-gram 分词"""
        query = query.strip().lower()
        if not query:
            return []

        has_chinese = bool(re.search(r'[\u4e00-\u9fff]', query))

        if has_chinese:
            tokens = []
            for n in [3, 2]:
                for i in range(len(query) - n + 1):
                    chunk = query[i:i + n]
                    if re.search(r'[\u4e00-\u9fff]', chunk):
                        tokens.append(query[i:i + n])
            return tokens[:10] if tokens else [query]
        else:
            return [t.strip() for t in re.split(r'[\s,.-]+', query) if len(t.strip()) > 1]

    def _get_suggestions(self, query: str, terms: list[str]) -> list[str]:
        """生成搜索建议"""
        suggestions = []
        synonyms = {
            "blender": ["mixer", "juicer", "smoothie maker"],
            "lamp": ["light", "desk light", "lighting"],
            "earbuds": ["earphones", "headphones", "earphone"],
            "mat": ["pad", "cushion", "floor mat"],
            "bottle": ["cup", "flask", "water bottle"],
            "toy": ["game", "plaything", "pet toy"],
            "case": ["cover", "casing", "shell"],
            "band": ["strap", "belt", "elastic"],
            "art": ["decor", "decoration", "painting"],
            "chair": ["seat", "cushion", "stool"],
        }
        for term in terms:
            if term in synonyms:
                suggestions.extend(synonyms[term][:2])
        return suggestions[:5]

    async def bulk_index(self, products: list[dict]):
        """批量索引产品"""
        es = await self._get_es_client()
        if es:
            try:
                import httpx
                bulk_body = ""
                for p in products:
                    action = '{"index": {"_id": "' + p.get("product_id", p.get("id", "")) + '"}}\n'
                    doc = {
                        "product_id": p.get("product_id", p.get("id")),
                        "asin": p.get("asin"),
                        "title": p.get("title"),
                        "brand": p.get("brand", ""),
                        "category": p.get("category", ""),
                        "price": p.get("price"),
                        "rating": p.get("rating"),
                        "review_count": p.get("review_count"),
                        "bsr_rank": p.get("bsr_rank"),
                    }
                    bulk_body += action + json.dumps(doc, ensure_ascii=False) + "\n"

                async with httpx.AsyncClient(timeout=30) as client:
                    await client.post(
                        f"{es}/_bulk",
                        content=bulk_body,
                        headers={"Content-Type": "application/x-ndjson"},
                    )
            except Exception:
                pass

        # FTS5 批量索引
        async with engine.begin() as conn:
            for p in products:
                await conn.execute(text(
                    f"DELETE FROM {self.FTS_TABLE} WHERE product_id = :pid"
                ), {"pid": p.get("product_id", p.get("id"))})
                await conn.execute(text(f"""
                    INSERT INTO {self.FTS_TABLE} (product_id, asin, title, brand, category)
                    VALUES (:pid, :asin, :title, :brand, :category)
                """), {
                    "pid": p.get("product_id", p.get("id")),
                    "asin": p.get("asin", ""),
                    "title": p.get("title", ""),
                    "brand": p.get("brand", ""),
                    "category": p.get("category", ""),
                })


# 全局单例
search_engine = SearchEngine()

# 为 search_engine 模块补充 json import
import json