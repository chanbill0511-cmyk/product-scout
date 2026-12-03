import { buildOfficialResearchDigest, type DigestRow } from "@/lib/officialResearchDigest";

function ResearchRows({ rows, titles, onEvidence }: {
  rows: DigestRow[]; titles: Map<string, string>; onEvidence: (key: string, asin?: string) => void;
}) {
  return <ul className="divide-y divide-slate-200">
    {rows.map(row => {
      const title = row.asin ? titles.get(row.asin) || row.title : row.title;
      return <li key={row.key} className="grid gap-1 py-2.5 text-sm sm:grid-cols-[minmax(0,1fr)_auto] sm:gap-x-4">
        <div className="min-w-0">
          <p className="break-words font-medium text-slate-900">{title}</p>
          {row.asin && row.asin !== title && <p className="mt-0.5 text-xs text-slate-600">{row.asin}</p>}
        </div>
        <p className="font-semibold tabular-nums text-teal-900 sm:text-right">{row.value}</p>
        <div className="min-w-0 space-y-0.5 sm:col-span-2">
          {row.details.map((detail, index) => <p className="break-words text-xs leading-relaxed text-slate-700" key={index}>{detail}</p>)}
          <button type="button" className="mt-1 text-xs text-primary-700 underline underline-offset-2"
            aria-label={`查看原始证据 ${row.asin || row.title}`} onClick={() => onEvidence(row.evidence, row.asin)}>查看原始证据</button>
        </div>
      </li>;
    })}
  </ul>;
}

export default function OfficialResearchDigest({ result, requested, titles, onEvidence }: {
  result: Record<string, unknown>; requested?: Record<string, unknown>; titles: Map<string, string>;
  onEvidence: (key: string, asin?: string) => void;
}) {
  const digest = buildOfficialResearchDigest(result, requested);
  if (!digest) return null;
  const initial = digest.rows.slice(0, 4);
  const rest = digest.rows.slice(4);
  return <section aria-label="本次研究速读" className="mt-3 overflow-hidden rounded-lg border border-teal-200 bg-white">
    <header className="border-b border-teal-100 bg-teal-50 px-3 py-3 sm:px-4">
      <h3 className="text-xs font-semibold text-teal-900">本次研究速读</h3>
      <p className="mt-1 break-words text-base font-semibold text-slate-950" aria-live="polite">{digest.headline}</p>
      {digest.scope && <p className="mt-1 break-words text-xs leading-relaxed text-slate-700">{digest.scope}</p>}
    </header>
    <div className="px-3 pb-3 sm:px-4">
      <p className="border-b border-slate-100 py-2.5 text-sm text-slate-700">
        <strong className="mr-2 text-slate-950">下一步</strong>{digest.next}
      </p>
      <ResearchRows rows={initial} titles={titles} onEvidence={onEvidence} />
      {!!rest.length && <details className="border-t border-slate-200 pt-2">
        <summary className="cursor-pointer text-sm text-primary-700">查看其余 {rest.length} 项</summary>
        <ResearchRows rows={rest} titles={titles} onEvidence={onEvidence} />
      </details>}
    </div>
  </section>;
}
