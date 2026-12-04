'use client';

import { useState, useEffect } from 'react';
import type { ReactNode } from 'react';
import { apiFetch as fetch } from '@/lib/api';
import {
  Shield, Truck, Package, Award, AlertTriangle,
  TrendingUp, Settings, BarChart3, CheckCircle,
  XCircle, Clock
} from 'lucide-react';

type CategoryProfile = {
  category_id: string;
  category_label_zh: string;
  category_path_zh: string[];
  profile: Record<string, { value: number; label_zh: string; level: string; level_description: string }>;
  cost_profile: { level: string; label_zh: string; summary: string };
  supply_chain_profile: { level: string; label_zh: string; summary: string };
  risk_profile: Array<{ type: string; label: string; level: string; description: string }>;
  operation_complexity: { level: string; label_zh: string; overall_score: number };
  default_validation_checks: Array<{
    check_id: string;
    action: string;
    detail: string;
    priority: string;
    pass_criteria: string;
    fail_action: string;
  }>;
  selection_tags: string[];
};

const LEVEL_COLORS: Record<string, string> = {
  high: 'text-red-600 bg-red-50 border-red-200',
  medium: 'text-yellow-600 bg-yellow-50 border-yellow-200',
  low: 'text-green-600 bg-green-50 border-green-200',
  mature: 'text-green-600 bg-green-50 border-green-200',
  moderate: 'text-blue-600 bg-blue-50 border-blue-200',
  constrained: 'text-orange-600 bg-orange-50 border-orange-200',
};

const PRIORITY_ICONS: Record<string, ReactNode> = {
  BLOCKING: <XCircle className="w-4 h-4 text-red-500" />,
  HIGH: <AlertTriangle className="w-4 h-4 text-orange-500" />,
  MEDIUM: <Clock className="w-4 h-4 text-blue-500" />,
};

async function fetchCategoryProfile(category: string) {
  const res = await fetch(`/api/v1/categories/profile?category=${encodeURIComponent(category)}&format=full`);
  if (!res.ok) return null;
  const data = await res.json();
  return data?.data || null;
}

export function CategoryProfileCard({ category }: { category: string }) {
  const [profile, setProfile] = useState<CategoryProfile | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!category) return;
    setLoading(true);
    fetchCategoryProfile(category)
      .then(setProfile)
      .finally(() => setLoading(false));
  }, [category]);

  if (!category) return null;
  if (loading) return <div className="animate-pulse h-24 bg-gray-100 rounded-lg" />;
  if (!profile) return null;

  const dims = profile.profile;
  const blockingChecks = profile.default_validation_checks.filter(c => c.priority === 'BLOCKING');

  return (
    <div className="border border-gray-200 rounded-lg p-4 bg-white space-y-3">
      <div className="flex items-center justify-between">
        <h4 className="text-sm font-semibold text-gray-700">
          类目画像 · {profile.category_label_zh}
        </h4>
        <div className="flex gap-1">
          {profile.selection_tags.slice(0, 3).map(tag => (
            <span key={tag} className="text-xs px-1.5 py-0.5 bg-blue-50 text-blue-600 rounded">
              {tag}
            </span>
          ))}
        </div>
      </div>

      {/* 8 维画像 Mini Bar */}
      <div className="grid grid-cols-4 gap-2">
        {dims && Object.entries(dims).map(([key, d]) => (
          <div key={key} className="text-center">
            <div className="text-xs text-gray-500 mb-0.5">{d.label_zh}</div>
            <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full transition-all ${
                  d.level === 'high' ? 'bg-red-400' : d.level === 'low' ? 'bg-green-400' : 'bg-yellow-400'
                }`}
                style={{ width: `${d.value}%` }}
              />
            </div>
            <div className="text-xs font-mono mt-0.5 text-gray-600">{d.value}</div>
          </div>
        ))}
      </div>

      {/* 风险/成本/供应链 三行概要 */}
      <div className="grid grid-cols-3 gap-2 text-xs">
        <div className={`p-1.5 rounded border ${LEVEL_COLORS[profile.cost_profile.level] || 'border-gray-200'}`}>
          <div className="font-medium">成本结构</div>
          <div>{profile.cost_profile.label_zh}</div>
        </div>
        <div className={`p-1.5 rounded border ${LEVEL_COLORS[profile.supply_chain_profile.level] || 'border-gray-200'}`}>
          <div className="font-medium">供应链</div>
          <div>{profile.supply_chain_profile.label_zh}</div>
        </div>
        <div className={`p-1.5 rounded border ${LEVEL_COLORS[profile.operation_complexity.level] || 'border-gray-200'}`}>
          <div className="font-medium">运营复杂度</div>
          <div>{profile.operation_complexity.label_zh}</div>
        </div>
      </div>

      {/* 风险项 */}
      {profile.risk_profile.length > 0 && (
        <div className="space-y-1">
          {profile.risk_profile.filter(r => r.level === 'high').slice(0, 2).map(r => (
            <div key={r.type} className="flex items-start gap-1.5 text-xs">
              <AlertTriangle className="w-3.5 h-3.5 text-red-500 mt-0.5 flex-shrink-0" />
              <span className="text-red-700">{r.description}</span>
            </div>
          ))}
        </div>
      )}

      {/* 阻断验证项 */}
      {blockingChecks.length > 0 && (
        <div className="border-t border-gray-100 pt-2">
          <div className="text-xs font-medium text-red-600 mb-1">
            ⛔ {blockingChecks.length} 项强制验证
          </div>
          <ul className="space-y-0.5">
            {blockingChecks.slice(0, 3).map(c => (
              <li key={c.check_id} className="text-xs text-gray-600 flex gap-1">
                <XCircle className="w-3 h-3 text-red-400 flex-shrink-0 mt-0.5" />
                {c.action}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function ValidationChecklist({ checks }: {
  checks: Array<{ check_id: string; action: string; priority: string; detail: string }>;
}) {
  if (!checks || checks.length === 0) {
    return (
      <div className="text-xs text-gray-400 p-2">
        <CheckCircle className="w-3.5 h-3.5 inline mr-1" />
        无特殊验证要求
      </div>
    );
  }

  const blocking = checks.filter(c => c.priority === 'BLOCKING');
  const high = checks.filter(c => c.priority === 'HIGH');

  return (
    <div className="space-y-1.5">
      {blocking.map(c => (
        <div key={c.check_id} className="flex items-start gap-1.5 text-xs">
          {PRIORITY_ICONS[c.priority]}
          <div>
            <span className="font-medium text-red-700">{c.action}</span>
            <p className="text-gray-500 mt-0.5">{c.detail}</p>
          </div>
        </div>
      ))}
      {high.slice(0, 3).map(c => (
        <div key={c.check_id} className="flex items-start gap-1.5 text-xs">
          {PRIORITY_ICONS[c.priority]}
          <div>
            <span className="font-medium text-orange-700">{c.action}</span>
            <p className="text-gray-500 mt-0.5">{c.detail}</p>
          </div>
        </div>
      ))}
    </div>
  );
}
