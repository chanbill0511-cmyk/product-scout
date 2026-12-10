"use client";

import { useEffect, useRef, useState } from "react";
import HealthSignal from "@/components/runtime/HealthSignal";
import Link from "next/link";
import { useRouter, usePathname } from "next/navigation";
import { ChevronDown, LogOut, Settings, SlidersHorizontal } from "lucide-react";
import { WorkspaceProvider, WorkspaceNotice } from "@/components/WorkspaceNotice";
import { useAuthStore } from "@/stores/authStore";

const navItems = [
  { label: "机会", href: "/opportunities" },
  { label: "找货", href: "/supply-chain" },
  { label: "候选", href: "/candidates" },
  { label: "待办", href: "/today" },
];
const secondaryNavItems = [
  { label: "卖家使用指南", href: "/seller-guide" },
  { label: "运行监控与准入", href: "/operations" },
  { label: "评论分析", href: "/review-analyzer" },
  { label: "资料管理", href: "/data-import" },
  { label: "候选比较", href: "/compare" },
  { label: "利润计算", href: "/profit-calc" },
  { label: "专项风险", href: "/risk" },
  { label: "关注记录", href: "/watchlist" },
  { label: "数据导出", href: "/export" },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const toolMenu = useRef<HTMLDivElement>(null);
  const toolButton = useRef<HTMLButtonElement>(null);
  const [toolsOpen, setToolsOpen] = useState(false);
  const accountMenu = useRef<HTMLDetailsElement>(null);
  const { user, loading, logout, expireSession, checkAuth, requirePasswordChange } = useAuthStore();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    checkAuth();
  }, []);

  useEffect(() => {
    if (!toolsOpen) return;
    const closeOnOutsidePress = (event: PointerEvent) => {
      if (event.target instanceof Node && !toolMenu.current?.contains(event.target)) {
        setToolsOpen(false);
      }
    };
    document.addEventListener("pointerdown", closeOnOutsidePress, true);
    return () => document.removeEventListener("pointerdown", closeOnOutsidePress, true);
  }, [toolsOpen]);

  useEffect(() => {
    window.addEventListener("productscout:password-change-required",requirePasswordChange);
    window.addEventListener("productscout:authentication-required",expireSession);
    return () => {window.removeEventListener("productscout:password-change-required",requirePasswordChange);window.removeEventListener("productscout:authentication-required",expireSession);};
  }, [requirePasswordChange,expireSession]);

  useEffect(() => {
    if (!loading && (!user || user.setup_required)) {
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

  if (!user || user.setup_required) return null;

  const handleLogout = () => {
    logout();
    router.replace("/login");
  };

  const at = (href: string) => pathname === href || pathname.startsWith(href + "/");
  return (
    <div className="product-app">
      <header className="app-header">
        <div className="app-header-inner">
          <Link href="/opportunities" className="app-wordmark">ProductScout</Link>
          <nav id="main-navigation" aria-label="主导航" className="app-nav">
            {navItems.map(({ href, label }) => <Link key={href} href={href} aria-current={at(href) ? "page" : undefined}>{label}</Link>)}
          </nav>
          <div className="app-header-actions">
            <div className="app-menu" ref={toolMenu} onBlur={(event) => {
              if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setToolsOpen(false);
            }} onKeyDown={(event) => {
              if (event.key !== "Escape" || !toolsOpen) return;
              event.preventDefault();
              setToolsOpen(false);
              toolButton.current?.focus();
            }}>
              <button type="button" className="app-icon-button" ref={toolButton} aria-label="工具"
                aria-expanded={toolsOpen} aria-controls="app-tool-links" onClick={() => setToolsOpen(open => !open)}>
                <SlidersHorizontal size={17} aria-hidden="true"/><span className="hidden sm:inline">工具</span><ChevronDown className="hidden sm:block" size={13} aria-hidden="true"/>
              </button>
              <nav id="app-tool-links" aria-label="工具导航" className={toolsOpen ? "app-menu-panel" : "hidden"} hidden={!toolsOpen}>
                {secondaryNavItems.map(({ href, label }) => <Link key={href} href={href} aria-current={at(href) ? "page" : undefined} onClick={(event) => {
                  if (event.detail === 0) toolButton.current?.focus();
                  setToolsOpen(false);
                }}>{label}</Link>)}
              </nav>
            </div>
            <Link href="/settings" className="app-icon-button" aria-label="设置" aria-current={at("/settings") ? "page" : undefined}><Settings size={19} aria-hidden="true"/></Link>
            <details className="app-menu" ref={accountMenu} onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false; }} onKeyDown={(event) => { if (event.key === "Escape") { event.currentTarget.open = false; event.currentTarget.querySelector("summary")?.focus(); } }}>
              <summary aria-label="账号菜单" className="app-account">{user.display_name?.[0]?.toUpperCase() || "U"}</summary>
              <div className="app-menu-panel"><span className="border-b border-slate-200 px-3 py-2 text-xs text-slate-600">{user.display_name || "当前账号"}</span><button type="button" onClick={handleLogout}><LogOut size={15}/>退出登录</button></div>
            </details>
          </div>
        </div>
      </header>
      <WorkspaceProvider><WorkspaceNotice/>{pathname!=="/operations"&&<HealthSignal/>}<div className="app-main">{children}</div></WorkspaceProvider>
    </div>
  );
}
