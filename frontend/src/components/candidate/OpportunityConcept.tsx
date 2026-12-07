"use client";
import Link from "next/link";
import type { FindingSelection } from "./CloudReviewReportView";
import { officialEntityLabel } from "@/lib/officialTopicGroups";

const input = "field";
type AttributeDraft = { id: string; key: string; value: string };

export default function OpportunityConcept(props: any) {
  const {
    concept, selectConcept, clearConceptDraft, copyConceptDraft, conceptMode, conceptError, conceptBaseVersion,
    concepts, setName, setDiff, setVariant, attributes, setAttributes, setUnit, setPieces,
    targetPrice, setTargetPrice, name, variant, unit, pieces, diff, refIds,
    busy, saveConcept, versions, topicEvidence, removeTopicSelection, listingOptimizerHref,
    comparableReferences, comparableRefIds, setComparableRefIds, feedbackHypotheses, onAdoptFeedback,
    cloudSelections = [] as FindingSelection[], removeCloudSelection,
  } = props;
  const current = concepts.find((item: any) => item.concept_id === concept);
  const currentVersion = current?.versions?.find((item: any) => item.version_id === current.current_version_id);
  const intent = conceptMode === "version" && currentVersion
    ? `给「${current.name}」保存版本 ${currentVersion.version + 1}`
    : conceptMode === "copy" ? "复制为新的独立方案 · 版本 1" : "新建空白方案 · 版本 1";
  const savedAttributes = Object.entries(currentVersion?.variant?.attributes || {}).sort(([a], [b]) => a.localeCompare(b));
  const draftAttributes = attributes.filter((item: AttributeDraft) => item.key || item.value).map((item: AttributeDraft) => [item.key, item.value] as [string, string]).sort(([a], [b]) => a.localeCompare(b));
  const savedTopics = (currentVersion?.topic_evidence || []).map((item: any) => item.selection).sort((a: any, b: any) => `${a.snapshot_id}:${a.component_key}:${a.collection}:${a.index}`.localeCompare(`${b.snapshot_id}:${b.component_key}:${b.collection}:${b.index}`));
  const draftTopics = (topicEvidence || []).map((item: any) => item.selection).sort((a: any, b: any) => `${a.snapshot_id}:${a.component_key}:${a.collection}:${a.index}`.localeCompare(`${b.snapshot_id}:${b.component_key}:${b.collection}:${b.index}`));
  const cloudKeys = (items: FindingSelection[]) => items.map(item => `${item.report_id}:${item.finding_id}`).sort().join(",");
  const unsaved = conceptMode !== "version" || !currentVersion || currentVersion.version_id !== conceptBaseVersion ||
    currentVersion.name !== name || currentVersion.differentiation !== diff || currentVersion.variant?.name !== variant ||
    JSON.stringify(savedAttributes) !== JSON.stringify(draftAttributes) || currentVersion.sales_unit?.label !== unit ||
    String(currentVersion.sales_unit?.units_per_sale ?? "") !== pieces || String(currentVersion.target_price_usd ?? "") !== targetPrice.trim() ||
    JSON.stringify([...(currentVersion.reference_ids || [])].sort()) !== JSON.stringify([...refIds].sort()) ||
    JSON.stringify([...(currentVersion.comparable_reference_ids || [])].sort()) !== JSON.stringify([...comparableRefIds].sort()) ||
    JSON.stringify(savedTopics) !== JSON.stringify(draftTopics) || cloudKeys(currentVersion.cloud_review_evidence || []) !== cloudKeys(cloudSelections);
  const updateAttribute = (rowId: string, field: "key" | "value", value: string) => {
    setAttributes((items: AttributeDraft[]) => items.map((item) => item.id === rowId ? { ...item, [field]: value } : item));
  };
  return (
    <section id="opportunity-concepts" tabIndex={-1} className="mt-7 space-y-4">
      <h2 className="text-xl font-semibold">产品方案</h2>
      <p className="text-sm text-slate-500">规格与销售单位随版本冻结；保存新版本不会改写旧版或自动继承旧版的报价确认。内容未变时会复用当前版本。</p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="block min-w-48 flex-1 text-sm">给已有方案保存新版本
          <select className={input} value={concept} disabled={busy} onChange={(e) => selectConcept(e.target.value)}>
            <option value="">选择已有方案</option>
            {concepts.map((item: any) => <option key={item.concept_id} value={item.concept_id}>{item.name}</option>)}
          </select>
        </label>
        <button type="button" className="btn-light" disabled={busy} onClick={clearConceptDraft}>新建空白方案</button>
        {conceptMode === "version" && currentVersion && <button type="button" className="btn-light" disabled={busy} onClick={copyConceptDraft}>复制当前内容为新方案</button>}
      </div>
      <p className="border-l-2 border-blue-600 pl-3 text-sm text-slate-700" role="status">当前操作：{intent}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label>方案名称<input className={input} value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label>规格名称<input className={input} value={variant} onChange={(e) => setVariant(e.target.value)} /></label>
        <label>销售单位<input className={input} placeholder="如 套、盒" value={unit} onChange={(e) => setUnit(e.target.value)} /></label>
        <label>每销售单位件数<input type="number" min="1" max="100000" step="1" className={input} value={pieces} onChange={(e) => setPieces(e.target.value)} /></label>
      </div>
      <div className="space-y-3 border-y border-slate-200 py-4">
        <div className="flex items-center justify-between gap-3">
          <div><h3 className="text-sm font-medium">规格属性</h3><p className="text-xs text-slate-500">例如尺寸、材质和包装；删除会从新版本移除，旧版本仍保留。</p></div>
          <button type="button" className="text-sm text-blue-700 underline disabled:text-slate-400" disabled={attributes.length >= 16} onClick={() => setAttributes((items: AttributeDraft[]) => [...items, { id: crypto.randomUUID(), key: "", value: "" }])}>添加属性</button>
        </div>
        {attributes.length === 0 && <p className="text-xs text-slate-500">未填写规格属性</p>}
        {attributes.map((row: AttributeDraft, index: number) => <div key={row.id} className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
          <label className="text-xs">属性名称 {index + 1}<input className={input} value={row.key} maxLength={80} onChange={(e) => updateAttribute(row.id, "key", e.target.value)} /></label>
          <label className="text-xs">属性值<input className={input} value={row.value} maxLength={200} onChange={(e) => updateAttribute(row.id, "value", e.target.value)} /></label>
          <button type="button" className="self-end pb-2 text-sm text-red-700 underline" onClick={() => setAttributes((items: AttributeDraft[]) => items.filter((item) => item.id !== row.id))}>删除属性</button>
        </div>)}
      </div>
      <label className="block">目标售价（USD，可留空表示未知）
        <input type="number" min="0" max="10000000" step="any" inputMode="decimal" className={input} value={targetPrice} onChange={(e) => setTargetPrice(e.target.value)} />
      </label>
      <label className="block">差异化假设<textarea className={input} value={diff} onChange={(e) => setDiff(e.target.value)} /></label>
      <p className="text-xs text-slate-500">已选 {refIds.length} 个参考商品。可在“参考商品”步骤勾选或取消；已有方案载入时保留原选择。</p>
      {comparableReferences.length > 0 && <fieldset className="space-y-1 rounded-lg border border-slate-200 p-3">
        <legend className="px-1 text-sm font-medium">核对同规格竞品</legend>
        <p className="text-xs text-slate-600">按标题自动分组。仅勾选已核对用途、材质、形态、尺寸和件数的同组商品，明确冲突的商品无法合并核价。更改规格或销售单位后需重新核对。</p>
        {comparableReferences.map((item: any) => <label key={item.reference_id} className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={comparableRefIds.includes(item.reference_id)} onChange={(event) => {
            const checked = event.target.checked;
            setComparableRefIds((current: string[]) => checked ? [...current, item.reference_id] : current.filter((id) => id !== item.reference_id));
          }} /><span>{item.title || item.asin}{item.title ? ` · ${item.asin}` : ""}
            <span className="block text-xs text-slate-600">{item.comparison_group || item.search_observations?.at(-1)?.group || "规格待核对"}</span>
          </span>
        </label>)}
      </fieldset>}
      {feedbackHypotheses.length > 0 && <details className="rounded-lg border border-slate-200 p-3">
        <summary className="cursor-pointer text-sm font-medium">跨竞品重复出现的评价问题</summary>
        <ul className="mt-2 divide-y divide-slate-100">{feedbackHypotheses.map((item: any) => <li key={item.topic} className="py-2 text-sm">
          <p className="font-medium">{item.topic} · {item.family_count} 个已核实的商品家族</p>
          <p className="break-words text-xs text-slate-600">来源 ASIN {item.asins.join("、")}</p>
          <button type="button" className="mt-1 text-xs text-blue-700 underline" onClick={() => onAdoptFeedback(item)}>加入待验证规格与出处</button>
        </li>)}</ul>
      </details>}
      {cloudSelections.length > 0 && <section className="space-y-2 rounded-lg border border-slate-200 p-3" aria-label="评论研究洞察">
        <h3 className="text-sm font-semibold">评论研究洞察</h3>
        {cloudSelections.map((item: FindingSelection) => <article key={`${item.report_id}:${item.finding_id}`} className="border-t border-slate-100 py-2 text-sm">
          <p className="font-medium">{item.title} · {item.asin}</p>
          {item.action && <p className="text-slate-700">{item.action}</p>}
          <div className="mt-2 flex flex-wrap gap-3 text-xs">
            <Link className="text-teal-800 underline" href={`/review-report/${item.report_id}#finding-${item.finding_id}`} target="_blank">查看报告出处</Link>
            <button type="button" className="text-slate-600 underline" onClick={() => removeCloudSelection(item)}>从草稿移除</button>
          </div>
        </article>)}
      </section>}
      <section className="space-y-2 border-y border-slate-200 py-4" aria-label="方案研究依据">
        <div><h3 className="text-sm font-medium">官方主题研究依据</h3><p className="mt-1 text-xs text-slate-500">仅作为方案研究线索保留原文和来源，不表示已证实为产品缺陷或需求。</p></div>
        {topicEvidence.length === 0 ? <p className="text-xs text-slate-500">当前草稿未引用官方主题。</p> : topicEvidence.map((item: any, index: number) => {
          const topic=item.topic || {};
          const selection=item.selection || {};
          const stale=Boolean(item.stale);
          return <div key={`${selection.snapshot_id}:${selection.component_key}:${selection.collection}:${selection.index}:${index}`} className={`rounded-lg border p-3 text-xs ${stale ? "border-amber-200 bg-amber-50" : "border-slate-200 bg-white"}`}>
            <p className="font-medium text-slate-800">{topic.topic || "原文主题未提供"} · {selection.collection === "return_topics" ? "退货主题" : topic.sentiment === "positive" ? "正向评价" : topic.sentiment === "negative" ? "负向评价" : "倾向未知"}</p>
            <p className="mt-1 text-slate-600">{officialEntityLabel(topic.entity_type)} {topic.entity_id || "ID 未提供"} · 观察时间 {item.observedAt || "未能从当前归档组件核实"}</p>
            <p className="mt-1 text-slate-500">周期 {Array.isArray(topic.report_period) && topic.report_period.length ? topic.report_period.map((period: any) => period.label || [period.start_date, period.end_date].filter(Boolean).join(" 至 ") || "未提供").join("；") : "未提供"}</p>
            <details className="mt-1"><summary className="cursor-pointer text-blue-700">来源技术信息</summary><p className="mt-1 break-all text-slate-500">端点 {topic.endpoint || selection.component_key || "未知"} · 证据 {topic.source_evidence_id || "未知"} · 快照 {selection.snapshot_id || "未知"} · 列表索引 {selection.index ?? "未知"}</p></details>
            {stale && <p role="status" className="mt-1 text-amber-800">研究范围已变化；保存新版本前请移除或重新选择当前范围的依据。</p>}
            {item.referenceSelected === false && <p role="status" className="mt-1 text-amber-800">此主题来源 ASIN 已从当前方案参考中移除；请重新勾选该参考或移除此主题。</p>}
            <button type="button" className="mt-2 text-blue-700 underline" onClick={() => removeTopicSelection(selection)}>从当前草稿移除</button>
          </div>;
        })}
      </section>
      <div className="border border-slate-200 bg-slate-50 p-4 text-sm" aria-label="保存前核对">
        <p className="font-medium">保存前核对 · {intent}</p>
        <p className="mt-2">{name || "未命名"} · {variant || "规格未填"} · {unit || "销售单位未填"}（{pieces || "未知"}件）</p>
        <p className="mt-1">规格属性：{attributes.length ? attributes.map((item: AttributeDraft) => `${item.key || "未命名"}：${item.value || "未填"}`).join("；") : "无"}</p>
        <p className="mt-1">目标售价：{targetPrice.trim() === "" ? "未知" : `${targetPrice} USD`} · 参考商品：{refIds.length} 个</p>
      </div>
      {conceptError && <p role="alert" className="text-sm text-red-700">{conceptError}</p>}
      <button className="btn-dark" disabled={busy || !name.trim() || !variant.trim() || !unit.trim() || !pieces} onClick={() => void saveConcept()}>{conceptMode === "version" ? "保存新版本" : "保存新方案"}</button>
      <p className="text-xs text-slate-500">文案工具只预填机会与已保存方案版本，不会自动执行研究或保存；未保存的编辑不会传入。</p>
      <Link href={listingOptimizerHref || "/listing-optimizer"} onClick={(event) => { if (unsaved && !window.confirm("当前方案有未保存编辑；文案工具只会收到已保存内容。仍要离开吗？")) event.preventDefault(); }} className="block text-sm text-blue-700">使用已保存方案优化文案</Link>
      <div className="divide-y border-y">{versions.map((item: any) => <p key={item.version_id} className="py-3 text-sm">{item.name} · 版本 {item.version} · {item.variant?.name} · {item.sales_unit?.label}（{item.sales_unit?.units_per_sale}件）{item.current ? " · 当前" : " · 历史"}</p>)}</div>
    </section>
  );
}
