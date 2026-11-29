"use client";

import AuthenticatedLink from "@/components/ui/AuthenticatedLink";

import { useEffect, useRef, useState } from "react";
import { apiRequest } from "@/lib/api";
import { displayDate } from "@/lib/displayDate";
import { dataModeLabel, sourceTypeLabel } from "@/lib/marketLabels";

export type MarketMetric = { metric_id: string; metric: string; asin?: string; value: number | null; unit?: string | null; period?: string | null; keyword?: string; source_row?: number; source_type?: string; is_scoring_eligible?: boolean };
export type MarketRecord = { data_mode?: string; source_reference?: string; import_id: string; display_name: string; marketplace: string; keyword: string; report_date: string; captured_at?: string; import_type: string; row_count: number; matching_row_count?: number; warnings?: string[]; available_metrics?: MarketMetric[]; competition_summary?: {sample_size?: number; avg_price?: number | null; avg_rating?: number | null; avg_review_count?: number | null; source_type?:string; is_scoring_eligible?:boolean; input_source_types?:string[]}; raw_download_url?: string };
type Preview = { file_format?: string; keyword_top_products?: { asin: string; rank: number; click_share: number; source_row: number }[]; available_metrics?:MarketMetric[]; asin_metrics?:MarketMetric[]; competition_summary?:MarketRecord["competition_summary"]; data_mode?:string; source_reference?:string; mapping_conflicts?: Record<string,string[]>; sheet_selection_required?: boolean; columns: string[]; sheets?: string[]; mapping?: Record<string,string>; preview_rows?: Array<Record<string,unknown>>; row_count: number; matching_row_count?: number; missing_fields?: string[]; warnings?: string[]; available_fields?: Array<{key:string;label:string;required:boolean}> };
type Props = {
  keyword: string;
  onSelect?: (record: MarketRecord, metric: MarketMetric | null) => boolean | void | Promise<boolean | void>;
  requireMetric?: boolean;
  selectionActionLabel?: string;
  onImported?: () => void;
  officialKeyword?: boolean;
};
const input = "mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm";
const labels: Record<string,string> = {search_volume:"搜索量",units_sold:"销量",conversion_rate:"转化率",search_frequency_rank:"搜索频率排名",keyword:"关键词",asin:"ASIN",title:"标题",price:"价格",rating:"评分",review_count:"评论数",brand:"品牌"};
const metricLabel = (m: string) => labels[m.toLowerCase()] || m;
const normalizeKeyword = (value: string) => value.trim().toLowerCase().replace(/\s+/g, " ");

export default function MarketImport({keyword,onSelect,requireMetric=false,selectionActionLabel,onImported,officialKeyword=false}:Props) {
  const keywordRef=useRef(keyword); keywordRef.current=keyword;
  const selectionPending=useRef(false);
  const fileInputRef=useRef<HTMLInputElement>(null);
  const dateInputRef=useRef<HTMLInputElement>(null);
  const sourceReferenceInputRef=useRef<HTMLInputElement>(null);
  const [file,setFile]=useState<File|null>(null);
  const [kind,setKind]=useState("traffic_keywords");
  const [officialReport,setOfficialReport]=useState("search_query_performance");
  const [sheet,setSheet]=useState("");
  const [sheets,setSheets]=useState<string[]>([]);
  const [mapping,setMapping]=useState<Record<string,string>>({});
  const [explicitMapping,setExplicitMapping]=useState<Record<string,string>>({});
  const [preview,setPreview]=useState<Preview|null>(null);
  const [mappingDirty,setMappingDirty]=useState(false);
  const [date,setDate]=useState("");
  const [displayName,setDisplayName]=useState("");
  const [dataMode,setDataMode]=useState("unknown");
  const [sourceReference,setSourceReference]=useState("");
  const [records,setRecords]=useState<MarketRecord[]>([]);
  const [recordsState,setRecordsState]=useState<"loading"|"ready"|"error">("loading");
  const [selected,setSelected]=useState("");
  const [metric,setMetric]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [selecting,setSelecting]=useState(false);
  const selectableRecords=requireMetric ? records.filter(record=>record.import_type === "traffic_keywords") : records;
  const selectedRecord=selectableRecords.find(r=>r.import_id===selected);
  const selectionActionText=selectionActionLabel || (selectedRecord?.import_type === "competition" ? "选择竞品文件并核对" : "选择文件和指标并继续核对");
  const chooseRecord=async()=>{
    if(selectionPending.current || !selectedRecord || !onSelect)return;
    const requestKeyword=keyword;
    if(selectedRecord.marketplace!=="US" || normalizeKeyword(selectedRecord.keyword)!==normalizeKeyword(keyword)){setError("所选文件不属于当前美国站关键词，请重新选择文件。");return}
    const selectedMetric=(selectedRecord.available_metrics||[]).find(m=>m.metric_id===metric)||null;
    if(requireMetric && !selectedMetric){setError("指标：请选择文件中的具体指标后再绑定。");return}
    selectionPending.current=true;
    setError("");setNotice("");setSelecting(true);
    try {
      const result=await onSelect(selectedRecord,selectedMetric);
      if(keywordRef.current!==requestKeyword)return;
      if(result===false)return;
      if(result!==undefined)setNotice(selectedRecord.import_type === "competition" ? "已提交竞品文件供当前工作区核对；其摘要不代表具体商品结论。" : "已提交所选文件和指标供当前工作区核对。");
    } catch(e) {
      if(keywordRef.current===requestKeyword)setError(e instanceof Error?e.message:"选择未完成，请核对后重试。");
    } finally {selectionPending.current=false;setSelecting(false)}
  };
  const load=async():Promise<boolean>=>{
    setRecordsState("loading");
    try { const data=await apiRequest<{records:MarketRecord[]}>(`/api/v1/import/market?marketplace=US&keyword=${encodeURIComponent(keyword)}`);if(keywordRef.current!==keyword)return false;setRecords(data.records || []);setRecordsState("ready");setError("");setNotice("");return true }
    catch(e){if(keywordRef.current===keyword){setRecordsState("error");setError(e instanceof Error?e.message:"市场文件列表加载失败")}return false}
  };
  useEffect(()=>{setRecords([]);setSelected("");setMetric("");setPreview(null);setMapping({});setExplicitMapping({});setSheet("");setSheets([]);setFile(null);if(fileInputRef.current)fileInputRef.current.value="";setDate("");setDisplayName("");setDataMode("unknown");setSourceReference("");setError("");setNotice("");if(keyword.trim() && onSelect)void load();else setRecordsState("ready")},[keyword]);
  const formData=()=>{
    const form=new FormData();
    if(file) form.append("file",file);
    form.append("import_type",kind);form.append("keyword",keyword);form.append("marketplace","US");form.append("data_mode",officialKeyword ? "observed" : dataMode);form.append("source_reference",sourceReference.trim());
    if(officialKeyword)form.append("amazon_report",officialReport);
    if(sheet)form.append("sheet_name",sheet);
    if(Object.keys(explicitMapping).length)form.append("column_mapping",JSON.stringify(explicitMapping));
    return form;
  };
  const previewFile=async()=>{
    if(!file){setError("文件：请选择支持的报表文件。");fileInputRef.current?.focus();return}
    if((officialKeyword || dataMode!=="unknown") && !sourceReference.trim()){setError("来源说明：选择实际观测或估算时，此项为必填。");sourceReferenceInputRef.current?.focus();return}
    setError("");setNotice("");setBusy(true);
    try {const data=await apiRequest<Preview>("/api/v1/import/market/preview",{method:"POST",body:formData()});if(keywordRef.current!==keyword)return;setPreview(data);setSheets(data.sheets || []);setMapping(data.mapping || {});setMappingDirty(false);if(!sheet && data.sheets?.length===1)setSheet(data.sheets[0]);}
    catch(e){if(keywordRef.current===keyword)setError(e instanceof Error?e.message:"预览失败")}
    finally{setBusy(false)}
  };
  const commit=async()=>{
    if(!file||!preview){setError("文件：请先选择文件并预览当前映射。");fileInputRef.current?.focus();return}
    if(!date){setError("报告日期：请填写文件对应的日期。");dateInputRef.current?.focus();return}
    if(mappingDirty){setError("字段映射已修改，请重新预览后导入。");return}
    const form=formData();form.append("report_date",new Date(officialKeyword ? `${date}T00:00:00Z` : `${date}T00:00:00`).toISOString());if(displayName.trim())form.append("display_name",displayName.trim());
    setError("");setBusy(true);
    try {const data=await apiRequest<{record:MarketRecord;reused:boolean;message?:string}>("/api/v1/import/market",{method:"POST",body:form});if(keywordRef.current!==keyword)return;onImported?.();if(!onSelect){setNotice(data.reused?"已复用相同文件记录。":"文件已归档。");return}const listed=await load();if(keywordRef.current!==keyword)return;if(!listed){setNotice("文件已导入，但当前关键词的文件列表读取失败；重试读取后再选择指标。");return}setSelected(data.record.import_id);setMetric("");setNotice(data.reused?"已复用相同文件记录；仍需核对来源与指标。":"文件已导入；请选择具体指标并核对来源，导入不等于复核完成。");}
    catch(e){if(keywordRef.current===keyword)setError(e instanceof Error?e.message:"导入失败")}
    finally{setBusy(false)}
  };
  return <section className="rounded-2xl border border-slate-200 bg-white p-5"><h2 className="text-lg font-semibold">{officialKeyword ? "导入 Amazon 官方关键词报告" : "导入美国市场文件"}</h2><p className="mt-2 text-sm text-slate-500">美国站 · {keyword || "未填写关键词"}。{officialKeyword ? "Brand Analytics 支持原始 JSON，也支持含明确周期的 CSV / XLSX。POE 支持含实际搜索词及搜索量的 CSV / XLSX。表格周期可用 YYYY-MM 或起止日期。" : "CSV / XLSX。导入后可选择具体指标；缺少周期时保留为未知。竞品价格须为美元。"}</p>
    {requireMetric && <p className="mt-2 text-xs text-slate-600">此处绑定关键词流量中的需求指标；竞品结构文件用于候选的市场资料核对，不在这里作为需求指标导入。</p>}
    <div className="mt-4 grid gap-3 md:grid-cols-3">{officialKeyword ? <label className="text-xs text-slate-600">Amazon 报表<select className={input} disabled={busy} value={officialReport} onChange={e=>{setOfficialReport(e.target.value);setPreview(null);setMapping({});setExplicitMapping({});setSheet("");setSheets([])}}><option value="search_query_performance">Search Query Performance · 搜索量</option><option value="search_terms">Amazon Search Terms · 头部产品</option><option value="poe">Product Opportunity Explorer · 搜索量</option></select></label> : <label className="text-xs text-slate-600">文件类型<select disabled={busy} className={input} value={kind} onChange={e=>{setKind(e.target.value);setPreview(null);setMapping({});setExplicitMapping({});setSheet("");setSheets([]);setDataMode("unknown");setSourceReference("")}}><option value="traffic_keywords">关键词流量</option>{onSelect && !requireMetric && <option value="competition">竞品</option>}</select></label>}<label className="text-xs text-slate-600">选择文件<input ref={fileInputRef} disabled={busy} type="file" accept={officialKeyword && officialReport !== "poe" ? ".json,.csv,.xlsx" : ".csv,.xlsx"} className={input} onChange={e=>{setFile(e.target.files?.[0]||null);setPreview(null);setMapping({});setExplicitMapping({});setSheet("");setSheets([]);setDataMode("unknown");setSourceReference("")}} /></label><label className="text-xs text-slate-600">{officialKeyword ? "报告的数据截止日" : "报告日期（本地日期）"}<input ref={dateInputRef} disabled={busy} type="date" className={input} value={date} onChange={e=>setDate(e.target.value)}/></label></div>
    <div className="mt-3 grid gap-3 md:grid-cols-2">{!officialKeyword && <label className="text-xs text-slate-600">文件数值的来源方法<select disabled={busy} className={input} value={dataMode} onChange={e=>{setDataMode(e.target.value);setPreview(null)}}><option value="unknown">方法未知</option><option value="observed">源头实际观测</option><option value="estimated">估算或预测</option></select></label>}<label className="text-xs text-slate-600">来源说明<input ref={sourceReferenceInputRef} disabled={busy} className={input} value={sourceReference} onChange={e=>{setSourceReference(e.target.value);setPreview(null)}} placeholder={officialKeyword ? "例如 Seller Central 美国站导出" : "说明数据来源与取得方式"} /></label></div><p className="mt-2 text-xs text-slate-500">来源方法由你声明，系统不会独立核验。第三方估算、预测或方法不明的数据不能标为实际观测；它们仍可导入用于研究。修改来源声明需重新导入形成新版本，并重新绑定候选。</p>
    <label className="mt-3 block text-xs text-slate-600">自定义名称（可选）<input disabled={busy} className={input} value={displayName} onChange={e=>setDisplayName(e.target.value)} placeholder="例如：11 月搜索词研究"/></label>
    {sheets.length>0 && <label className="mt-3 block text-xs text-slate-600">Excel 工作表<select disabled={busy} value={sheet} onChange={e=>{setSheet(e.target.value);setPreview(null);setMapping({});setExplicitMapping({});setMappingDirty(false)}} className={input}><option value="">请选择工作表</option>{sheets.map(s=><option key={s} value={s}>{s}</option>)}</select></label>}
    <button type="button" className="btn-light mt-4" disabled={busy||!keyword} onClick={previewFile}>预览文件</button>
    {preview && <div className="mt-4 space-y-3 rounded-xl bg-slate-50 p-4"><div className="flex flex-wrap items-center gap-4 text-sm"><strong>{preview.sheet_selection_required ? "请选择要导入的 Excel 工作表" : `预览 ${preview.row_count} 行 · 匹配 ${preview.matching_row_count ?? "未知"} 行`}</strong></div><p className="text-xs text-slate-500">{preview.file_format === "json" ? "已按 Amazon 报表结构读取字段。" : "核对字段对应关系。修改后可再次预览，再导入。"}</p>{preview.file_format !== "json" && <div className="grid gap-2 md:grid-cols-3">{(preview.available_fields || Object.keys(mapping).map(key=>({key,label:labels[key] || key,required:false}))).map(({key,label,required})=><label key={key} className="text-xs text-slate-600">{label}{required ? " *" : ""}<select disabled={busy} className={input} value={preview.mapping_conflicts?.[key] && !(key in explicitMapping) ? "" : mapping[key] || ""} onChange={e=>{setMapping({...mapping,[key]:e.target.value});setExplicitMapping({...explicitMapping,[key]:e.target.value});setMappingDirty(true)}}><option value="">{preview.mapping_conflicts?.[key] && !(key in explicitMapping) ? "请选择对应列" : "未映射"}</option>{preview.columns.map(col=><option key={col} value={col}>{col}</option>)}</select></label>)}</div>}<div className="overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr>{preview.columns.slice(0,6).map(c=><th key={c} className="p-2">{c}</th>)}</tr></thead><tbody>{(preview.preview_rows||[]).slice(0,3).map((row,i)=><tr key={i} className="border-t border-slate-200">{preview.columns.slice(0,6).map(c=><td key={c} className="p-2">{String(row[c] ?? "—")}</td>)}</tr>)}</tbody></table></div>{[...(preview.available_metrics || []), ...(preview.asin_metrics || []).slice(0,30)].map(m=><p key={m.metric_id} className="text-xs text-slate-600">{m.asin ? `ASIN ${m.asin} · ` : ""}{metricLabel(m.metric)}：{m.value ?? "未知"} · {sourceTypeLabel(m.source_type)}{m.is_scoring_eligible === false ? "（仅研究）" : ""} · {m.period || "周期未提供"}</p>)}{preview.keyword_top_products?.slice(0, 12).map((row,index)=><p className="text-xs text-slate-600" key={`${row.source_row}:${row.rank}:${index}`}>#{row.rank} · {row.asin} · 点击份额 {(row.click_share * 100).toLocaleString()}%</p>)}{preview.competition_summary && <p className="text-xs text-slate-600">竞品摘要：{sourceTypeLabel(preview.competition_summary.source_type)} · {preview.competition_summary.is_scoring_eligible ? "输入可用于评估" : "仅研究，不能作为正式门禁依据"}</p>}{preview.warnings?.map(w=><p key={w} className="text-xs text-amber-700">{w}</p>)}{mappingDirty && <p className="text-xs text-amber-700">映射已更改，请重新预览后导入。</p>}<button type="button" className="btn-dark" disabled={busy || mappingDirty || Boolean(Object.keys(preview.mapping_conflicts || {}).length) || preview.sheet_selection_required || Boolean(preview.missing_fields?.length) || preview.matching_row_count === 0} onClick={commit}>导入文件</button></div>}
    {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}{notice && <p className="mt-3 text-sm text-emerald-700">{notice}</p>}
    {onSelect && <div className="mt-6 border-t border-slate-100 pt-4"><h3 className="text-sm font-semibold">选择已导入的当前关键词证据</h3>{recordsState === "loading" ? <p role="status" className="mt-2 text-sm text-slate-500">正在读取匹配当前关键词的文件…</p> : recordsState === "error" ? <div className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><p role="alert">文件列表读取失败，不能确认当前关键词已有的资料。</p><button type="button" className="mt-2 underline" onClick={()=>void load()}>重试读取</button></div> : selectableRecords.length === 0 ? <p className="mt-2 text-sm text-slate-500">没有找到 US / “{keyword}” 的{requireMetric ? "关键词流量文件" : "已导入文件"}。可在上方直接导入，或保留未知并继续。</p> : <label className="mt-2 block text-xs text-slate-600">文件<select disabled={selecting} className={input} value={selected} onChange={e=>{setSelected(e.target.value);setMetric("")}}><option value="">请选择文件</option>{selectableRecords.map(r=><option key={r.import_id} value={r.import_id}>{r.display_name} · {r.marketplace} · {r.keyword} · {displayDate(r.report_date)} · {dataModeLabel(r.data_mode)}</option>)}</select></label>}{selectedRecord && <div className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600"><p>来源方法：{dataModeLabel(selectedRecord.data_mode)} · {selectedRecord.source_reference || "来源说明未填写"}</p><p className="mt-1">{selectedRecord.row_count} 行 · 匹配 {selectedRecord.matching_row_count ?? "未知"} 行 · 报告日期 {displayDate(selectedRecord.report_date)}</p>{selectedRecord.competition_summary && <p className="mt-1">完整竞品样本 {selectedRecord.competition_summary.sample_size ?? "未知"} · {selectedRecord.competition_summary.is_scoring_eligible ? "输入可用于评估" : "仅研究"} · 均价 {selectedRecord.competition_summary.avg_price == null ? "未知" : `$${selectedRecord.competition_summary.avg_price}`}</p>}{selectedRecord.warnings?.map(w=><p key={w} className="mt-1 text-amber-700">{w}</p>)}{selectedRecord.raw_download_url && <AuthenticatedLink className="mt-2 inline-block text-amber-800 underline" href={selectedRecord.raw_download_url}>查看原始文件</AuthenticatedLink>}{(selectedRecord.available_metrics || []).length === 0 ? requireMetric ? <p className="mt-3 text-amber-800">此文件没有可选择的数值指标；请选其他文件或继续手工记录。</p> : null : <label className="mt-3 block">具体指标<select disabled={selecting} className={input} value={metric} onChange={e=>setMetric(e.target.value)}><option value="">{requireMetric ? "请选择指标" : "仅选文件，不指定指标"}</option>{(selectedRecord.available_metrics || []).map(m=><option key={m.metric_id} value={m.metric_id}>{metricLabel(m.metric)}：{m.value ?? "未知"} · {sourceTypeLabel(m.source_type)}{m.is_scoring_eligible === false ? "（仅研究）" : ""} {m.unit || ""} · {m.period || "周期未提供"} · 第 {m.source_row ?? "?"} 行</option>)}</select></label>}{requireMetric ? <p className="mt-2 text-xs text-slate-600">选择一个指标后再绑定；未提供的数值、来源方法或周期仍显示为未知。</p> : null}<button type="button" className="btn-dark mt-3 disabled:cursor-not-allowed disabled:opacity-50" disabled={selecting || recordsState !== "ready" || !selectedRecord || (selectedRecord.marketplace!=="US" || normalizeKeyword(selectedRecord.keyword)!==normalizeKeyword(keyword)) || (requireMetric && (!selectedRecord.available_metrics?.length || !metric))} onClick={()=>void chooseRecord()}>{selecting?"处理中…":selectionActionText}</button></div>}</div>}
  </section>;
}
