import { useCallback, useEffect, useRef, useState } from "react";
import { apiRequest } from "@/lib/api";
import { opportunityError } from "@/lib/useDiscoveryJob";

export type PreviewPrice = {
  state: "unqueried" | "observed" | "historical" | "no_price" | "unavailable" | "parent";
  price_min_usd?: number | null;
  price_max_usd?: number | null;
  offer_count?: number;
  observed_at?: string;
  error_code?: string;
};

export type PageReviewInput = {
  rating: number | null;
  rating_count: number | null;
  review_count: number | null;
  scope: "page" | "variation" | "child";
};

export type CatalogRank = { category_id: string; category: string; rank: number };

export type CatalogObservations = {
  review: (PageReviewInput & { observed_at: string; source_url: string }) | null;
  tracking: {
    enabled: boolean;
    last_checked_at: string | null;
    status: "pending" | "paused" | "account_changed" | "observed" | "partial" | "unavailable" | "deferred" | null;
  };
  window_start: string;
  window_end: string;
  days: {
    day: string;
    quote: { price_min_usd: number; price_max_usd: number } | null;
    ranks: CatalogRank[];
  }[];
};

export type PreviewLookup<T> = { path: string; data?: T; error?: string };

export function useCatalogPreviewMetrics(path: string, requestPrice = true) {
  const [quote, setQuote] = useState<PreviewLookup<PreviewPrice>>();
  const [observations, setObservations] = useState<PreviewLookup<CatalogObservations> & { busy: boolean }>();
  const observationsRequest = useRef<AbortController | null>(null);
  const [quoteRetry, setQuoteRetry] = useState(0);

  useEffect(() => {
    if (!path || !requestPrice) return;
    const controller = new AbortController();
    apiRequest<PreviewPrice>(`${path}/price`, { method: "POST", signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted) setQuote({ path, data });
      })
      .catch(error => {
        if (!controller.signal.aborted) setQuote({ path, error: opportunityError(error, "暂时无法读取报价") });
      });
    return () => controller.abort();
  }, [path, quoteRetry, requestPrice]);

  const requestObservations = useCallback(async (suffix = "", input?: PageReviewInput | { enabled: boolean }) => {
    if (!path) return false;
    observationsRequest.current?.abort();
    const controller = new AbortController();
    observationsRequest.current = controller;
    setObservations(previous => ({ path, busy: true, data: previous?.path === path ? previous.data : undefined }));
    try {
      const data = await apiRequest<CatalogObservations>(`${path}/observations${suffix}`, {
        method: input ? "PUT" : "GET", body: input ? JSON.stringify(input) : undefined, signal: controller.signal,
      });
      if (controller.signal.aborted) return false;
      setObservations({ path, data, busy: false });
      return true;
    } catch (error) {
      if (!controller.signal.aborted) {
        const message = opportunityError(error, input ? "保存失败，请重试" : "暂时无法读取商品观测");
        setObservations(previous => ({ path, data: previous?.data, error: message, busy: false }));
      }
      return false;
    }
  }, [path]);

  useEffect(() => {
    void requestObservations();
    return () => observationsRequest.current?.abort();
  }, [requestObservations]);

  return {
    quote: quote?.path === path ? quote : undefined,
    observations: observations?.path === path ? observations : undefined,
    retryQuote: requestPrice ? () => { setQuote(undefined); setQuoteRetry(value => value + 1); } : undefined,
    reloadObservations: () => requestObservations(),
    savePageReview: (input: PageReviewInput) => requestObservations("/review", input),
    setTracking: (enabled: boolean) => requestObservations("/tracking", { enabled }),
  };
}
