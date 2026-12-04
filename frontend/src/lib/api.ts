export class ApiError extends Error {
  status: number;
  requestId: string;
  detail?: unknown;

  constructor(message: string, status: number, requestId: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.requestId = requestId;
    this.detail = detail;
  }
}

export async function apiRequest<T>(
  path: string,
  init: RequestInit = {},
  timeoutMs = 20_000,
): Promise<T> {
  const response = await apiFetch(path, init, timeoutMs);
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload?.success === false) {
    throw new ApiError(
      payload?.message || payload?.detail || `请求失败 (${response.status})`,
      response.status,
      response.headers.get("X-Request-ID") || "",
      payload,
    );
  }
  return payload.data as T;
}

export async function apiFetch(
  path: string,
  init: RequestInit & { timeoutMs?: number } = {},
  timeoutMs = 20_000,
): Promise<Response> {
  const { timeoutMs: initTimeoutMs, ...requestInit } = init;
  const effectiveTimeoutMs = initTimeoutMs ?? timeoutMs;
  const requestId = crypto.randomUUID();
  const method = String(requestInit.method || "GET").toUpperCase();
  const maxAttempts = method === "GET" ? 3 : 1;
  let lastError: unknown;
  const isFormData = typeof FormData !== "undefined" && requestInit.body instanceof FormData;
  const headers = new Headers(requestInit.headers);
  if (!isFormData && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const target = typeof window !== "undefined" ? new URL(path, window.location.href) : null;
  if (!headers.has("Authorization") && target) {
    if (target.origin === window.location.origin && target.pathname.startsWith("/api/v1/")) {
      const token = window.localStorage.getItem("token");
      if (token) headers.set("Authorization", `Bearer ${token}`);
    }
  }

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    const controller = new AbortController();
    const forwardAbort = () => controller.abort();
    requestInit.signal?.addEventListener("abort", forwardAbort, { once: true });
    const timeout = window.setTimeout(() => controller.abort(), effectiveTimeoutMs);
    try {
      const response = await fetch(path, {
        ...requestInit,
        headers: (() => {
          const attemptHeaders = new Headers(headers);
          if (!attemptHeaders.has("X-Request-ID")) attemptHeaders.set("X-Request-ID", requestId);
          if (!attemptHeaders.has("X-Request-Attempt")) attemptHeaders.set("X-Request-Attempt", String(attempt));
          return attemptHeaders;
        })(),
        signal: controller.signal,
      });
      if (!response.ok) {
        const payload = await response.clone().json().catch(() => null);
        if (target && target.origin === window.location.origin && target.pathname.startsWith("/api/v1/") && !target.pathname.startsWith("/api/v1/auth/")) {
          if (payload?.detail?.code === "PASSWORD_CHANGE_REQUIRED") window.dispatchEvent(new Event("productscout:password-change-required"));
          if (response.status === 401 && payload?.detail?.code === "AUTHENTICATION_REQUIRED") window.dispatchEvent(new Event("productscout:authentication-required"));
        }
        const error = new ApiError(
          payload?.message || payload?.detail || `请求失败 (${response.status})`,
          response.status,
          requestId,
          payload,
        );
        if (attempt < maxAttempts && [502, 503, 504].includes(response.status)) {
          lastError = error;
          continue;
        }
        throw error;
      }
      return response;
    } catch (error) {
      lastError = error;
      if (error instanceof ApiError) throw error;
      if (error instanceof DOMException && error.name === "AbortError") {
        if (attempt < maxAttempts) continue;
        throw new ApiError("请求超时，请检查本地服务状态后重试", 408, requestId);
      }
      if (attempt >= maxAttempts) {
        throw new ApiError("无法连接 ProductScout 后端", 0, requestId, error);
      }
    } finally {
      window.clearTimeout(timeout);
      requestInit.signal?.removeEventListener("abort", forwardAbort);
    }
  }
  throw new ApiError("请求失败", 0, requestId, lastError);
}
