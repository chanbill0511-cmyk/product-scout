"use client";

import React, { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import OpportunityToolContext from "@/components/research/OpportunityToolContext";
import { StandaloneOfficialReview } from "@/components/candidate/OfficialReviewPanel";
import { apiFetch as fetch } from "@/lib/api";
import {
  MessageSquare,
  ThumbsUp,
  ThumbsDown,
  AlertCircle,
  Lightbulb,
  Star,
  TrendingUp,
  Send,
  Check,
  X,
  ChevronRight,
  Target,
} from "lucide-react";
import Tag from "@/components/ui/Tag";
import LoadingState from "@/components/ui/LoadingState";

interface ReviewInput {
  rating: number;
  title: string;
  content: string;
  date: string;
}

interface SentimentBreakdown {
  positive: number;
  neutral: number;
  negative: number;
  positivePercent: number;
  neutralPercent: number;
  negativePercent: number;
}

interface KeywordItem {
  text: string;
  sentiment: "positive" | "neutral" | "negative";
}

interface OpportunitySignals {
  painpointScore: number;
  differentiationScore: number;
  sentimentRisk: "LOW" | "MEDIUM" | "HIGH";
  topPainpoints: string[];
  featureOpportunities: string[];
  reasonCodes: string[];
  nextActions: string[];
  summary: string;
}

interface AnalysisResult {
  total: number;
  avgRating: number;
  sentiment: SentimentBreakdown;
  keywords: KeywordItem[];
  pros: string[];
  cons: string[];
  featureRequests: string[];
  opportunitySignals?: OpportunitySignals;
  summary: string;
  recommendation: string;
}

const DEFAULT_MOCK_REVIEWS = `{"rating": 5, "title": "Great product!", "content": "Love this blender, works perfectly for smoothies.", "date": "2025-12-01"}
{"rating": 4, "title": "Good value", "content": "Works well but a bit noisy.", "date": "2025-11-28"}
{"rating": 2, "title": "Broke after a week", "content": "Motor stopped working. Very disappointed.", "date": "2025-11-20"}
{"rating": 5, "title": "Best purchase ever", "content": "Use it every day, highly recommend!", "date": "2025-12-10"}
{"rating": 3, "title": "It's okay", "content": "Does the job but nothing special.", "date": "2025-11-15"}
{"rating": 1, "title": "Terrible quality", "content": "Leaked on first use, returned immediately.", "date": "2025-10-05"}`;

export default function ReviewAnalyzerPage() {
  return <Suspense fallback={<LoadingState text="正在打开评论分析..." />}><ReviewAnalyzerRoute /></Suspense>;
}

function ReviewAnalyzerRoute() {
  const query = useSearchParams();
  const source = query.get("opportunity_id") || query.get("return_to") || "";
  const asin = (query.get("asin") || "").toUpperCase();
  return <ReviewAnalyzerForm key={source} initialAsin={/^[A-Z0-9]{10}$/.test(asin) ? asin : ""} fromOpportunity={Boolean(source)} />;
}

function ReviewAnalyzerForm({ initialAsin, fromOpportunity }: { initialAsin: string; fromOpportunity: boolean }) {
  const [mode, setMode] = useState<"official" | "manual">("official");
  const [submittedAsin, setSubmittedAsin] = useState(initialAsin);
  const [attempt, setAttempt] = useState(0);
  const [asin, setAsin] = useState(initialAsin);
  const [reviewsText, setReviewsText] = useState("");
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState<AnalysisResult | null>(null);
  const [error, setError] = useState("");

  const parseReviews = (): ReviewInput[] => {
    if (!reviewsText.trim()) return [];
    const lines = reviewsText.trim().split("\n");
    const parsed: ReviewInput[] = [];
    for (const line of lines) {
      try {
        const obj = JSON.parse(line.trim());
        if (obj && typeof obj.rating === "number") {
          parsed.push({
            rating: obj.rating,
            title: obj.title || "",
            content: obj.content || "",
            date: obj.date || "",
          });
        }
      } catch {
        // skip invalid lines
      }
    }
    return parsed;
  };

  const handleAnalyze = async () => {
    setError("");
    setResults(null);
    setLoading(true);

    const reviews = parseReviews();
    if (!reviews.length) {
      setError("请粘贴至少一条有效评论，再开始手动分析。");
      setLoading(false);
      return;
    }

    try {
      const res = await fetch("/api/v1/review-analyzer/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ asin: asin.trim() || undefined, reviews }),
      });

      const data = await res.json();

      if (!res.ok || !data.success) {
        throw new Error(data.message || "分析失败");
      }

      setResults(normalizeAnalysisResult(data.data));
    } catch (err: any) {
      setError(err.message || "请求失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  };

  const sentimentColor = (s: string) => {
    if (s === "positive") return "success";
    if (s === "negative") return "danger";
    return "warning";
  };

  const sentimentLabel = (s: string) => {
    if (s === "positive") return "正面";
    if (s === "negative") return "负面";
    return "中性";
  };

  const normalizeAnalysisResult = (raw: any): AnalysisResult => {
    const overview = raw?.overview || {};
    const sentiment = overview.sentiment || {};
    const signals = raw?.opportunity_signals;
    return {
      total: overview.total_reviews ?? raw?.total ?? 0,
      avgRating: overview.average_rating ?? raw?.avgRating ?? 0,
      sentiment: {
        positive: sentiment.positive ?? 0,
        neutral: sentiment.neutral ?? 0,
        negative: sentiment.negative ?? 0,
        positivePercent: sentiment.positive_pct ?? sentiment.positivePercent ?? 0,
        neutralPercent: sentiment.neutral_pct ?? sentiment.neutralPercent ?? 0,
        negativePercent: sentiment.negative_pct ?? sentiment.negativePercent ?? 0,
      },
      keywords: (raw?.keywords || []).map((kw: any) => ({
        text: kw.text || kw.keyword || "",
        sentiment: kw.sentiment || "neutral",
      })).filter((kw: KeywordItem) => kw.text),
      pros: raw?.pros || [],
      cons: raw?.cons || [],
      featureRequests: raw?.feature_requests || raw?.featureRequests || [],
      opportunitySignals: signals ? {
        painpointScore: signals.painpoint_score ?? 0,
        differentiationScore: signals.differentiation_score ?? 0,
        sentimentRisk: signals.sentiment_risk ?? "LOW",
        topPainpoints: signals.top_painpoints || [],
        featureOpportunities: signals.feature_opportunities || [],
        reasonCodes: signals.reason_codes || [],
        nextActions: signals.next_actions || [],
        summary: signals.summary || "",
      } : undefined,
      summary: raw?.summary || "",
      recommendation: raw?.recommendation || "",
    };
  };

  const riskColor = (risk?: string): "success" | "warning" | "danger" | "slate" => {
    if (risk === "HIGH") return "danger";
    if (risk === "MEDIUM") return "warning";
    if (risk === "LOW") return "success";
    return "slate";
  };

  return (
    <div className="max-w-5xl mx-auto">
      {fromOpportunity && <OpportunityToolContext />}
      {/* Header */}
      <div className="mb-6">
        <h2 className="text-3xl font-bold text-slate-900">评论分析</h2>
        <p className="text-slate-500 mt-1">输入美国站 ASIN，生成基于 Amazon 官方证据的评论深度报告。</p>
      </div>

      <nav className="mb-4 flex flex-wrap gap-2" aria-label="评论分析方式">
        <button type="button" aria-pressed={mode === "official"} className={mode === "official" ? "btn-dark" : "btn-light"} onClick={() => setMode("official")}>按 ASIN 分析</button>
        <button type="button" aria-pressed={mode === "manual"} className={mode === "manual" ? "btn-dark" : "btn-light"} onClick={() => setMode("manual")}>粘贴评论</button>
      </nav>
      {mode === "official" ? <div className="space-y-4">
        <form className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4" onSubmit={event => {
          event.preventDefault();
          const value = asin.trim().toUpperCase();
          if (!/^[A-Z0-9]{10}$/.test(value)) return;
          const url = new URL(window.location.href);
          url.searchParams.set("asin", value);
          window.history.replaceState(window.history.state, "", url.pathname + url.search);
          setSubmittedAsin(value);
          setAttempt(current => current + 1);
        }}>
          <label className="min-w-0 flex-1 text-sm font-medium">美国站 ASIN
            <input className="field mt-1 w-full" value={asin} onChange={event => setAsin(event.target.value.toUpperCase())} maxLength={10} required placeholder="例如 B0FYLYCM5X" />
          </label>
          <button className="btn-dark" disabled={!/^[A-Z0-9]{10}$/.test(asin.trim())}>分析此 ASIN</button>
        </form>
        {submittedAsin && <StandaloneOfficialReview key={submittedAsin} asin={submittedAsin} kickoff={attempt} />}
      </div> : <>

      {/* Input Section */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 mb-6">
        <div className="mb-4">
          <label className="block text-sm font-medium text-slate-700 mb-1.5">
            ASIN（选填）
          </label>
          <input
            type="text"
            value={asin}
            onChange={(e) => setAsin(e.target.value)}
            placeholder="输入亚马逊 ASIN，如 B0XXXXXXX"
            className="w-full px-4 py-2.5 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary transition"
          />
        </div>

        <div className="mb-4">
          <label className="block text-sm font-medium text-slate-700 mb-1.5">
            粘贴评论数据（JSON 格式，每行一条）
          </label>
          <textarea
            value={reviewsText}
            onChange={(e) => setReviewsText(e.target.value)}
            placeholder={DEFAULT_MOCK_REVIEWS}
            rows={8}
            className="w-full px-4 py-2.5 rounded-lg border border-slate-200 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary transition resize-y"
          />
          <p className="text-xs text-slate-400 mt-1.5">
            每行一条 JSON，包含评分、标题、内容和日期。输入框中的文字仅为格式示例。
          </p>
        </div>

        <button
          onClick={handleAnalyze}
          disabled={loading || !reviewsText.trim()}
          className="flex items-center gap-2 px-6 py-2.5 bg-primary text-white rounded-lg font-medium hover:bg-primary-700 disabled:opacity-50 transition"
        >
          {loading ? (
            <>
              <span className="animate-spin w-4 h-4 border-2 border-white border-t-transparent rounded-full" />
              分析中...
            </>
          ) : (
            <>
              <Send size={16} />
              分析
            </>
          )}
        </button>

        {error && (
          <div className="mt-4 p-3 bg-danger-50 border border-danger/20 rounded-lg text-sm text-danger flex items-center gap-2">
            <AlertCircle size={16} />
            {error}
          </div>
        )}
      </div>

      {/* Loading */}
      {loading && <LoadingState text="正在分析评论数据..." />}

      {/* Results */}
      {results && (
        <div className="space-y-6">
          {/* Overview Cards */}
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
            <div className="bg-white rounded-xl border border-slate-200 p-4">
              <div className="flex items-center gap-2 mb-2">
                <MessageSquare size={16} className="text-primary" />
                <span className="text-xs text-slate-500">评论总数</span>
              </div>
              <div className="text-2xl font-bold text-slate-900">{results.total}</div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-4">
              <div className="flex items-center gap-2 mb-2">
                <Star size={16} className="text-warning" />
                <span className="text-xs text-slate-500">平均评分</span>
              </div>
              <div className="text-2xl font-bold text-slate-900">
                {results.avgRating.toFixed(1)}
              </div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-4">
              <div className="flex items-center gap-2 mb-2">
                <ThumbsUp size={16} className="text-success" />
                <span className="text-xs text-slate-500">正面</span>
              </div>
              <div className="text-2xl font-bold text-success">
                {results.sentiment.positivePercent.toFixed(0)}%
              </div>
              <div className="text-xs text-slate-400">{results.sentiment.positive} 条</div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-4">
              <div className="flex items-center gap-2 mb-2">
                <AlertCircle size={16} className="text-warning" />
                <span className="text-xs text-slate-500">中性</span>
              </div>
              <div className="text-2xl font-bold text-warning">
                {results.sentiment.neutralPercent.toFixed(0)}%
              </div>
              <div className="text-xs text-slate-400">{results.sentiment.neutral} 条</div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-4">
              <div className="flex items-center gap-2 mb-2">
                <ThumbsDown size={16} className="text-danger" />
                <span className="text-xs text-slate-500">负面</span>
              </div>
              <div className="text-2xl font-bold text-danger">
                {results.sentiment.negativePercent.toFixed(0)}%
              </div>
              <div className="text-xs text-slate-400">{results.sentiment.negative} 条</div>
            </div>
          </div>

          {/* Sentiment Bar Chart */}
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="text-sm font-semibold text-slate-700 mb-4 flex items-center gap-2">
              <TrendingUp size={16} className="text-primary" />
              情感分布
            </h3>
            <div className="space-y-3">
              <div>
                <div className="flex items-center justify-between text-sm mb-1">
                  <span className="text-slate-600">正面</span>
                  <span className="text-success font-medium">
                    {results.sentiment.positivePercent.toFixed(1)}%
                  </span>
                </div>
                <div className="w-full bg-slate-100 rounded-full h-3">
                  <div
                    className="bg-success h-3 rounded-full transition-all duration-500"
                    style={{ width: `${results.sentiment.positivePercent}%` }}
                  />
                </div>
              </div>
              <div>
                <div className="flex items-center justify-between text-sm mb-1">
                  <span className="text-slate-600">中性</span>
                  <span className="text-warning font-medium">
                    {results.sentiment.neutralPercent.toFixed(1)}%
                  </span>
                </div>
                <div className="w-full bg-slate-100 rounded-full h-3">
                  <div
                    className="bg-warning h-3 rounded-full transition-all duration-500"
                    style={{ width: `${results.sentiment.neutralPercent}%` }}
                  />
                </div>
              </div>
              <div>
                <div className="flex items-center justify-between text-sm mb-1">
                  <span className="text-slate-600">负面</span>
                  <span className="text-danger font-medium">
                    {results.sentiment.negativePercent.toFixed(1)}%
                  </span>
                </div>
                <div className="w-full bg-slate-100 rounded-full h-3">
                  <div
                    className="bg-danger h-3 rounded-full transition-all duration-500"
                    style={{ width: `${results.sentiment.negativePercent}%` }}
                  />
                </div>
              </div>
            </div>
          </div>

          {results.opportunitySignals && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <div className="flex items-start justify-between gap-3 mb-4">
                <div>
                  <h3 className="text-sm font-semibold text-slate-700 flex items-center gap-2">
                    <Target size={16} className="text-primary" />
                    评论机会信号
                  </h3>
                  <p className="text-xs text-slate-500 mt-1">{results.opportunitySignals.summary}</p>
                </div>
                <Tag color={riskColor(results.opportunitySignals.sentimentRisk)} size="sm">
                  情绪风险 {results.opportunitySignals.sentimentRisk}
                </Tag>
              </div>

              <div className="grid grid-cols-2 gap-4 mb-4">
                <div className="p-4 bg-slate-50 rounded-lg">
                  <p className="text-xs text-slate-500 mb-1">痛点强度</p>
                  <p className="text-2xl font-bold text-slate-900">{results.opportunitySignals.painpointScore}</p>
                </div>
                <div className="p-4 bg-slate-50 rounded-lg">
                  <p className="text-xs text-slate-500 mb-1">差异化机会</p>
                  <p className="text-2xl font-bold text-slate-900">{results.opportunitySignals.differentiationScore}</p>
                </div>
              </div>

              <div className="flex flex-wrap gap-1.5 mb-4">
                {results.opportunitySignals.reasonCodes.map((code) => (
                  <Tag key={code} color="slate" size="sm">{code}</Tag>
                ))}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <p className="text-xs font-semibold text-slate-500 mb-2">优先验证痛点</p>
                  <ul className="space-y-1.5">
                    {results.opportunitySignals.topPainpoints.map((item) => (
                      <li key={item} className="text-sm text-slate-600 flex items-start gap-2">
                        <X size={14} className="text-danger mt-0.5 shrink-0" />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <p className="text-xs font-semibold text-slate-500 mb-2">下一步动作</p>
                  <ul className="space-y-1.5">
                    {results.opportunitySignals.nextActions.map((item) => (
                      <li key={item} className="text-sm text-slate-600 flex items-start gap-2">
                        <ChevronRight size={14} className="text-primary mt-0.5 shrink-0" />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </div>
          )}

          {/* Keywords Cloud */}
          {results.keywords && results.keywords.length > 0 && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="text-sm font-semibold text-slate-700 mb-4 flex items-center gap-2">
                <MessageSquare size={16} className="text-primary" />
                关键词提取
              </h3>
              <div className="flex flex-wrap gap-2">
                {results.keywords.map((kw, i) => (
                  <Tag key={i} color={sentimentColor(kw.sentiment)} size="md">
                    {kw.text}
                  </Tag>
                ))}
              </div>
            </div>
          )}

          {/* Pros & Cons */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Pros */}
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="text-sm font-semibold text-slate-700 mb-4 flex items-center gap-2">
                <ThumbsUp size={16} className="text-success" />
                优点
              </h3>
              {results.pros && results.pros.length > 0 ? (
                <ul className="space-y-2.5">
                  {results.pros.map((item, i) => (
                    <li key={i} className="flex items-start gap-2.5 text-sm text-slate-600">
                      <Check size={16} className="text-success flex-shrink-0 mt-0.5" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-slate-400">暂无数据</p>
              )}
            </div>

            {/* Cons */}
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="text-sm font-semibold text-slate-700 mb-4 flex items-center gap-2">
                <ThumbsDown size={16} className="text-danger" />
                缺点
              </h3>
              {results.cons && results.cons.length > 0 ? (
                <ul className="space-y-2.5">
                  {results.cons.map((item, i) => (
                    <li key={i} className="flex items-start gap-2.5 text-sm text-slate-600">
                      <X size={16} className="text-danger flex-shrink-0 mt-0.5" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-slate-400">暂无数据</p>
              )}
            </div>
          </div>

          {/* Feature Requests */}
          {results.featureRequests && results.featureRequests.length > 0 && (
            <div className="bg-white rounded-xl border border-slate-200 p-6">
              <h3 className="text-sm font-semibold text-slate-700 mb-4 flex items-center gap-2">
                <Lightbulb size={16} className="text-ai" />
                功能需求
              </h3>
              <ul className="space-y-2.5">
                {results.featureRequests.map((item, i) => (
                  <li key={i} className="flex items-start gap-2.5 text-sm text-slate-600">
                    <ChevronRight size={16} className="text-ai flex-shrink-0 mt-0.5" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* AI Summary */}
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="text-sm font-semibold text-slate-700 mb-4 flex items-center gap-2">
              <MessageSquare size={16} className="text-ai" />
              AI 总结
            </h3>
            <p className="text-sm text-slate-600 leading-relaxed whitespace-pre-wrap">
              {results.summary}
            </p>
          </div>

          {/* Recommendation */}
          <div className="bg-primary-50 rounded-xl border border-primary/20 p-6">
            <h3 className="text-sm font-semibold text-primary mb-4 flex items-center gap-2">
              <TrendingUp size={16} />
              选品建议
            </h3>
            <p className="text-sm text-slate-700 leading-relaxed whitespace-pre-wrap">
              {results.recommendation}
            </p>
          </div>
        </div>
      )}
      </>}
    </div>
  );
}
