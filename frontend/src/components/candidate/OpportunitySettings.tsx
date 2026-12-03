"use client";
import { useState } from "react";
import AmazonCategorySelect from "@/components/ui/AmazonCategorySelect";
export default function OpportunitySettings({
  opportunity: o,
  write,
  busy = false,
}: {
  opportunity: any;
  busy?: boolean;
  write: (path: string, body: any, method?: string) => Promise<any>;
}) {
  const [keyword, setKeyword] = useState(o.keyword || ""),
    [nameZh, setNameZh] = useState(o.name_zh || ""),
    [category, setCategory] = useState(o.category || "general"),
    [scenario, setScenario] = useState(o.user_scenario || ""),
    [reason, setReason] = useState(o.recommendation_reason || ""),
    [budget, setBudget] = useState(
      o.budget_usd == null ? "" : String(o.budget_usd),
    ),
    [min, setMin] = useState(
      o.target_price_min == null ? "" : String(o.target_price_min),
    ),
    [max, setMax] = useState(
      o.target_price_max == null ? "" : String(o.target_price_max),
    ),
    [fulfillment, setFulfillment] = useState(o.fulfillment || "UNKNOWN"),
    [status, setStatus] = useState(o.status || "active"),
    [message, setMessage] = useState("");
  const normalize = (value: string) => value.normalize("NFKC").toLowerCase().trim().replace(/\s+/g, " ");
  const scopeChanged = normalize(keyword) !== normalize(o.keyword) || normalize(category) !== normalize(o.category || "general");
  return (
    <details id="opportunity-settings" tabIndex={-1} className="mt-2 py-1">
      <summary className="cursor-pointer text-sm text-blue-700">
        编辑机会资料
      </summary>
      {scopeChanged && <p role="status" className="mt-2 rounded-md bg-amber-50 p-2 text-xs text-amber-900">
        保存后将切换研究范围。已有资料可从历史查看，可在「市场与竞品」沿用适用的参考商品。
      </p>}
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="text-sm">
          美国市场关键词
          <input
            className="field"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
          />
        </label>
        <label className="text-sm">
          产品中文名
          <input className="field" value={nameZh} onChange={(e) => setNameZh(e.target.value)} maxLength={200} />
        </label>
        <label className="text-sm">
          品类
          <AmazonCategorySelect
            className="field"
            value={category}
            onChange={setCategory}
            includeAll
            allValue="general"
            allLabel="通用商品"
          />
        </label>
        <label className="text-sm">
          使用场景
          <input
            className="field"
            value={scenario}
            onChange={(e) => setScenario(e.target.value)}
          />
        </label>
        <label className="text-sm sm:col-span-2">
          推荐理由
          <textarea className="field mt-1" rows={3} maxLength={3000} value={reason} onChange={event => setReason(event.target.value)} />
        </label>
        <label className="text-sm">
          预算 USD
          <input
            type="number"
            min="0"
            className="field"
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
          />
        </label>
        <label className="text-sm">
          目标最低售价 USD
          <input
            type="number"
            min="0"
            className="field"
            value={min}
            onChange={(e) => setMin(e.target.value)}
          />
        </label>
        <label className="text-sm">
          目标最高售价 USD
          <input
            type="number"
            min="0"
            className="field"
            value={max}
            onChange={(e) => setMax(e.target.value)}
          />
        </label>
        <label className="text-sm">
          配送偏好
          <select
            className="field"
            value={fulfillment}
            onChange={(e) => setFulfillment(e.target.value)}
          >
            <option value="UNKNOWN">未确定</option>
            <option>FBA</option>
            <option>FBM</option>
          </select>
        </label>
        <label className="text-sm">
          状态
          <select
            className="field"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            <option value="active">进行中</option>
            <option value="watch">观察</option>
            <option value="archived">归档</option>
          </select>
        </label>
      </div>
      {message && (
        <p role="status" className="mt-2 text-sm text-blue-700">
          {message}
        </p>
      )}
      <button
        className="btn-dark mt-3"
        disabled={busy}
        onClick={async () => {
          const x = await write(
            "",
            {
              keyword,
              name_zh: nameZh.trim() || null,
              category,
              user_scenario: scenario,
              recommendation_reason: reason.trim() || null,
              budget_usd: budget === "" ? null : Number(budget),
              target_price_min: min === "" ? null : Number(min),
              target_price_max: max === "" ? null : Number(max),
              fulfillment,
              status,
            },
            "PATCH",
          );
          if (x) setMessage("机会资料已保存");
        }}
      >
        保存
      </button>
    </details>
  );
}
