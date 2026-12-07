import importlib

from fastapi import APIRouter, Depends
from app.api.v1 import auth, products, risk, advisor, library, trends, competition, supply_chain, settings, comparison, dashboard, export, tasks, chat_history, keyword_research, profit_calc, watchlist, review_analyzer, listing_optimizer, niche_finder, sp_api, evaluation, opportunity, evidence, decision_runs, categories, candidates

from app.api.v1 import search_observations
from app.api.v1 import opportunities, opportunity_research, opportunity_candidates, selection_trash, amazon_reports

import_router = importlib.import_module("app.api.v1.import").router

router = APIRouter()

router.include_router(auth.router, prefix="/auth", tags=["认证"])
business = APIRouter(dependencies=[Depends(auth.require_owner)])
business.include_router(products.router, prefix="/products", tags=["产品"])
business.include_router(risk.router, prefix="/risk", tags=["风险"])
business.include_router(advisor.router, prefix="/advisor", tags=["AI顾问"])
business.include_router(library.router, prefix="/library", tags=["选品库"])
business.include_router(trends.router, prefix="/trends", tags=["趋势"])
business.include_router(competition.router, prefix="/competition", tags=["竞争"])
business.include_router(supply_chain.router, prefix="/supply-chain", tags=["供应链"])
business.include_router(selection_trash.router, prefix="/settings/recycle-bin", tags=["回收站"])
business.include_router(settings.router, prefix="/settings", tags=["配置"])
business.include_router(comparison.router, prefix="/comparison", tags=["对比"])
business.include_router(dashboard.router, prefix="/dashboard", tags=["工作台"])
business.include_router(export.router, prefix="/export", tags=["导出"])
business.include_router(tasks.router, prefix="", tags=["任务"])
business.include_router(chat_history.router, prefix="/chat-history", tags=["聊天历史"])
business.include_router(search_observations.router, prefix="/keyword-research/search-observations", tags=["美国站搜索观察"])
business.include_router(keyword_research.router, prefix="/keyword-research", tags=["关键词研究"])
business.include_router(profit_calc.router, prefix="/profit-calc", tags=["利润计算"])
business.include_router(watchlist.router, prefix="/watchlist", tags=["关注列表"])
business.include_router(review_analyzer.router, prefix="/review-analyzer", tags=["评论分析"])
business.include_router(listing_optimizer.router, prefix="/listing-optimizer", tags=["Listing优化"])
business.include_router(niche_finder.router, prefix="/niche-finder", tags=["机会发现"])
business.include_router(sp_api.router, prefix="/sp-api", tags=["SP-API"])
business.include_router(evaluation.router, prefix="/evaluation", tags=["选品评估"])
business.include_router(opportunity.router, prefix="/opportunity", tags=["机会评分"])
business.include_router(evidence.router, prefix="/evidence", tags=["证据"])
business.include_router(decision_runs.router, prefix="/decision-runs", tags=["选品决策单"])
business.include_router(categories.router, prefix="/categories", tags=["品类"])
business.include_router(candidates.router, prefix="/candidates", tags=["候选产品"])
business.include_router(import_router, prefix="/import", tags=["import"])
business.include_router(amazon_reports.router, prefix="/amazon-reports", tags=["Amazon 报表"])

business.include_router(opportunities.router, prefix="/opportunities", tags=["市场机会"])
business.include_router(opportunity_research.router, prefix="/opportunities", tags=["官方研究"])
business.include_router(opportunity_candidates.router, prefix="/opportunities", tags=["方案转候选"])

router.include_router(business)
