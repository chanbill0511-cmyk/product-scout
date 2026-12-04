"use client";

import React, { useState, useRef, useEffect, useCallback } from "react";
import { apiFetch as fetch } from "@/lib/api";
import { Bot, Send, Loader2, User, Cpu, ChevronDown, Check, Zap, Globe, Server, History, Plus, Trash2, MessageSquare, Save } from "lucide-react";
import Tag from "@/components/ui/Tag";

interface Message {
  role: "user" | "assistant";
  content: string;
}

interface ModelInfo {
  id: string;
  name: string;
  provider: string;
  group: string;
  description: string;
}

interface Conversation {
  id: string;
  conversation_id: string;
  title: string;
  model: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export default function AdvisorPage() {
  const [messages, setMessages] = useState<Message[]>([
    { role: "assistant", content: "你好！我是 ProductScout AI 选品顾问。\n\n我可以帮你：\n\n1. **分析产品**的市场机会和竞争格局\n2. **风险评估** — 识别专利、商标、合规风险\n3. **供应链优化** — 成本估算和供应商建议\n4. **对比产品** — 多产品横向对比\n\n请告诉我你想分析的产品或关键词" },
  ]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [currentModel, setCurrentModel] = useState("claude-sonnet-4");
  const [showModelPicker, setShowModelPicker] = useState(false);
  const [availableModels, setAvailableModels] = useState<ModelInfo[]>([]);
  const [switchingModel, setSwitchingModel] = useState(false);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string>("");
  const [showHistory, setShowHistory] = useState(true);
  const [saving, setSaving] = useState(false);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const pickerRef = useRef<HTMLDivElement>(null);

  useEffect(() => { chatEndRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);
  useEffect(() => { fetchModels(); fetchCurrentModel(); fetchConversations(); }, []);
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (pickerRef.current && !pickerRef.current.contains(e.target as Node)) setShowModelPicker(false);
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const fetchConversations = async () => {
    try {
      const res = await fetch("/api/v1/chat-history");
      const data = await res.json();
      if (data.success) setConversations(data.data.conversations || []);
    } catch {}
  };

  const fetchModels = async () => {
    try {
      const res = await fetch("/api/v1/advisor/models");
      const data = await res.json();
      if (data.success && data.data.models) {
        const models = data.data.models;
        const groups = data.data.groups;
        const parsed: ModelInfo[] = [];
        for (const [group, ids] of Object.entries(groups)) {
          for (const id of ids as string[]) {
            if (models[id]) parsed.push({ id, name: models[id].model, provider: models[id].provider, group, description: models[id].description });
          }
        }
        setAvailableModels(parsed);
      }
    } catch {}
  };

  const fetchCurrentModel = async () => {
    try {
      const res = await fetch("/api/v1/advisor/models/current");
      const data = await res.json();
      if (data.success) setCurrentModel(data.data.model);
    } catch {}
  };

  const handleSwitchModel = async (modelId: string) => {
    setSwitchingModel(true); setShowModelPicker(false);
    try {
      await fetch("/api/v1/advisor/models/switch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model: modelId }) });
      setCurrentModel(modelId);
    } catch {} finally { setSwitchingModel(false); }
  };

  const saveConversation = async () => {
    if (messages.length <= 1) return;
    setSaving(true);
    try {
      const convId = activeConversationId || crypto.randomUUID();
      await fetch("/api/v1/chat-history/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conversation_id: convId, messages, model: currentModel, title: "新对话" }),
      });
      setActiveConversationId(convId);
      await fetchConversations();
    } catch {} finally { setSaving(false); }
  };

  const loadConversation = async (convId: string) => {
    try {
      const res = await fetch(`/api/v1/chat-history/${convId}`);
      const data = await res.json();
      if (data.success) {
        setMessages(data.data.messages || []);
        setActiveConversationId(convId);
        if (data.data.model) {
          setCurrentModel(data.data.model);
          await fetch("/api/v1/advisor/models/switch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model: data.data.model }) });
        }
      }
    } catch {}
  };

  const deleteConversation = async (convId: string) => {
    try {
      await fetch(`/api/v1/chat-history/${convId}`, { method: "DELETE" });
      if (activeConversationId === convId) {
        newConversation();
      }
      await fetchConversations();
    } catch {}
  };

  const newConversation = () => {
    setMessages([{ role: "assistant", content: "你好！我是 ProductScout AI 选品顾问。\n\n我可以帮你：\n\n1. **分析产品**的市场机会和竞争格局\n2. **风险评估** — 识别专利、商标、合规风险\n3. **供应链优化** — 成本估算和供应商建议\n4. **对比产品** — 多产品横向对比\n\n请告诉我你想分析的产品或关键词" }]);
    setActiveConversationId("");
  };

  const handleSend = async () => {
    if (!input.trim() || streaming) return;
    const userMsg: Message = { role: "user", content: input };
    setMessages((prev) => [...prev, userMsg]); setInput(""); setStreaming(true);
    setMessages((prev) => [...prev, { role: "assistant", content: "" }]);

    try {
      const res = await fetch("/api/v1/advisor/chat/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: input }) });
      const reader = res.body?.getReader();
      if (!reader) return;
      const decoder = new TextDecoder(); let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n"); buffer = lines.pop() || "";
        for (const line of lines) {
          if (line.startsWith("data: ")) {
            try {
              const data = JSON.parse(line.slice(6));
              if (data.type === "text") {
                setMessages((prev) => { const updated = [...prev]; const last = updated[updated.length - 1]; if (last.role === "assistant") updated[updated.length - 1] = { ...last, content: last.content + data.content }; return updated; });
              }
            } catch {}
          }
        }
      }
    } catch {
      setMessages((prev) => { const updated = [...prev]; const last = updated[updated.length - 1]; if (last.role === "assistant") updated[updated.length - 1] = { ...last, content: last.content || "抱歉，AI 服务暂时不可用。" }; return updated; });
    } finally { setStreaming(false); }
  };

  const renderMessage = (msg: Message) => {
    const isUser = msg.role === "user";
    const html = msg.content.replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>").replace(/\n/g, "<br/>");
    return (
      <div className={`flex gap-3 ${isUser ? "flex-row-reverse" : ""}`}>
        <div className={`w-8 h-8 rounded-full flex items-center justify-center flex-shrink-0 ${isUser ? "bg-primary text-white" : "bg-ai text-white"}`}>{isUser ? <User size={16} /> : <Bot size={16} />}</div>
        <div className={`max-w-[80%] rounded-2xl px-4 py-3 ${isUser ? "bg-primary text-white rounded-tr-sm" : "bg-white border border-slate-200 rounded-tl-sm"}`}>
          <div className={`text-sm leading-relaxed ${isUser ? "" : "text-slate-700"}`} dangerouslySetInnerHTML={{ __html: html }} />
        </div>
      </div>
    );
  };

  const currentModelInfo = availableModels.find(m => m.id === currentModel);
  const modelGroups = { premium: "高性能", fast: "快速响应", local: "本地部署" };
  const groupedModels = availableModels.reduce((acc, m) => { if (!acc[m.group]) acc[m.group] = []; acc[m.group].push(m); return acc; }, {} as Record<string, ModelInfo[]>);
  const groupIcons: Record<string, React.ReactNode> = { premium: <Zap size={14} />, fast: <Globe size={14} />, local: <Server size={14} /> };

  return (
    <div className="max-w-5xl mx-auto h-[calc(100vh-8rem)] flex gap-4">
      {/* History Sidebar */}
      <div className={`${showHistory ? "w-64" : "w-0"} transition-all duration-200 overflow-hidden flex-shrink-0`}>
        <div className="bg-white rounded-xl border border-slate-200 h-full flex flex-col">
          <div className="p-3 border-b border-slate-100 flex items-center justify-between">
            <span className="text-sm font-medium text-slate-700 flex items-center gap-1.5"><History size={14} />历史记录</span>
            <button onClick={newConversation} className="p-1 hover:bg-primary-50 rounded-lg text-primary" title="新对话"><Plus size={16} /></button>
          </div>
          <div className="flex-1 overflow-auto p-2 space-y-1">
            {conversations.length === 0 ? (
              <p className="text-xs text-slate-400 text-center py-8">暂无历史记录</p>
            ) : (
              conversations.map(conv => (
                <div key={conv.conversation_id} className={`group flex items-center gap-1 p-2 rounded-lg cursor-pointer transition ${activeConversationId === conv.conversation_id ? "bg-primary-50" : "hover:bg-slate-50"}`}>
                  <div className="flex-1 min-w-0" onClick={() => loadConversation(conv.conversation_id)}>
                    <p className="text-xs text-slate-700 truncate font-medium">{conv.title}</p>
                    <p className="text-[10px] text-slate-400">{conv.message_count} 条消息 · {new Date(conv.updated_at).toLocaleDateString("zh-CN")}</p>
                  </div>
                  <button onClick={(e) => { e.stopPropagation(); deleteConversation(conv.conversation_id); }} className="opacity-0 group-hover:opacity-100 p-1 hover:bg-danger-50 rounded text-danger transition"><Trash2 size={12} /></button>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Chat Area */}
      <div className="flex-1 flex flex-col min-w-0">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <button onClick={() => setShowHistory(!showHistory)} className={`p-2 rounded-lg transition ${showHistory ? "bg-primary-50 text-primary" : "hover:bg-slate-100 text-slate-500"}`} title="历史记录"><History size={18} /></button>
            <div>
              <h2 className="text-3xl font-bold text-slate-900">AI 选品顾问</h2>
              <p className="text-slate-500">多模型驱动的智能选品分析</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button onClick={saveConversation} disabled={saving || messages.length <= 1} className="px-3 py-1.5 text-xs rounded-lg border border-slate-200 hover:bg-primary-50 hover:border-primary/30 transition disabled:opacity-50 flex items-center gap-1" title="保存对话">
              {saving ? <Loader2 size={12} className="animate-spin" /> : <Save size={12} />}保存
            </button>
            <div className="relative" ref={pickerRef}>
              <button onClick={() => setShowModelPicker(!showModelPicker)} disabled={switchingModel} className="flex items-center gap-2 px-4 py-2 bg-white rounded-xl border border-slate-200 hover:border-primary/30 transition text-sm">
                {switchingModel ? <Loader2 size={16} className="animate-spin text-slate-400" /> : <Cpu size={16} className="text-primary" />}
                <span className="font-medium text-slate-700">{currentModelInfo?.name || currentModel}</span>
                <ChevronDown size={14} className="text-slate-400" />
              </button>
              {showModelPicker && (
                <div className="absolute right-0 top-full mt-2 w-72 bg-white rounded-xl border border-slate-200 shadow-lg z-50 overflow-hidden">
                  <div className="p-3 border-b border-slate-100"><p className="text-xs text-slate-400 font-medium">选择模型</p></div>
                  {Object.entries(groupedModels).map(([group, models]) => (
                    <div key={group}>
                      <div className="px-3 py-1.5 text-xs text-slate-400 font-medium flex items-center gap-1.5">{groupIcons[group]}{modelGroups[group as keyof typeof modelGroups] || group}</div>
                      {models.map(model => (
                        <button key={model.id} onClick={() => handleSwitchModel(model.id)} className={`w-full px-4 py-2.5 text-left flex items-center justify-between hover:bg-slate-50 transition ${currentModel === model.id ? "bg-primary-50" : ""}`}>
                          <div><p className="text-sm font-medium text-slate-700">{model.name}</p><p className="text-xs text-slate-400">{model.provider} · {model.description}</p></div>
                          {currentModel === model.id && <Check size={16} className="text-primary" />}
                        </button>
                      ))}
                    </div>
                  ))}
                  <div className="p-3 border-t border-slate-100"><a href="/settings" className="text-xs text-primary hover:underline">前往 API 配置管理密钥</a></div>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Messages */}
        <div className="flex-1 overflow-auto space-y-4 mb-4 pr-2">
          {messages.map((msg, i) => (<div key={i}>{renderMessage(msg)}</div>))}
          {streaming && messages[messages.length - 1]?.content === "" && (
            <div className="flex gap-3">
              <div className="w-8 h-8 rounded-full bg-ai text-white flex items-center justify-center"><Bot size={16} /></div>
              <div className="bg-white border border-slate-200 rounded-2xl rounded-tl-sm px-4 py-3"><Loader2 size={20} className="animate-spin text-ai" /></div>
            </div>
          )}
          <div ref={chatEndRef} />
        </div>

        {/* Input */}
        <div className="bg-white rounded-xl border border-slate-200 p-3 flex gap-3">
          <input type="text" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && handleSend()} placeholder="输入你的问题，如：分析 portable blender 这个品类..." disabled={streaming} className="flex-1 px-4 py-2 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-ai/20 disabled:opacity-50" />
          <button onClick={handleSend} disabled={!input.trim() || streaming} className="px-4 py-2 bg-ai text-white rounded-lg font-medium hover:bg-ai-600 disabled:opacity-50 transition flex items-center gap-2"><Send size={18} /></button>
        </div>
      </div>
    </div>
  );
}
