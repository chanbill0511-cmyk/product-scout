"use client";

import React, { useState } from "react";
import { Calculator, DollarSign, TrendingUp, PieChart, Target, Loader2 } from "lucide-react";
import StatCard from "@/components/ui/StatCard";
import CostBar from "@/components/ui/CostBar";
import Tag from "@/components/ui/Tag";

interface ProfitResult {
  revenue: {
    selling_price: number;
    monthly_units: number;
    monthly_revenue: number;
  };
  fees: {
    referral_fee: number;
    fba_fee: number;
    storage_fee: number;
    shipping: number;
    ad_spend: number;
    return_loss: number;
    total_fees: number;
  };
  profit: {
    product_cost: number;
    net_profit_per_unit: number;
    profit_margin: number;
    roi: number;
    monthly_profit: number;
    yearly_profit: number;
  };
  benchmark: {
    avg_margin: number;
    good_margin: number;
    break_even_price: number;
    recommended_price: number;
  };
}

const SIZE_TIERS = [
  { value: "standard_small", label: "标准小件" },
  { value: "standard_large", label: "标准大件" },
  { value: "oversize", label: "超大件" },
];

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

function StackedCostBar({ data }: { data: { label: string; value: number; color: string }[] }) {
  const total = data.reduce((s, d) => s + d.value, 0);
  return (
    <div>
      <div className="flex h-8 rounded-lg overflow-hidden">
        {data.map((item, i) => {
          const pct = total > 0 ? (item.value / total) * 100 : 0;
          return pct > 0 ? (
            <div
              key={i}
              className={item.color}
              style={{ width: `${pct}%`, minWidth: pct > 0 ? "4px" : "0" }}
              title={`${item.label}: $${item.value.toFixed(2)} (${pct.toFixed(1)}%)`}
            />
          ) : null;
        })}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 mt-3">
        {data.map((item, i) => {
          const pct = total > 0 ? (item.value / total) * 100 : 0;
          return (
            <div key={i} className="flex items-center gap-1.5 text-xs">
              <div className={`w-3 h-3 rounded ${item.color}`} />
              <span className="text-slate-600">{item.label}</span>
              <span className="font-medium text-slate-800">${item.value.toFixed(2)}</span>
              <span className="text-slate-400">({pct.toFixed(1)}%)</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function ProfitCalcPage() {
  const [productCost, setProductCost] = useState<number | string>("");
  const [sellingPrice, setSellingPrice] = useState<number | string>("");
  const [weightLb, setWeightLb] = useState<number | string>(1.0);
  const [sizeTier, setSizeTier] = useState("standard_small");
  const [category, setCategory] = useState("general");
  const [monthlyUnits, setMonthlyUnits] = useState<number | string>(100);
  const [shippingCost, setShippingCost] = useState<number | string>(3.0);
  const [adSpendRatio, setAdSpendRatio] = useState<number | string>(10);
  const [returnRate, setReturnRate] = useState<number | string>(3);

  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<ProfitResult | null>(null);
  const [error, setError] = useState("");

  const handleCalculate = async () => {
    setError("");
    setLoading(true);
    try {
      const body = {
        product_cost: Number(productCost),
        selling_price: Number(sellingPrice),
        weight_lb: Number(weightLb),
        size_tier: sizeTier,
        category,
        monthly_units: Number(monthlyUnits),
        shipping_cost: Number(shippingCost),
        ad_spend_ratio: Number(adSpendRatio) / 100,
        return_rate: Number(returnRate) / 100,
      };
      const res = await fetch("/api/v1/profit-calc/calculate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (data.success) {
        setResult(data.data);
      } else {
        setError(data.message || "计算失败，请重试");
      }
    } catch (_e) {
      setError("网络错误，请检查连接后重试");
    } finally {
      setLoading(false);
    }
  };

  const r = result;

  const costBarData = r
    ? [
        { label: "产品成本", value: r.profit.product_cost, color: "bg-primary" },
        { label: "佣金", value: r.fees.referral_fee, color: "bg-ai" },
        { label: "FBA费用", value: r.fees.fba_fee, color: "bg-warning" },
        { label: "仓储费", value: r.fees.storage_fee, color: "bg-danger" },
        { label: "头程运费", value: r.fees.shipping, color: "bg-slate-400" },
        { label: "广告费", value: r.fees.ad_spend, color: "bg-slate-300" },
        { label: "退货损失", value: r.fees.return_loss, color: "bg-slate-200" },
      ]
    : [];

  return (
    <div className="max-w-6xl mx-auto">
      <h2 className="text-3xl font-bold text-slate-900 mb-3">利润计算器</h2>
      <p className="text-slate-500 mb-8">FBA 成本模拟 · 利润分析 · 定价建议</p>

      {/* Form */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 mb-6">
        <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
          <Calculator size={18} className="text-primary" />产品参数
        </h3>

        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-4 mb-4">
          <div>
            <label className="text-xs text-slate-500 mb-1 block">产品成本 (USD)</label>
            <input
              type="number" step="0.01" min="0"
              value={productCost}
              onChange={e => setProductCost(e.target.value)}
              placeholder="0.00"
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">售价 (USD)</label>
            <input
              type="number" step="0.01" min="0"
              value={sellingPrice}
              onChange={e => setSellingPrice(e.target.value)}
              placeholder="0.00"
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">重量 (磅)</label>
            <input
              type="number" step="0.1" min="0"
              value={weightLb}
              onChange={e => setWeightLb(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">尺寸等级</label>
            <select
              value={sizeTier}
              onChange={e => setSizeTier(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            >
              {SIZE_TIERS.map(t => (
                <option key={t.value} value={t.value}>{t.label}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">品类</label>
            <select
              value={category}
              onChange={e => setCategory(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            >
              {CATEGORIES.map(c => (
                <option key={c.value} value={c.value}>{c.label}</option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-4">
          <div>
            <label className="text-xs text-slate-500 mb-1 block">月销量</label>
            <input
              type="number" min="0"
              value={monthlyUnits}
              onChange={e => setMonthlyUnits(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">头程运费/件 (USD)</label>
            <input
              type="number" step="0.01" min="0"
              value={shippingCost}
              onChange={e => setShippingCost(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">广告费占比 (%)</label>
            <input
              type="number" step="0.1" min="0" max="100"
              value={adSpendRatio}
              onChange={e => setAdSpendRatio(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
          <div>
            <label className="text-xs text-slate-500 mb-1 block">退货率 (%)</label>
            <input
              type="number" step="0.1" min="0" max="100"
              value={returnRate}
              onChange={e => setReturnRate(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
          </div>
        </div>

        {error && (
          <div className="mb-4 p-3 bg-danger-50 text-danger rounded-lg text-sm">
            {error}
          </div>
        )}

        <button
          onClick={handleCalculate}
          disabled={loading}
          className="w-full py-3 bg-primary text-white rounded-xl font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center justify-center gap-2"
        >
          {loading ? <Loader2 size={20} className="animate-spin" /> : <Calculator size={20} />}
          {loading ? "计算中..." : "计算利润"}
        </button>
      </div>

      {/* Results */}
      {r && (
        <div className="space-y-6">
          {/* Revenue Stats */}
          <div>
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <DollarSign size={18} className="text-primary" />收入概览
            </h3>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
              <StatCard title="售价" value={"$" + r.revenue.selling_price.toFixed(2)} color="primary" />
              <StatCard title="月销量" value={r.revenue.monthly_units} subtitle="件" color="ai" />
              <StatCard title="月收入" value={"$" + r.revenue.monthly_revenue.toFixed(2)} color="success" />
            </div>
          </div>

          {/* Fees Breakdown */}
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <PieChart size={18} className="text-warning" />费用明细
            </h3>
            <CostBar
              data={[
                { label: "佣金", value: r.fees.referral_fee, color: "bg-ai" },
                { label: "FBA 费用", value: r.fees.fba_fee, color: "bg-warning" },
                { label: "仓储费", value: r.fees.storage_fee, color: "bg-danger" },
                { label: "头程运费", value: r.fees.shipping, color: "bg-slate-400" },
                { label: "广告费", value: r.fees.ad_spend, color: "bg-slate-300" },
                { label: "退货损失", value: r.fees.return_loss, color: "bg-slate-200" },
              ]}
              total={r.revenue.selling_price}
            />
            <div className="mt-4 pt-4 border-t border-slate-100 flex items-center justify-between">
              <span className="text-sm font-medium text-slate-700">费用合计</span>
              <span className="text-lg font-bold text-slate-900">${r.fees.total_fees.toFixed(2)}</span>
            </div>
          </div>

          {/* Profit Section */}
          <div>
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <TrendingUp size={18} className="text-success" />利润分析
            </h3>
            <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
              <StatCard
                title="产品成本"
                value={"$" + r.profit.product_cost.toFixed(2)}
                color="primary"
              />
              <StatCard
                title="单件净利润"
                value={"$" + r.profit.net_profit_per_unit.toFixed(2)}
                trend={r.profit.net_profit_per_unit > 0 ? "up" : "down"}
                color="success"
              />
              <StatCard
                title="利润率"
                value={(r.profit.profit_margin * 100).toFixed(1) + "%"}
                color={r.profit.profit_margin > 0.25 ? "success" : r.profit.profit_margin > 0.1 ? "warning" : "danger"}
              />
              <StatCard
                title="ROI"
                value={(r.profit.roi * 100).toFixed(1) + "%"}
                color={r.profit.roi > 0.5 ? "success" : r.profit.roi > 0.2 ? "warning" : "danger"}
              />
              <StatCard
                title="月利润"
                value={"$" + r.profit.monthly_profit.toFixed(2)}
                trend={r.profit.monthly_profit > 0 ? "up" : "down"}
                color="success"
              />
              <StatCard
                title="年利润"
                value={"$" + r.profit.yearly_profit.toFixed(2)}
                trend={r.profit.yearly_profit > 0 ? "up" : "down"}
                color="ai"
              />
            </div>
          </div>

          {/* Cost Distribution Chart */}
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <PieChart size={18} className="text-ai" />成本分布
            </h3>
            <StackedCostBar data={costBarData} />
          </div>

          {/* Benchmark */}
          <div>
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              <Target size={18} className="text-danger" />定价参考
            </h3>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              <StatCard title="平均利润率" value={(r.benchmark.avg_margin * 100).toFixed(1) + "%"} subtitle="同类产品" color="ai" />
              <StatCard title="良好利润率" value={(r.benchmark.good_margin * 100).toFixed(1) + "%"} subtitle="推荐目标" color="success" />
              <StatCard
                title="盈亏平衡价"
                value={"$" + r.benchmark.break_even_price.toFixed(2)}
                subtitle="最低售价"
                color="warning"
              />
              <StatCard
                title="建议售价"
                value={"$" + r.benchmark.recommended_price.toFixed(2)}
                subtitle="达到良好利润"
                color="primary"
              />
            </div>
          </div>
        </div>
      )}

      {/* Empty State */}
      {!r && !loading && (
        <div className="text-center py-16">
          <Calculator size={48} className="mx-auto mb-4 text-slate-200" />
          <p className="text-slate-400">填写产品参数，点击计算利润</p>
          <p className="text-slate-300 text-sm mt-1">自动计算 FBA 各项费用和利润</p>
        </div>
      )}
    </div>
  );
}