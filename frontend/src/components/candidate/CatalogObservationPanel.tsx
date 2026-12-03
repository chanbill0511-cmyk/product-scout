import { useState, type FormEvent } from "react";
import { bilingualCatalogValue } from "@/lib/catalogLabels";
import type { CatalogObservations, PageReviewInput, useCatalogPreviewMetrics } from "@/lib/catalogPreviewMetrics";
import type { ResultRow } from "@/lib/useDiscoveryJob";

type Metrics = ReturnType<typeof useCatalogPreviewMetrics>;
const integer = new Intl.NumberFormat("en-US");
const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const scopeLabel = { page: "商品页汇总", variation: "变体共享", child: "当前子 ASIN" };
const statuses = {
  pending: "已开启，等待首次采集",
  paused: "已暂停",
  account_changed: "Amazon 授权已变更，跟踪已暂停",
  observed: "已取得报价和排名",
  partial: "最近一次仅取得部分数据",
  unavailable: "最近一次暂无可用数据",
  deferred: "受调用额度或并发限制，等待重试",
};

function count(value?: number | null) {
  return value == null ? "未记录" : integer.format(value);
}

function ObservedTime({ value }: { value: string }) {
  return <time dateTime={value}>{value.slice(0, 16).replace("T", " ")} UTC</time>;
}

function PageReview({ review, row, metrics }: {
  review: CatalogObservations["review"]; row: ResultRow; metrics: Metrics;
}) {
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const number = (key: string) => form.get(key) === "" ? null : Number(form.get(key));
    const input = {
      rating: number("rating"), rating_count: number("rating_count"), review_count: number("review_count"),
      scope: form.get("scope") as PageReviewInput["scope"],
    };
    if (input.rating == null && input.rating_count == null && input.review_count == null) {
      setError("请至少填写一项页面上明确显示的数据。");
      return;
    }
    setError("");
    if (await metrics.savePageReview(input)) setEditing(false);
  }

  return <div className="py-2">
    <dl className="grid grid-cols-3 gap-2 text-xs">
      <div><dt className="text-slate-500">星级</dt><dd className="mt-1 font-medium tabular-nums">
        {review?.rating == null ? "未记录" : `${review.rating.toFixed(1)} / 5`}
      </dd></div>
      <div><dt className="text-slate-500">评分数</dt><dd className="mt-1 font-medium tabular-nums">{count(review?.rating_count)}</dd></div>
      <div><dt className="text-slate-500">文字评论数</dt><dd className="mt-1 font-medium tabular-nums">{count(review?.review_count)}</dd></div>
    </dl>
    {review && <p className="mt-1.5 text-slate-600">
      <a href={review.source_url} target="_blank" rel="noreferrer" className="underline">Amazon 商品页 ↗</a>
      {" · 人工记录 · "}{scopeLabel[review.scope]}{" · "}<ObservedTime value={review.observed_at} />
    </p>}
    {!editing ? <button type="button" className="mt-2 text-primary-700 underline"
      onClick={() => { setError(""); setEditing(true); }}>{review ? "更新页面观测" : "记录页面评分与评论数"}</button>
      : <form onSubmit={submit} className="mt-2 space-y-2 rounded-md bg-slate-50 p-2.5">
        <p className="text-slate-600">按 Amazon 商品页显示值填写。页面未显示或口径不明确的数字留空。</p>
        <div className="grid grid-cols-3 gap-2">
          <label>星级<input className="field mt-1 min-w-0 px-2 py-1.5" name="rating" type="number" min={1} max={5} step={0.1}
            defaultValue={review?.rating ?? ""} /></label>
          <label>评分数<input className="field mt-1 min-w-0 px-2 py-1.5" name="rating_count" type="number" min={0} max={1e9} step={1}
            defaultValue={review?.rating_count ?? ""} /></label>
          <label>文字评论数<input className="field mt-1 min-w-0 px-2 py-1.5" name="review_count" type="number" min={0} max={1e9} step={1}
            defaultValue={review?.review_count ?? ""} /></label>
        </div>
        <label className="block">观测范围
          <select className="field ml-2 w-auto px-2 py-1.5" name="scope"
            defaultValue={review?.scope === "child" && row.variation_role !== "child" ? "page" : review?.scope ?? "page"}>
            <option value="page">{scopeLabel.page}</option>
            <option value="variation">{scopeLabel.variation}</option>
            {row.variation_role === "child" && <option value="child">{scopeLabel.child}</option>}
          </select>
        </label>
        {error && <p role="alert" className="text-red-700">{error}</p>}
        <div className="flex gap-3">
          <button type="submit" disabled={metrics.observations?.busy} className="btn-light">保存观测</button>
          <button type="button" disabled={metrics.observations?.busy} className="text-slate-700 underline"
            onClick={() => setEditing(false)}>取消</button>
        </div>
      </form>}
  </div>;
}

function SeriesPlot({ title, points, start, end, format, smallerIsBetter = false }: {
  title: string; points: { day: string; value: number }[]; start: string; end: string;
  format: (value: number) => string; smallerIsBetter?: boolean;
}) {
  if (!points.length) return <p className="my-2 text-slate-500">{title}暂无观测</p>;
  const min = Math.min(...points.map(point => point.value));
  const max = Math.max(...points.map(point => point.value));
  const span = Date.parse(end) - Date.parse(start);
  return <div className="my-3" aria-hidden="true">
    <p className="font-medium">{title}</p>
    <div className="mt-1 grid grid-cols-[minmax(0,1fr)_auto] gap-2">
      <div className="relative h-14 border-y border-slate-200 bg-slate-50">
        {points.map(point => {
          const x = 2 + 96 * (Date.parse(point.day) - Date.parse(start)) / span;
          const offset = max === min ? 50 : 10 + 80 * (point.value - min) / (max - min);
          return <span key={point.day} title={`${point.day} · ${format(point.value)}`}
            className="absolute h-1.5 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-teal-700"
            style={{ left: `${x}%`, top: `${smallerIsBetter ? offset : 100 - offset}%` }} />;
        })}
      </div>
      <div className="flex flex-col justify-between text-slate-500 tabular-nums">
        <span>{format(smallerIsBetter ? min : max)}</span><span>{max !== min && format(smallerIsBetter ? max : min)}</span>
      </div>
    </div>
    <div className="mt-1 flex justify-between text-slate-500"><span>{start}</span><span>{end}</span></div>
  </div>;
}

function CompareWindows({ points, end }: { points: { day: string; quote?: { price_min_usd: number } | null; rank?: number }[]; end: string }) {
  const days = (value: string) => Date.parse(value) / 86_400_000;
  function change(window: number, metric: "price" | "rank") {
    const series = points.flatMap(point => {
      const value = metric === "price" ? point.quote?.price_min_usd : point.rank;
      const age = days(end) - days(point.day);
      return age >= 0 && age < window && value != null ? [{ day: point.day, value }] : [];
    }).sort((a, b) => a.day.localeCompare(b.day));
    const first = series[0], last = series.at(-1);
    if (!first || !last || days(last.day) - days(first.day) < (window === 7 ? 4 : 20) || days(end) - days(last.day) > (window === 7 ? 2 : 7)) return null;
    const delta = last.value - first.value;
    const value = metric === "price" ? `${delta > 0 ? "+" : ""}${dollars.format(delta)}`
      : delta === 0 ? "持平" : `${delta < 0 ? "上升" : "下降"} ${integer.format(Math.abs(delta))} 位`;
    return `${value}（${first.day.slice(5)} 至 ${last.day.slice(5)}，${series.length} 次）`;
  }
  return <dl className="mt-2 grid gap-2 sm:grid-cols-2">
    {[7, 30].map(window => <div className="rounded-md bg-slate-50 p-2" key={window}>
      <dt className="font-medium">近 {window} 天变化</dt>
      <dd className="mt-1 text-slate-600">报价 {change(window, "price") || "观测不足"}</dd>
      <dd className="text-slate-600">BSR {change(window, "rank") || "观测不足"}</dd>
    </div>)}
  </dl>;
}

function TrendHistory({ data }: { data: CatalogObservations }) {
  const [chosen, setChosen] = useState("");
  const categories = new Map(data.days.flatMap(day => day.ranks.map(rank => [rank.category_id, rank.category] as const)));
  const labels = [...categories.values()];
  const category = categories.has(chosen) ? chosen : categories.keys().next().value;
  const points = data.days.map(day => ({ ...day, rank: day.ranks.find(rank => rank.category_id === category)?.rank }));
  const rankLabel = (value: number) => `#${integer.format(value)}`;
  if (!data.days.length) return <p className="mt-2 text-slate-500">近 7 天及 30 天的报价和 BSR 观测不足。</p>;

  return <>
    {categories.size > 0 && <label className="mt-2 flex items-center gap-2">
      <span className="shrink-0">BSR 类目</span>
      <select className="field min-w-0 flex-1 px-2 py-1.5" value={category} onChange={event => setChosen(event.target.value)}>
        {[...categories].map(([id, name]) => <option key={id} value={id}>{bilingualCatalogValue(name)}
          {labels.indexOf(name) !== labels.lastIndexOf(name) && ` · ${id.split(":").slice(1).join(":")}`}</option>)}
      </select>
    </label>}
    <CompareWindows points={points} end={data.window_end} />
    <SeriesPlot title="新品最低报价" start={data.window_start} end={data.window_end} format={value => dollars.format(value)}
      points={points.flatMap(point => point.quote ? [{ day: point.day, value: point.quote.price_min_usd }] : [])} />
    <SeriesPlot title="类目 BSR" start={data.window_start} end={data.window_end} format={rankLabel} smallerIsBetter
      points={points.flatMap(point => point.rank != null ? [{ day: point.day, value: point.rank }] : [])} />
    <details>
      <summary className="cursor-pointer text-primary-700">查看每日观测明细</summary>
      <div className="max-h-52 overflow-auto">
        <table className="mt-2 w-full text-left tabular-nums">
          <thead className="sticky top-0 bg-white"><tr><th scope="col">日期（UTC）</th><th scope="col">最低报价</th><th scope="col">类目 BSR</th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {points.filter(point => point.quote || point.rank != null).reverse().map(point => <tr key={point.day}>
              <th className="py-1 font-normal" scope="row">{point.day}</th>
              <td>{point.quote ? dollars.format(point.quote.price_min_usd) : "—"}</td>
              <td>{point.rank != null ? rankLabel(point.rank) : "—"}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
    </details>
  </>;
}

export default function CatalogObservationPanel({ row, metrics }: { row: ResultRow; metrics: Metrics }) {
  const lookup = metrics.observations;
  const data = lookup?.data;
  if (!data) return <div className="py-2 text-xs text-slate-600" aria-live="polite">
    {lookup?.error || "正在读取商品观测…"}
    {lookup?.error && <button type="button" className="ml-2 text-primary-700 underline" onClick={metrics.reloadObservations}>重试</button>}
  </div>;
  const tracking = data.tracking;

  return <div className="text-xs">
    <PageReview review={data.review} row={row} metrics={metrics} />
    <details className="mt-1 rounded-md border border-slate-200 p-2.5">
      <summary className="cursor-pointer font-medium text-primary-700">近 90 天本机报价与 BSR · {data.days.length} 个观测日</summary>
      <p className="mt-2 text-slate-600">
        Amazon 美国站 · SP-API 新品消费者最低报价（未含运费）与类目排名。图上仅显示实际观测日。
      </p>
      <TrendHistory data={data} />
      <div className="mt-3 flex flex-wrap gap-2">
        {(tracking.enabled || row.variation_role !== "parent") && <button type="button"
          disabled={lookup?.busy} onClick={() => metrics.setTracking(!tracking.enabled)} className="btn-light">
          {tracking.enabled ? "暂停跟踪" : "开启每日跟踪"}
        </button>}
        <button type="button" disabled={lookup?.busy} onClick={metrics.reloadObservations}
          className="text-primary-700 underline disabled:text-slate-500">刷新观测</button>
      </div>
      <p className="mt-2 text-slate-600" aria-live="polite">
        {tracking.status ? statuses[tracking.status] : row.variation_role === "parent" ? "请选择具体子 ASIN 开始跟踪" : "未开启跟踪"}
        {tracking.last_checked_at && <>{" · "}<ObservedTime value={tracking.last_checked_at} /></>}
        {row.variation_role !== "parent" && <><br />启用后在本机服务运行且调用额度允许时，每天尝试更新一次。</>}
      </p>
    </details>
    {lookup?.error && <p role="alert" className="mt-2 text-red-700">{lookup.error}</p>}
  </div>;
}
