"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import { useRouter, usePathname } from "next/navigation";
import { useAuthStore } from "@/stores/authStore";
import {
  Search, TrendingUp, Shield, Bot, Package, Star, Settings, Menu, X,
  LayoutDashboard, BarChart3, LogOut, Download, FileSpreadsheet,
  Calculator, Crosshair, MessageSquare, Target, Compass, Eye,
} from "lucide-react";

const navItems = [
  { icon: LayoutDashboard, label: "仪表盘", href: "/dashboard" },
  { icon: Search, label: "市场探索", href: "/" },
  { icon: BarChart3, label: "产品对比", href: "/compare" },
  { icon: TrendingUp, label: "趋势预警", href: "/trends" },
  { icon: Shield, label: "风险扫描", href: "/risk" },
  { icon: Bot, label: "AI 顾问", href: "/advisor" },
  { icon: Package, label: "供应链", href: "/supply-chain" },
  { icon: Crosshair, label: "关键词研究", href: "/keyword-research" },
  { icon: Calculator, label: "利润计算", href: "/profit-calc" },
  { icon: Compass, label: "机会发现", href: "/niche-finder" },
  { icon: Eye, label: "关注列表", href: "/watchlist" },
  { icon: MessageSquare, label: "评论分析", href: "/review-analyzer" },
  { icon: Target, label: "Listing 优化", href: "/listing-optimizer" },
  { icon: Star, label: "选品库", href: "/library" },
  { icon: Download, label: "数据导出", href: "/export" },
  { icon: Settings, label: "API 配置", href: "/settings" },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const { user, loading, logout, checkAuth } = useAuthStore();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    checkAuth();
  }, []);

  useEffect(() => {
    if (!loading && !user) {
      router.replace("/login");
    }
  }, [user, loading, router]);

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-slate-50">
        <div className="animate-spin w-8 h-8 border-2 border-primary border-t-transparent rounded-full" />
      </div>
    );
  }

  if (!user) return null;

  const handleLogout = () => {
    logout();
    router.replace("/login");
  };

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Sidebar */}
      <aside className={`${sidebarOpen ? "translate-x-0" : "-translate-x-full"} lg:translate-x-0 fixed lg:static z-50 w-64 h-full bg-white border-r border-slate-200 flex flex-col transition-transform duration-200`}>
        <div className="p-5 border-b border-slate-200">
          <h1 className="text-xl font-bold text-primary">
            ProductScout
          </h1>
          <p className="text-xs text-slate-500 mt-1">亚马逊智能选品平台</p>
        </div>
        <nav className="flex-1 p-3 space-y-1 overflow-auto">
          {navItems.map((item) => {
            const isActive = pathname === item.href || (item.href !== "/" && pathname.startsWith(item.href));
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-3 px-4 py-2.5 rounded-lg transition-colors ${
                  isActive
                    ? "bg-primary-50 text-primary font-medium"
                    : "text-slate-600 hover:bg-primary-50 hover:text-primary"
                }`}
                onClick={() => setSidebarOpen(false)}
              >
                <item.icon size={20} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="p-4 border-t border-slate-200">
          <button
            onClick={handleLogout}
            className="flex items-center gap-2 w-full px-4 py-2 text-sm text-slate-500 hover:text-danger hover:bg-danger-50 rounded-lg transition"
          >
            <LogOut size={16} />
            退出登录
          </button>
          <div className="mt-2 text-xs text-slate-400">
            ProductScout v1.0 — MVP
          </div>
        </div>
      </aside>

      {/* Mobile overlay */}
      {sidebarOpen && (
        <div className="fixed inset-0 bg-black/30 z-40 lg:hidden" onClick={() => setSidebarOpen(false)} />
      )}

      {/* Main */}
      <div className="flex-1 flex flex-col overflow-hidden">
        <header className="h-14 bg-white border-b border-slate-200 flex items-center px-4 gap-4">
          <button className="lg:hidden" onClick={() => setSidebarOpen(true)}>
            <Menu size={20} />
          </button>
          <div className="flex-1" />
          <div className="flex items-center gap-3 text-sm text-slate-600">
            <span className="text-slate-400">{user.email}</span>
            <div className="w-8 h-8 rounded-full bg-primary text-white flex items-center justify-center text-xs font-bold">
              {user.display_name?.[0]?.toUpperCase() || "U"}
            </div>
          </div>
        </header>
        <main className="flex-1 overflow-auto p-6">
          {children}
        </main>
      </div>
    </div>
  );
}