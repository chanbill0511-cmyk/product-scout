export type SearchRun = {
  keyword: string;
  status: string;
  result_count: number | null;
  finished_at: string | null;
  error_category: string | null;
};

export type ScraperStatus = {
  connected: boolean;
  browser_ready: boolean;
  main_enabled: boolean | null;
  navigation_enabled: boolean | null;
  daily_visits: number | null;
  rate: { limit: number; used: number; wait_seconds: number } | null;
  waiting_seconds: number | null;
  queued: number | null;
  running: number | null;
  pause_reason: string | null;
  blocked_until: string | null;
  site_session: { state?: string; observed_at?: string };
  last_success: { at?: string; count?: number } | null;
  recent: SearchRun[] | null;
};

export type NextAction = {
  title: string;
  detail: string;
  label: string;
  href?: string;
  command?: "scraper-service/start" | "scraper-restart" | "scraper-open-login";
};

const settings = "/settings#scraper-control";
const login = { label: "打开登录与验证", command: "scraper-open-login" } as const;

export function sourcingAction(status: ScraperStatus): NextAction {
  if (!status.connected) {
    return { title: "1688 服务未连接", detail: "先恢复本地服务，再检查登录和访问频率。", label: "恢复采集服务", command: "scraper-service/start" };
  }
  if (status.main_enabled === false) {
    return { title: "1688 采集许可已关闭", detail: "可以查看历史记录。采集新商品前，请先核对许可。", label: "核对许可", href: "/settings#runtime-scraper_1688" };
  }
  if (status.navigation_enabled === false) {
    return { title: "1688 网页访问已暂停", detail: "采集服务已连接，请在设置里核对导航开关。", label: "查看导航设置", href: settings };
  }
  if (status.blocked_until && Date.parse(status.blocked_until) > Date.now()) {
    const until = new Date(status.blocked_until).toLocaleString("zh-CN", { hour12: false });
    if (status.pause_reason === "COLLECTION_PAUSED") {
      return { title: "1688 采集已自动暂停", detail: "10 分钟内连续 3 次异常。请检查网络和浏览器，" + until + " 后可以重试。", label: "查看采集设置", href: settings };
    }
    return { title: "1688 处于验证冷却期", detail: "请先完成平台验证，等到 " + until + " 后再搜索。", ...login };
  }
  if (status.main_enabled !== true || status.navigation_enabled !== true || !status.rate) {
    return { title: "1688 采集设置待确认", detail: "暂时无法读取许可或访问频率，请检查本地采集服务。", label: "核对采集设置", href: settings };
  }
  if (status.waiting_seconds && status.waiting_seconds > 0) {
    return { title: "1688 正在排队", detail: "已达到访问频率，约 " + status.waiting_seconds + " 秒后自动继续，无需重复提交。", label: "查看采集记录", href: "/supply-chain?tab=supplier1688&history=1" };
  }
  if (status.running || status.queued) {
    return { title: "1688 正在处理找货任务", detail: "运行 " + status.running + " 个 · 排队 " + status.queued + " 个。任务按顺序执行。", label: "查看采集记录", href: "/supply-chain?tab=supplier1688&history=1" };
  }
  const session = status.site_session?.state;
  if (session === "verification_required" || session === "login_required" || session === "guest") {
    return { title: session === "verification_required" ? "1688 需要平台验证" : "1688 需要登录",
      detail: "请在专用窗口完成操作，再回到这里重新检查。", ...login };
  }
  if (!status.browser_ready) {
    return { title: "1688 浏览器待启动", detail: "本地服务已连接。需要找新货源时，再启动专用浏览器。", label: "准备采集浏览器", command: "scraper-restart" };
  }
  if (session !== "signed_in" && status.last_success?.at && status.last_success.count
    && status.recent?.[0]?.status === "succeeded"
    && Date.parse(status.last_success.at) >= Date.now() - 86400000) {
    return { title: "1688 已取得商品列表", detail: "最近一次采集取得 " + status.last_success.count + " 条商品，登录状态待确认。", label: "去找货", href: "/supply-chain" };
  }
  if (session !== "signed_in") {
    return { title: "1688 登录状态待确认", detail: "浏览器已连接，请在专用窗口确认登录状态。", ...login };
  }
  return { title: "1688 浏览器已连接", detail: "已观察到登录状态。达到访问频率后，任务会自动排队。", label: "去找货", href: "/supply-chain" };
}

// The service returns newest first. A later successful search resolves older failures.
export function searchesToReview(runs: SearchRun[]) {
  const seen = new Set<string>();
  return runs.filter(run => {
    const key = run.keyword?.trim();
    if (!key || seen.has(key)) return false;
    seen.add(key);
    return ["failed", "interrupted", "partial"].includes(run.status)
      || (run.status === "succeeded" && run.result_count === 0);
  });
}

type SearchReply = {
  error?: string;
  data?: {
    task?: { status: string; task_type?: string };
    result?: { source?: string; results?: unknown[]; quality_gate?: { passed?: boolean } };
  };
};

export function hasReviewableListings(reply: SearchReply) {
  const { task, result } = reply.data ?? {};
  return reply.error === "SCRAPER_LOW_QUALITY" && task?.status === "succeeded"
    && task.task_type !== "enrich" && result?.source === "low_quality"
    && result.quality_gate?.passed === false && Array.isArray(result.results) && result.results.length > 0;
}
