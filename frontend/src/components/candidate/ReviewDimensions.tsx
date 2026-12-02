export type ReviewDimension = {
  title: string; guidance: string;
  entries: { text: string; sources: { id: string; topic: string; scope: string; at: string; sentiment?: string; index?: number | null; endpoint?: string;
    period: { label?: string; start_date?: string; end_date?: string }[] }[] }[];
};

const sourceLabels: Record<string, string> = {
  item_review_topics: "提及量榜",
  item_review_topics_impact: "评分影响榜",
  item_review_trends: "分期主题占比",
  browse_node_return_topics: "类目退货主题",
};

export default function ReviewDimensions({ dimensions }: { dimensions: ReviewDimension[] }) {
  return <div className="grid gap-3 md:grid-cols-2">
    {dimensions.map(dimension => <section key={dimension.title} className="min-w-0 rounded-xl border border-slate-200 bg-white p-4">
      <h4 className="text-sm font-semibold">{dimension.title}</h4>
      <p className="my-2 text-xs leading-relaxed text-slate-600">{dimension.guidance}</p>
      {dimension.entries.length ? <ul className="max-h-56 divide-y divide-slate-100 overflow-auto">
        {dimension.entries.map((entry, index) => <li key={index}><details className="py-2 text-xs">
          <summary className="cursor-pointer break-words text-teal-800">{entry.text}</summary>
          {entry.sources.map((source, i) => <div key={i} className="mt-2 break-words text-slate-600">
            <p>{[
              source.sentiment === "positive" ? "正向" : source.sentiment === "negative" ? "负向" : null,
              source.topic, source.scope, source.endpoint && sourceLabels[source.endpoint],
              source.index != null && `记录 ${source.index + 1}`, `观察于 ${source.at.slice(0, 10)}`,
            ].filter(Boolean).join(" · ")}</p>
            {source.period.map((p, j) => <p key={j}>{p.label || [p.start_date, p.end_date].map(value => value?.slice(0, 10)).filter(Boolean).join(" 至 ")}</p>)}
            <p className="break-all">证据 {source.id}</p>
          </div>)}
        </details></li>)}
      </ul> : <span className="text-xs text-slate-500">暂无可引用的当前证据</span>}
    </section>)}
  </div>;
}
