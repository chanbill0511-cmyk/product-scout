import { comparableQuotes, currentPrice, representativeReferences } from "@/lib/opportunityPool";
import type { PoolGroup, PoolSpec } from "@/lib/opportunityPoolTypes";

export function describeSpec(spec: PoolSpec) {
  const dimensions = spec.item_dimensions_cm;
  const measurements = ([["长", dimensions.length], ["宽", dimensions.width], ["高", dimensions.height]] as const)
    .flatMap(([axis, value]) => value === undefined ? [] : [`${axis} ${value} cm`]);
  return [
    spec.package_quantity ? `目录包装 ${spec.package_quantity} 件` : "包装件数待核对",
    measurements.length ? measurements.join(" × ") : "商品尺寸待核对",
  ].join(" · ");
}

export default function OpportunityPoolComparison({ groups, time, onClear }: {
  groups: PoolGroup[]; time: number; onClear: () => void;
}) {
  if (!groups.length) return null;
  const matched = comparableQuotes(groups, time);
  return <section aria-labelledby="pool-comparison" className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 id="pool-comparison" className="font-semibold">方向对比 · 已选 {groups.length}/3</h3>
      <button type="button" className="btn-light" onClick={onClear}>清空对比</button>
    </div>
    {groups.length === 1 ? <p className="text-sm text-slate-600">再选一个方向即可比较。</p> : <>
      <div className="reference-table-scroll" tabIndex={0} role="region" aria-label="方向对比表">
        <table className="reference-table">
          <thead><tr><th scope="col">样本与报价</th>
            {groups.map(group => <th scope="col" key={group.id}>{group.title}</th>)}</tr></thead>
          <tbody>
            <tr><th scope="row">去重后的可见样本</th>
              {groups.map(group => <td key={group.id}>{new Set(group.references.map(item => item.family_key)).size} 个</td>)}
            </tr>
            <tr><th scope="row">代表 ASIN 与目录规格</th>
              {groups.map(group => <td key={group.id}>
                {representativeReferences(group, 2).map(item => <p key={item.asin} className="mb-1 text-xs">
                  {item.asin} · {describeSpec(item.spec)}
                </p>)}
                {group.references.every(item => item.is_parent) && <p className="text-xs">暂无可比较的子商品</p>}
              </td>)}
            </tr>
            <tr><th scope="row">当前报价覆盖</th>
              {groups.map(group => <td key={group.id}>
                {new Set(group.references.filter(item => !item.is_parent && currentPrice(item.price, time).state === "observed")
                  .map(item => item.family_key)).size} 个去重样本有报价
              </td>)}
            </tr>
          </tbody>
        </table>
      </div>
      <h4 className="text-sm font-medium">目录包装件数和尺寸均相同的当前报价</h4>
      {!matched.length ? <p className="text-sm text-slate-600">当前方向之间暂无可按该口径对照的报价。</p> :
        <ul className="space-y-2 text-sm text-slate-700">{matched.map(rows => <li key={rows[0].reference.asin}>
          <p className="font-medium">{describeSpec(rows[0].reference.spec)}</p>
          {rows.map(({ group, reference }) => <p key={reference.asin} className="break-words text-xs">
            {group.title} · {reference.asin} · {reference.price.offer_points_usd?.map(value => '$' + value.toFixed(2)).join("、")}
            {reference.price.observed_at && <> · <time dateTime={reference.price.observed_at}>{reference.price.observed_at.slice(0, 16).replace("T", " ")} UTC</time></>}
          </p>)}
        </li>)}</ul>}
    </>}
  </section>;
}
