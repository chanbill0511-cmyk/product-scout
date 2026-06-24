"use client";

import React, { useState } from "react";
import { DollarSign, Search, Loader2, Truck, Store, Globe, Star, ShoppingCart, Factory } from "lucide-react";
import StatCard from "@/components/ui/StatCard";
import CostBar from "@/components/ui/CostBar";
import Tag from "@/components/ui/Tag";

interface CostBreakdown {
  selling_price: number; purchase_cost: number; international_shipping: number;
  tariff: number; fba_fulfillment: number; fba_storage: number;
  referral_fee: number; advertising: number; net_profit: number;
  profit_margin: number; size_tier: string; hs_code: string;
}

interface Supplier {
  name: string; price_rmb: number; moq: number; rating: number;
  monthly_sales: number; location: string; supports_oem: boolean;
}

interface SupplierResult {
  keyword: string; source: string; total_results: number;
  avg_price_rmb: number; results: Supplier[];
}

interface FullEstimate {
  keyword: string; category: string;
  supplier_search: SupplierResult; cost_breakdown: CostBreakdown;
  recommendation: string;
}

function SupplierCard({ s }: { s: Supplier }) {
  return (
    <div className="flex items-center justify-between p-4 bg-slate-50 rounded-lg hover:bg-slate-100 transition">
      <div className="flex-1">
        <div className="flex items-center gap-2">
          <span className="font-medium text-slate-800">{s.name}</span>
          <span className="text-amber-500 text-sm flex items-center gap-0.5">
            <Star size={14} fill="currentColor" />{s.rating}
          </span>
          {s.supports_oem && <Tag color="success" size="sm">OEM</Tag>}
        </div>
        <div className="text-xs text-slate-500 mt-1 flex items-center gap-3">
          <span className="flex items-center gap-1"><Factory size={12} />{s.location}</span>
          <span className="flex items-center gap-1"><ShoppingCart size={12} />MOQ: {s.moq}</span>
          <span>月销: {s.monthly_sales}</span>
        </div>
      </div>
      <div className="text-right ml-4">
        <div className="font-bold text-primary text-lg">¥{s.price_rmb}</div>
        <div className="text-xs text-slate-400">≈ ${(s.price_rmb * 0.14).toFixed(2)} USD</div>
      </div>
    </div>
  );
}

type TabKey = "calc" | "supplier1688" | "supplierAlibaba" | "full";

export default function SupplyChainPage() {
  const [activeTab, setActiveTab] = useState<TabKey>("calc");
  const [category, setCategory] = useState("kitchen");
  const [sellingPrice, setSellingPrice] = useState(29.99);
  const [purchasePriceRmb, setPurchasePriceRmb] = useState(0);
  const [weight, setWeight] = useState(0.5);
  const [dims, setDims] = useState({ l: 8, w: 4, h: 2 });
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<{ breakdown: CostBreakdown; suppliers: Supplier[]; recommendation?: string } | null>(null);
  const [searchKeyword, setSearchKeyword] = useState("");
  const [searchLoading, setSearchLoading] = useState(false);
  const [supplierResults, setSupplierResults] = useState<SupplierResult | null>(null);
  const [fullEstimateResult, setFullEstimateResult] = useState<FullEstimate | null>(null);
  const [fullEstimateLoading, setFullEstimateLoading] = useState(false);

  const handleEstimate = async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({
        category, selling_price: sellingPrice.toString(),
        purchase_price_rmb: purchasePriceRmb.toString() || "0",
        weight_kg: weight.toString(),
        length_inch: dims.l.toString(), width_inch: dims.w.toString(), height_inch: dims.h.toString(),
      });
      const res = await fetch("/api/v1/supply-chain/estimate?" + params);
      const data = await res.json();
      if (data.success) setResult(data.data);
    } catch (_e) {} finally { setLoading(false); }
  };

  const handleSupplierSearch = async (source: "1688" | "alibaba") => {
    if (!searchKeyword.trim()) return;
    setSearchLoading(true);
    setActiveTab(source === "1688" ? "supplier1688" : "supplierAlibaba");
    try {
      const res = await fetch("/api/v1/supply-chain/search/" + source + "?keyword=" + encodeURIComponent(searchKeyword));
      const data = await res.json();
      if (data.success) setSupplierResults(data.data);
    } catch (_e) {} finally { setSearchLoading(false); }
  };

  const handleFullEstimate = async () => {
    if (!searchKeyword.trim()) return;
    setFullEstimateLoading(true);
    setActiveTab("full");
    try {
      const params = new URLSearchParams({
        keyword: searchKeyword, category, selling_price: sellingPrice.toString(),
        weight_kg: weight.toString(),
        length_inch: dims.l.toString(), width_inch: dims.w.toString(), height_inch: dims.h.toString(),
      });
      const res = await fetch("/api/v1/supply-chain/full-estimate?" + params);
      const data = await res.json();
      if (data.success) setFullEstimateResult(data.data);
    } catch (_e) {} finally { setFullEstimateLoading(false); }
  };

  const b = result?.breakdown;
  const fe = fullEstimateResult;

  const tabs = [
    { key: "calc" as TabKey, label: "成本计算器", icon: <DollarSign size={14} /> },
    { key: "supplier1688" as TabKey, label: "1688 搜索", icon: <Store size={14} /> },
    { key: "supplierAlibaba" as TabKey, label: "阿里国际站", icon: <Globe size={14} /> },
    { key: "full" as TabKey, label: "全链路分析", icon: <Truck size={14} /> },
  ];

  const showSearch = activeTab === "supplier1688" || activeTab === "supplierAlibaba" || activeTab === "full";

  return (
    <div className="max-w-6xl mx-auto">
      <h2 className="text-3xl font-bold text-slate-900 mb-3">供应链估价</h2>
      <p className="text-slate-500 mb-6">1688 批发价 → 阿里国际站 → FBA 成本 → 全链路利润分析</p>

      {/* Tabs */}
      <div className="flex gap-1 bg-white rounded-xl border border-slate-200 p-1 mb-6">
        {tabs.map(tab => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            className={"flex-1 py-2.5 rounded-lg text-sm font-medium flex items-center justify-center gap-1.5 transition " +
              (activeTab === tab.key ? "bg-primary text-white" : "text-slate-500 hover:bg-slate-50")}
          >
            {tab.icon}{tab.label}
          </button>
        ))}
      </div>

      {/* Search Bar */}
      {showSearch && (
        <div className="bg-white rounded-xl border border-slate-200 p-4 mb-6">
          <div className="flex gap-3">
            <div className="flex-1 relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={18} />
              <input
                type="text" value={searchKeyword}
                onChange={e => setSearchKeyword(e.target.value)}
                onKeyDown={e => {
                  if (e.key === "Enter") {
                    if (activeTab === "full") handleFullEstimate();
                    else if (activeTab === "supplier1688") handleSupplierSearch("1688");
                    else if (activeTab === "supplierAlibaba") handleSupplierSearch("alibaba");
                  }
                }}
                placeholder="输入产品关键词搜索供应商..."
                className="w-full pl-10 pr-4 py-2.5 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/20"
              />
            </div>
            {activeTab !== "full" && (
              <button
                onClick={() => handleSupplierSearch(activeTab === "supplier1688" ? "1688" : "alibaba")}
                disabled={searchLoading || !searchKeyword.trim()}
                className="px-4 py-2.5 bg-primary text-white rounded-lg font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center gap-2"
              >
                {searchLoading ? <Loader2 size={18} className="animate-spin" /> : <Search size={18} />}
                搜索
              </button>
            )}
            {activeTab === "full" && (
              <button
                onClick={handleFullEstimate}
                disabled={fullEstimateLoading || !searchKeyword.trim()}
                className="px-4 py-2.5 bg-success text-white rounded-lg font-medium hover:bg-success-600 disabled:opacity-50 transition flex items-center gap-2"
              >
                {fullEstimateLoading ? <Loader2 size={18} className="animate-spin" /> : <Truck size={18} />}
                全链路分析
              </button>
            )}
          </div>
        </div>
      )}

      {/* Calculator Tab */}
      {activeTab === "calc" && (
        <>
          <div className="bg-white rounded-xl border border-slate-200 p-6 mb-6">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-4">
              <div>
                <label className="text-xs text-slate-500 mb-1 block">品类</label>
                <select value={category} onChange={e => setCategory(e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm">
                  {["kitchen","electronics","home","office","sports","toys","beauty","baby","pet_supplies","clothing"].map(c => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="text-xs text-slate-500 mb-1 block">售价 (USD)</label>
                <input type="number" value={sellingPrice} onChange={e => setSellingPrice(+e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
              </div>
              <div>
                <label className="text-xs text-slate-500 mb-1 block">采购价 (RMB)</label>
                <input type="number" value={purchasePriceRmb} onChange={e => setPurchasePriceRmb(+e.target.value)} placeholder="0=自动估算" className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
              </div>
              <div>
                <label className="text-xs text-slate-500 mb-1 block">重量 (kg)</label>
                <input type="number" value={weight} onChange={e => setWeight(+e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
              </div>
            </div>
            <div className="grid grid-cols-3 gap-4 mb-4">
              {["l","w","h"].map((d, i) => (
                <div key={d}>
                  <label className="text-xs text-slate-500 mb-1 block">{d === "l" ? "长" : d === "w" ? "宽" : "高"} (英寸)</label>
                  <input type="number" value={Object.values(dims)[i]} onChange={e => setDims(prev => ({ ...prev, [d]: +e.target.value }))} className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm" />
                </div>
              ))}
            </div>
            <button onClick={handleEstimate} disabled={loading} className="w-full py-3 bg-primary text-white rounded-xl font-medium hover:bg-primary-700 disabled:opacity-50 transition flex items-center justify-center gap-2">
              {loading ? <Loader2 size={20} className="animate-spin" /> : <DollarSign size={20} />}
              {loading ? "计算中..." : "计算成本"}
            </button>
          </div>

          {b && (
            <div className="space-y-6">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <StatCard title="售价" value={"$" + b.selling_price} color="primary" />
                <StatCard title="总成本" value={"$" + (b.selling_price - b.net_profit).toFixed(2)} color="warning" />
                <StatCard title="净利润" value={"$" + b.net_profit} trend={b.profit_margin > 0.2 ? "up" : "down"} color="success" />
                <StatCard title="利润率" value={(b.profit_margin * 100).toFixed(1) + "%"} color={b.profit_margin > 0.25 ? "success" : b.profit_margin > 0.1 ? "warning" : "danger"} />
              </div>
              <div className="bg-white rounded-xl border border-slate-200 p-6">
                <h3 className="font-semibold text-slate-900 mb-4">成本明细</h3>
                <CostBar
                  data={[
                    { label: "采购成本", value: b.purchase_cost, color: "bg-primary" },
                    { label: "国际运费", value: b.international_shipping, color: "bg-ai" },
                    { label: "关税", value: b.tariff, color: "bg-warning" },
                    { label: "FBA 配送", value: b.fba_fulfillment, color: "bg-danger" },
                    { label: "亚马逊佣金", value: b.referral_fee, color: "bg-slate-400" },
                    { label: "广告费", value: b.advertising, color: "bg-slate-300" },
                  ]}
                  total={b.selling_price}
                />
                <div className="mt-4 pt-4 border-t border-slate-100 flex items-center gap-4 text-sm">
                  <Tag color="slate">FBA: {b.size_tier}</Tag>
                  <Tag color="slate">HS: {b.hs_code}</Tag>
                  <Tag color="slate">仓储: ${b.fba_storage}/月</Tag>
                </div>
              </div>
              {result?.suppliers && result.suppliers.length > 0 && (
                <div className="bg-white rounded-xl border border-slate-200 p-6">
                  <h3 className="font-semibold text-slate-900 mb-4">供应商推荐</h3>
                  <div className="space-y-3">
                    {result.suppliers.map((s, i) => <SupplierCard key={i} s={s} />)}
                  </div>
                </div>
              )}
            </div>
          )}
        </>
      )}

      {/* 1688/Alibaba Search Results */}
      {(activeTab === "supplier1688" || activeTab === "supplierAlibaba") && supplierResults && (
        <div className="space-y-4">
          <div className="grid grid-cols-3 gap-4">
            <StatCard title="搜索结果" value={supplierResults.total_results} subtitle="供应商" color="primary" />
            <StatCard title="平均价格" value={"¥" + supplierResults.avg_price_rmb} subtitle="RMB" color="warning" />
            <StatCard title="数据来源" value={supplierResults.source} subtitle="实时查询" color="ai" />
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4 flex items-center gap-2">
              {activeTab === "supplier1688" ? <Store size={18} className="text-primary" /> : <Globe size={18} className="text-primary" />}
              {activeTab === "supplier1688" ? "1688 供应商列表" : "阿里国际站供应商列表"}
            </h3>
            <div className="space-y-3">
              {supplierResults.results.map((s, i) => <SupplierCard key={i} s={s} />)}
            </div>
          </div>
        </div>
      )}

      {/* Full Estimate Results */}
      {activeTab === "full" && fe && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <StatCard title="供应商数量" value={fe.supplier_search.total_results} color="primary" />
            <StatCard title="平均批发价" value={"¥" + fe.supplier_search.avg_price_rmb} subtitle="RMB" color="warning" />
            <StatCard title="售价" value={"$" + fe.cost_breakdown.selling_price} color="primary" />
            <StatCard title="净利润" value={"$" + fe.cost_breakdown.net_profit} trend={fe.cost_breakdown.profit_margin > 0.2 ? "up" : "down"} color="success" />
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4">全链路成本分析</h3>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <CostBar
                  data={[
                    { label: "采购成本", value: fe.cost_breakdown.purchase_cost, color: "bg-primary" },
                    { label: "国际运费", value: fe.cost_breakdown.international_shipping, color: "bg-ai" },
                    { label: "关税", value: fe.cost_breakdown.tariff, color: "bg-warning" },
                    { label: "FBA 配送", value: fe.cost_breakdown.fba_fulfillment, color: "bg-danger" },
                    { label: "亚马逊佣金", value: fe.cost_breakdown.referral_fee, color: "bg-slate-400" },
                    { label: "广告费", value: fe.cost_breakdown.advertising, color: "bg-slate-300" },
                  ]}
                  total={fe.cost_breakdown.selling_price}
                />
              </div>
              <div className="flex flex-col justify-center">
                <div className="text-center">
                  <div className="text-4xl font-bold text-success">{(fe.cost_breakdown.profit_margin * 100).toFixed(1)}%</div>
                  <div className="text-sm text-slate-500 mt-1">净利润率</div>
                  <div className="text-2xl font-bold text-slate-900 mt-3">${fe.cost_breakdown.net_profit}</div>
                  <div className="text-sm text-slate-500">单件净利润</div>
                </div>
                <div className="mt-4 flex items-center gap-2 text-sm text-slate-500 justify-center">
                  <Tag color="slate">FBA: {fe.cost_breakdown.size_tier}</Tag>
                  <Tag color="slate">HS: {fe.cost_breakdown.hs_code}</Tag>
                </div>
              </div>
            </div>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-4">推荐供应商</h3>
            <div className="space-y-3">
              {fe.supplier_search.results.slice(0, 5).map((s, i) => <SupplierCard key={i} s={s} />)}
            </div>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-6">
            <h3 className="font-semibold text-slate-900 mb-2">综合建议</h3>
            <p className="text-slate-600">{fe.recommendation}</p>
          </div>
        </div>
      )}

      {/* Empty states */}
      {(activeTab === "supplier1688" || activeTab === "supplierAlibaba") && !supplierResults && !searchLoading && (
        <div className="text-center py-16">
          <Search size={48} className="mx-auto mb-4 text-slate-200" />
          <p className="text-slate-400">输入关键词搜索{activeTab === "supplier1688" ? "1688" : "阿里国际站"}供应商</p>
          <p className="text-slate-300 text-sm mt-1">支持产品名称、品类关键词</p>
        </div>
      )}
      {activeTab === "full" && !fe && !fullEstimateLoading && (
        <div className="text-center py-16">
          <Truck size={48} className="mx-auto mb-4 text-slate-200" />
          <p className="text-slate-400">输入关键词开始全链路分析</p>
          <p className="text-slate-300 text-sm mt-1">自动搜索供应商 + 计算FBA成本 + 利润分析</p>
        </div>
      )}
    </div>
  );
}