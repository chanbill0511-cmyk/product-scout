type Price = {
  state: "observed" | "historical" | "no_price" | "unavailable" | "unqueried";
  price_min_usd?: number;
  price_max_usd?: number;
  observed_at?: string;
  snapshot_id?: string;
  refresh_failed?: boolean;
};

export type Decision = {
  status: "needs_evidence" | "watch" | "continue" | "archived";
  next_step: string;
  demand: {
    state: "positive" | "zero" | "historical" | "unknown";
    metric?: string;
    value?: number;
    period?: string;
    captured_at?: string;
    source_reference?: string;
  };
  competitors: { asin: string; title?: string; brand?: string; family_asin?: string; price: Price; price_history?: Price[] }[];
  fresh_price_count: number;
  known_family_count: number;
};

const statuses = {
  needs_evidence: "先补关键依据",
  watch: "保留观察",
  continue: "继续小范围验证",
  archived: "已归档",
};
const steps: Record<string, string> = {
  SCENARIO_UNKNOWN: "明确目标买家与使用场景",
  DEMAND_UNVERIFIED: "补充当前美国站需求资料",
  DEMAND_NOT_SUPPORTED: "核对需求记录的周期与范围",
  REFERENCES_MISSING: "选出直接竞品",
  COMPETITOR_PRICE_MISSING: "核对直接竞品报价",
  CONCEPT_MISSING: "定义要验证的产品方案",
  SOURCE_MISSING: "按当前方案寻找供货",
  QUOTE_UNCONFIRMED: "核对供应商报价与销售单位",
  REVIEW_CANDIDATE: "进入候选复核",
};
export const priceLabels: Record<Price["state"], string> = {
  observed: "近期观察",
  historical: "历史报价",
  no_price: "响应无可比较报价",
  unavailable: "报价未取得",
  unqueried: "暂无归档报价",
};
const metricLabels: Record<string, string> = {
  SEARCH_VOLUME: "搜索量",
  UNITS_SOLD: "销量",
  CONVERSION_RATE: "转化率",
};
const number = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 4 });
const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

function displayDate(value?: string) {
  return value ? new Date(value).toLocaleString("zh-CN") : "时间未知";
}

function demandLabel(demand: Decision["demand"]) {
  if (demand.state === "unknown") return "待补需求证据";
  if (demand.state === "historical") return "当前需求待复核";
  if (demand.state === "zero") return "该记录未观察到需求";
  return "已有需求信号";
}

export function priceText(price: Price) {
  if (price.price_min_usd == null || price.price_max_usd == null) return "—";
  const minimum = money.format(price.price_min_usd);
  return price.price_min_usd === price.price_max_usd ? minimum : `${minimum}–${money.format(price.price_max_usd)}`;
}

export default function OpportunityDecision({ decision, onNext }: {
  decision: Decision;
  onNext: (step: string) => void;
}) {
  const { status, next_step: step, demand, competitors } = decision;
  const observedValue = demand.value == null ? null : demand.metric === "CONVERSION_RATE"
    ? `${number.format(demand.value * 100)}%` : number.format(demand.value);

  return <section aria-label="选品判断" className="decision-strip">
    <div className="min-w-0">
      <p className="font-semibold">{statuses[status]}</p>
      <p className="mt-0.5 text-xs text-slate-600">
        {demandLabel(demand)}{observedValue !== null ? ` · ${metricLabels[demand.metric || ""] || "记录值"} ${observedValue} · ${demand.period || "周期未知"}` : ""}
        {competitors.length > 0 ? ` · ${decision.fresh_price_count}/${competitors.length} 个直接竞品有近期报价` : ""}
      </p>
      {demand.source_reference && <p className="mt-0.5 break-words text-xs text-slate-600">{demand.source_reference} · {displayDate(demand.captured_at)}</p>}
    </div>
    {status !== "archived" && <button type="button" onClick={() => onNext(step)} className="btn-dark shrink-0">{steps[step] || "查看下一步"} →</button>}
  </section>;
}
