"use client";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { apiFetch } from "@/lib/api";

const Scope = createContext("unknown");

export function useWorkspaceScope() { return useContext(Scope); }

export function WorkspaceProvider({children}: {children: ReactNode}) {
  const [scope, setScope] = useState("unknown");
  useEffect(() => {
    const controller = new AbortController();
    apiFetch("/api/v1/auth/status", {signal: controller.signal}).then(response => {
      if (!controller.signal.aborted) setScope(response.headers.get("X-Workspace-Scope") || "unknown");
    }).catch(() => {});
    return () => controller.abort();
  }, []);
  return <Scope.Provider value={scope}>{children}</Scope.Provider>;
}

export function WorkspaceNotice({printOnly = false}: {printOnly?: boolean}) {
  const scope = useContext(Scope);
  if (scope === "production") return null;
  return <div role="status" className={`${printOnly ? "hidden print:block" : "print:hidden"} bg-amber-50 px-4 py-2 text-center text-sm text-amber-950`}>
    {scope === "test" ? "测试工作区 · 所有商品、报价和决策均为测试数据，不用于实际采购。" : "工作区用途未确认，请勿用于采购。"}
  </div>;
}
