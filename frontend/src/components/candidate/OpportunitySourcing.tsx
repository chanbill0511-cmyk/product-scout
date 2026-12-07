"use client";
import { useState } from "react";
import SupplierQuoteFields, { emptyTerms } from "./SupplierQuoteFields";
import Link from "next/link";
import { sameOpportunityScope } from "@/lib/opportunityScope";
import ProductImage from "@/components/product/ProductImage";
const input = "field";
export default function OpportunitySourcing(props: any) {
  const {
    version,
    selectVersion,
    versions,
    o,
    capture,
    setCapture,
    url,
    setUrl,
    supplier,
    setSupplier,
    busy,
    write,
    setNotice,
    selectMatch,
    fillDetailObservation,
    match,
    matchObj,
    matches,
    reason,
    setReason,
    price,
    setPrice,
    setConfirmed,
    currency,
    setCurrency,
    moq,
    setMoq,
    date,
    setDate,
    minQty,
    setMinQty,
    maxQty,
    setMaxQty,
    lead,
    setLead,
    reference,
    setReference,
    selected,
    confirmed,
    setQuote,
  } = props;
  const [review, setReview] = useState({ match: "", terms: emptyTerms, attributes: [] as string[] });
  const current = review.match === match ? review : { match, terms: emptyTerms, attributes: [] as string[] };
  const attributes = [["purpose", "用途"], ["form", "形态"], ["material", "材质"], ["size", "尺寸"], ["bundle", "套装件数"]];
  const detail = matchObj?.source_evidence?.detail_observation;
  const normalizedName = (value?: string) => (value || "").normalize("NFKC").trim().replace(/\s+/g, " ").toLowerCase();
  const supplierMismatch = Boolean(matchObj?.supplier_name) && normalizedName(supplier) !== normalizedName(matchObj?.supplier_name);
  const tierError = minQty && maxQty && Number(minQty) > Number(maxQty) ? "数量档下限不能大于上限" :
    moq && [minQty, maxQty].some(v => v && Number(v) < Number(moq)) ? "数量档不能低于起订量" : "";
  const confirmationError = !confirmed ? "" : matchObj?.match_status !== "confirmed" ? "请先核对货源规格" :
    !current.terms.sku_id.trim() || !current.terms.freight_terms || !current.terms.quote_source || !Number(minQty)
      ? "请核对 SKU、书面报价来源、国内运费和数量档下限" :
    supplierMismatch ? "供应商与当前货源不一致，请另建货源" :
    reference.trim().startsWith("1688 商品详情 ") && reference.includes(" · 采集 ") ? "请用实际报价依据替换自动带入的详情记录" :
    !(Number(price) > 0 && currency && Number(moq) > 0 && date && reference.trim().length >= 4)
      ? "确认报价需要正数价格、币种、起订量、日期和报价依据" : "";
  const comparableIds = new Set(selected?.comparable_reference_ids || []);
  const comparableAsins = new Set((o.references || []).filter((item: any) => comparableIds.has(item.reference_id) && item.role === "direct" && sameOpportunityScope(item.scope, o.research_scope)).map((item: any) => item.asin));
  const peerPrices = (o.decision_analysis?.competitors || []).filter((row: any) => comparableAsins.has(row.asin) && row.price.price_min_usd != null);
  return (
    <section id="opportunity-sourcing" tabIndex={-1} className="mt-7 space-y-4">
      <h2 className="text-xl font-semibold">找货与报价</h2>
      <p className="text-sm text-slate-600">可手填 1688 商品链接、供应商、MOQ 和报价。只有报价与包装资料时，可先在「市场与竞品」保存利润早筛。</p>
      <Link href="/supply-chain" className="text-sm text-blue-700">
        打开 1688 独立找货 ↗
      </Link>
      <label className="block">
        方案版本
        <select
          className={input}
          value={version}
          onChange={(e) => {
            selectVersion(e.target.value);
          }}
        >
          <option value="">选择版本</option>
          {versions
            .filter(
              (v: any) =>
                v.current && sameOpportunityScope(v.scope, o.research_scope),
            )
            .map((v: any) => (
              <option key={v.version_id} value={v.version_id}>
                {v.name} · 版本 {v.version}
              </option>
            ))}
        </select>
      </label>
      {selected && <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
        <p className="font-medium">报价对照 · {selected.sales_unit.label}（{selected.sales_unit.units_per_sale}件）</p>
        <p className="mt-1">方案目标售价 {selected.target_price_usd == null ? "待定" : `USD ${selected.target_price_usd}`}</p>
        {peerPrices.length ? <ul className="mt-1 space-y-1 text-xs text-slate-600">{peerPrices.map((row: any) => <li key={row.asin}>{row.asin} · USD {row.price.price_min_usd}{row.price.price_max_usd !== row.price.price_min_usd ? `–${row.price.price_max_usd}` : ""} · {row.price.state === "observed" ? "近期观察" : "历史报价"} · 不含运费</li>)}</ul> : <p className="mt-1 text-xs text-slate-600">可在方案中核对直接竞品的规格和件数，再归档对应的 Amazon 报价。</p>}
        <p className="mt-2 text-xs text-slate-600">保存阶梯报价并转为候选后，可结合费用、汇率和首单数量核对采购上限。</p>
      </div>}
      {capture && (
        <p className="text-sm text-slate-600">
          已选采集商品 {capture.offer_id}。{capture.detail_task_id ? "将核对详情记录并带入观察字段。" : "保存时将核对列表来源。"}
          <button
            className="ml-2 text-blue-700 underline"
            onClick={() => setCapture(null)}
          >
            改用链接
          </button>
        </p>
      )}
      <label className="block">
        1688 商品链接
        <input
          className={input}
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://detail.1688.com/offer/…html"
        />
      </label>
      <label className="block">
        供应商
        <input
          className={input}
          value={supplier}
          onChange={(e) => { setSupplier(e.target.value); setConfirmed(false); }}
        />
      </label>
      <button
        className="btn-light"
        disabled={busy || !selected || (!url && !capture)}
        onClick={async () => {
          const x = await write("/sourcing-matches", {
            concept_version_id: version,
            source: capture || { kind: "OFFER_URL", url },
            supplier_name: supplier || null,
            match_status: "proposed",
            match_reason: "",
            source_reference: "",
          });
          if (x) {
            selectMatch(x.entity_id || "", x.opportunity?.sourcing_matches?.find((item: any) => item.match_id === x.entity_id));
            setCapture(null);
            setUrl("");
            setNotice("货源已记录，规格仍需确认");
          }
        }}
      >
        添加货源
      </button>
      <label className="block">
        选择货源
        <select
          className={input}
          value={match}
          onChange={(e) => {
            setReview({ match: e.target.value, terms: emptyTerms, attributes: [] });
            selectMatch(e.target.value);
          }}
        >
          <option value="">选择货源</option>
          {matches
            .filter((m: any) => m.concept_version_id === version)
            .map((m: any) => (
              <option key={m.match_id} value={m.match_id}>
                {m.supplier_name || m.offer_id} · {m.match_status}
              </option>
            ))}
        </select>
      </label>
      {matchObj && (
        <>
          {matchObj.source_evidence?.detail_observation && <div className="flex flex-wrap items-center gap-2 text-sm">
            <div className="space-y-1">
              <p>已归档 1688 详情观测 · {new Date(detail.observed_at).toLocaleString("zh-CN")}</p>
              {detail.display_price_cny != null && <p>商品展示价 ¥{detail.display_price_cny}，不能当作供应商确认价。</p>}
              {detail.tiers?.length ? <ul>{detail.tiers.map((t: any) =>
                <li key={JSON.stringify([t.sku_id,t.quantity])}>SKU {t.sku_id} · {t.quantity} {t.unit}起 · ¥{t.unit_price}/{t.unit} · 待核对</li>)}</ul>
                : <p className="text-amber-800">缺少可核验的 SKU 数量档，请另填供应商报价依据。</p>}
            </div>
            <button className="btn-light" type="button" disabled={busy} onClick={() => fillDetailObservation(matchObj)}>带入详情观测</button>
          </div>}
          <div className="flex items-center gap-4 border-y border-slate-200 py-3">
            <ProductImage source="1688" url={matchObj.capture_validated ? matchObj.source_evidence?.image_url : undefined} title={matchObj.source_evidence?.title || `1688 商品 ${matchObj.offer_id}`} className="h-24 w-24" detail />
            <div className="min-w-0"><p className="break-words font-medium">{matchObj.source_evidence?.title || matchObj.supplier_name || `1688 商品 ${matchObj.offer_id}`}</p>
              <p className="text-xs text-slate-600">{matchObj.capture_validated ? "1688 已归档采集" : "手动商品链接"}</p>
              <a href={matchObj.offer_url} target="_blank" rel="noreferrer" className="text-sm text-primary-700 underline">打开 1688 商品</a>
            </div>
          </div>
          <fieldset className="space-y-2">
            <legend className="font-medium">逐项核对方案与货源</legend>
            <p className="text-sm">{selected?.variant?.name} · {Object.entries(selected?.variant?.attributes || {}).map(([k,v]) => k + " " + v).join(" · ")} · {selected?.sales_unit?.units_per_sale} 件</p>
            <div className="flex flex-wrap gap-4">{attributes.map(([key, label]) =>
              <label key={key}><input type="checkbox" checked={current.attributes.includes(key)} onChange={e =>
                setReview({ ...current, attributes: e.target.checked ? [...current.attributes, key] : current.attributes.filter(k => k !== key) })} /> {label}</label>)}</div>
            <p className="text-xs text-slate-600">请打开商品详情或依据供应商资料逐项核实，缺少信息时保留待核对状态。</p>
          </fieldset>
          <label className="block">
            规格核对说明
            <input
              className={input}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <button
            className="btn-light"
            disabled={busy || reason.trim().length < 4 || current.attributes.length !== attributes.length}
            onClick={async () => {
              if (
                await write(
                  `/sourcing-matches/${match}`,
                  { match_status: "confirmed", match_reason: reason, verified_attributes: current.attributes },
                  "PATCH",
                )
              )
                setNotice("规格匹配已确认");
            }}
          >
            确认规格匹配
          </button>
          <div className="grid gap-3 sm:grid-cols-2">
            <label>
              报价
              <input
                type="number"
                min="0"
                className={input}
                value={price}
                onChange={(e) => {
                  setPrice(e.target.value);
                  setConfirmed(false);
                }}
              />
            </label>
            <label>
              币种
              <select
                className={input}
                value={currency}
                onChange={(e) => {
                  setCurrency(e.target.value);
                  setConfirmed(false);
                }}
              >
                <option value="">未知</option>
                <option>CNY</option>
                <option>USD</option>
              </select>
            </label>
            <label>
              起订量
              <input
                type="number"
                min="1"
                className={input}
                value={moq}
                onChange={(e) => {
                  setMoq(e.target.value);
                  setConfirmed(false);
                }}
              />
            </label>
            <label>
              报价日期
              <input
                type="date"
                className={input}
                value={date}
                onChange={(e) => {
                  setDate(e.target.value);
                  setConfirmed(false);
                }}
              />
            </label>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <label>
              数量档下限
              <input
                type="number"
                min="1"
                className={input}
                value={minQty}
                onChange={(e) => {
                  setMinQty(e.target.value);
                  setConfirmed(false);
                }}
              />
            </label>
            <label>
              数量档上限
              <input
                type="number"
                min="1"
                className={input}
                value={maxQty}
                onChange={(e) => {
                  setMaxQty(e.target.value);
                  setConfirmed(false);
                }}
              />
            </label>
            <label>
              交期（天）
              <input
                type="number"
                min="0"
                className={input}
                value={lead}
                onChange={(e) => {
                  setLead(e.target.value);
                  setConfirmed(false);
                }}
              />
            </label>
          </div>
          <SupplierQuoteFields value={current.terms} onChange={terms => { setReview({ ...current, terms }); setConfirmed(false); }} />
          <label className="block">
            报价依据
            <input
              className={input}
              value={reference}
              onChange={(e) => {
                setReference(e.target.value);
                setConfirmed(false);
              }}
            />
          </label>
          <p className="text-xs text-slate-500">
            销售单位：{selected?.sales_unit?.label || "未知"} · 每单位{" "}
            {selected?.sales_unit?.units_per_sale ?? "未知"} 件
          </p>
          <label className="flex gap-2 text-sm">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />
            我已核对供应商、报价、数量档和销售规格
          </label>
          {(tierError || confirmationError) && <p role="alert" className="text-sm text-amber-900">{tierError || confirmationError}</p>}
          <button
            className="btn-dark"
            disabled={busy || reason.trim().length < 2 || !supplier.trim() || Boolean(tierError || confirmationError)}
            onClick={async () => {
              const x = await write(`/sourcing-matches/${match}/quotes`, {
                supplier_name: supplier,
                quoted_price: price === "" ? null : Number(price),
                quote_currency: currency || null,
                moq: moq === "" ? null : Number(moq),
                quoted_at: date
                  ? new Date(`${date}T00:00:00`).toISOString()
                  : null,
                quote_reference: reference,
                sku_id: current.terms.sku_id,
                quote_source: current.terms.quote_source || null,
                freight_terms: current.terms.freight_terms || null,
                quantity_min: minQty === "" ? null : Number(minQty),
                quantity_max: maxQty === "" ? null : Number(maxQty),
                lead_time_days: lead === "" ? null : Number(lead),
                match_confirmed: confirmed,
                reason,
                quote_sales_unit: confirmed ? selected?.sales_unit : null,
              });
              if (x) {
                setQuote(x.entity_id || "");
                setNotice("报价已保存");
              }
            }}
          >
            保存报价
          </button>
          <div className="divide-y">
            {(matchObj.quotes || []).map((q: any) => (
              <p className="py-2 text-sm" key={q.quote_id}>
                {q.supplier_name} · {q.quote_currency || "未知币种"} {q.quoted_price ?? "未知"} ·
                起订 {q.moq ?? "未知"} · 数量档 {q.quantity_min ?? "未知"}–
                {q.quantity_max ?? "不限"} · SKU {q.sku_id || "待核对"} ·{" "}
                {q.freight_terms === "included" ? "含运费" : q.freight_terms === "excluded" ? "运费另计" : "运费待确认"} ·{" "}
                {q.match_confirmed ? "已核对" : "待核对"}
              </p>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
