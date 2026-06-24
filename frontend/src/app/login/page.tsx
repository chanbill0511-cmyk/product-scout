"use client";

import React, { useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuthStore } from "@/stores/authStore";
import { Loader2, Eye, EyeOff, Shield, Zap } from "lucide-react";

export default function LoginPage() {
  const router = useRouter();
  const { login, register, user, loading } = useAuthStore();

  const [isRegister, setIsRegister] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!loading && user) {
      router.replace("/dashboard");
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
      const result = await register(email, password, displayName || email.split("@")[0]);
      if (result.success) {
        // 注册成功后自动登录
        const loginResult = await login(email, password);
        if (loginResult.success) {
          router.replace("/dashboard");
        }
      } else {
        setError(result.error || "注册失败");
      }
    } else {
      const result = await login(email, password);
      if (result.success) {
        router.replace("/dashboard");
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
                placeholder="admin@productscout.com"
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
                  placeholder="admin123"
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

          <div className="mt-6 text-center">
            <button
              onClick={() => { setIsRegister(!isRegister); setError(""); }}
              className="text-sm text-slate-400 hover:text-white transition"
            >
              {isRegister ? "已有账号？去登录" : "没有账号？去注册"}
            </button>
          </div>

          {!isRegister && (
            <div className="mt-4 p-3 rounded-lg bg-white/5 border border-white/5">
              <p className="text-xs text-slate-400 text-center">
                测试账号: <span className="text-slate-300">admin@productscout.com</span> / <span className="text-slate-300">admin123</span>
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}