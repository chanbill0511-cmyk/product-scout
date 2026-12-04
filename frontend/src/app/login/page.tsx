"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuthStore } from "@/stores/authStore";
import {apiRequest} from "@/lib/api";
import { Loader2, Eye, EyeOff, Shield, Zap } from "lucide-react";

export default function LoginPage() {
  const router = useRouter();
  const { login, register, user, loading, checkAuth, changePassword, logout } = useAuthStore();

  const [isRegister, setIsRegister] = useState(false);
  const [registrationAllowed,setRegistrationAllowed]=useState(false);
  const [statusError,setStatusError]=useState("");
  const [currentPassword,setCurrentPassword]=useState("");
  const [newPassword,setNewPassword]=useState("");
  const [confirmPassword,setConfirmPassword]=useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    apiRequest<{initialized:boolean;registration_allowed:boolean}>("/api/v1/auth/status").then(status=>{setRegistrationAllowed(status.registration_allowed);if(!status.initialized && status.registration_allowed)setIsRegister(true);}).catch(()=>setStatusError("无法读取账号初始化状态，请确认本地服务可用。"));
  }, []);

  useEffect(() => {
    if (!loading && user && !user.setup_required) {
      router.replace("/");
    }
  }, [user, loading, router]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);

    if (!email.trim() || !password.trim()) {
      setError("请填写邮箱和密码");
      setSubmitting(false);
      return;
    }

    if (isRegister) {
      if (Array.from(password).length < 12 || new TextEncoder().encode(password).length > 72) {setError("密码至少 12 个字符，且不超过 72 个 UTF-8 字节。");setSubmitting(false);return;}
      const result = await register(email, password, displayName || email.split("@")[0]);
      if (result.success) {
        if (!result.setup_required) router.replace("/");
      } else {
        setError(result.error || "注册失败");
      }
    } else {
      const result = await login(email, password);
      if (result.success) {
        if (!result.setup_required) router.replace("/");
      } else {
        setError(result.error || "登录失败");
      }
    }
    setSubmitting(false);
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-900 via-primary-900 to-slate-800">
        <Loader2 size={32} className="animate-spin text-white" />
      </div>
    );
  }

  if (user?.setup_required) return <div className="grid min-h-screen place-items-center bg-slate-900 p-4"><form onSubmit={async event=>{event.preventDefault();setError("");if(Array.from(newPassword).length<12 || new TextEncoder().encode(newPassword).length>72 || newPassword==="admin123")return setError("新密码至少 12 个字符，且不超过 72 个 UTF-8 字节。");if(newPassword!==confirmPassword)return setError("两次新密码不一致。");setSubmitting(true);const result=await changePassword(currentPassword,newPassword);setSubmitting(false);if(result.success){setCurrentPassword("");setNewPassword("");setConfirmPassword("");router.replace("/");}else setError(result.error || "密码修改未完成。");}} className="w-full max-w-md space-y-4 rounded-2xl border border-white/10 bg-white/10 p-8 text-white"><h1 className="text-xl font-semibold">请先设置新密码</h1><p className="text-sm text-slate-300">当前账号需要先更换初始密码，完成后才能使用业务功能。密码由你自行设置。</p>{error && <p role="alert" className="text-sm text-red-300">{error}</p>}<label className="block text-sm">当前密码<input type="password" autoComplete="current-password" value={currentPassword} onChange={event=>setCurrentPassword(event.target.value)} required className="mt-1 w-full rounded-lg bg-white/10 p-3" /></label><label className="block text-sm">新密码（至少 12 个字符）<input type="password" autoComplete="new-password" value={newPassword} onChange={event=>setNewPassword(event.target.value)} required className="mt-1 w-full rounded-lg bg-white/10 p-3" /></label><label className="block text-sm">确认新密码<input type="password" autoComplete="new-password" value={confirmPassword} onChange={event=>setConfirmPassword(event.target.value)} required className="mt-1 w-full rounded-lg bg-white/10 p-3" /></label><button disabled={submitting} className="w-full rounded-lg bg-blue-600 p-3 disabled:opacity-50">{submitting ? "保存中…" : "设置密码并继续"}</button><button type="button" onClick={()=>{logout();setCurrentPassword("");setNewPassword("");setConfirmPassword("");}} className="text-sm text-slate-300 underline">退出登录</button></form></div>;
  if (user) return null;

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-900 via-primary-900 to-slate-800 p-4">
      {/* Background decoration */}
      <div className="absolute inset-0 overflow-hidden">
        <div className="absolute -top-40 -right-40 w-96 h-96 bg-primary/20 rounded-full blur-3xl" />
        <div className="absolute -bottom-40 -left-40 w-96 h-96 bg-ai/20 rounded-full blur-3xl" />
      </div>

      <div className="relative w-full max-w-md">
        {/* Logo */}
        <div className="text-center mb-8">
          <div className="flex items-center justify-center gap-3 mb-2">
            <div className="w-14 h-14 rounded-2xl flex items-center justify-center" style={{ background: "linear-gradient(135deg, #2563EB, #7C3AED)", boxShadow: "0 8px 32px rgba(37, 99, 235, 0.3)" }}>
              <svg viewBox="0 0 48 48" fill="none" className="w-7 h-7">
                <circle cx="24" cy="24" r="20" stroke="white" strokeWidth="2.5" fill="none"/>
                <path d="M24 6 L30 18 L24 14 L18 18 Z" fill="white" opacity="0.9"/>
                <circle cx="24" cy="24" r="5" fill="white"/>
                <line x1="24" y1="29" x2="24" y2="42" stroke="white" strokeWidth="2.5" strokeLinecap="round"/>
                <line x1="16" y1="38" x2="32" y2="38" stroke="white" strokeWidth="2" strokeLinecap="round" opacity="0.6"/>
              </svg>
            </div>
          </div>
          <h1 className="text-2xl font-bold text-white">ProductScout</h1>
          <p className="text-slate-400 text-sm mt-1">亚马逊智能选品平台</p>
        </div>

        {/* Card */}
        <div className="bg-white/10 backdrop-blur-lg rounded-2xl border border-white/10 p-8 shadow-2xl">
          <h2 className="text-xl font-semibold text-white mb-6">
            {isRegister ? "创建账号" : "登录"}
          </h2>

          {statusError && <p role="alert" className="mb-4 text-sm text-amber-300">{statusError}</p>}
          {isRegister && <p className="mb-4 text-sm text-slate-300">首次使用：创建本地所有者账号。密码至少 12 个字符，且不超过 72 个 UTF-8 字节。</p>}
          {error && (
            <div className="mb-4 p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-300 text-sm">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            {isRegister && (
              <div>
                <label className="block text-sm text-slate-300 mb-1">昵称</label>
                <input
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="请输入昵称"
                  className="w-full px-4 py-2.5 bg-white/5 border border-white/10 rounded-xl text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary/50 transition"
                />
              </div>
            )}

            <div>
              <label className="block text-sm text-slate-300 mb-1">邮箱</label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="请输入邮箱"
                className="w-full px-4 py-2.5 bg-white/5 border border-white/10 rounded-xl text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary/50 transition"
                autoFocus
              />
            </div>

            <div>
              <label className="block text-sm text-slate-300 mb-1">密码</label>
              <div className="relative">
                <input
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={isRegister ? "至少 12 个字符" : "请输入密码"}
                  className="w-full px-4 py-2.5 pr-10 bg-white/5 border border-white/10 rounded-xl text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-primary/50 focus:border-primary/50 transition"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white"
                >
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 bg-gradient-to-r from-primary to-ai text-white rounded-xl font-medium hover:opacity-90 disabled:opacity-50 transition flex items-center justify-center gap-2"
            >
              {submitting ? (
                <Loader2 size={18} className="animate-spin" />
              ) : isRegister ? (
                <>
                  <Shield size={18} />
                  注册
                </>
              ) : (
                <>
                  <Zap size={18} />
                  登录
                </>
              )}
            </button>
          </form>

          {registrationAllowed && <div className="mt-6 text-center">
            <button
              onClick={() => { setIsRegister(!isRegister); setError(""); }}
              className="text-sm text-slate-400 hover:text-white transition"
            >
              {isRegister ? "已有账号？去登录" : "没有账号？去注册"}
            </button>
          </div>}
        </div>
      </div>
    </div>
  );
}
