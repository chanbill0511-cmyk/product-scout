"use client";

import React, { useState, useEffect } from "react";
import { Settings, Key, CheckCircle, XCircle, Eye, EyeOff, Loader2, AlertCircle, Trash2, Info } from "lucide-react";
import LoadingState from "@/components/ui/LoadingState";
import Tag from "@/components/ui/Tag";

interface ProviderInfo {
  label: string;
  models: string[];
  configured: boolean;
  masked: string | null;
  // SP-API 多字段
  fields?: { name: string; label: string; placeholder: string; type: string }[];
  client_id_masked?: string;
  client_secret_masked?: string;
  refresh_token_masked?: string;
}

export default function SettingsPage() {
  const [providers, setProviders] = useState<Record<string, ProviderInfo>>({});
  const [loading, setLoading] = useState(true);
  const [editingProvider, setEditingProvider] = useState<string | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, { valid: boolean; message: string }>>({});
  const [message, setMessage] = useState<{ type: "success" | "error"; text: string } | null>(null);
  const [appVersion, setAppVersion] = useState<string>("");

  // 获取版本号
  useEffect(() => {
    fetch("http://localhost:8000/health")
      .then((r) => r.json())
      .then((d) => setAppVersion(d.version || ""))
      .catch(() => setAppVersion(""));
  }, []);

  // SP-API 多字段状态
  const [spFields, setSpFields] = useState({ client_id: "", client_secret: "", refresh_token: "" });
  const [showSpFields, setShowSpFields] = useState<Record<string, boolean>>({});

  useEffect(() => { fetchProviders(); }, []);

  const fetchProviders = async () => {
    try {
      const res = await fetch("/api/v1/settings");
      const data = await res.json();
      if (data.success) setProviders(data.data);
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
      } else {
        body.api_key = apiKeyInput;
      }

      const res = await fetch("/api/v1/settings/update", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (data.success) {
        setMessage({ type: "success", text: data.message || "已保存" });
        setEditingProvider(null);
        setApiKeyInput("");
        setSpFields({ client_id: "", client_secret: "", refresh_token: "" });
        await fetchProviders();
      } else {
        setMessage({ type: "error", text: data.message || "保存失败" });
      }
    } catch {
      setMessage({ type: "error", text: "网络错误" });
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async (provider: string) => {
    setTesting(provider);
    try {
      const res = await fetch(`/api/v1/settings/test/${provider}`, { method: "POST" });
      const data = await res.json();
      setTestResults(prev => ({ ...prev, [provider]: data.data }));
    } catch {
      setTestResults(prev => ({ ...prev, [provider]: { valid: false, message: "测试失败" } }));
    } finally {
      setTesting(null);
    }
  };

  const handleDelete = async (provider: string) => {
    try {
      await fetch(`/api/v1/settings/${provider}`, { method: "DELETE" });
      await fetchProviders();
    } catch {}
  };

  const canSave = () => {
    if (!editingProvider) return false;
    if (editingProvider === "amazon_sp") {
      return spFields.client_id || spFields.client_secret || spFields.refresh_token;
    }
    return !!apiKeyInput;
  };

  const providerGroups = {
    "AI 模型": ["claude", "openai", "deepseek", "ollama"],
    "供应链数据": ["1688", "alibaba"],
    "市场数据": ["amazon_sp", "keepa", "jungle_scout", "google_trends"],
  };

  if (loading) return <LoadingState text="加载配置..." />;

  return (
    <div className="max-w-3xl mx-auto">
      <h2 className="text-3xl font-bold text-slate-900 mb-3">API 配置</h2>
      <p className="text-slate-500 mb-8">管理第三方 API 接入密钥，激活数据源和 AI 模型</p>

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

              return (
                <div key={provider} className="bg-white rounded-xl border border-slate-200 p-4">
                  <div className="flex items-center justify-between">
                    <div className="flex-1">
                      <div className="flex items-center gap-2 mb-1">
                        <Key size={14} className={info.configured ? "text-success" : "text-slate-300"} />
                        <span className="font-medium text-slate-800">{info.label}</span>
                        <Tag color={info.configured ? "success" : "slate"} size="sm">
                          {info.configured ? "已配置" : "未配置"}
                        </Tag>
                        {testResult && (
                          <Tag color={testResult.valid ? "success" : "danger"} size="sm">
                            {testResult.valid ? "连接正常" : "连接失败"}
                          </Tag>
                        )}
                      </div>
                      {/* SP-API 显示三个脱敏字段 */}
                      {isSpApi && info.configured && !isEditing && (
                        <div className="space-y-0.5 mt-1">
                          <p className="text-xs text-slate-400">
                            <span className="text-slate-500">客户端 ID: </span>
                            <span className="font-mono">{info.client_id_masked}</span>
                          </p>
                          <p className="text-xs text-slate-400">
                            <span className="text-slate-500">客户端密钥: </span>
                            <span className="font-mono">{info.client_secret_masked}</span>
                          </p>
                          <p className="text-xs text-slate-400">
                            <span className="text-slate-500">刷新令牌: </span>
                            <span className="font-mono">{info.refresh_token_masked}</span>
                          </p>
                        </div>
                      )}
                      {/* 普通服务商显示脱敏 key */}
                      {!isSpApi && info.configured && !isEditing && info.masked && (
                        <p className="text-xs text-slate-400 font-mono">{info.masked}</p>
                      )}
                      {info.models.length > 0 && (
                        <div className="flex flex-wrap gap-1 mt-1">
                          {info.models.map(m => (
                            <span key={m} className="text-xs px-1.5 py-0.5 bg-slate-100 text-slate-500 rounded">{m}</span>
                          ))}
                        </div>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      {info.configured && (
                        <button
                          onClick={() => handleTest(provider)}
                          disabled={testing === provider}
                          className="px-2 py-1 text-xs rounded border border-slate-200 hover:bg-slate-50 disabled:opacity-50 flex items-center gap-1"
                        >
                          {testing === provider ? <Loader2 size={12} className="animate-spin" /> : null}
                          测试
                        </button>
                      )}
                      <button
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
                    <div className="mt-3 pt-3 border-t border-slate-100">
                      {isSpApi ? (
                        /* SP-API 多字段编辑 */
                        <div className="space-y-3">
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
                        <div className="flex gap-2">
                          <div className="flex-1 relative">
                            <input
                              type={showKey ? "text" : "password"}
                              value={apiKeyInput}
                              onChange={e => setApiKeyInput(e.target.value)}
                              placeholder={`输入 ${info.label} API Key...`}
                              className="w-full pl-3 pr-10 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-primary/20"
                              autoFocus
                            />
                            <button
                              onClick={() => setShowKey(!showKey)}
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
                          {info.configured && (
                            <button
                              onClick={() => { handleDelete(provider); setEditingProvider(null); }}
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
                    <div className={`mt-2 text-xs ${testResult.valid ? "text-success" : "text-danger"}`}>
                      {testResult.message}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      ))}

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