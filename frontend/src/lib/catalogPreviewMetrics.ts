import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import { opportunityError } from "@/lib/useDiscoveryJob";

export type PreviewPrice = {
  state: "observed" | "historical" | "no_price" | "unavailable" | "parent";
  price_min_usd?: number;
  price_max_usd?: number;
  offer_count?: number;
  observed_at?: string;
  error_code?: string;
};

export type MarketMetrics = {
  keepa_status: string;
  sellersprite_status: string;
  keepa?: {
    listed_on: string | null;
    tracked_on: string | null;
    rank_category: string | null;
    weeks: { week: string; price_usd: number | null; rank: number | null }[];
  } | null;
  sellersprite?: {
    listed_on: string | null;
    rating: number | null;
    rating_count: number | null;
    revenue_usd: number | null;
    revenue_month: string;
    revenue_scope: "parent" | "child";
  } | null;
};

export type PreviewLookup<T> = { path: string; data?: T; error?: string };

export function useCatalogPreviewMetrics(path: string) {
  const [quote, setQuote] = useState<PreviewLookup<PreviewPrice>>();
  const [market, setMarket] = useState<PreviewLookup<MarketMetrics>>();
  const [quoteRetry, setQuoteRetry] = useState(0);

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    apiRequest<PreviewPrice>(`${path}/price`, { method: "POST", signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted) setQuote({ path, data });
      })
      .catch(error => {
        if (!controller.signal.aborted) setQuote({ path, error: opportunityError(error, "暂时无法读取报价") });
      });
    return () => controller.abort();
  }, [path, quoteRetry]);

  async function loadMarket() {
    setMarket({ path });
    try {
      const data = await apiRequest<MarketMetrics>(`${path}/market-metrics`, { method: "POST" });
      setMarket(current => current?.path === path ? { path, data } : current);
    } catch (error) {
      const message = opportunityError(error, "暂时无法读取补充数据");
      setMarket(current => current?.path === path ? { path, error: message } : current);
    }
  }

  return {
    quote: quote?.path === path ? quote : undefined,
    market: market?.path === path ? market : undefined,
    retryQuote: () => { setQuote(undefined); setQuoteRetry(value => value + 1); },
    loadMarket,
  };
}
