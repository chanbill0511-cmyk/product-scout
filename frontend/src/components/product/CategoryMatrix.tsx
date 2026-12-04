'use client';

import { useState } from 'react';
import { apiFetch as fetch } from '@/lib/api';
import { BarChart3, TrendingUp, Shield, Truck, DollarSign, Target } from 'lucide-react';

type MatrixRow = {
  category_id: string;
  category_label_zh: string;
  category_path: string[];
  selection_tags: string[];
  demand: number;
  competition: number;
  profit: number;
  supply: number;
  opportunity_score: number;
  decision: string;
  confidence: number;
  risk_level: string;
  ranking_reasons: string[];
  category_modifiers: Record<string, unknown>;
  recommendation_summary: string;
};

type MatrixData = {
  seed: string;
  parent_category: { id: string; label_zh: string };
  matrix: MatrixRow[];
  evidence_status?: string;
  warnings?: string[];
  confidence_cap?: number;
  summary: {
    top_pick: string;
    top_pick_score: number;
    strong_buy_count: number;
    buy_count: number;
    watch_count: number;
    avg_score: number;
  };
};

const DECISION_COLORS: Record<string, string> = {
  STRONG_BUY: 'bg-green-100 text-green-800 border-green-300',
  BUY: 'bg-blue-100 text-blue-800 border-blue-300',
  WATCH: 'bg-yellow-100 text-yellow-800 border-yellow-300',
  REJECT: 'bg-red-100 text-red-800 border-red-300',
};

async function fetchMatrix(seed: string, parent: string) {
  const res = await fetch(
    `/api/v1/niche-finder/category-matrix?seed=${encodeURIComponent(seed)}&parent_category=${encodeURIComponent(parent)}`
  );
  if (!res.ok) return null;
  const data = await res.json();
  return data?.data || null;
}

export function CategoryMatrixView({ seed, parentCategory }: { seed: string; parentCategory: string }) {
  const [matrix, setMatrix] = useState<MatrixData | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const loadMatrix = async () => {
    if (!seed || !parentCategory) return;
    setLoading(true);
    setError('');
    try {
      const data = await fetchMatrix(seed, parentCategory);
      if (!data) {
        setError('类目矩阵暂不可用');
        setMatrix(null);
      } else {
        setMatrix(data);
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="border border-gray-200 rounded-lg bg-white overflow-hidden">
      <div className="p-3 border-b border-gray-100 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <BarChart3 className="w-4 h-4 text-blue-500" />
          <span className="text-sm font-semibold text-gray-700">类目机会矩阵</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs text-gray-400">
            {seed} · {parentCategory}
          </span>
          <button
            onClick={loadMatrix}
            disabled={loading}
            className="text-xs px-2 py-1 bg-blue-50 text-blue-600 rounded hover:bg-blue-100 disabled:opacity-50"
          >
            {loading ? '加载中...' : matrix ? '刷新' : '查看'}
          </button>
        </div>
      </div>

      {!matrix && !loading && (
        <div className="p-4 text-center text-sm text-gray-400">
          点击"查看"横向比较 {parentCategory} 下各子类的机会
          {error && <div className="mt-2 text-xs text-red-500">{error}</div>}
        </div>
      )}

      {loading && (
        <div className="p-4 text-center">
          <div className="animate-spin w-5 h-5 border-2 border-blue-500 border-t-transparent rounded-full mx-auto" />
          <p className="text-xs text-gray-400 mt-2">正在分析各子类机会...</p>
        </div>
      )}

      {matrix && (
        <div>
          {/* 摘要行 */}
          <div className="px-3 py-2 bg-amber-50 border-b border-amber-100 text-[11px] text-amber-700">
            估算横评，仅用于子类方向排序；未接入真实竞品/供应链证据前，置信上限 {Math.round((matrix.confidence_cap ?? 0.45) * 100)}%。
            {matrix.warnings?.length ? ` ${matrix.warnings.join(' · ')}` : ''}
          </div>
          <div className="grid grid-cols-5 gap-1 p-2 bg-gray-50 text-xs font-medium text-gray-500">
            <span>子类目</span>
            <span className="text-center">需求</span>
            <span className="text-center">竞争</span>
            <span className="text-center">利润</span>
            <span className="text-center">评分</span>
          </div>

          {/* 矩阵行 */}
          {matrix.matrix.map((row, idx) => (
            <div key={row.category_id}>
              <div
                className={`grid grid-cols-5 gap-1 p-2 text-xs border-b border-gray-50 items-center ${
                  idx === 0 ? 'bg-green-50/50' : ''
                }`}
              >
                <div>
                  <div className="font-medium text-gray-700">{row.category_label_zh}</div>
                  <span className={`inline-block mt-0.5 px-1 py-0.5 rounded text-[10px] border ${
                    DECISION_COLORS[row.decision] || 'bg-gray-100'
                  }`}>
                    {row.decision}
                  </span>
                </div>
                <div className="text-center">
                  <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
                    <div className="h-full bg-blue-400 rounded-full" style={{ width: `${Math.min(100, (row.demand / 30) * 100)}%` }} />
                  </div>
                  <span className="text-gray-500">{row.demand.toFixed(0)}</span>
                </div>
                <div className="text-center">
                  <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
                    <div className="h-full bg-violet-400 rounded-full" style={{ width: `${Math.min(100, (row.competition / 25) * 100)}%` }} />
                  </div>
                  <span className="text-gray-500">{row.competition.toFixed(0)}</span>
                </div>
                <div className="text-center">
                  <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
                    <div className="h-full bg-emerald-400 rounded-full" style={{ width: `${Math.min(100, (row.profit / 25) * 100)}%` }} />
                  </div>
                  <span className="text-gray-500">{row.profit.toFixed(0)}</span>
                </div>
                <div className="text-center font-mono font-bold text-gray-700">
                  {row.opportunity_score}
                </div>
              </div>

              {/* 排名原因 */}
              {idx < 3 && row.ranking_reasons.length > 0 && (
                <div className="px-2 pb-1.5">
                  <ul className="space-y-0.5">
                    {row.ranking_reasons.map((r, i) => (
                      <li key={i} className="text-[11px] text-gray-500 flex gap-1">
                        <span className="text-gray-300">•</span>
                        {r}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ))}

          {/* 底部摘要 */}
          <div className="p-2 bg-gray-50 text-xs text-gray-500 flex gap-3">
            <span>🟢 {matrix.summary.strong_buy_count} 强推荐</span>
            <span>🔵 {matrix.summary.buy_count} 可进入</span>
            <span>🟡 {matrix.summary.watch_count} 观望</span>
            <span className="ml-auto">均分 {matrix.summary.avg_score}</span>
          </div>
        </div>
      )}
    </div>
  );
}
