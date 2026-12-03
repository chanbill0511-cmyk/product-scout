import { sameOpportunityScope } from "./opportunityScope";
export const OPPORTUNITY_WORKSPACES = ["references", "demand", "concepts", "sourcing", "candidate"] as const;
export type OpportunityWorkspace = typeof OPPORTUNITY_WORKSPACES[number];
export type OpportunityLocation = { workspace: OpportunityWorkspace; version: string; match: string; quote: string; primary: string; concept?:string; conceptVersion?:string };
export const CANDIDATE_WORKSPACES = ["cockpit","amazon","supply","profit-risk","execution","review","evidence"] as const;
export function candidateWorkspaceHref(candidateId:string, workspace:string, anchor?:string, search=""):string {
  const query=new URLSearchParams(search);
  query.set("workspace",(CANDIDATE_WORKSPACES as readonly string[]).includes(workspace) ? workspace : "cockpit");
  if(anchor)query.set("anchor",anchor);else query.delete("anchor");
  return `/candidates/${encodeURIComponent(candidateId)}?${query}`;
}
const choiceKeys = {version:"version_id",match:"match_id",quote:"quote_id",primary:"primary_reference_id",concept:"concept_id",conceptVersion:"concept_version_id"} as const;
export function resolveOpportunityLocation(opportunity: any, query: URLSearchParams): {location:OpportunityLocation; invalid:string[]} {
  const requested=query.get("workspace") || query.get("tab");
  const sourceEntry=Boolean(query.get("offer_url") || (query.get("capture_task_id") && query.get("offer_id")));
  const workspace=(OPPORTUNITY_WORKSPACES as readonly string[]).includes(requested || "") ? requested as OpportunityWorkspace : sourceEntry ? "sourcing" : "references";
  const invalid:string[]=[];
  if(requested && !(OPPORTUNITY_WORKSPACES as readonly string[]).includes(requested))invalid.push("工作区");
  const location:OpportunityLocation={workspace,version:"",match:"",quote:"",primary:""};
  const conceptId=query.get(choiceKeys.concept) || "", editorVersion=query.get(choiceKeys.conceptVersion) || "";
  const concept=(opportunity.concepts || []).find((item:any)=>item.concept_id===conceptId);
  const edit=concept?.versions?.find((item:any)=>item.version_id===concept.current_version_id && (!editorVersion || item.version_id===editorVersion) && sameOpportunityScope(item.scope,opportunity.research_scope));
  if(edit){location.concept=conceptId;location.conceptVersion=edit.version_id;}else if(conceptId || editorVersion)invalid.push("编辑方案");
  const versionId=query.get(choiceKeys.version) || "";
  const versions=(opportunity.concepts || []).flatMap((concept:any)=>(concept.versions || []).filter((version:any)=>version.version_id===concept.current_version_id));
  const version=versions.find((item:any)=>item.version_id===versionId && sameOpportunityScope(item.scope,opportunity.research_scope));
  if(version)location.version=versionId;else if(versionId)invalid.push("方案版本");
  const matchId=query.get(choiceKeys.match) || "";
  const match=version && (opportunity.sourcing_matches || []).find((item:any)=>item.match_id===matchId && item.concept_version_id===version?.version_id && item.match_status!=="rejected" && sameOpportunityScope(item.scope,opportunity.research_scope));
  if(match)location.match=matchId;else if(matchId)invalid.push("货源");
  const quoteId=query.get(choiceKeys.quote) || "";
  const quote=match && version && (match?.quotes || []).find((item:any)=>item.quote_id===quoteId && item.match_id===match?.match_id && item.concept_version_id===version?.version_id && sameOpportunityScope(item.scope,opportunity.research_scope));
  if(quote)location.quote=quoteId;else if(quoteId)invalid.push("报价");
  const primaryId=query.get(choiceKeys.primary) || "";
  const primary=(opportunity.references || []).find((item:any)=>item.reference_id===primaryId && item.role!=="excluded" && version?.reference_ids?.includes(primaryId) && sameOpportunityScope(item.scope,opportunity.research_scope));
  if(primary)location.primary=primaryId;else if(primaryId)invalid.push("主要参考");
  return {location,invalid};
}
export function opportunityLocationHref(opportunityId:string, location:OpportunityLocation, search=""):string {
  const query=new URLSearchParams(search);query.delete("tab");query.set("workspace",location.workspace);
  for(const [key,parameter] of Object.entries(choiceKeys)){
    const value=location[key as keyof typeof choiceKeys];if(value)query.set(parameter,value);else query.delete(parameter);
  }
  return `/opportunities/${encodeURIComponent(opportunityId)}?${query}`;
}
const opportunitySteps: Record<string, [OpportunityWorkspace, string, string]> = {
  SCENARIO_UNKNOWN: ["references", "opportunity-settings", "明确目标买家与使用场景"],
  DEMAND_UNVERIFIED: ["demand", "opportunity-demand", "补充当前美国站需求资料"],
  DEMAND_TREND_MISSING: ["demand", "opportunity-demand", "补充连续需求趋势"],
  DEMAND_NOT_SUPPORTED: ["demand", "opportunity-demand", "核对需求记录的周期与范围"],
  REFERENCES_MISSING: ["references", "opportunity-references", "选出直接竞品"],
  COMPETITOR_PRICE_MISSING: ["references", "opportunity-research", "核对直接竞品报价"],
  CONCEPT_MISSING: ["concepts", "opportunity-concepts", "定义要验证的产品方案"],
  SOURCE_MISSING: ["sourcing", "opportunity-sourcing", "按当前方案寻找供货"],
  QUOTE_UNCONFIRMED: ["sourcing", "opportunity-sourcing", "核对供应商报价与销售单位"],
  REVIEW_CANDIDATE: ["candidate", "opportunity-candidate", "进入候选复核"],
};

export function opportunityStepLabel(step?: string) {
  return opportunitySteps[step || ""]?.[2] || "查看下一步";
}

export function opportunityNextHref(opportunity:any, sourceQuery="", step?:string):string {
  const query=new URLSearchParams(sourceQuery);
  const sourceEntry=Boolean(query.get("offer_url") || (query.get("capture_task_id") && query.get("offer_id")));
  const gap=step || opportunity.decision_next_step || opportunity.readiness?.gaps?.[0]?.code;
  const [workspace, anchor] = sourceEntry ? ["sourcing", "opportunity-sourcing"] as const
    : opportunitySteps[gap] || opportunitySteps.REVIEW_CANDIDATE;
  query.set("anchor", anchor);
  if (!sourceEntry && gap === "COMPETITOR_PRICE_MISSING") query.set("decision_research", "pricing");
  return opportunityLocationHref(opportunity.opportunity_id,{workspace,version:"",match:"",quote:"",primary:""},query.toString());
}
/** Return navigation is internal and cannot become an external or API URL. */
export function safeJourneyReturnPath(value:string|null|undefined):string|null {
  if(!value || !value.startsWith("/") || value.startsWith("//") || /[\\\u0000-\u001f]/.test(value))return null;
  try {
    const url=new URL(value,"https://productscout.invalid");
    if(url.origin!=="https://productscout.invalid" || !["/opportunities","/candidates","/supply-chain"].some(prefix=>url.pathname===prefix || url.pathname.startsWith(prefix+"/")))return null;
    return url.pathname+url.search+url.hash;
  } catch {return null;}
}
export function journeyToolHref(path:string, context:{opportunityId?:string;keyword?:string;asin?:string;conceptVersionId?:string;returnTo:string}):string {
  if(!["/keyword-research","/niche-finder","/competitors","/review-analyzer","/listing-optimizer","/data-import","/profit-calc"].includes(path))throw new Error("研究工具路径不受支持");
  const query=new URLSearchParams();
  if(context.opportunityId)query.set("opportunity_id",context.opportunityId);
  if(context.keyword)query.set("keyword",context.keyword);
  if(context.asin)query.set("asin",context.asin);
  if(context.conceptVersionId)query.set("concept_version_id",context.conceptVersionId);
  query.set("marketplace","US");
  const returnTo=safeJourneyReturnPath(context.returnTo);if(returnTo)query.set("return_to",returnTo);
  return `${path}?${query}`;
}

export function opportunitySupplierHref(opportunityId: string, asin: string, version = "") {
  return `/supply-chain?${new URLSearchParams({ tab: "supplier1688", opportunity_id: opportunityId, reference_asin: asin, version_id: version })}`;
}

export function sourcingReturnHref(opportunityId: string, version: string, capture?: { taskId: string; offerId: string }) {
  const query = new URLSearchParams({ anchor: "opportunity-sourcing" });
  if (capture) {
    query.set("capture_task_id", capture.taskId);
    query.set("offer_id", capture.offerId);
  }
  return opportunityLocationHref(opportunityId, { workspace: "sourcing", version, match: "", quote: "", primary: "" }, query.toString());
}
