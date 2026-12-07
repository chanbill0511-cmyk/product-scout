type Terms = { sku_id: string; freight_terms: string; quote_source: string };

export const emptyTerms: Terms = { sku_id: "", freight_terms: "", quote_source: "" };

export default function SupplierQuoteFields({ value, onChange }: {
  value: Terms;
  onChange: (terms: Terms) => void;
}) {
  return <fieldset className="mt-3 space-y-2">
    <legend className="text-sm font-medium">供应商书面报价</legend>
    <p className="text-xs text-slate-600">列表和详情展示价仅供参考。请按同一 SKU、销售包装和数量档填写，运费另计时还需计入成本。</p>
    <div className="grid gap-3 sm:grid-cols-3">
      <label>供应商 SKU<input className="field" value={value.sku_id} maxLength={200}
        onChange={e => onChange({ ...value, sku_id: e.target.value })} /></label>
      <label>报价来源<select className="field" value={value.quote_source}
        onChange={e => onChange({ ...value, quote_source: e.target.value })}>
        <option value="">未核实</option><option value="supplier_written">书面报价或消息</option>
        <option value="supplier_contract">供应合同</option>
      </select></label>
      <label>国内运费<select className="field" value={value.freight_terms}
        onChange={e => onChange({ ...value, freight_terms: e.target.value })}>
        <option value="">待确认</option><option value="included">已含运费</option>
        <option value="excluded">运费另计</option>
      </select></label>
    </div>
  </fieldset>;
}
