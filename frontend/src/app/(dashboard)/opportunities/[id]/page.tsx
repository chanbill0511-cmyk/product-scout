"use client";
import { buildOfficialResearchDigest } from "@/lib/officialResearchDigest";
import type { FindingSelection } from "@/components/candidate/CloudReviewReportView";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { journeyToolHref, opportunityLocationHref, opportunityNextHref, resolveOpportunityLocation, type OpportunityLocation } from "@/lib/journeyNavigation";
import { sameOpportunityScope } from "@/lib/opportunityScope";
import { referencePackage } from "@/lib/multiKeywordScreen";
import { resolveOfficialTopicObservedAt } from "@/lib/officialTopicGroups";
import OpportunityChecks from "@/components/candidate/OpportunityChecks";
import OpportunityFollowUp from "@/components/candidate/OpportunityFollowUp";
import OpportunityConcept from "@/components/candidate/OpportunityConcept";
import { opportunitySupplierHref } from "@/lib/journeyNavigation";
import OpportunityProfitScreen from "@/components/candidate/OpportunityProfitScreen";
import OpportunitySourcing from "@/components/candidate/OpportunitySourcing";
import OpportunitySettings from "@/components/candidate/OpportunitySettings";
import OpportunityResearch from "@/components/candidate/OpportunityResearch";
import OpportunityDemand from "@/components/candidate/OpportunityDemand";
import OpportunityDecision from "@/components/candidate/OpportunityDecision";
import OpportunityReferenceWorkspace from "@/components/candidate/OpportunityReferenceWorkspace";
import { OpportunityOfficialReview } from "@/components/candidate/OfficialReviewPanel";
import { useParams, useRouter } from "next/navigation";
import { apiRequest, ApiError } from "@/lib/api";
const id = () => crypto.randomUUID();
const input = "field";
type AttributeDraft = { id: string; key: string; value: string };
export default function OpportunityDetail() {
  const { id: opId } = useParams<{ id: string }>(),
    router = useRouter();
  const [o, setO] = useState<any>(null),
    [tab, setTab] = useState("references"),
    [error, setError] = useState(""),
    [existingProject, setExistingProject] = useState(""),
    [notice, setNotice] = useState(""),
    [pendingAnchor, setPendingAnchor] = useState(""),
    [busy, setBusy] = useState(false),
    [conflict, setConflict] = useState(false);
  const [reuseCandidate, setReuseCandidate] = useState("");
  const [reusePreview, setReusePreview] = useState<any>(null);
  const [reuseError, setReuseError] = useState("");
  const [reuseBusy, setReuseBusy] = useState(false);
  const [reuseReadFailed, setReuseReadFailed] = useState(false);
  const [researchEntry, setResearchEntry] = useState<{ value: string } | null>(null);
  const [reviewAsin, setReviewAsin] = useState("");
  const [reviewKickoff, setReviewKickoff] = useState(0);
  const [comparableRefIds, setComparableRefIds] = useState<string[]>([]);
  const rev = useRef(0);
  const routeOpRef=useRef(opId);routeOpRef.current=opId;
  const locationOwner=useRef("");
  const opportunityRef=useRef<any>(null);
  const selectionRef=useRef({version:"",match:""});
  const editorRef=useRef({concept:"",version:""});
  const topicScope = useRef<any>(null);
  const reusePreviewRequestIdentity = useRef("");
  const confirmInFlight = useRef(false);
  const pendingReuseRequest = useRef<any>(null);
  const pending = useRef<Record<string, string>>({});
  const invalidateReusePreview = () => {
    reusePreviewRequestIdentity.current = "";
    setReusePreview(null);
    setReuseError("");
    if (!confirmInFlight.current) setReuseBusy(false);
  };
  const [capture, setCapture] = useState<{
    kind: "CAPTURE";
    capture_task_id: string;
    offer_id: string;
    detail_task_id?: string;
  } | null>(null);
  const [asin, setAsin] = useState(""),
    [role, setRole] = useState("direct"),
    [refIds, setRefIds] = useState<string[]>([]),
    [topicSelections, setTopicSelections] = useState<any[]>([]),
    [cloudSelections, setCloudSelections] = useState<FindingSelection[]>([]),
    [name, setName] = useState(""),
    [diff, setDiff] = useState(""),
    [variant, setVariant] = useState(""),
    [attributes, setAttributes] = useState<AttributeDraft[]>([]),
    [unit, setUnit] = useState(""),
    [pieces, setPieces] = useState("1"),
    [targetPrice, setTargetPrice] = useState(""),
    [concept, setConcept] = useState(""),
    [conceptBaseVersion,setConceptBaseVersion] = useState(""),
    [conceptMode, setConceptMode] = useState<"new" | "copy" | "version">("new"),
    [conceptError, setConceptError] = useState(""),
    [version, setVersion] = useState(""),
    [url, setUrl] = useState(""),
    [supplier, setSupplier] = useState(""),
    [match, setMatch] = useState(""),
    [reason, setReason] = useState(""),
    [price, setPrice] = useState(""),
    [currency, setCurrency] = useState(""),
    [moq, setMoq] = useState(""),
    [date, setDate] = useState(""),
    [reference, setReference] = useState(""),
    [minQty, setMinQty] = useState(""),
    [maxQty, setMaxQty] = useState(""),
    [lead, setLead] = useState(""),
    [confirmed, setConfirmed] = useState(false),
    [quote, setQuote] = useState(""),
    [primary, setPrimary] = useState("");
  selectionRef.current={version,match};
  editorRef.current={concept,version:conceptBaseVersion};
  const base = `/api/v1/opportunities/${opId}`;
  const restoreLocation = (value:any) => {
    const query=new URLSearchParams(window.location.search);
    const anchor=query.get("anchor");
    const review = (query.get("review_asin") || "").toUpperCase();
    const validReview = (value.references || []).some((ref: any) => ref.asin === review && ref.role !== "excluded" && sameOpportunityScope(ref.scope, value.research_scope));
    setReviewAsin(validReview ? review : "");
    setReviewKickoff(0);
    setPendingAnchor((["opportunity-settings","opportunity-references","opportunity-demand","opportunity-concepts","opportunity-sourcing","opportunity-candidate","opportunity-research"].includes(anchor || "") || anchor === "opportunity-feedback" && validReview) ? anchor || "" : "");
    const entry = query.get("decision_research");
    setResearchEntry(entry ? { value: entry } : null);
    const resolved=resolveOpportunityLocation(value,query);
    const location=resolved.location;
    if(editorRef.current.concept!==(location.concept || "") || editorRef.current.version!==(location.conceptVersion || "")){
      const saved=(value.concepts || []).find((item:any)=>item.concept_id===location.concept)?.versions?.find((item:any)=>item.version_id===location.conceptVersion);
      setConcept(location.concept || "");setConceptBaseVersion(location.conceptVersion || "");setConceptMode(saved ? "version" : "new");setConceptError("");
      setName(saved?.name || "");setDiff(saved?.differentiation || "");setVariant(saved?.variant?.name || "");
      setAttributes(Object.entries(saved?.variant?.attributes || {}).map(([key,value])=>({id:id(),key,value:String(value)})));
      setUnit(saved?.sales_unit?.label || "");setPieces(String(saved?.sales_unit?.units_per_sale ?? 1));setTargetPrice(saved?.target_price_usd==null ? "" : String(saved.target_price_usd));
      setRefIds(saved?.reference_ids || []);setTopicSelections((saved?.topic_evidence || []).map((item:any)=>item.selection));
      setCloudSelections(saved?.scope && sameOpportunityScope(saved.scope, value.research_scope) ? saved.cloud_review_evidence || [] : []);
      setComparableRefIds(saved?.comparable_reference_ids || []);
    }
    if(selectionRef.current.version!==location.version || selectionRef.current.match!==location.match){
      setPrice("");setCurrency("");setMoq("");setDate("");setReference("");setMinQty("");setMaxQty("");setLead("");setReason("");setConfirmed(false);
      setSupplier((value.sourcing_matches || []).find((item:any)=>item.match_id===location.match)?.supplier_name || "");
    }
    invalidateReusePreview();setTab(location.workspace);setVersion(location.version);setMatch(location.match);setQuote(location.quote);setPrimary(location.primary);
    const task=query.get("capture_task_id"),offer=query.get("offer_id"),detail=query.get("detail_task_id");
    setCapture(task && offer ? {kind:"CAPTURE",capture_task_id:task,offer_id:offer,...(detail ? {detail_task_id:detail} : {})} : null);setUrl(query.get("offer_url") || "");
    if(resolved.invalid.length)setNotice(`链接中的${resolved.invalid.join("、")}已过期或不属于当前机会，已清除，请重新选择。`);
    locationOwner.current=opId;
    window.history.replaceState(window.history.state,"",opportunityLocationHref(opId,location,query.toString()));
  };
  const showReviews = (asin: string, kickoff = true) => {
    setReviewAsin(asin);
    setReviewKickoff(asin && kickoff ? 1 : 0);
    const current = new URL(window.location.href);
    if (asin) current.searchParams.set("review_asin", asin);
    else {
      current.searchParams.delete("review_asin");
      if (current.searchParams.get("anchor") === "opportunity-feedback") current.searchParams.delete("anchor");
    }
    window.history.replaceState(window.history.state, "", current.pathname + current.search);
  };
  const apply = (x: any) => {
    if(x?.opportunity_id!==routeOpRef.current || (opportunityRef.current?.opportunity_id===x.opportunity_id && x.revision<rev.current))return;
    opportunityRef.current=x;
    if (topicScope.current && !sameOpportunityScope(topicScope.current, x.research_scope)) {
      setTopicSelections([]);
      setCloudSelections([]);
      setComparableRefIds([]);
      setConceptError("研究范围已变化，已清除草稿中的官方主题引用；请重新核对当前范围的研究依据。");
    }
    if (x.revision !== rev.current) invalidateReusePreview();
    topicScope.current = x.research_scope;
    rev.current = x.revision;
    setO(x);
  };
  const load = async () => {
    const x = await apiRequest<{ opportunity: any }>(base);
    if(routeOpRef.current!==opId)return;
    apply(x.opportunity);
    if(locationOwner.current!==opId)restoreLocation(x.opportunity);
  };
  const retryReuseOpportunityRead = async () => {
    setReuseReadFailed(false);
    setReuseError("");
    try {
      await load();
      setReuseError("机会已重新读取；请核对当前选择并重新预览。");
    } catch (e) {
      setReuseReadFailed(true);
      setReuseError(e instanceof Error ? `最新机会读取失败：${e.message}` : "最新机会读取失败；请重试读取。");
    }
  };
  useEffect(() => {
    locationOwner.current="";opportunityRef.current=null;rev.current=0;topicScope.current=null;pendingReuseRequest.current=null;
    setO(null);setError("");setNotice("");setConflict(false);setBusy(false);setReviewAsin("");invalidateReusePreview();
    setExistingProject("");setReuseCandidate("");setConceptError("");
    setVersion("");setMatch("");setQuote("");setPrimary("");setSupplier("");setPrice("");setCurrency("");setMoq("");setDate("");setReference("");setMinQty("");setMaxQty("");setLead("");setReason("");setConfirmed(false);
    setRefIds([]);setComparableRefIds([]);setTopicSelections([]);setCloudSelections([]);setConcept("");setConceptBaseVersion("");setConceptMode("new");setName("");setDiff("");setVariant("");setAttributes([]);setUnit("");setPieces("1");setTargetPrice("");
    load().catch(() => {if(routeOpRef.current===opId)setError("机会资料读取失败");});
    const onPop=()=>{if(opportunityRef.current?.opportunity_id===opId)restoreLocation(opportunityRef.current);};
    window.addEventListener("popstate",onPop);
    return()=>window.removeEventListener("popstate",onPop);
  }, [base]);
  useEffect(() => {
    if (!pendingAnchor || !o || tab !== new URLSearchParams(window.location.search).get("workspace")) return;
    const frame = window.requestAnimationFrame(() => {
      const target = document.getElementById(pendingAnchor);
      if (target) {
        let parent: HTMLElement | null = target;
        while (parent) { if (parent instanceof HTMLDetailsElement) parent.open = true; parent = parent.parentElement; }
        target.scrollIntoView({ behavior: "smooth", block: "start" });
        target.focus({ preventScroll: true });
      } else setNotice("链接中的操作位置已变化，请在当前工作区核对。");
      setPendingAnchor("");
    });
    return () => window.cancelAnimationFrame(frame);
  }, [pendingAnchor, o, tab]);
  useEffect(()=>{
    if(!o || o.opportunity_id!==opId || locationOwner.current!==opId)return;
    const proposed:OpportunityLocation={workspace:tab as OpportunityLocation["workspace"],version,match,quote,primary,concept:conceptMode==="version" ? concept : "",conceptVersion:conceptMode==="version" ? conceptBaseVersion : ""};
    const query=new URLSearchParams(opportunityLocationHref(opId,proposed).split("?")[1]);
    const resolved=resolveOpportunityLocation(o,query);
    if(resolved.invalid.length){
      setVersion(resolved.location.version);setMatch(resolved.location.match);setQuote(resolved.location.quote);setPrimary(resolved.location.primary);invalidateReusePreview();
      setNotice(`当前${resolved.invalid.join("、")}已失效，已保留历史并清除当前选择，请重新核对。`);
    }
    const href=opportunityLocationHref(opId,resolved.location,window.location.search);
    if(window.location.pathname+window.location.search===href)return;
    const currentWorkspace=new URLSearchParams(window.location.search).get("workspace");
    if(currentWorkspace && currentWorkspace!==resolved.location.workspace)window.history.pushState(window.history.state,"",href);
    else window.history.replaceState(window.history.state,"",href);
  },[o,opId,tab,version,match,quote,primary,concept,conceptBaseVersion,conceptMode]);
  const write = async (path: string, body: any, method = "POST") => {
    if (conflict || busy || reuseBusy) return null;
    const operationOwner=opId;
    setBusy(true);
    setError("");
    setExistingProject("");
    setNotice("");
    try {
      const key = JSON.stringify({ path, body, method });
      if (method === "POST" && !pending.current[key])
        pending.current[key] = id();
      const x = await apiRequest<any>(base + path, {
        method,
        headers: { "If-Match": `\"${rev.current}\"` },
        body: JSON.stringify(
          method === "POST"
            ? { request_id: pending.current[key], ...body }
            : body,
        ),
      });
      if(routeOpRef.current!==operationOwner)return null;
      delete pending.current[key];
      if (x.opportunity) apply(x.opportunity);
      return x;
    } catch (e) {
      if(routeOpRef.current!==operationOwner)return null;
      const detail = e instanceof ApiError ? (e.detail as any)?.detail : null;
      if (
        e instanceof ApiError &&
        e.status === 409 &&
        detail?.code === "REVISION_CONFLICT"
      ) {
        setConflict(true);
        try {
          await load();
        } catch {}
        setError("资料已更新。输入已保留，请核对最新资料后再重试。");
      } else if (detail?.code === "CANDIDATE_SOURCE_CONFLICT") {
        setExistingProject(detail.project_id || "");
        setReuseCandidate(detail.project_id || "");
        invalidateReusePreview();
        setError("该商品规格已有候选。");
      } else
        setError(
          typeof detail?.message === "string"
            ? detail.message
            : typeof detail === "string"
              ? detail
              : e instanceof ApiError && e.status >= 500
                ? "服务暂时不可用；输入已保留，可稍后用相同内容重试。"
                : e instanceof ApiError && typeof (e.detail as any)?.error?.details?.[0]?.msg === "string"
                  ? (e.detail as any).error.details[0].msg.replace(/^Value error, /, "")
                  : "保存未完成，请检查填写内容。",
        );
      return null;
    } finally {
      if(routeOpRef.current===operationOwner)setBusy(false);
    }
  };
  if (!o) return <main className="p-10">{error || "加载中…"}</main>;
  const refs = o.references || [],
    concepts = o.concepts || [],
    matches = o.sourcing_matches || [];
  const catalogSnapshotIds = new Set((o.research_results || []).filter((item: any) => item.operation === "catalog_search").map((item: any) => item.snapshot_id));
  const historicalReferences = refs.filter((item: any) => item.source_type === "OBSERVED" && catalogSnapshotIds.has(item.research_result_id) &&
    item.role !== "excluded" && !sameOpportunityScope(item.scope, o.research_scope));
  const versions = concepts.flatMap((c: any) =>
    c.versions.map((v: any) => ({
      ...v,
      current: c.current_version_id === v.version_id,
    })),
  );
  const currentVersions = versions.filter((v: any) => v.current && sameOpportunityScope(v.scope, o.research_scope));
  const selected = currentVersions.find((v: any) => v.version_id === version);
  const screeningVersion = selected ?? (currentVersions.length === 1 ? currentVersions[0] : undefined);
  const screeningKey = screeningVersion?.version_id || "draft";
  const matchObj = matches.find((m: any) => m.match_id === match);
  const conversions: any[] = o.conversions || [];
  const unavailableCandidates = new Set<string>(o.unavailable_candidate_ids || []);
  const existingCandidates = Array.from(new Map<string, any>(
    conversions.filter((item) => !unavailableCandidates.has(item.project_id)).map((item) => [String(item.project_id), item]),
  ).values());
  const conversionDisplay = (item: any) => {
    const savedVersion = versions.find((entry: any) => entry.version_id === item.concept_version_id);
    const savedMatch = matches.find((entry: any) => entry.match_id === item.match_id);
    const savedQuote = (savedMatch?.quotes || []).find((entry: any) => entry.quote_id === item.quote_id);
    const label = [
      savedVersion?.name || "方案原件未找到",
      `1688 ${savedMatch?.offer_id || "商品未记录"}`,
      savedQuote?.supplier_name || "供应商未记录",
      savedVersion?.variant?.name || "规格未记录",
      savedVersion?.sales_unit ? `${savedVersion.sales_unit.label}（${savedVersion.sales_unit.units_per_sale}件）` : "销售单位未记录",
      `方案 v${savedVersion?.version ?? "未知"}`,
    ].join(" · ");
    const quoteLabel = savedQuote
      ? `${savedQuote.quote_currency || "币种未知"} ${savedQuote.quoted_price ?? "未知"} · MOQ ${savedQuote.moq ?? "未知"} · 数量档 ${savedQuote.quantity_min ?? "不限"}–${savedQuote.quantity_max ?? "不限"} · 报价 v${savedQuote.quote_version ?? "未知"}`
      : "该次未选择报价";
    const timestamp = Date.parse(item.created_at || "");
    return { label, quoteLabel, recordedAt: Number.isFinite(timestamp) ? new Date(timestamp).toLocaleString("zh-CN") : "关联时间未记录" };
  };
  const toolReference = refs.find((item: any) => item.reference_id === primary && item.role !== "excluded" && sameOpportunityScope(item.scope, o.research_scope)) || (() => {
    const selectedRefs = refs.filter((item: any) => refIds.includes(item.reference_id) && item.role !== "excluded" && sameOpportunityScope(item.scope, o.research_scope));
    return selectedRefs.length === 1 ? selectedRefs[0] : null;
  })();
  const screenReference = toolReference || refs.find((item: any) => item.role === "direct" && sameOpportunityScope(item.scope, o.research_scope));
  const screenQuote = (o.demand_evidence || []).filter((item: any) => item.amazon_badge?.asin === screenReference?.asin &&
    item.amazon_badge?.regular_price_usd != null && sameOpportunityScope(item.scope, o.research_scope) &&
    Date.now() - Date.parse(item.captured_at) <= 30 * 86_400_000)
    .sort((a: any, b: any) => Date.parse(b.captured_at) - Date.parse(a.captured_at))[0]?.amazon_badge.regular_price_usd;
  const currentOpportunityReturnTo = () => opportunityLocationHref(opId, {
    workspace: tab as OpportunityLocation["workspace"], version, match, quote, primary,
    concept: conceptMode === "version" ? concept : "",
    conceptVersion: conceptMode === "version" ? conceptBaseVersion : "",
  }, typeof window === "undefined" ? "" : window.location.search);
  const opportunityToolHref = (path: string, conceptVersionId?: string) => journeyToolHref(path, {
    opportunityId: opId, keyword: o.keyword, ...(toolReference?.asin ? { asin: toolReference.asin } : {}),
    ...(conceptVersionId ? { conceptVersionId } : {}), returnTo: currentOpportunityReturnTo(),
  });
  const openOpportunityNextStep = (step?: string, snapshotId?: string) => {
    const next = new URL(opportunityNextHref(o, "", step), window.location.origin);
    const target = new URL(currentOpportunityReturnTo(), window.location.origin);
    target.searchParams.set("workspace", next.searchParams.get("workspace") || "references");
    target.searchParams.delete("anchor");
    target.searchParams.delete("decision_research");
    const anchor = next.searchParams.get("anchor");
    const research = next.searchParams.get("decision_research");
    if (anchor) target.searchParams.set("anchor", anchor);
    if (research) target.searchParams.set("decision_research", snapshotId || research);
    window.history.pushState(window.history.state, "", target.pathname + target.search);
    restoreLocation(o);
  };
  const currentSelection = () => ({
    concept_version_id: version,
    match_id: match || null,
    quote_id: quote || null,
    primary_reference_id: primary || null,
  });
  const reuseIdentity = (candidateId: string) => JSON.stringify({ candidate_id: candidateId, ...currentSelection(), opportunity_revision: rev.current });
  const quoteOptionLabel = (item: any) => {
    const quantity = item.quantity_min == null && item.quantity_max == null ? "数量档未知" : `数量档 ${item.quantity_min ?? "不限"}–${item.quantity_max ?? "不限"}`;
    const dateLabel = item.quoted_at ? new Date(item.quoted_at).toLocaleDateString("zh-CN") : "日期未知";
    const salesUnit = item.quote_sales_unit?.label ? ` · ${item.quote_sales_unit.label}（${item.quote_sales_unit.units_per_sale ?? "件数未知"}件）` : " · 销售单位未核对";
    return `${item.quote_currency || "币种未知"} ${item.quoted_price ?? "未知"} · MOQ ${item.moq ?? "未知"} · ${quantity} · ${dateLabel} · v${item.quote_version ?? "未知"} · ${item.match_confirmed ? "已核对" : "待核对"}${salesUnit}`;
  };
  const previewCandidateReuse = async () => {
    if (!reuseCandidate || !selected || !match) return;
    if (pendingReuseRequest.current) {
      setReuseError("上次候选关联提交仍待确认；请先重试该固定请求，不要创建新的预览请求。");
      return;
    }
    const candidateId = reuseCandidate;
    const selection = currentSelection();
    const opportunityRevision = rev.current;
    const inputIdentity = JSON.stringify({ candidate_id: candidateId, ...selection, opportunity_revision: opportunityRevision });
    reusePreviewRequestIdentity.current = inputIdentity;
    setReuseError("");
    setReuseReadFailed(false);
    setReusePreview(null);
    setReuseBusy(true);
    try {
      const response = await apiRequest<any>(`${base}/candidates/reuse-preview`, {
        method: "POST",
        headers: { "If-Match": `\"${opportunityRevision}\"` },
        body: JSON.stringify({ candidate_id: candidateId, ...selection }),
      });
      if (reusePreviewRequestIdentity.current !== inputIdentity || rev.current !== opportunityRevision || reuseIdentity(candidateId) !== inputIdentity) return;
      setReusePreview({ ...response, candidate_id: candidateId, input_identity: inputIdentity });
    } catch (e) {
      if (reusePreviewRequestIdentity.current !== inputIdentity) return;
      const detail = e instanceof ApiError ? (e.detail as any)?.detail : null;
      if (e instanceof ApiError && e.status === 409 && detail?.code === "REVISION_CONFLICT") {
        invalidateReusePreview();
        let loaded = false;
        try { await load(); loaded = true; } catch {}
        setReuseReadFailed(!loaded);
        setReuseError(loaded ? "机会版本已变化；已重新读取机会，请核对当前选择后重新预览。没有自动确认任何变更。" : "机会版本已变化，但最新机会读取失败；请重试读取。没有自动确认任何变更。");
      } else setReuseError(detail?.message || (e instanceof Error ? e.message : "候选变更预览失败，请重新读取机会后重试。"));
    } finally {
      if (reusePreviewRequestIdentity.current === inputIdentity) setReuseBusy(false);
    }
  };
  const confirmCandidateReuse = async () => {
    if (confirmInFlight.current) return;
    const operationOwner=opId;
    const frozenRetry = pendingReuseRequest.current;
    const preview = reusePreview || frozenRetry?.preview;
    if (!preview || (!frozenRetry && (preview.candidate_id !== reuseCandidate || preview.input_identity !== reuseIdentity(preview.candidate_id) || preview.opportunity_revision !== rev.current))) {
      setReuseError("预览已过期；请重新预览当前方案、货源、报价和参考商品。");
      return;
    }
    const frozenSelection = frozenRetry?.body ? { concept_version_id: frozenRetry.body.concept_version_id, match_id: frozenRetry.body.match_id, quote_id: frozenRetry.body.quote_id, primary_reference_id: frozenRetry.body.primary_reference_id } : currentSelection();
    const requestIdentity = JSON.stringify({candidate_id:preview.candidate_id,candidate_revision:preview.candidate_revision,preview_token:preview.preview_token,selection:frozenSelection,opportunity_revision:preview.opportunity_revision});
    const pendingRequest = frozenRetry?.identity === requestIdentity ? frozenRetry : {
      identity: requestIdentity,
      request_id: id(),
      preview,
      body: { candidate_id: preview.candidate_id, ...frozenSelection, candidate_revision: preview.candidate_revision, preview_token: preview.preview_token },
    };
    pendingReuseRequest.current = pendingRequest;
    confirmInFlight.current = true;
    setReuseError("");
    setReuseBusy(true);
    try {
      const response = await apiRequest<any>(`${base}/candidates/reuse`, {
        method: "POST",
        headers: { "If-Match": `\"${preview.opportunity_revision}\"` },
        body: JSON.stringify({ ...pendingRequest.body, request_id: pendingRequest.request_id }),
      });
      if(routeOpRef.current!==operationOwner)return;
      if (response.selection_current === false) {
        pendingReuseRequest.current = null;
        invalidateReusePreview();
        setReuseError("历史请求曾提交，但当前候选来源后来已变化；本次没有再次应用，请重新读取并预览。");
        return;
      }
      pendingReuseRequest.current = null;
      if (response.opportunity) apply(response.opportunity);
      if (response.project?.project_id) router.push(`/candidates/${response.project.project_id}`);
    } catch (e) {
      if(routeOpRef.current!==operationOwner)return;
      const detail = e instanceof ApiError ? (e.detail as any)?.detail : null;
      const conflict = e instanceof ApiError && e.status === 409;
      const revisionConflict = conflict && detail?.code === "REVISION_CONFLICT";
      if (conflict) {
        pendingReuseRequest.current = null;
        invalidateReusePreview();
        if (revisionConflict) {
          let loaded = false;
          try { await load(); loaded = true; } catch {}
          setReuseReadFailed(!loaded);
          setReuseError(loaded ? "机会或候选版本已变化；已重新读取机会，请核对当前选择后重新预览。没有自动确认任何变更。" : "机会或候选版本已变化，但最新机会读取失败；请重试读取。没有自动确认任何变更。");
        } else {
          setReuseError(detail?.code === "REUSE_SELECTION_NEEDS_REVIEW" ? "历史请求不再是当前关联；本次没有再次应用，请刷新并重新预览。" : detail?.message || "候选或机会已更新，旧预览已作废；请重新预览后确认。");
        }
      } else if (e instanceof ApiError && e.status < 500) {
        pendingReuseRequest.current = null;
        setReuseError(detail?.message || e.message || "候选复核未完成；核对后可重新预览。");
      } else {
        setReuseError("提交结果暂未确认。请按重试再次提交；系统会沿用同一请求编号与冻结选择核对结果。");
      }
    } finally {
      confirmInFlight.current = false;
      setReuseBusy(false);
    }
  };
  const resetQuoteDraft = () => {
    setPrice("");
    setCurrency("");
    setMoq("");
    setDate("");
    setReference("");
    setMinQty("");
    setMaxQty("");
    setLead("");
    setReason("");
    setConfirmed(false);
    setQuote("");
    setPrimary("");
  };
  const fillDetailObservation = (source: any) => {
    const detail = source?.source_evidence?.detail_observation;
    if (!detail) return;
    const date = new Date(detail.observed_at);
    const localDate = Number.isFinite(date.getTime()) ? [
      date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0"),
    ].join("-") : "";
    setSupplier(source.supplier_name || detail.supplier_name || "");
    setPrice(detail.tiers?.length === 1 && detail.price != null ? String(detail.price) : "");
    setMoq(detail.moq == null ? "" : String(detail.moq));
    setCurrency(detail.tiers?.length === 1 ? detail.currency || "" : "");
    setDate(localDate);
    setMinQty(""); setMaxQty(""); setLead("");
    setReference(`1688 商品详情 ${source.offer_url} · 采集 ${detail.task_id} · ${detail.observed_at}`);
    setReason("商品详情观测，待核对所选 SKU、数量档和包装。");
    setConfirmed(false);
  };
  const selectMatch = (matchId: string, added?: any) => {
    invalidateReusePreview();
    resetQuoteDraft();
    setMatch(matchId);
    const current = added ?? matches.find((item: any) => item.match_id === matchId);
    setSupplier(current?.supplier_name || "");
    if (added) fillDetailObservation(added);
  };
  const selectVersion = (versionId: string) => {
    invalidateReusePreview();
    resetQuoteDraft();
    setVersion(versionId);
    setMatch("");
    setSupplier("");
  };
  const clearConceptDraft = () => {
    invalidateReusePreview();
    setConcept("");
    setConceptBaseVersion("");
    setConceptMode("new");
    setConceptError("");
    setName("");
    setDiff("");
    setVariant("");
    setAttributes([]);
    setUnit("");
    setPieces("1");
    setTargetPrice("");
    setRefIds([]);
    setComparableRefIds([]);
    setTopicSelections([]);
    setCloudSelections([]);
  };
  const selectConcept = (conceptId: string) => {
    if (!conceptId) { clearConceptDraft(); return; }
    invalidateReusePreview();
    const existing = concepts.find((item: any) => item.concept_id === conceptId);
    const current = existing?.versions?.find((item: any) => item.version_id === existing.current_version_id);
    if (!current) return;
    setConcept(conceptId);
    setConceptBaseVersion(current.version_id);
    setConceptMode("version");
    setConceptError("");
    setName(current.name);
    setDiff(current.differentiation);
    setVariant(current.variant.name);
    setAttributes(Object.entries(current.variant.attributes || {}).map(([key, value]) => ({ id: id(), key, value: String(value) })));
    setUnit(current.sales_unit.label);
    setPieces(String(current.sales_unit.units_per_sale));
    setTargetPrice(current.target_price_usd == null ? "" : String(current.target_price_usd));
    setRefIds(current.reference_ids || []);
    if (sameOpportunityScope(current.scope, o?.research_scope)) {
      setComparableRefIds(current.comparable_reference_ids || []);
      setCloudSelections(current.cloud_review_evidence || []);
      setTopicSelections(Array.isArray(current.topic_evidence) ? current.topic_evidence.map((item: any) => item.selection) : current.topic_selections || []);
    } else {
      setComparableRefIds([]);
      setTopicSelections([]);
      setCloudSelections([]);
      setConceptError("此方案版本来自旧研究范围。主题引用已清空；新版本保存前请重新选择当前范围的研究依据。");
    }
  };
  const addTopicSelection = (selection: any, hypothesis?: string) => {
    if (!selection?.snapshot_id || !selection?.component_key || !Number.isInteger(selection.index) || selection.index < 0) return;
    const asin = String(selection.component_key).startsWith("reference_") ? String(selection.component_key).slice("reference_".length) : "";
    const reference = refs.find((item: any) => item.asin === asin && item.role !== "excluded" && refIds.includes(item.reference_id));
    if (!reference) {
      setConceptError("请先在参考商品步骤勾选该 ASIN 为当前方案参考，再加入它的主题。");
      return;
    }
    const source = (o?.research_results || []).find((item: any) => item.snapshot_id === selection.snapshot_id && item.operation === "reference_enrichment");
    if (!source || !sameOpportunityScope(source.scope, o?.research_scope)) {
      setConceptError("该主题不属于当前已归档的研究范围；请刷新研究结果后重新选择。");
      return;
    }
    setTopicSelections((items) => items.some((item) => sameTopicSelection(item, selection)) ? items : [...items, selection]);
    const draft = hypothesis?.trim();
    if (draft) {
      const line = `待验证：${draft}`;
      if (!diff.includes(line) && diff.trim().length + line.length + 1 <= 3000) {
        setDiff((current) => current.includes(line) ? current : [current.trim(), line].filter(Boolean).join("\n"));
      } else if (!diff.includes(line)) {
        setNotice("主题已加入草稿。差异化说明已接近字数上限，可整理后补充核验动作。");
        return;
      }
    }
    setNotice("主题已加入方案草稿；保存方案版本后才会归档。");
  };
  const adoptCloudFinding = (item: FindingSelection) => {
    const reference = refs.find((ref: any) => ref.asin === item.asin && ref.role !== "excluded" && sameOpportunityScope(ref.scope, o?.research_scope));
    if (!reference) {
      setConceptError("此评论报告的参考商品需要在当前研究范围有效。");
      return;
    }
    if (cloudSelections.some(value => value.report_id === item.report_id && value.finding_id === item.finding_id)) return;
    if (cloudSelections.length >= 30) {
      setNotice("评论研究引用已达 30 条，请先整理方案草稿。");
      return;
    }
    setRefIds(items => [...new Set([...items, reference.reference_id])]);
    setCloudSelections(items => [...items, item]);
    setNotice("评论洞察已加入产品方案草稿，保存方案版本后会归档出处。");
  };
  const removeTopicSelection = (selection: any) => setTopicSelections((items) => items.filter((item) => !sameTopicSelection(item, selection)));
  const saveConcept = async () => {
    setConceptError("");
    if(concept && concepts.find((item:any)=>item.concept_id===concept)?.current_version_id!==conceptBaseVersion){setConceptError("已保存方案版本已变化；请重新选择最新方案核对，或明确复制当前内容为新方案。");return;}
    if (cloudSelections.some(item => !refs.some((ref: any) => ref.asin === item.asin && refIds.includes(ref.reference_id)
      && ref.role !== "excluded" && sameOpportunityScope(ref.scope, o?.research_scope)))) {
      setConceptError("请恢复评论洞察对应的方案参考商品，或从草稿移除此条洞察。");
      return;
    }
    const unselectedTopic = topicSelections.find((selection: any) => {
      const asin = String(selection.component_key || "").startsWith("reference_") ? String(selection.component_key).slice("reference_".length) : "";
      return !refs.some((item: any) => item.asin === asin && item.role !== "excluded" && refIds.includes(item.reference_id));
    });
    if (unselectedTopic) {
      setConceptError("有主题来源 ASIN 未纳入当前方案参考；请重新勾选，或从草稿中移除该主题。");
      return;
    }
    const units = Number(pieces);
    if (!Number.isInteger(units) || units < 1 || units > 100000) {
      setConceptError("每销售单位件数须为 1 到 100000 的整数。");
      return;
    }
    const price = targetPrice.trim() === "" ? null : Number(targetPrice);
    if (price !== null && (!Number.isFinite(price) || price < 0 || price > 1e7)) {
      setConceptError("目标售价须为 0 到 10000000 美元；未知时留空。");
      return;
    }
    const attributeValues: Record<string, string> = Object.create(null);
    const seen = new Set<string>();
    if (attributes.length > 16) {
      setConceptError("规格属性最多填写 16 项。");
      return;
    }
    for (const row of attributes) {
      const normalized = row.key.toLowerCase().trim().replace(/\s+/g, " ");
      if (!normalized || !row.value.trim() || row.key.length > 80 || row.value.length > 200 || seen.has(normalized)) {
        setConceptError("规格属性须填写唯一名称和值；名称最多 80 字，值最多 200 字。");
        return;
      }
      seen.add(normalized);
      attributeValues[row.key] = row.value;
    }
    const x = await write(
      concept ? `/concepts/${concept}/versions` : "/concepts",
      {
        name,
        differentiation: diff,
        reference_ids: refIds,
        comparable_reference_ids: comparableRefIds.filter((referenceId) => refIds.includes(referenceId) && refs.some((item: any) => item.reference_id === referenceId && item.role === "direct" && sameOpportunityScope(item.scope, o.research_scope))),
        topic_selections: topicSelections,
        cloud_review_selections: cloudSelections.map(({ report_id, finding_id }) => ({ report_id, finding_id })),
        variant: { name: variant, attributes: attributeValues },
        sales_unit: { label: unit, units_per_sale: units },
        target_price_usd: price,
      },
    );
    if (x) {
      const saved = x.opportunity?.concepts?.find((item: any) => item.versions?.some((v: any) => v.version_id === x.entity_id));
      if (saved) {
        setConcept(saved.concept_id);
        setConceptBaseVersion(x.entity_id);
        setConceptMode("version");
      }
      selectVersion(x.entity_id || "");
      setNotice("方案版本已保存");
    }
  };
  const readingReview = tab === "references" && !!reviewAsin && refs.some((ref: any) =>
    ref.asin === reviewAsin && ref.role !== "excluded" && sameOpportunityScope(ref.scope, o.research_scope));
  return (
    <main className="app-page mx-auto max-w-[1440px]">
      <p className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
        <Link href="/opportunities" className="text-primary-700">市场机会</Link><span aria-hidden="true">/</span><span>美国站</span>
        <span>· {o.status === "archived" ? "已归档" : o.status === "watch" ? "观察中" : "进行中"}</span>
        {readingReview && <span>· {o.presentation?.name_zh || o.keyword}</span>}
      </p>
      <div hidden={readingReview}>
      <div className="mt-2 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="mt-1 break-words text-3xl font-semibold">{o.presentation?.name_zh || o.keyword}</h1>
          {o.presentation?.name_zh && o.presentation.name_zh !== o.keyword && <p className="text-sm text-slate-600">{o.keyword}</p>}
        </div>
        {!o.decision_analysis && <button type="button" className="text-sm text-blue-700 underline underline-offset-4" onClick={() => openOpportunityNextStep()}>
          {o.readiness?.next_action || "继续研究"} →
        </button>}
      </div>
      {!!o.evidence_review?.length && <details open className="my-4 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
        <summary className="cursor-pointer font-medium">历史资料待复核 · {o.evidence_review.length} 项</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5">{o.evidence_review.map((finding: {message:string;record_id:string}, index:number) =>
          <li key={index}>{finding.message} <span className="text-xs text-amber-800">记录 {finding.record_id?.slice(0,10)}</span></li>)}</ul>
        <p className="mt-2">保留原始记录。请在对应步骤核对商品、补录需求或添加新报价。</p>
      </details>}
      {o.decision_analysis && <OpportunityDecision decision={o.decision_analysis} onNext={openOpportunityNextStep} />}
      {o.decision_analysis && <OpportunityChecks value={o} />}
      {o.follow_up && <OpportunityFollowUp key={opId} value={o.follow_up} history={o.decision_history || []}
        busy={busy || reuseBusy || conflict} save={async data=>Boolean(await write("/follow-up", data))}/>}
      {o.recommendation_reason && <section aria-label="推荐理由" className="mt-3 rounded-lg border border-slate-200 px-4 py-3">
        <h2 className="text-sm font-semibold">推荐理由</h2>
        <p className="mt-1 whitespace-pre-wrap break-words text-sm text-slate-700">{o.recommendation_reason}</p>
      </section>}
      {(tab === "references" || tab === "concepts") && <OpportunityProfitScreen
        key={`${opId}:${o.research_scope?.scope_version}:${screeningKey}:${screenReference?.asin || ""}:${screenQuote ?? ""}`}
        screen={o.profit_screens?.[screeningKey]}
        summary={o.profit_screen_views?.[screeningKey] ?? null}
        threshold={o.profit_threshold_views?.[screeningKey]}
        versionId={screeningVersion?.version_id} target={screeningVersion?.target_price_usd ?? o.target_price_min}
        opportunityId={opId} referencePrice={screenQuote} referencePack={referencePackage(screenReference)}
        fulfillment={o.fulfillment} busy={busy || conflict} onSave={data => write("/profit-screen", data)}
        onSaveThreshold={data => write("/profit-screen/threshold/save", data)} />}
        <OpportunitySettings opportunity={o} write={write} busy={busy || conflict} />
      </div>
      {error && (
        <p
          role="alert"
          className="mt-5 rounded-lg bg-amber-50 p-3 text-sm text-amber-900"
        >
          {error}{" "}
          {existingProject && (
            <span className="inline-flex gap-3"><Link className="underline" href={`/candidates/${existingProject}`}>打开已有候选</Link><button type="button" className="underline" onClick={() => { setReuseCandidate(existingProject); invalidateReusePreview(); setTab("candidate"); }}>预览并核对本次新依据</button></span>
          )}{" "}
          {conflict && (
            <button className="underline" onClick={() => setConflict(false)}>
              已核对，允许重试
            </button>
          )}
        </p>
      )}
      {notice && (
        <p role="status" className="mt-4 text-sm text-blue-700">
          {notice}
        </p>
      )}
      <nav
        className="work-tabs mt-5"
        aria-label="机会工作区"
      >
        {[
          ["references", "市场与竞品"],
          ["demand", "需求资料"],
          ["concepts", "产品方案"],
          ["sourcing", "找货与报价"],
          ["candidate", "创建候选"],
        ].map(([k, l]) => (
          <button
            key={k}
            onClick={() => setTab(k)}
            aria-current={tab === k ? "page" : undefined}
            className="work-tab"
          >
            {l}
          </button>
        ))}
      </nav>
      <p className="mt-2 text-xs text-slate-400 sm:hidden">工作区标签可左右滑动查看</p>
      {tab === "references" && (
        <section className="mt-5 space-y-5">
          <OpportunityReferenceWorkspace
            references={refs}
            images={o.presentation?.reference_images || {}}
            scope={o.research_scope}
            competitors={[...(o.decision_analysis?.competitors || []), ...(o.decision_analysis?.reference_prices || [])]}
            selectedIds={refIds}
            comparableIds={selected?.comparable_reference_ids || []}
            salesUnit={selected?.sales_unit}
            matches={selected ? matches.filter((item: any) => item.concept_version_id === selected.version_id && item.match_status !== "rejected" && sameOpportunityScope(item.scope, o.research_scope)) : []}
            feedback={o.decision_analysis?.feedback_hypotheses || []}
            overviews={o.presentation?.reference_overviews}
            pricingDetails={(asin, snapshot) => {
              const record = (o.research_results || []).find((item: any) => item.snapshot_id === snapshot
                && item.operation === "pricing" && sameOpportunityScope(item.scope, o.research_scope));
              return record ? buildOfficialResearchDigest(record, { asins: [asin] })?.rows.find(row => row.asin === asin)?.details || [] : [];
            }}
            busy={busy || reuseBusy}
            onRole={async (referenceId, next) => {
              const saved = await write(`/references/${referenceId}`, {role: next}, "PATCH");
              if (saved && next === "excluded") {
                setRefIds((ids) => ids.filter((id) => id !== referenceId));
                setComparableRefIds((ids) => ids.filter((id) => id !== referenceId));
              }
            }}
            onUse={(referenceId, use) => {
              setRefIds((ids) => use ? [...new Set([...ids, referenceId])] : ids.filter((id) => id !== referenceId));
              if (!use) setComparableRefIds((ids) => ids.filter((id) => id !== referenceId));
            }}
            onResearch={(snapshotId) => openOpportunityNextStep("COMPETITOR_PRICE_MISSING", snapshotId)}
            onFindImage={(objectAsin) => openOpportunityNextStep("COMPETITOR_PRICE_MISSING", `cover:${objectAsin}`)}
            reviewAsin={reviewAsin}
            standaloneReviewHref={(objectAsin) => journeyToolHref("/review-analyzer", {
              opportunityId: opId, keyword: o.keyword, asin: objectAsin, returnTo: currentOpportunityReturnTo(),
            })}
            onShowReviews={showReviews}
            renderReviews={(objectAsin, productImage) => <OpportunityOfficialReview key={`${opId}:${objectAsin}`} asin={objectAsin}
              opportunityId={opId} kickoff={reviewKickoff} busy={busy || reuseBusy || conflict} write={write} onReload={load} productImage={productImage}
              onAdopt={refs.some((ref: any) => ref.asin === objectAsin && refIds.includes(ref.reference_id)) ? addTopicSelection : undefined}
              selectedTopics={topicSelections} onCloudAdopt={adoptCloudFinding} selectedCloud={cloudSelections} />}
            onSourcing={() => openOpportunityNextStep("SOURCE_MISSING")}
            supplierHref={(objectAsin) => opportunitySupplierHref(opId, objectAsin, selected?.version_id)}
            sourcingPlans={{
              selectedId: selected?.version_id || "",
              options: currentVersions.map((v: any) => ({ id: v.version_id, label: v.name })),
              onSelect: selectVersion,
            }}
          />
          <div hidden={readingReview} className="space-y-5">
          {historicalReferences.length > 0 && <details className="rounded-lg border border-slate-200 p-3 text-sm">
            <summary className="cursor-pointer font-medium">历史参考商品 · {historicalReferences.length} 件</summary>
            {historicalReferences.map((item: any) => <div key={item.reference_id} className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t pt-2">
              <span className="min-w-0 flex-1 break-words">{item.title || item.asin} · {item.asin} · {item.scope?.keyword}</span>
              <button className="btn-light" type="button" disabled={busy || conflict} onClick={async () => {
                if (await write("/references/reuse", { reference_id: item.reference_id })) setNotice("已沿用目录参考商品");
              }}>沿用此参考</button>
            </div>)}
          </details>}
          <div className="grid gap-3 sm:grid-cols-[1fr_160px_auto]">
            <label>
              <span className="text-xs">ASIN</span>
              <input
                className={input}
                value={asin}
                onChange={(e) => setAsin(e.target.value.toUpperCase())}
              />
            </label>
            <label>
              <span className="text-xs">参考类型</span>
              <select
                className={input}
                value={role}
                onChange={(e) => setRole(e.target.value)}
              >
                <option value="direct">直接竞品</option>
                <option value="substitute">替代品</option>
                <option value="benchmark">对标</option>
                <option value="excluded">排除</option>
              </select>
            </label>
            <button
              className="btn-dark self-end"
              disabled={busy || reuseBusy || asin.length !== 10}
              onClick={async () => {
                if (await write("/references", { asin, role, note: "" })) {
                  setAsin("");
                  setNotice("参考商品已保存");
                }
              }}
            >
              添加参考
            </button>
          </div>
          <OpportunityResearch
            base={base}
            keyword={o.keyword}
            references={refs}
            archived={o.research_results || []}
            researchScope={o.research_scope}
            busy={busy || reuseBusy}
            write={write}
            onReload={load}
            topicSelections={topicSelections}
            selectedReferenceIds={refIds}
            onTopicSelect={addTopicSelection}
            entry={researchEntry}
          />
          <div className="flex flex-wrap gap-4 border-t pt-4 text-sm">
            <Link href={opportunityToolHref("/keyword-research")} className="text-blue-700">
              关键词研究
            </Link>
            <Link href={opportunityToolHref("/niche-finder")} className="text-blue-700">
              批量机会池
            </Link>
            <Link href={opportunityToolHref("/competitors")} className="text-blue-700">
              竞品资料
            </Link>
          </div>
          </div>
        </section>
      )}
      {tab === "demand" && (
        <OpportunityDemand
          keyword={o.keyword}
          records={o.demand_evidence || []}
          references={refs.filter((item: any) => item.role !== "excluded" && sameOpportunityScope(item.scope, o.research_scope))}
          busy={busy || conflict}
          series={o.demand_series || []}
          scope={o.research_scope}
          write={write}
        />
      )}
      {tab === "concepts" && (
        <OpportunityConcept
          concept={concept}
          selectConcept={selectConcept}
          clearConceptDraft={clearConceptDraft}
          copyConceptDraft={() => { setConcept(""); setConceptBaseVersion(""); setConceptMode("copy"); setConceptError(""); }}
          conceptMode={conceptMode}
          conceptBaseVersion={conceptBaseVersion}
          conceptError={conceptError}
          concepts={concepts}
          setName={setName}
          setDiff={setDiff}
          setVariant={(value: string) => { setVariant(value); setComparableRefIds([]); }}
          attributes={attributes}
          setAttributes={(value: Parameters<typeof setAttributes>[0]) => { setAttributes(value); setComparableRefIds([]); }}
          setUnit={(value: string) => { setUnit(value); setComparableRefIds([]); }}
          setPieces={(value: string) => { setPieces(value); setComparableRefIds([]); }}
          targetPrice={targetPrice}
          setTargetPrice={setTargetPrice}
          setRefIds={setRefIds}
          name={name}
          variant={variant}
          unit={unit}
          pieces={pieces}
          diff={diff}
          refIds={refIds}
          comparableRefIds={comparableRefIds}
          setComparableRefIds={setComparableRefIds}
          comparableReferences={refs.filter((item: any) => item.role === "direct" && refIds.includes(item.reference_id) && sameOpportunityScope(item.scope, o.research_scope))}
          feedbackHypotheses={o.decision_analysis?.feedback_hypotheses || []}
          onAdoptFeedback={(hypothesis: { topic: string; asins: string[]; selections: any[] }) => {
            const entry = `待验证「${hypothesis.topic}」：定义可测的规格和合格阈值，询问现有方案与样品资料，再按阈值验货。`;
            const nextDiff = diff.includes(entry) ? diff : [diff.trim(), entry].filter(Boolean).join("\n");
            const additions = hypothesis.selections.filter((selection) => !topicSelections.some((saved) => sameTopicSelection(saved, selection)));
            if (nextDiff.length > 3000 || topicSelections.length + additions.length > 100) {
              setConceptError("方案差异化或引用已达长度上限，请先整理现有内容。");
              return;
            }
            const references = refs.filter((item: any) => hypothesis.asins.includes(item.asin) && item.role === "direct" && sameOpportunityScope(item.scope, o.research_scope));
            setRefIds((current) => [...new Set([...current, ...references.map((item: any) => String(item.reference_id))])]);
            setTopicSelections((current) => [...current, ...additions]);
            setDiff(nextDiff);
            setConceptError("");
          }}
          busy={busy || reuseBusy}
          saveConcept={saveConcept}
          versions={versions}
          listingOptimizerHref={opportunityToolHref("/listing-optimizer", conceptBaseVersion || undefined)}
          cloudSelections={cloudSelections}
          removeCloudSelection={(item: FindingSelection) => setCloudSelections(items => items.filter(value => value.report_id !== item.report_id || value.finding_id !== item.finding_id))}
          topicEvidence={topicSelections.map((selection: any) => {
            const saved = versions.flatMap((item: any) => item.topic_evidence || []).find((item: any) => sameTopicSelection(item.selection, selection));
            const source = (o.research_results || []).find((item: any) => item.snapshot_id === selection.snapshot_id);
            const component = source?.components?.[selection.component_key];
            const bundle = component?.last_success?.payload;
            const topic = saved?.topic || bundle?.[selection.collection]?.[selection.index] || null;
            const asin = String(selection.component_key || "").startsWith("reference_") ? String(selection.component_key).slice("reference_".length) : "";
            const referenceSelected = refs.some((item: any) => item.asin === asin && item.role !== "excluded" && refIds.includes(item.reference_id));
            return { ...(saved || {}), selection, topic, observedAt: resolveOfficialTopicObservedAt({selection,topic},o.research_results || []), stale: !source || !sameOpportunityScope(source.scope, o.research_scope), referenceSelected };
          })}
          removeTopicSelection={removeTopicSelection}
        />
      )}
      {tab === "sourcing" && (
        <OpportunitySourcing
          version={version}
          selectVersion={selectVersion}
          versions={versions}
          o={o}
          capture={capture}
          setCapture={setCapture}
          url={url}
          setUrl={setUrl}
          supplier={supplier}
          setSupplier={setSupplier}
          busy={busy || reuseBusy}
          write={write}
          setNotice={setNotice}
          selectMatch={selectMatch}
          fillDetailObservation={fillDetailObservation}
          match={match}
          matchObj={matchObj}
          matches={matches}
          reason={reason}
          setReason={setReason}
          price={price}
          setPrice={setPrice}
          setConfirmed={setConfirmed}
          currency={currency}
          setCurrency={setCurrency}
          moq={moq}
          setMoq={setMoq}
          date={date}
          setDate={setDate}
          minQty={minQty}
          setMinQty={setMinQty}
          maxQty={maxQty}
          setMaxQty={setMaxQty}
          lead={lead}
          setLead={setLead}
          reference={reference}
          setReference={setReference}
          selected={selected}
          confirmed={confirmed}
          setQuote={(value: string) => { invalidateReusePreview(); setQuote(value); }}
        />
      )}
      {tab === "candidate" && (
        <section id="opportunity-candidate" tabIndex={-1} className="mt-7 space-y-4">
          <h2 className="text-xl font-semibold">创建候选</h2>
          {existingCandidates.length > 0 && <section aria-label="已有候选" className="divide-y border-y border-slate-200">
            <div className="py-3"><h3 className="text-sm font-medium">已有候选 · {existingCandidates.length} 个</h3><p className="mt-1 text-xs text-slate-500">按最近一次关联的历史来源辨识；当前报价和资格请进入候选核对。</p></div>
            {existingCandidates.map((item: any) => <Link key={item.project_id} className="block break-words py-3 text-sm text-blue-700" href={`/candidates/${item.project_id}`}>{conversionDisplay(item).label}<span className="mt-1 block text-xs text-slate-500">历史来源 · 候选 {String(item.project_id).slice(0, 8)} · 打开候选 →</span></Link>)}
          </section>}
          {conversions.length > 0 && <details className="divide-y border-y border-slate-200">
            <summary className="cursor-pointer py-3 text-sm font-medium">全部转换历史 · {conversions.length} 条</summary>
            <p className="py-3 text-xs text-slate-500">每次关联均保留；下列报价是当次选择，不表示当前仍然有效。</p>
            {conversions.slice().reverse().map((item: any) => {
              const details = conversionDisplay(item);
              return <article key={item.conversion_id} className="space-y-1 break-words py-3 text-xs text-slate-600"><p>{details.recordedAt}</p><p className="font-medium text-slate-800">{details.label}</p><p>历史报价：{details.quoteLabel}</p>{unavailableCandidates.has(item.project_id) ? <p>关联候选已移除</p> : <Link className="inline-block text-blue-700 underline" href={`/candidates/${item.project_id}`}>查看关联候选 {String(item.project_id).slice(0, 8)}</Link>}</article>;
            })}
          </details>}

          {existingCandidates.length > 0 && <section className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div><h3 className="text-sm font-semibold">将新依据关联到已有候选</h3><p className="mt-1 text-xs text-slate-600">仅用于同一实物货源与规格。确认前查看旧/新方案、报价和失效门槛；历史关联与预测保留。</p></div>
            <label className="block text-sm">目标候选
              <select className={input} value={reuseCandidate} disabled={reuseBusy} onChange={(event) => { setReuseCandidate(event.target.value); invalidateReusePreview(); }}>
                <option value="">选择本机会已有候选</option>
                {existingCandidates.map((item: any) => <option key={item.project_id} value={item.project_id}>{conversionDisplay(item).label} · 历史来源 · {String(item.project_id).slice(0, 8)}</option>)}
              </select>
            </label>
            <button type="button" className="btn-light" disabled={reuseBusy || busy || Boolean(pendingReuseRequest.current) || !reuseCandidate || !selected || !match} onClick={() => void previewCandidateReuse()}>{reuseBusy ? "正在核对…" : pendingReuseRequest.current ? "先重试未确认的提交" : "预览关联变更"}</button>
            {reuseError && <p role="alert" className="text-sm text-red-700">{reuseError}{reuseReadFailed && <button type="button" className="ml-2 underline" disabled={reuseBusy} onClick={() => void retryReuseOpportunityRead()}>重试读取最新机会</button>}</p>}
      {reusePreview && <ReusePreviewCard preview={reusePreview} stale={reusePreview.candidate_id !== reuseCandidate || reusePreview.input_identity !== reuseIdentity(reusePreview.candidate_id) || reusePreview.opportunity_revision !== rev.current} busy={reuseBusy} retrying={pendingReuseRequest.current?.identity != null} onConfirm={confirmCandidateReuse} onRefresh={() => void previewCandidateReuse()} />}
            {pendingReuseRequest.current && !reusePreview && <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3"><p role="status" className="text-xs text-amber-900">当前表单选择已变化；下面保留上次结果未确认的冻结选择。重试只会核对该请求，不会采用当前新选择。</p><ReusePreviewCard preview={pendingReuseRequest.current.preview} stale={false} busy={reuseBusy} retrying onConfirm={confirmCandidateReuse} onRefresh={() => {}} /></div>}
          </section>}

          <p className="text-sm text-slate-500">
            候选用于进一步核对成本、风险与执行，不代表已通过打样条件。
          </p>
          <label className="block">
            方案版本
            <select
              className={input}
              disabled={busy || reuseBusy}
              value={version}
              onChange={(e) => {
                selectVersion(e.target.value);
              }}
            >
              <option value="">选择版本</option>
              {currentVersions.map((v: any) => (
                  <option key={v.version_id} value={v.version_id}>
                    {v.name} · 版本 {v.version}
                  </option>
                ))}
            </select>
          </label>
          <label className="block">
            货源（可选）
            <select
              className={input}
              disabled={busy || reuseBusy}
              value={match}
              onChange={(e) => {
                selectMatch(e.target.value);
              }}
            >
              <option value="">暂不选择</option>
              {matches
                .filter((m: any) => m.concept_version_id === version)
                .map((m: any) => (
                  <option key={m.match_id} value={m.match_id}>
                    {m.supplier_name || m.offer_id}
                  </option>
                ))}
            </select>
          </label>
          <label className="block">
            报价（可选）
            <select
              className={input}
              disabled={busy || reuseBusy}
              value={quote}
              onChange={(e) => { invalidateReusePreview(); setQuote(e.target.value); }}
            >
              <option value="">暂不选择</option>
              {(matchObj?.quotes || []).map((q: any) => (
                <option key={q.quote_id} value={q.quote_id}>
                  {quoteOptionLabel(q)}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            主要参考商品（可选）
            <select
              className={input}
              disabled={busy || reuseBusy}
              value={primary}
              onChange={(e) => { invalidateReusePreview(); setPrimary(e.target.value); }}
            >
              <option value="">暂不选择</option>
              {refs
                .filter(
                  (r: any) =>
                    r.role !== "excluded" &&
                    selected?.reference_ids?.includes(r.reference_id),
                )
                .map((r: any) => (
                  <option key={r.reference_id} value={r.reference_id}>
                    {r.asin}
                  </option>
                ))}
            </select>
          </label>
          <button
            className="btn-dark"
            disabled={busy || reuseBusy || Boolean(pendingReuseRequest.current) || !selected}
            onClick={async () => {
              const x = await write("/candidates", {
                concept_version_id: version,
                match_id: match || null,
                quote_id: quote || null,
                primary_reference_id: primary || null,
              });
              if (x?.project)
                router.push(`/candidates/${x.project.project_id}`);
            }}
          >
            进入候选
          </button>
        </section>
      )}
    </main>
  );
}

function ReusePreviewCard({ preview, stale, busy, retrying, onConfirm, onRefresh }: { preview: any; stale: boolean; busy: boolean; retrying: boolean; onConfirm: () => void; onRefresh: () => void }) {
  const oldOrigin = preview.current_origin || {};
  const nextOrigin = preview.next_origin || {};
  const versionLabel = (origin: any) => {
    const version = origin?.concept_snapshot || {};
    return `${version.name || "产品方案"} · v${version.version ?? "未知"} · ${version.variant?.name || "规格未知"} · ${version.sales_unit?.label || "单位未知"}（${version.sales_unit?.units_per_sale ?? "件数未知"}件） · 目标售价 ${version.target_price_usd ?? "未知"} USD`;
  };
  const quoteLabel = (quote: any) => quote ? `${quote.quote_currency || "币种未知"} ${quote.quoted_price ?? "未知"} · MOQ ${quote.moq ?? "未知"} · 数量档 ${quote.quantity_min ?? "不限"}–${quote.quantity_max ?? "不限"} · ${quote.quoted_at || "日期未知"} · v${quote.quote_version ?? "未知"} · ${quote.match_confirmed ? "已核对" : "待核对"}` : "未选报价";
  const changeLabels: Record<string, string> = { concept_version: "方案版本", match: "1688 货源", quote: "报价", primary_reference: "主要参考商品", target_price: "目标售价", keyword: "美国市场关键词", category: "商品品类" };
  const invalidationLabels: Record<string, string> = { cost: "利润与成本核验需重评", user_decision: "人工决定需重新核对", risk_review: "风险复核需重新核对", candidate_scope_evidence: "市场证据范围需重新核对" };
  return <div className="space-y-3 rounded-lg border border-blue-200 bg-white p-4">
    <div><h4 className="text-sm font-semibold">关联变更预览</h4><p className="mt-1 text-xs text-slate-500">候选版本 {preview.candidate_revision ?? "未知"} · 机会版本 {preview.opportunity_revision ?? "未知"}</p></div>
    {stale && <p role="alert" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">预览已过期；所选方案、货源、报价、参考商品或机会版本已变化。请重新预览。</p>}
    {!preview.same_source_identity && <p role="alert" className="text-sm text-red-700">货源或规格与已有候选不同，请建立独立候选。</p>}
    <div className="grid gap-3 md:grid-cols-2"><div className="rounded-lg bg-slate-50 p-3 text-xs"><p className="font-medium">当前关联（历史保留）</p><p className="mt-2">{versionLabel(oldOrigin)}</p><p className="mt-1">货源：{oldOrigin.match_snapshot?.supplier_name || oldOrigin.match_snapshot?.offer_id || "未知"}</p><p className="mt-1">报价：{quoteLabel(oldOrigin.quote_snapshot)}</p><p className="mt-1">主要参考：{oldOrigin.primary_reference_snapshot?.asin || "未选择"}</p></div><div className="rounded-lg border border-blue-100 p-3 text-xs"><p className="font-medium">拟关联依据</p><p className="mt-2">{versionLabel(nextOrigin)}</p><p className="mt-1">货源：{nextOrigin.match_snapshot?.supplier_name || nextOrigin.match_snapshot?.offer_id || "未知"}</p><p className="mt-1">报价：{quoteLabel(nextOrigin.quote_snapshot)}</p><p className="mt-1">主要参考：{nextOrigin.primary_reference_snapshot?.asin || "未选择"}</p></div></div>
    {(!nextOrigin.quote_snapshot || !nextOrigin.quote_snapshot.match_confirmed) && <p className="rounded-lg bg-amber-50 p-2 text-xs text-amber-900">新选择没有已确认报价；旧确认报价仅保留历史，不会沿用为当前报价，供应报价仍待核对。</p>}
    <div><p className="text-xs font-medium text-slate-700">差异</p>{Object.entries(preview.changes || {}).some(([, changed]) => changed) ? <ul className="mt-1 space-y-1 text-xs text-slate-600">{Object.entries(preview.changes || {}).filter(([, changed]) => changed).map(([key]) => <li key={key}>• {changeLabels[key] || key} 已变化</li>)}</ul> : <p className="mt-1 text-xs text-slate-500">选择内容与当前关联一致，无需提交变更。</p>}</div>
    <div><p className="text-xs font-medium text-slate-700">确认后需要重评</p>{preview.invalidated?.length ? <ul className="mt-1 space-y-1 text-xs text-amber-800">{preview.invalidated.map((key: string) => <li key={key}>• {invalidationLabels[key] || key}</li>)}</ul> : <p className="mt-1 text-xs text-slate-500">没有新增失效项。</p>}{preview.invalidated?.includes("candidate_scope_evidence") && <p className="mt-2 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">关键词、类目或主要参考商品变化；旧需求等证据保留为历史，需按新范围重新绑定。系统不会自动判断其仍适用。</p>}</div>
    {retrying && <p role="status" className="rounded-lg bg-blue-50 p-2 text-xs text-blue-800">上次提交结果未确认；“重试”将沿用相同请求编号核对结果。</p>}
    <div className="flex flex-wrap gap-2"><button type="button" className="btn-dark" disabled={busy || stale || !preview.same_source_identity || !(Object.values(preview.changes || {}) as boolean[]).some(Boolean)} onClick={onConfirm}>{busy ? "正在保存…" : retrying ? "重试提交（沿用同一请求）" : "确认关联到此候选"}</button><button type="button" className="btn-light" disabled={busy || retrying} onClick={onRefresh}>重新预览</button></div>
  </div>;
}

function sameTopicSelection(left: any, right: any) {
  return left?.snapshot_id === right?.snapshot_id &&
    left?.component_key === right?.component_key &&
    left?.collection === right?.collection && left?.index === right?.index;
}
