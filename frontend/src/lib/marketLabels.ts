export const dataModeLabel = (mode?:string) => ({observed:"声明实际观测",estimated:"估算或预测",unknown:"方法未知"} as Record<string,string>)[mode || "unknown"] || "方法未知";
export const sourceTypeLabel = (type?:string) => ({OBSERVED:"声明实测",DERIVED:"计算所得",INFERRED:"估算或预测",UNKNOWN:"方法未知",SIMULATED:"模拟"} as Record<string,string>)[type || ""] || "来源未标注";
export const marketMetricLabel = (metric?:string) => ({SEARCH_VOLUME:"搜索量",UNITS_SOLD:"销量",CONVERSION_RATE:"转化率",SEARCH_FREQUENCY_RANK:"搜索频率排名",TOP_ASIN_CLICK_SHARE:"头部 ASIN 点击占比"} as Record<string,string>)[metric || ""] || metric || "需求记录";
