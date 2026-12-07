"use client";

import React, { useState, useEffect, useRef } from "react";
import { Settings, Key, CheckCircle, XCircle, Eye, EyeOff, Loader2, AlertCircle, Trash2, Info } from "lucide-react";
import LoadingState from "@/components/ui/LoadingState";
import Tag from "@/components/ui/Tag";
import { ApiError, apiRequest } from "@/lib/api";
import RuntimeControls from "@/components/runtime/RuntimeControls";
import MonitoringControls from "@/components/runtime/MonitoringControls";

interface ProviderInfo {
  label: string;
  models: string[];
  configured: boolean;
  masked: string | null;
  model?: string;
  default_model?: string;
  effective_model?: string;
  key_saved?: boolean;
  // SP-API 多字段
  fields?: { name: string; label: string; placeholder: string; type: string }[];
  client_id_masked?: string;
  client_secret_masked?: string;
  refresh_token_masked?: string;
  seller_id?: string | null;
  credential_source?: "file" | "environment" | "disabled";
  source?: "file" | "environment" | "disabled";
}

interface PatentSourceInfo {
  label: string;
  configured: boolean;
  status: string;
  mode: string;
  env_vars: string[];
  role: string;
  next_action: string;
}

interface SPDiagnostic {
  configured: boolean;
  authenticated: boolean;
  selling_partner_insights_verified: boolean;
  next_action: string;
  message?: string;
  error?: string;
  verification?: { scope?: string; checked_at?: string; marketplace_id?: string; endpoint?: string };
  request_failed?: boolean;
  outcome?:"blocked"|"rejected"|"request_failed"|"success";
  stage?:"local_policy"|"lwa"|"customer_feedback";
  tested?:boolean;
  cache_hit?:boolean;
}

interface TestResult {
  valid:boolean; message:string; authenticated?:boolean;
  outcome?:"blocked"|"rejected"|"request_failed"|"success";
  stage?:"local_policy"|"lwa"; tested?:boolean; error?:string|null; next_action?:string|null; cache_hit?:boolean;
}

const safeCode = (value:unknown) => typeof value === "string" && /^[A-Z][A-Z0-9_]{1,79}$/.test(value) ? value : null;
const deepseekModelPattern = /^(?:[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127})?$/;

import SelectionRecycleBin from "@/components/product/SelectionTrash";

export default function SettingsPage() {
  const [providers, setProviders] = useState<Record<string, ProviderInfo>>({});
  const [loading, setLoading] = useState(true);
  const [editingProvider, setEditingProvider] = useState<string | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [deepseekModel, setDeepseekModel] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, TestResult>>({});
  const [message, setMessage] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [appVersion, setAppVersion] = useState<string>("");
  const [patentSources, setPatentSources] = useState<{ sources: Record<string, PatentSourceInfo>; summary: string } | null>(null);
  const credentialVersion = useRef<Record<string, number>>({});
  const diagnosticObjectVersion = useRef(0);
  const spVerificationBusy = useRef(false);

  // 获取版本号
  useEffect(() => {
    apiRequest<{ version: string }>("/api/v1/settings/app-health")
      .then((data) => setAppVersion(data.version || ""))
      .catch(() => setAppVersion(""));
  }, []);

  // SP-API 多字段状态
  const [spFields, setSpFields] = useState({ client_id: "", client_secret: "", refresh_token: "" });
  const [showSpFields, setShowSpFields] = useState<Record<string, boolean>>({});
  const [spDiagnosticForm, setSpDiagnosticForm] = useState({ marketplace: "US", asin: "", browse_node_id: "" });
  const [runtimeRefreshVersion,setRuntimeRefreshVersion]=useState(0);
  const [sellerId,setSellerId]=useState("");
  const [spDiagnostic, setSpDiagnostic] = useState<SPDiagnostic | null>(null);
  const [diagnosingSp, setDiagnosingSp] = useState(false);

  useEffect(() => { fetchProviders(); }, []);

  const fetchProviders = async () => {
    try {
      const [settingsData, patentData] = await Promise.all([
        apiRequest<Record<string, ProviderInfo>>("/api/v1/settings"),
        apiRequest<{ sources: Record<string, PatentSourceInfo>; summary: string }>("/api/v1/settings/patent-sources"),
      ]);
      setProviders(settingsData);
      setPatentSources(patentData);
    } catch {} finally {
      setLoading(false);
    }
  };

  const handleSave = async () => {
    if (!editingProvider) return;
    setSaving(true);
    setMessage(null);
    try {
      const isSpApi = editingProvider === "amazon_sp";
      const body: Record<string, string> = { provider: editingProvider };

      if (isSpApi) {
        body.client_id = spFields.client_id;
        body.client_secret = spFields.client_secret;
        body.refresh_token = spFields.refresh_token;
      } else if (editingProvider === "deepseek") {
        body.model = deepseekModel.trim();
        if (apiKeyInput.trim()) body.api_key = apiKeyInput.trim();
      } else {
        body.api_key = apiKeyInput;
      }

      await apiRequest<{ provider: string; configured: boolean }>("/api/v1/settings/update", {
        method: "POST",
        body: JSON.stringify(body),
      });
      credentialVersion.current[editingProvider]=(credentialVersion.current[editingProvider] || 0)+1;
      setTestResults(prev => {const next={...prev};delete next[editingProvider];return next;});
      if (isSpApi) {setSpDiagnostic(null);setRuntimeRefreshVersion(v=>v+1);}
      setMessage({ type: "success", text: "已保存" });
      setEditingProvider(null);
      setApiKeyInput("");
      setSpFields({ client_id: "", client_secret: "", refresh_token: "" });
      await fetchProviders();
    } catch (error) {
      const detail=error instanceof ApiError ? (error.detail as any)?.detail : null;
      setMessage({ type: "error", text: detail?.code === "SP_CREDENTIAL_GROUP_REQUIRED" ? "首次保存文件凭证必须完整填写三项。" : typeof detail?.message === "string" ? detail.message : "保存未完成，请检查配置或服务状态。" });
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async (provider: string) => {
    if (provider === "amazon_sp" && spVerificationBusy.current) return;
    if (provider === "amazon_sp") spVerificationBusy.current = true;
    setTesting(provider);
    const version=credentialVersion.current[provider] || 0;
    setTestResults(prev => {const next={...prev};delete next[provider];return next;});
    try {
      const data = await apiRequest<TestResult>(`/api/v1/settings/test/${provider}`, { method: "POST" }, provider === "amazon_sp" ? 50_000 : 20_000);
      if ((credentialVersion.current[provider] || 0) === version) setTestResults(prev => ({ ...prev, [provider]: data }));
    } catch (error) {
      if ((credentialVersion.current[provider] || 0) !== version) return;
      const payload=error instanceof ApiError ? error.detail as any : null;
      const code=safeCode(payload?.detail?.code || payload?.error);
      const blocked=provider === "amazon_sp" && ["INTEGRATION_DISABLED","INTEGRATION_BUDGET_EXHAUSTED","INTEGRATION_BUSY","INTEGRATION_POLICY_BLOCKED","DAILY_BUDGET_EXCEEDED","BUDGET_EXCEEDED"].includes(code || "");
      setTestResults(prev => ({ ...prev, [provider]: { valid: false, outcome:blocked ? "blocked" : "request_failed",stage:blocked ? "local_policy" : undefined,tested:false,error:code,message:blocked ? "本次测试未执行。" : "测试请求未完成，无法判断认证是否通过。",next_action:blocked ? "请检查运行开关和当日额度。" : "后台状态可能已变化，请先查看尝试记录，再决定是否重试。" } }));
    } finally {
      if (provider === "amazon_sp") {spVerificationBusy.current = false;setRuntimeRefreshVersion(v=>v+1);}
      setTesting(null);
    }
  };

  const handleDelete = async (provider: string) => {
    try {
      await apiRequest<{ provider: string }>(`/api/v1/settings/${provider}`, { method: "DELETE" });
      credentialVersion.current[provider]=(credentialVersion.current[provider] || 0)+1;
      setTestResults(prev => {const next={...prev};delete next[provider];return next;});
      if (provider === "amazon_sp") {setSpDiagnostic(null);setRuntimeRefreshVersion(v=>v+1);}
      await fetchProviders();
    } catch {}
  };

  const diagnoseInsights = async () => {
    if (spVerificationBusy.current) return;
    spVerificationBusy.current = true;
    setDiagnosingSp(true);
    setSpDiagnostic(null);
    const version=credentialVersion.current.amazon_sp || 0;
    const objectVersion=diagnosticObjectVersion.current;
    try {
      const data = await apiRequest<SPDiagnostic>("/api/v1/sp-api/diagnose-insights", {
        method: "POST",
        body: JSON.stringify(spDiagnosticForm),
      }, 90_000);
      if ((credentialVersion.current.amazon_sp || 0) === version && diagnosticObjectVersion.current === objectVersion) setSpDiagnostic(data);
    } catch (error) {
      if ((credentialVersion.current.amazon_sp || 0) !== version || diagnosticObjectVersion.current !== objectVersion) return;
      setSpDiagnostic({
        configured: providers.amazon_sp?.configured ?? false,
        authenticated: false,
        selling_partner_insights_verified: false,
        next_action: "后台状态可能已变化，请先查看尝试记录，再决定是否重试。",
        request_failed: true,
      });
    } finally {
      spVerificationBusy.current = false;
      setRuntimeRefreshVersion(v=>v+1);
      setDiagnosingSp(false);
    }
  };

  const updateDiagnosticObject = (field:"marketplace"|"asin"|"browse_node_id",value:string) => {
    diagnosticObjectVersion.current += 1;setSpDiagnostic(null);
    setSpDiagnosticForm(current=>({...current,[field]:value.toUpperCase()}));
  };

  const canSave = () => {
    if (!editingProvider) return false;
    if (editingProvider === "amazon_sp") {
      const values=Object.values(spFields);
      return (providers.amazon_sp?.credential_source || providers.amazon_sp?.source) === "file" ? values.some(Boolean) : values.every(Boolean);
    }
    if (editingProvider === "deepseek") {
      const model = deepseekModel.trim();
      return deepseekModelPattern.test(model) && (!!apiKeyInput.trim() || model !== (providers.deepseek?.model ?? ""));
    }
    return !!apiKeyInput;
  };

  const providerGroups = {
    "AI 模型": ["deepseek"],
    "供应链数据": ["1688", "alibaba"],
    "市场数据": ["amazon_sp", "keepa", "sellersprite", "jungle_scout", "google_trends"],
    "专利数据": ["patentsview", "google_patents", "euipo", "wipo"],
  };

  const sourceStatusColor = (status: string): "success" | "warning" | "slate" => {
    if (status === "ready" || status === "bigquery_ready" || status.endsWith("_configured")) return "success";
    if (status.includes("manual") || status.includes("needs")) return "warning";
    return "slate";
  };

  if (loading) return <LoadingState text="加载配置..." />;

  return (
    <div className="max-w-3xl mx-auto">
      <h2 className="text-2xl font-bold text-slate-900 mb-3 sm:text-3xl">连接与数据源</h2>
      <p className="text-sm text-slate-500 mb-6 sm:mb-8 sm:text-base">集中管理 API 密钥、Amazon 官方数据权限和 AI 模型连接。</p>

      <MonitoringControls />
      <SelectionRecycleBin />
      <RuntimeControls refreshVersion={runtimeRefreshVersion} />

      {message && (
        <div className={`mb-4 p-3 rounded-lg text-sm flex items-center gap-2 ${message.type === "success" ? "bg-success-50 text-success border border-success/20" : "bg-danger-50 text-danger border border-danger/20"}`}>
          {message.type === "success" ? <CheckCircle size={16} /> : <AlertCircle size={16} />}
          {message.text}
        </div>
      )}

      {Object.entries(providerGroups).map(([group, providerKeys]) => (
        <div key={group} className="mb-6">
          <h3 className="font-semibold text-slate-700 mb-3 flex items-center gap-2">
            <Settings size={16} className="text-slate-400" />
            {group}
          </h3>
          <div className="space-y-3">
            {providerKeys.map(provider => {
              const info = providers[provider];
              if (!info) return null;
              const isEditing = editingProvider === provider;
              const testResult = testResults[provider];
              const isSpApi = provider === "amazon_sp";
              const isDeepSeek = provider === "deepseek";
              const spOutcome = testResult?.outcome || (testResult?.valid ? "success" : "request_failed");

              return (
                <div key={provider} className="bg-white rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2 mb-1">
                        <Key size={14} className={info.configured ? "text-success" : "text-slate-300"} />
                        <span className="font-medium text-slate-800">{info.label}</span>
                        <Tag color={info.configured ? "success" : "slate"} size="sm">
                          {info.configured ? "已配置" : "未配置"}
                        </Tag>
                        {testResult && (
                          <Tag color={isSpApi ? (spOutcome === "success" ? "success" : spOutcome === "rejected" ? "danger" : "warning") : testResult.valid ? "success" : "danger"} size="sm">
                            {isSpApi ? (spOutcome === "blocked" ? "未执行测试" : spOutcome === "rejected" ? "凭据认证未通过" : spOutcome === "request_failed" ? "认证请求未完成" : testResult.cache_hit ? "验证通过（缓存）" : "登录验证通过") : testResult.valid ? "连接正常" : "连接失败"}
                          </Tag>
                        )}
                      </div>
                      {/* 配置状态不代表线上授权通过。 */}
                      {isSpApi && info.configured && !isEditing && (
                        <p className="mt-1 text-xs text-slate-500">凭证已保存；线上授权和角色仍需单独验证。</p>
                      )}
                      {/* 普通服务商显示脱敏 key */}
                      {!isSpApi && info.configured && !isEditing && info.masked && (
                        <p className="text-xs text-slate-400 font-mono">{info.masked}</p>
                      )}
                      {info.models.length > 0 && (!isDeepSeek || !isEditing) && (
                        <div className="flex flex-wrap gap-1 mt-1">
                          {info.models.map(m => (
                            <span key={m} className="text-xs px-1.5 py-0.5 bg-slate-100 text-slate-500 rounded">{m}</span>
                          ))}
                        </div>
                      )}
                      {isDeepSeek && !isEditing && info.effective_model && (
                        <p className="mt-2 text-xs text-slate-600">
                          当前模型 <span className="break-all font-mono text-slate-800">{info.effective_model}</span>
                        </p>
                      )}
                      {isSpApi && (
                        <div className="mt-3 space-y-3">
                          <details className="text-xs text-slate-600"><summary className="cursor-pointer">卖家账号标识</summary><p className="mt-2">卖家 ID 仅用于上架限制查询；缺失不影响其他操作。</p><div className="mt-2 flex gap-2"><label className="flex-1"><span className="sr-only">卖家 ID</span><input className="field" value={sellerId} onChange={e=>setSellerId(e.target.value)} placeholder={info.seller_id || "未填写"}/></label><button className="btn-light" onClick={async()=>{try{await apiRequest("/api/v1/settings/update",{method:"POST",body:JSON.stringify({provider:"amazon_sp",seller_id:sellerId})});setSellerId("");setMessage({type:"success",text:"卖家 ID 已更新"});await fetchProviders();}catch(error){const detail=error instanceof ApiError ? (error.detail as any)?.detail : null;setMessage({type:"error",text:typeof detail?.message === "string" ? detail.message : "卖家 ID 保存失败"});}}}>保存</button></div><p className="mt-1">当前：{info.seller_id || "未填写"}；保存空值可清除。</p></details>
                          <p className="text-xs text-slate-500">凭证来源：{(info.credential_source || info.source) === "file" ? "本地文件" : (info.credential_source || info.source) === "environment" ? "环境配置" : (info.credential_source || info.source) === "disabled" ? "已停用" : "未知"}</p>
                          <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">
                            已配置凭证不代表授权或线上验证成功。SP-API 授权获取中时可继续使用手工和文件资料；Opportunity Explorer 自动补充需要 Selling Partner Insights 角色。
                            Customer Feedback 按账号、站点、ASIN 与 Browse Node 分区入库；仅在运行控制中启用定时刷新并选择项目后才会按计划更新。页面打开不会实时请求。
                          </div>
                          {info.configured && <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                            <p className="text-xs font-medium text-slate-700">Selling Partner Insights 权限诊断</p>
                            <p className="mt-1 text-[11px] text-slate-500">普通“测试”只验证 LWA 登录；这里仅调用指定站点和对象的一个只读 Customer Feedback 评价主题端点；通过不代表其他端点或对象均可用。</p>
                            <div className="mt-3 grid gap-2 sm:grid-cols-[80px_1fr_1fr_auto]">
                              <input value={spDiagnosticForm.marketplace} onChange={event => updateDiagnosticObject("marketplace",event.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs" placeholder="US" />
                              <input value={spDiagnosticForm.asin} onChange={event => updateDiagnosticObject("asin",event.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs" placeholder="测试 ASIN（优先）" />
                              <input value={spDiagnosticForm.browse_node_id} onChange={event => updateDiagnosticObject("browse_node_id",event.target.value)} className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs" placeholder="或 Browse Node" />
                              <button onClick={diagnoseInsights} disabled={diagnosingSp || testing === "amazon_sp" || (!spDiagnosticForm.asin && !spDiagnosticForm.browse_node_id)} className="flex items-center justify-center gap-1 rounded-lg bg-[#17211c] px-3 py-1.5 text-xs text-white disabled:opacity-50">{diagnosingSp && <Loader2 size={12} className="animate-spin" />}{diagnosingSp ? "验证中…" : "验证角色"}</button>
                            </div>
                            {(diagnosingSp || testing === "amazon_sp") && <p role="status" className="mt-2 text-xs text-slate-500">正在验证，可能需要一些时间；请勿重复提交。</p>}
                            {spDiagnostic && <div className={`mt-3 rounded-lg border px-3 py-2 text-xs ${spDiagnostic.selling_partner_insights_verified ? "border-emerald-200 bg-emerald-50 text-emerald-800" : spDiagnostic.outcome === "rejected" ? "border-red-200 bg-red-50 text-red-800" : "border-amber-200 bg-amber-50 text-amber-800"}`}><p className="font-medium">{spDiagnostic.selling_partner_insights_verified ? "指定对象的 Customer Feedback 端点已通过" : spDiagnostic.request_failed || spDiagnostic.outcome === "request_failed" ? (spDiagnostic.authenticated ? "LWA 已认证，角色请求未完成" : "认证或角色诊断请求未完成") : spDiagnostic.outcome === "blocked" ? (spDiagnostic.authenticated ? "LWA 已认证，角色验证未执行" : "未执行诊断") : spDiagnostic.outcome === "rejected" ? (spDiagnostic.stage === "customer_feedback" ? "LWA 已认证，业务访问被拒绝" : "凭据认证未通过") : spDiagnostic.authenticated ? "LWA 已登录，角色尚未验证" : "LWA 状态未知"}</p>{spDiagnostic.message && <p className="mt-1">{spDiagnostic.message}</p>}<p className="mt-1">{spDiagnostic.next_action}</p>{safeCode(spDiagnostic.error) && <p className="mt-1">状态代码：{safeCode(spDiagnostic.error)}</p>}{(spDiagnostic.outcome === "blocked" || spDiagnostic.outcome === "request_failed" || spDiagnostic.request_failed) && <a href="#runtime-amazon_sp" className="mt-1 inline-block underline">查看运行开关、额度与尝试记录</a>}{spDiagnostic.verification && <p className="mt-1 opacity-70">验证范围：{spDiagnostic.verification.scope || "未知对象"} · 站点 {spDiagnostic.verification.marketplace_id || "未知"} · {spDiagnostic.verification.endpoint || "端点未知"} · {spDiagnostic.verification.checked_at ? new Date(spDiagnostic.verification.checked_at).toLocaleString("zh-CN") : "时间未知"}</p>}</div>}
                          </div>}
                        </div>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-2 sm:pt-0.5">
                      {info.configured && (
                        <button
                          onClick={() => handleTest(provider)}
                          disabled={!!testing || (isSpApi && diagnosingSp)}
                          className="px-2 py-1 text-xs rounded border border-slate-200 hover:bg-slate-50 disabled:opacity-50 flex items-center gap-1"
                        >
                          {testing === provider ? <Loader2 size={12} className="animate-spin" /> : null}
                          {testing === provider ? "测试中…" : "测试"}
                        </button>
                      )}
                      <button
                        disabled={saving}
                        onClick={() => {
                          if (isEditing) {
                            setEditingProvider(null);
                            setApiKeyInput("");
                            setSpFields({ client_id: "", client_secret: "", refresh_token: "" });
                          } else {
                            setEditingProvider(provider);
                            setApiKeyInput("");
                            setShowKey(false);
                            setShowSpFields({});
                            if (isDeepSeek) setDeepseekModel(info.model ?? "");
                          }
                        }}
                        className="px-3 py-1 text-xs rounded bg-primary text-white hover:bg-primary-700"
                      >
                        {isEditing ? "取消" : info.configured ? "修改" : "配置"}
                      </button>
                    </div>
                  </div>

                  {/* 编辑区域 */}
                  {isEditing && (
                    <div className="mt-3 space-y-3 border-t border-slate-100 pt-3">
                      {isDeepSeek && (
                        <div>
                          <label htmlFor="deepseek-model" className="mb-1 block text-xs font-medium text-slate-600">
                            模型名（选填）
                          </label>
                          <input
                            id="deepseek-model"
                            className="field"
                            value={deepseekModel}
                            onChange={event => setDeepseekModel(event.target.value)}
                            placeholder={info.default_model}
                            maxLength={128}
                            autoComplete="off"
                            spellCheck={false}
                            aria-describedby="deepseek-model-help"
                            aria-invalid={!deepseekModelPattern.test(deepseekModel.trim())}
                          />
                          <div className="mt-2 flex flex-wrap gap-1.5">
                            {info.models.map(model => (
                              <button
                                key={model}
                                type="button"
                                disabled={saving}
                                aria-pressed={deepseekModel.trim() === model}
                                onClick={() => setDeepseekModel(model)}
                                className="rounded-md border border-slate-200 px-2 py-1 font-mono text-xs text-slate-600 hover:border-primary/40 hover:text-primary aria-pressed:border-primary/40 aria-pressed:bg-primary-50 aria-pressed:text-primary"
                              >
                                {model}
                              </button>
                            ))}
                          </div>
                          <p id="deepseek-model-help" className="mt-1.5 text-xs text-slate-500">
                            {deepseekModelPattern.test(deepseekModel.trim())
                              ? <>可选择预设或输入 DeepSeek 模型名。留空使用 <span className="font-mono">{info.default_model}</span>。</>
                              : "请使用英文字母或数字开头，可包含点、下划线、连字符和冒号。"}
                          </p>
                        </div>
                      )}
                      {isSpApi ? (
                        /* SP-API 多字段编辑 */
                        <div className="space-y-3">
                          <p className="text-xs text-slate-500">{(info.credential_source || info.source) === "file" ? "当前使用文件凭证，修改时留空的字段保留原值。" : "创建文件凭证需完整填写三项；不会混用环境变量中的字段。"}</p>
                          {info.fields?.map(field => {
                            const fieldName = field.name as keyof typeof spFields;
                            const isVisible = showSpFields[field.name];
                            return (
                              <div key={field.name} className="relative">
                                <label className="block text-xs font-medium text-slate-600 mb-1">{field.label}</label>
                                <input
                                  type={field.type === "password" && !isVisible ? "password" : "text"}
                                  value={spFields[fieldName]}
                                  onChange={e => setSpFields(prev => ({ ...prev, [field.name]: e.target.value }))}
                                  placeholder={field.placeholder}
                                  className="w-full pl-3 pr-10 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
                                />
                                {field.type === "password" && (
                                  <button
                                    onClick={() => setShowSpFields(prev => ({ ...prev, [field.name]: !prev[field.name] }))}
                                    className="absolute right-2 top-7 text-slate-400 hover:text-slate-600"
                                  >
                                    {isVisible ? <EyeOff size={16} /> : <Eye size={16} />}
                                  </button>
                                )}
                              </div>
                            );
                          })}
                          <div className="flex gap-2">
                            <button
                              onClick={handleSave}
                              disabled={!canSave() || saving}
                              className="px-4 py-2 bg-success text-white rounded-lg text-sm font-medium hover:bg-success-600 disabled:opacity-50 flex items-center gap-1"
                            >
                              {saving ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle size={14} />}
                              保存
                            </button>
                            {info.configured && (
                              <button
                                onClick={() => { handleDelete(provider); setEditingProvider(null); }}
                                className="px-2 py-2 text-danger hover:bg-danger-50 rounded-lg"
                              >
                                <Trash2 size={16} />
                              </button>
                            )}
                          </div>
                        </div>
                      ) : (
                        /* 普通单字段编辑 */
                        <div className="flex flex-col gap-2 sm:flex-row">
                          <div className="flex-1 relative">
                            <input
                              type={showKey ? "text" : "password"}
                              value={apiKeyInput}
                              onChange={e => setApiKeyInput(e.target.value)}
                              placeholder={isDeepSeek && info.configured ? "留空沿用现有 API Key" : `输入 ${info.label} API Key...`}
                              aria-label={`${info.label} API Key`}
                              className="w-full pl-3 pr-10 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
                              autoFocus={!isDeepSeek || !info.configured}
                            />
                            <button
                              onClick={() => setShowKey(!showKey)}
                              aria-label={showKey ? "隐藏 API Key" : "显示 API Key"}
                              className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                            >
                              {showKey ? <EyeOff size={16} /> : <Eye size={16} />}
                            </button>
                          </div>
                          <button
                            onClick={handleSave}
                            disabled={!canSave() || saving}
                            className="px-4 py-2 bg-success text-white rounded-lg text-sm font-medium hover:bg-success-600 disabled:opacity-50 flex items-center gap-1"
                          >
                            {saving ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle size={14} />}
                            保存
                          </button>
                          {(isDeepSeek ? info.key_saved : info.configured) && (
                            <button
                              onClick={() => { handleDelete(provider); setEditingProvider(null); }}
                              disabled={saving}
                              aria-label={`清除 ${info.label} API Key`}
                              className="px-2 py-2 text-danger hover:bg-danger-50 rounded-lg"
                            >
                              <Trash2 size={16} />
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {testResult && editingProvider !== provider && (
                    <div className={`mt-2 text-xs ${isSpApi ? (spOutcome === "success" ? "text-success" : spOutcome === "rejected" ? "text-danger" : "text-amber-800") : testResult.valid ? "text-success" : "text-danger"}`}>
                      <p>{testResult.message}</p>
                      {isSpApi && testResult.cache_hit && <p className="mt-1">本次使用有效缓存令牌，未发送新的 LWA 认证请求。</p>}
                      {isSpApi && safeCode(testResult.error) && <p className="mt-1">状态代码：{safeCode(testResult.error)}</p>}
                      {isSpApi && testResult.next_action && <p className="mt-1">{testResult.next_action}</p>}
                      {isSpApi && (spOutcome === "blocked" || spOutcome === "request_failed") && <a href="#runtime-amazon_sp" className="mt-1 inline-block underline">查看运行开关、额度与尝试记录</a>}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      ))}

      {patentSources && (
        <div className="mb-6">
          <h3 className="font-semibold text-slate-700 mb-3 flex items-center gap-2">
            <Settings size={16} className="text-slate-400" />
            外观专利数据源
          </h3>
          <div className="bg-white rounded-xl border border-slate-200 p-4 mb-3">
            <p className="text-sm text-slate-600">{patentSources.summary}</p>
            <p className="text-xs text-slate-400 mt-1">
              这些凭证通过本地 `.env` 或环境变量读取；页面只显示状态，不显示密钥。
            </p>
          </div>
          <div className="space-y-3">
            {Object.entries(patentSources.sources).map(([key, source]) => (
              <div key={key} className="bg-white rounded-xl border border-slate-200 p-4">
                <div className="flex items-start justify-between gap-4">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-1">
                      <Key size={14} className={source.configured ? "text-success" : "text-slate-300"} />
                      <span className="font-medium text-slate-800">{source.label}</span>
                      <Tag color={sourceStatusColor(source.status)} size="sm">
                        {source.status}
                      </Tag>
                    </div>
                    <p className="text-xs text-slate-500 mb-2">{source.role}</p>
                    <div className="flex flex-wrap gap-1 mb-2">
                      {source.env_vars.map((envVar) => (
                        <span key={envVar} className="text-[11px] px-1.5 py-0.5 bg-slate-100 text-slate-500 rounded font-mono">
                          {envVar}
                        </span>
                      ))}
                    </div>
                    <p className="text-xs text-slate-500">{source.next_action}</p>
                  </div>
                  <Tag color={source.configured ? "success" : "warning"} size="sm">
                    {source.configured ? "可自动化" : "人工复核"}
                  </Tag>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="bg-primary-50 rounded-xl border border-primary/20 p-4 text-sm text-primary-700">
        <p className="font-medium mb-1">提示</p>
        <p>API Key 仅保存在本地服务器，不会上传到云端。未配置 API Key 的服务将使用模拟数据运行。</p>
      </div>

      {appVersion && (
        <div className="flex items-center justify-center gap-2 text-xs text-muted-foreground mt-4">
          <Info size={12} />
          <span>ProductScout v{appVersion}</span>
        </div>
      )}
    </div>
  );
}
