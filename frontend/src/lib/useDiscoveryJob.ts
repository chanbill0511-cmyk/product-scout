"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, apiRequest } from "@/lib/api";

export const jobPath = "/api/v1/opportunities/discover/jobs";

type Measurement = { value?: number; unit?: string };
type Measurements = Partial<Record<"length" | "width" | "height" | "weight", Measurement>>;
type Classification = { classificationId?: string; displayName?: string };
type SalesRank = { rank?: number; title?: string };
export type ResultRow = {
  asin: string; title?: string | null; brand?: string; main_image_url?: string | null;
  marketplace?: string; product_type?: string | null; variation_role?: string;
  observed_at?: string; source_evidence_id?: string; catalog_classification?: Classification | null;
  browse_nodes?: { marketplaceId?: string; classifications?: Classification[] }[];
  dimensions?: { marketplaceId?: string; item?: Measurements; package?: Measurements }[];
  package_quantity?: number | null;
  item_count?: number | null;
  sales_ranks?: { marketplaceId?: string; classificationRanks?: SalesRank[]; displayGroupRanks?: SalesRank[] }[];
};
export type Catalog = { result_id: string | null; products: ResultRow[]; observed_at: string; cache_hit: boolean };
export type DiscoveryJob = {
  job_id: string; status: string; catalog?: Catalog; error_code?: string; retry_not_before?: string | null;
  scope: { marketplace: string; keyword: string };
  parameters?: { keyword?: string; asins?: string[]; identifier_only?: boolean };
};
type StoredJob = { body: string; request_id: string; job?: string };

const errors: Record<string, string> = {
  TIMEOUT: "Amazon 查询超时，可以重新查询。",
  HTTP_429: "Amazon 查询达到限流，请稍后重试。",
  CATALOG_RESPONSE_INVALID: "Amazon 目录返回的数据无法核验，请稍后重试。",
  HTTP_401: "Amazon 授权未通过，请核对账号和凭证。",
  HTTP_403: "Amazon 拒绝访问，请核对当前操作所需的授权角色。",
  SP_API_UNCONFIGURED: "请先配置 Amazon SP-API。",
  INTEGRATION_DISABLED: "Amazon SP-API 已停用。",
  INTEGRATION_BUDGET_EXHAUSTED: "Amazon 当日调用额度已用完。",
  POOL_NO_NEXT_PAGE: "本批目录已经没有可追加的页面。",
  SELLER_ID_REQUIRED: "请先配置当前卖家 ID，再核对上架限制。",
  POOL_FEE_SCENARIO_REQUIRED: "请填写售价、买家运费和履约方式。",
  POOL_RESEARCH_SAMPLE_LIMIT: "所选 ASIN 数量超出本次核对范围。",
  DISCOVERY_EXPIRED: "目录结果已过期，请重新查询。",
  PROCESS_INTERRUPTED: "任务随服务重启中断，可以重新查询。",
  CREDENTIAL_SCOPE_CHANGED: "Amazon 账号或授权发生变化，请重新查询。",
  RESEARCH_QUEUE_FULL: "Amazon 查询队列已满，请稍后重试。",
  RESEARCH_JOB_NOT_FOUND: "当前会话无法读取这项任务，请重新查询。",
  AUTHENTICATION_REQUIRED: "请登录后继续研究。",
  CANCELLED: "查询已取消。",
  REVISION_CONFLICT: "机会资料已更新，请核对最新版本后再保存。",
};

export function opportunityError(error: unknown, fallback: string) {
  if (error instanceof ApiError) {
    const detail = (error.detail as { detail?: { message?: string; code?: string } })?.detail;
    if (typeof detail?.message === "string") return detail.message;
    if (detail?.code && errors[detail.code]) return errors[detail.code];
  }
  return fallback;
}

function remember(key: string, value: StoredJob | null) {
  try {
    if (value) sessionStorage.setItem(key, JSON.stringify(value));
    else sessionStorage.removeItem(key);
  } catch { /* The task can run without browser storage. */ }
}

export function useDiscoveryJob<Body extends object>(storageKey: string, submitPath = jobPath,
  migrate?: (value: unknown) => Body | null) {
  const pending = useRef<StoredJob | null>(null);
  const submitController = useRef<AbortController | null>(null);
  const [restoredBody, setRestoredBody] = useState<Body | null>(null);
  const [job, setJob] = useState("");
  const [status, setStatus] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [completed, setCompleted] = useState<DiscoveryJob | null>(null);
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState(false);
  const [pollRevision, setPollRevision] = useState(0);

  useEffect(() => {
    try {
      const raw = JSON.parse(sessionStorage.getItem(storageKey) || "null") as StoredJob | null;
      const legacy = raw && typeof raw.body !== "string" ? migrate?.(raw) : null;
      const value = legacy && raw ? { ...raw, body: JSON.stringify(legacy) } : raw;
      if (value && typeof value.body === "string" && typeof value.request_id === "string") {
        setRestoredBody(JSON.parse(value.body) as Body);
        pending.current = value;
        setJob(value.job || "");
      }
    } catch { /* An obsolete session cannot block a new lookup. */ }
    return () => submitController.current?.abort();
  }, [storageKey, migrate]);

  useEffect(() => {
    if (!job) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      try {
        const task = await apiRequest<DiscoveryJob>(`${jobPath}/${encodeURIComponent(job)}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (task.job_id !== job) throw new Error("Unexpected job identity");
        setStatus(task.status);
        if (task.status === "queued" || task.status === "running") {
          timer = setTimeout(read, 1000);
          return;
        }
        setJob("");
        setCompleted(task);
        if (task.status !== "succeeded" && task.status !== "partial") {
          setError(errors[task.error_code || ""] || "本次 Amazon 查询失败，可以重新查询。");
        }
        if (["failed", "cancelled", "interrupted", "conflict"].includes(task.status)) remember(storageKey, null);
        pending.current = null;
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 404) {
          remember(storageKey, null);
          pending.current = null;
          setJob("");
        } else {
          setPollError(true);
        }
        setError(opportunityError(error, "暂时无法读取任务进度，可以继续读取。"));
      }
    }
    void read();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [job, pollRevision, storageKey]);

  async function start(input: Body) {
    if (submitController.current || job) return;
    const controller = new AbortController();
    submitController.current = controller;
    const body = JSON.stringify(input);
    const request = pending.current?.body === body && !pending.current.job ? pending.current : { body, request_id: crypto.randomUUID() };
    pending.current = request;
    remember(storageKey, request);
    setSubmitting(true);
    setError("");
    setPollError(false);
    try {
      const task = await apiRequest<DiscoveryJob>(submitPath, {
        method: "POST", body: JSON.stringify({ ...input, request_id: request.request_id }), signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      remember(storageKey, { ...request, job: task.job_id });
      setStatus(task.status);
      setJob(task.job_id);
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 408) {
        remember(storageKey, null);
        pending.current = null;
      }
      setError(opportunityError(error, "查询提交未确认，可使用相同条件重试。"));
    } finally {
      submitController.current = null;
      if (!controller.signal.aborted) setSubmitting(false);
    }
  }

  function resume() {
    setPollError(false);
    setError("");
    setPollRevision(value => value + 1);
  }

  async function cancel() {
    try {
      await apiRequest(`${jobPath}/${encodeURIComponent(job)}/cancel`, { method: "POST" });
      resume();
    } catch (error) {
      setError(opportunityError(error, "取消未确认，可继续查看任务。"));
    }
  }

  function clear() {
    remember(storageKey, null);
    pending.current = null;
    setCompleted(null);
    setError("");
  }

  return { busy: submitting || !!job, job, status, completed, restoredBody, error, pollError, start, resume, cancel, clear };
}
