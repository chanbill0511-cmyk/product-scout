/** Preserve every returned topic while separating feedback polarity and returns. */
export function groupOfficialTopics(payload: unknown) {
  const value = payload && typeof payload === "object" ? payload as Record<string, unknown> : {};
  const hasReviews = Array.isArray(value.review_topics);
  const hasReturns = Array.isArray(value.return_topics);
  const reviews = hasReviews ? value.review_topics as any[] : [];
  const returns = hasReturns ? value.return_topics as any[] : [];
  return [
    { title: "正向评价", present: hasReviews, items: reviews.filter((topic) => topic?.sentiment === "positive") },
    { title: "负向评价", present: hasReviews, items: reviews.filter((topic) => topic?.sentiment === "negative") },
    { title: "倾向未知的评价", present: hasReviews, items: reviews.filter((topic) => topic?.sentiment !== "positive" && topic?.sentiment !== "negative") },
    { title: "退货主题", present: hasReturns, items: returns },
  ];
}

/** Resolve time from the exact archived endpoint, never from a cache or today's clock. */
export function resolveOfficialTopicObservedAt(evidence:any, researchResults:any[]):string|null {
  const selection=evidence?.selection, topic=evidence?.topic;
  if(!selection || !topic || !["review_topics","return_topics"].includes(selection.collection))return null;
  const record=researchResults.find(item=>item.snapshot_id===selection.snapshot_id);
  const bundle=record?.components?.[selection.component_key]?.last_success?.payload;
  const original=bundle?.[selection.collection]?.[selection.index];
  if(!original || !topic.source_evidence_id || ["topic","sentiment","entity_type","entity_id","endpoint","source_evidence_id"].some(key=>original[key]!==topic[key]))return null;
  if(topic.topic_id && original.topic_id!==topic.topic_id)return null;
  const success=bundle?.components?.[topic.endpoint]?.last_success;
  if(!success || success.source_evidence_id!==topic.source_evidence_id || (topic.payload_hash && success.payload_hash!==topic.payload_hash))return null;
  return typeof success.observed_at==="string" && Number.isFinite(Date.parse(success.observed_at)) ? success.observed_at : null;
}
export const officialEntityLabel=(value?:string):string=>({asin:"参考 ASIN",parent_asin:"父 ASIN",child_asin:"子 ASIN",browse_node:"类目节点"} as Record<string,string>)[value || ""] || value || "范围未知";
