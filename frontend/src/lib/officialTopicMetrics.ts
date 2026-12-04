/** Present Amazon's metrics within their original entity and grouping. */
export function formatOfficialTopicMetrics(entity:string, value:unknown):string[] {
  if (!value || typeof value !== "object" || Array.isArray(value)) return [];
  const metric=value as Record<string,unknown>;
  const entityLabel=({asin:"ASIN",parent_asin:"父 ASIN",browse_node:"类目节点",child_asin:"子 ASIN"} as Record<string,string>)[entity] || entity;
  const lines:string[]=[];
  const number=(v:unknown)=>typeof v === "number" && Number.isFinite(v) ? String(v) : null;
  const groupLabel=(key:string)=>({allProducts:"全部商品",bestProducts:"bestProducts"} as Record<string,string>)[key] || key;
  for (const [field,label,suffix] of [["numberOfMentions","提及","次"],["occurrencePercentage","占比","%"],["starRatingImpact","评分影响",""]] as const) {
    const item=metric[field];const single=number(item);
    if(single!==null) lines.push(`${entityLabel} · ${label} ${single}${suffix}`);
    else if(item && typeof item === "object" && !Array.isArray(item)) {
      for(const [group,entry] of Object.entries(item)) {
        const amount=number(entry);
        if(amount!==null) lines.push(`${entityLabel} · ${groupLabel(group)} · ${label} ${amount}${suffix}`);
      }
    }
  }
  if(entity === "child_asin") {
    for(const [key,label] of [["mostMentions","提及最多"],["leastMentions","提及最少"]] as const) {
      const item=metric[key];if(!item || typeof item !== "object" || Array.isArray(item))continue;
      const child=item as Record<string,unknown>;const asin=typeof child.asin === "string" && child.asin.trim() ? child.asin : "ASIN 未提供";
      const mentions=number(child.numberOfMentions);
      lines.push(`${entityLabel} · ${label} · ${asin}${mentions!==null ? ` · 提及 ${mentions}次` : " · 提及次数未提供"}`);
    }
  }
  return lines;
}
