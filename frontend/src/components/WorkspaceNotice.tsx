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
  const [peer, setPeer] = useState("");
  useEffect(() => {
    if (!["127.0.0.1","localhost"].includes(window.location.hostname)) return;
    const {port, hostname} = window.location;
    if ((port === "3000" && scope === "test") || (port === "3100" && scope === "production"))
      setPeer("http://" + hostname + (scope === "test" ? ":3100" : ":3000") + "/opportunities");
  }, [scope]);
  if (scope === "production") return <div role="status" className={`${printOnly ? "hidden print:block" : "print:hidden"} bg-emerald-50 px-4 py-1.5 text-center text-xs text-emerald-900`}>
    正式工作区 · 真实业务资料，估算仍需核价。{peer && !printOnly && <a className="underline" href={peer}>打开测试工作区</a>}
  </div>;
  return <div role="status" className={`${printOnly ? "hidden print:block" : "print:hidden"} bg-amber-50 px-4 py-2 text-center text-sm text-amber-950`}>
    {scope === "test" ? "测试工作区 · 用于试验与历史复核，记录不会自动进入正式采购。" : "工作区用途未确认，请勿用于采购。"}
    {peer && scope === "test" && !printOnly && <a className="underline" href={peer}>打开正式工作区</a>}
  </div>;
}
