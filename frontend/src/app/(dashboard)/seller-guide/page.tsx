import Link from "next/link";
import guide from "./guide.json";

const parts = [
  { id: "benchmark", label: "找 Amazon 对标", href: "/keyword-research", action: "打开关键词研究" },
  { id: "source", label: "找货与核价", href: "/supply-chain", action: "打开 1688 找货" },
  { id: "margin", label: "算利润与打样", href: "/opportunities?view=saved", action: "打开我的机会" },
];

export default function SellerGuide() {
  return <main className="app-page mx-auto max-w-4xl px-4 pb-12">
    <header className="mb-5 flex flex-wrap items-end justify-between gap-4 border-b pb-5">
      <div><h1 className="text-3xl font-semibold tracking-tight">卖家使用指南</h1>
        <p className="mt-2 text-sm text-slate-600">跟着一套 18 顶的硅胶防脱帽，从选对标走到小批量打样判断。</p></div>
      <a className="btn-light" download="ProductScout-卖家图文速查.pdf" href="/seller-guide/seller-guide.pdf">下载图文 PDF</a>
    </header>
    <nav aria-label="指南目录" className="flex flex-wrap gap-2">{parts.map((part, i) =>
      <a key={part.id} href={'#'+part.id} className="rounded-md bg-teal-50 px-3 py-2 text-sm font-medium text-teal-900">{i+1} · {part.label}</a>)}</nav>
    {guide.map((page, i) => {
      const part = parts[i];
      return <section key={part.id} id={part.id} className="mt-9 scroll-mt-24 border-b pb-7">
        <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-xl font-semibold">{page.title}</h2>
          <Link className="btn-light" href={part.href}>{part.action} →</Link></div>
        <p className="mt-2 text-sm text-slate-600">{page.description}</p>
        {page.image && <figure className="mt-4"><img className="w-full rounded-lg border" src={'/seller-guide/'+page.image.file} alt={page.image.caption} width={i===0?1222:1199} height={i===0?319:336} />
          <figcaption className="mt-1 text-xs text-slate-600">{page.image.caption}</figcaption></figure>}
        <ol className="mt-5 space-y-4">{page.steps.map((step, j) =>
          <li key={step.title} className="flex gap-3">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-teal-800 text-sm text-white">{j+1}</span>
            <div className="min-w-0"><h3 className="font-semibold">{step.title}</h3><p className="mt-1 text-sm leading-6 text-slate-700">{step.body}</p></div>
          </li>)}</ol>
        {page.example && <aside className="mt-5 rounded-lg bg-amber-50 p-4 text-sm leading-6"><strong>{page.example.title}</strong><p>{page.example.body}</p></aside>}
        {i===1 && <p className="mt-3 text-sm leading-6">搜不动时点「检查并恢复采集环境」，查看浏览器、1688 登录和访问频率及排队状态。也可以查看历史采集，或在机会中手填已有商品链接。</p>}
        {i===2 && <aside className="mt-5 rounded-lg bg-teal-50 p-4 text-sm leading-6">
          <h3 className="font-semibold">防脱帽案例 · 首批 30 套</h3>
          <p>对标售价 $8.95/套。按每套采购 $1.00、头程 $0.35、FBA 配送 $2.60、广告占售价 15% 试算，保守情景利润为 $0.02/套。</p>
          <p className="mt-2">要达到 10% 净利，预计到岸费用上限为 <strong>$1.72/套</strong>。减去头程，还剩 $1.37 支付整套采购及其他到岸费用。包装和书面报价待核，跟进状态选「待询价」。</p>
        </aside>}
      </section>;
    })}
    <p className="mt-5 text-sm leading-6 text-slate-600">下次从「机会 → 我的机会」继续。按中文名、关键词或 ASIN 搜索，也可以按「待询价」「待核价」筛选。</p>
  </main>;
}
