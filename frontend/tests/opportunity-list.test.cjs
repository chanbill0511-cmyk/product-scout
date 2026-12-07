const assert=require("node:assert/strict");
const test=require("node:test");
const ts=require("typescript");
const fs=require("node:fs");
const {join}=require("node:path");
const source=fs.readFileSync(join(__dirname,"../src/lib/opportunityList.ts"),"utf8");
const mod={};
new Function("exports",ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText)(mod);
const rows=Array.from({length:36},(_,i)=>({keyword:"term "+i,opportunity_id:String(i),category:i%2?"home":"general",status:i===35?"archived":"active",follow_up:{status:i===5?"pending_quote":"watch"},created_at:new Date(2026,10,i+1,12).toISOString(),updated_at:new Date(2026,11,1,12,i).toISOString(),reference_asins:["B0ABC"+i],search_terms:["四层竹制抽屉架"+i]}));
const find=(f,view="active",data=rows)=>mod.selectOpportunities(data,view,{...mod.emptyFilters,...f});
test("search across all pages and archived records by normalized text and ASIN",()=>{
 assert.equal(find({}).length,35);
 assert.equal(find({search:"b0abc0"})[0].item.keyword,"term 0");
 assert.equal(find({search:"四层竹制抽屉架３４"})[0].item.keyword,"term 34");
 assert.equal(find({search:" TERM    35 "},"archived").length,1);
 assert.equal(find({search:"term 35"}).length,0);
});
test("filter by stage, category and inclusive local days",()=>{
 assert.equal(find({category:"home",stage:"pending_quote",clock:"created_at",since:"2026-11-06",until:"2026-11-06"})[0].item.keyword,"term 5");
 assert.equal(find({stage:"pending_quote",category:"general"}).length,0);
 assert.equal(find({order:"asc"})[0].item.keyword,"term 0");
});
test("transitive groups keep the originals, never group by unrelated historical references",()=>{
 const set=[{...rows[0],group_asins:["A"]},{...rows[1],group_asins:["B"]},{...rows[2],group_asins:["B","A"]},{...rows[3],reference_asins:["A"]}];
 const grouped=find({group:true},"all",set);
 assert.equal(grouped.length,2);assert.equal(grouped[1].others.length,2);
 assert.equal(find({},"all",set).length,4);
});
