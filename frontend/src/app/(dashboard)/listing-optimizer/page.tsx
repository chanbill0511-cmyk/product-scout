"use client";

import React, { useState } from "react";
import { FileText, Sparkles, CheckCircle, XCircle, Target, Search, Zap, Star } from "lucide-react";
import Tag from "@/components/ui/Tag";
import LoadingState from "@/components/ui/LoadingState";

interface TitleAnalysis {
  length: string;
  suggestions: string;
}

interface SeoScore {
  overall: number;
  grade: string;
  suggestions: string[];
}

interface OptimizeResult {
  optimized_title: string;
  title_analysis: TitleAnalysis;
  optimized_bullet_points: string[];
  optimized_description: string;
  search_terms: string[];
  seo_score: SeoScore;
}

interface ChecklistItem {
  item: string;
  passed: boolean;
}

interface ScoreResult {
  overall_score: number;
  grade: string;
  checklist: ChecklistItem[];
  improvement_tips: string[];
}

interface FormData {
  title: string;
  bullet_points: string[];
  description: string;
  keywords: string;
  category: string;
  target_audience: string;
}

const CATEGORIES = [
  { value: "general", label: "通用" },
  { value: "electronics", label: "电子产品" },
  { value: "beauty", label: "美妆" },
  { value: "clothing", label: "服装" },
  { value: "home", label: "家居" },
  { value: "sports", label: "运动" },
  { value: "baby", label: "母婴" },
  { value: "kitchen", label: "厨房" },
  { value: "pet", label: "宠物" },
  { value: "office", label: "办公" },
];

const INITIAL_FORM: FormData = {
  title: "",
  bullet_points: ["", "", "", "", ""],
  description: "",
  keywords: "",
  category: "general",
  target_audience: "",
};

function getGradeColor(grade: string): string {
  if (grade === "A") return "text-success";
  if (grade === "B") return "text-primary";
  if (grade === "C") return "text-warning";
  return "text-danger";
}

function getGradeBg(grade: string): string {
  if (grade === "A") return "bg-success-50 border-success";
  if (grade === "B") return "bg-primary-50 border-primary";
  if (grade === "C") return "bg-warning-50 border-warning";
  return "bg-danger-50 border-danger";
}

export default function ListingOptimizerPage() {
  const [form, setForm] = useState<FormData>(INITIAL_FORM);
  const [activeTab, setActiveTab] = useState<"optimize" | "score">("optimize");
  const [optimizeLoading, setOptimizeLoading] = useState(false);
  const [scoreLoading, setScoreLoading] = useState(false);
  const [optimizeResult, setOptimizeResult] = useState<OptimizeResult | null>(null);
  const [scoreResult, setScoreResult] = useState<ScoreResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const updateBulletPoint = (index: number, value: string) => {
    const newBullets = [...form.bullet_points];
    newBullets[index] = value;
    setForm({ ...form, bullet_points: newBullets });
  };

  const handleOptimize = async () => {
    if (!form.title.trim()) return;
    setOptimizeLoading(true);
    setError(null);
    setOptimizeResult(null);
    try {
      const res = await fetch("/api/v1/listing-optimizer/optimize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: form.title,
          bullet_points: form.bullet_points.filter(b => b.trim()),
          description: form.description,
          keywords: form.keywords,
          category: form.category,
          target_audience: form.target_audience,
        }),
      });
      const data = await res.json();
      if (data.success) {
        setOptimizeResult(data.data);
        setActiveTab("optimize");
      } else {
        setError(data.message || "优化失败，请重试");
      }
    } catch {
      setError("网络错误，请检查连接后重试");
    } finally {
      setOptimizeLoading(false);
    }
  };

  const handleScore = async () => {
    if (!form.title.trim()) return;
    setScoreLoading(true);
    setError(null);
    setScoreResult(null);
    try {
      const res = await fetch("/api/v1/listing-optimizer/score", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: form.title,
          bullet_points: form.bullet_points.filter(b => b.trim()),
          description: form.description,
          keywords: form.keywords,
          category: form.category,
          target_audience: form.target_audience,
        }),
      });
      const data = await res.json();
      if (data.success) {
        setScoreResult(data.data);
        setActiveTab("score");
      } else {
        setError(data.message || "评分失败，请重试");
      }
    } catch {
      setError("网络错误，请检查连接后重试");
    } finally {
      setScoreLoading(false);
    }
  };

  const renderOptimizeResults = () => {
    if (!optimizeResult) return null;

    return (
      <div className="space-y-6">
        {/* Optimized Title */}
        <div className="bg-white rounded-xl border border-slate-200 p-6">
          <h3 className="font-semibold text-slate-900 mb-3 flex items-center gap-2">
            <Sparkles size={18} className="text-primary" />
            优化标题
          </h3>
          <p className="text-lg font-medium text-slate-800 mb-3">
            {optimizeResult.optimized_title}
          </p>
          <div className="flex items-center gap-4 text-sm">
            <span className="text-slate-500">
              长度：<span className="font-medium text-slate-700">{optimizeResult.title_analysis.length}</span>
            </span>
            <span className="text-slate-400">|</span>
            <span className="text-slate-500">
              建议：<span className="text-slate-700">{optimizeResult.title_analysis.suggestions}</span>
            </span>
          </div>
        </div>

        {/* Optimized Bullet Points */}
        <div className="bg-white rounded-xl border border-slate-200 p-6">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
            <FileText size={18} className="text-primary" />
            优化五点描述
          </h3>
          <ul className="space-y-3">
            {optimizeResult.optimized_bullet_points.map((point, i) => (
              <li key={i} className="flex items-start gap-3 p-3 bg-slate-50 rounded-lg">
                <span className="w-6 h-6 rounded-full bg-primary text-white flex items-center justify-center text-xs font-bold shrink-0 mt-0.5">
                  {i + 1}
                </span>
                <span className="text-sm text-slate-700 leading-relaxed">{point}</span>
              </li>
            ))}
          </ul>
        </div>

        {/* Optimized Description */}
        <div className="bg-white rounded-xl border border-slate-200 p-6">
          <h3 className="font-semibold text-slate-900 mb-3 flex items-center gap-2">
            <FileText size={18} className="text-primary" />
            优化产品描述
          </h3>
          <p className="text-sm text-slate-700 leading-relaxed whitespace-pre-wrap">
            {optimizeResult.optimized_description}
          </p>
        </div>

        {/* Search Terms */}
        <div className="bg-white rounded-xl border border-slate-200 p-6">
          <h3 className="font-semibold text-slate-900 mb-3 flex items-center gap-2">
            <Search size={18} className="text-primary" />
            生成搜索词
          </h3>
          <div className="flex flex-wrap gap-2">
            {optimizeResult.search_terms.map((term, i) => (
              <Tag key={i} color="primary" size="md">{term}</Tag>
            ))}
          </div>
        </div>

        {/* SEO Score Card */}
        <div className="bg-white rounded-xl border border-slate-200 p-6">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
            <Target size={18} className="text-primary" />
            SEO 评分
          </h3>
          <div className="flex items-center gap-4 mb-4">
            <div className={`w-16 h-16 rounded-full border-4 ${getGradeBg(optimizeResult.seo_score.grade)} flex items-center justify-center`}>
              <span className={`text-2xl font-bold ${getGradeColor(optimizeResult.seo_score.grade)}`}>
                {optimizeResult.seo_score.grade}
              </span>
            </div>
            <div>
              <div className="text-2xl font-bold text-slate-900">
                {optimizeResult.seo_score.overall} 分
              </div>
              <div className="text-sm text-slate-500">综合 SEO 评分</div>
            </div>
          </div>
          {optimizeResult.seo_score.suggestions.length > 0 && (
            <div className="space-y-2">
              <p className="text-sm font-medium text-slate-600">优化建议：</p>
              {optimizeResult.seo_score.suggestions.map((suggestion, i) => (
                <div key={i} className="flex items-start gap-2 text-sm text-slate-600">
                  <Zap size={14} className="text-warning mt-0.5 shrink-0" />
                  <span>{suggestion}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    );
  };

  const renderScoreResults = () => {
    if (!scoreResult) return null;

    return (
      <div className="space-y-6">
        {/* Overall Score Circle */}
        <div className="bg-white rounded-xl border border-slate-200 p-8 flex flex-col items-center">
          <div className={`w-32 h-32 rounded-full border-8 ${getGradeBg(scoreResult.grade)} flex items-center justify-center mb-4`}>
            <span className={`text-5xl font-bold ${getGradeColor(scoreResult.grade)}`}>
              {scoreResult.grade}
            </span>
          </div>
          <div className="text-3xl font-bold text-slate-900 mb-1">
            {scoreResult.overall_score} 分
          </div>
          <p className="text-sm text-slate-500">综合质量评分</p>
        </div>

        {/* Checklist */}
        <div className="bg-white rounded-xl border border-slate-200 p-6">
          <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
            <CheckCircle size={18} className="text-primary" />
            检查清单
          </h3>
          <div className="space-y-3">
            {scoreResult.checklist.map((item, i) => (
              <div
                key={i}
                className={`flex items-center gap-3 p-3 rounded-lg ${
                  item.passed ? "bg-success-50" : "bg-slate-50"
                }`}
              >
                {item.passed ? (
                  <CheckCircle size={18} className="text-success shrink-0" />
                ) : (
                  <XCircle size={18} className="text-danger shrink-0" />
                )}
                <span className={`text-sm ${item.passed ? "text-success font-medium" : "text-slate-600"}`}>
                  {item.item}
                </span>
              </div>
            ))}
          </div>
        </div>

        {/* Improvement Tips */}
        {scoreResult.improvement_tips.length > 0 && (
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <Star size={18} className="text-warning" />
              改进建议
            </h3>
            <ul className="space-y-2">
              {scoreResult.improvement_tips.map((tip, i) => (
                <li key={i} className="flex items-start gap-2 text-sm text-slate-600">
                  <span className="w-1.5 h-1.5 rounded-full bg-warning mt-1.5 shrink-0" />
                  <span>{tip}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  };

  const hasResults = optimizeResult || scoreResult;

  return (
    <div className="max-w-6xl mx-auto">
      <h2 className="text-3xl font-bold text-slate-900 mb-3">Listing 优化</h2>
      <p className="text-slate-500 mb-8">AI 驱动的亚马逊 Listing 优化，提升搜索排名和转化率</p>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Left: Form */}
        <div className="bg-white rounded-xl border border-slate-200 p-6">
          <h3 className="font-semibold text-slate-900 mb-5 flex items-center gap-2">
            <FileText size={18} className="text-primary" />
            产品信息
          </h3>

          {/* Title */}
          <div className="mb-4">
            <label className="block text-sm font-medium text-slate-700 mb-1.5">
              产品标题 <span className="text-danger">*</span>
            </label>
            <input
              type="text"
              value={form.title}
              onChange={e => setForm({ ...form, title: e.target.value })}
              placeholder="输入产品标题，如：Portable Blender 便携榨汁机..."
              className="w-full px-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20 text-slate-900 placeholder:text-slate-400"
            />
          </div>

          {/* Bullet Points */}
          <div className="mb-4">
            <label className="block text-sm font-medium text-slate-700 mb-2">
              五点描述
            </label>
            <div className="space-y-2">
              {form.bullet_points.map((point, i) => (
                <textarea
                  key={i}
                  value={point}
                  onChange={e => updateBulletPoint(i, e.target.value)}
                  placeholder={`要点 ${i + 1}`}
                  rows={2}
                  className="w-full px-4 py-2 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20 text-slate-900 placeholder:text-slate-400 resize-none"
                />
              ))}
            </div>
          </div>

          {/* Description */}
          <div className="mb-4">
            <label className="block text-sm font-medium text-slate-700 mb-1.5">
              产品描述
            </label>
            <textarea
              value={form.description}
              onChange={e => setForm({ ...form, description: e.target.value })}
              placeholder="输入产品详细描述..."
              rows={4}
              className="w-full px-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20 text-slate-900 placeholder:text-slate-400 resize-none"
            />
          </div>

          {/* Keywords */}
          <div className="mb-4">
            <label className="block text-sm font-medium text-slate-700 mb-1.5">
              关键词
            </label>
            <input
              type="text"
              value={form.keywords}
              onChange={e => setForm({ ...form, keywords: e.target.value })}
              placeholder="用逗号分隔关键词，如：blender, portable, kitchen..."
              className="w-full px-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20 text-slate-900 placeholder:text-slate-400"
            />
          </div>

          {/* Category & Target Audience */}
          <div className="grid grid-cols-2 gap-4 mb-6">
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1.5">
                品类
              </label>
              <select
                value={form.category}
                onChange={e => setForm({ ...form, category: e.target.value })}
                className="w-full px-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20 text-slate-900 bg-white"
              >
                {CATEGORIES.map(cat => (
                  <option key={cat.value} value={cat.value}>{cat.label}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1.5">
                目标受众
              </label>
              <input
                type="text"
                value={form.target_audience}
                onChange={e => setForm({ ...form, target_audience: e.target.value })}
                placeholder="如：健身爱好者、家庭主妇..."
                className="w-full px-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20 text-slate-900 placeholder:text-slate-400"
              />
            </div>
          </div>

          {/* Action Buttons */}
          <div className="flex gap-3">
            <button
              onClick={handleOptimize}
              disabled={!form.title.trim() || optimizeLoading}
              className="flex-1 px-4 py-2.5 bg-primary text-white rounded-lg font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center justify-center gap-2"
            >
              <Sparkles size={18} />
              AI 优化
            </button>
            <button
              onClick={handleScore}
              disabled={!form.title.trim() || scoreLoading}
              className="flex-1 px-4 py-2.5 bg-white text-primary border border-primary rounded-lg font-medium hover:bg-primary-50 disabled:opacity-50 transition flex items-center justify-center gap-2"
            >
              <Target size={18} />
              质量评分
            </button>
          </div>
        </div>

        {/* Right: Results */}
        <div>
          {/* Error */}
          {error && (
            <div className="bg-danger-50 border border-danger/20 rounded-xl p-4 text-danger text-sm mb-6">
              {error}
            </div>
          )}

          {/* Loading */}
          {optimizeLoading && <LoadingState text="正在进行 AI 优化分析..." />}
          {scoreLoading && <LoadingState text="正在进行质量评分分析..." />}

          {/* Results */}
          {!optimizeLoading && !scoreLoading && hasResults && (
            <div>
              {/* Tabs */}
              <div className="flex gap-1 bg-slate-100 rounded-lg p-1 mb-6">
                <button
                  onClick={() => setActiveTab("optimize")}
                  className={`flex-1 px-4 py-2 rounded-md text-sm font-medium transition ${
                    activeTab === "optimize"
                      ? "bg-white text-primary shadow-sm"
                      : "text-slate-500 hover:text-slate-700"
                  }`}
                >
                  <Sparkles size={16} className="inline mr-1.5" />
                  AI 优化结果
                </button>
                <button
                  onClick={() => setActiveTab("score")}
                  className={`flex-1 px-4 py-2 rounded-md text-sm font-medium transition ${
                    activeTab === "score"
                      ? "bg-white text-primary shadow-sm"
                      : "text-slate-500 hover:text-slate-700"
                  }`}
                >
                  <Target size={16} className="inline mr-1.5" />
                  质量评分
                </button>
              </div>

              {activeTab === "optimize" && optimizeResult ? renderOptimizeResults() : null}
              {activeTab === "score" && scoreResult ? renderScoreResults() : null}
            </div>
          )}

          {/* Empty State */}
          {!optimizeLoading && !scoreLoading && !hasResults && !error && (
            <div className="flex flex-col items-center justify-center py-20 text-slate-400">
              <Sparkles size={64} className="mb-4 opacity-20" />
              <p className="text-lg font-medium mb-1">填写产品信息开始优化</p>
              <p className="text-sm">输入产品标题、描述等信息，点击 "AI 优化" 或 "质量评分" 查看结果</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}