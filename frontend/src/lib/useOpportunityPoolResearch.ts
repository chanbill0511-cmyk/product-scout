"use client";

import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { PoolOperation, PoolResult } from "@/lib/opportunityPoolTypes";
import { jobPath, opportunityError, useDiscoveryJob } from "@/lib/useDiscoveryJob";

export type EvidenceRequest = { operation: PoolOperation; asins: string[]; selling_price?: number; shipping_price?: number; fulfillment?: "FBA" | "FBM" };
type Jobs = { pricing: string[]; feedback_job?: string; fees_job?: string; restrictions_job?: string };

export function useOpportunityPoolResearch(initial: PoolResult, opportunityId: string) {
  const catalogUrl = `${jobPath}/${encodeURIComponent(initial.job_id)}`;
  const key = `productscout.opportunity-pool.research.v2:${initial.catalog_snapshot.root_job_id || initial.job_id}`;
  const quotes = useDiscoveryJob<{ asins: string[] }>(
    `productscout.opportunity-pool.pricing.v1:${initial.catalog_snapshot.root_job_id || initial.job_id}`, `${catalogUrl}/pricing`);
  const feedback = useDiscoveryJob<EvidenceRequest>(`${key}.feedback`, `${catalogUrl}/evidence`);
  const fees = useDiscoveryJob<EvidenceRequest>(`${key}.fees`, `${catalogUrl}/evidence`);
  const restrictions = useDiscoveryJob<EvidenceRequest>(`${key}.restrictions`, `${catalogUrl}/evidence`);
  const [jobs, setJobs] = useState<Jobs>({ pricing: [] });
  const [received, setReceived] = useState<PoolResult | null>(null);
  const [reading, setReading] = useState(false);
  const [readError, setReadError] = useState("");
  const [retry, setRetry] = useState(0);
  const [readAt, setReadAt] = useState(0);

  useEffect(() => {
    try {
      const stored = JSON.parse(sessionStorage.getItem(key) || "null") as Jobs | null;
      if (stored && Array.isArray(stored.pricing)) setJobs(stored);
    } catch { /* Search can proceed without session storage. */ }
  }, [key]);

  const quote = quotes.completed;
  const feedbackTask = feedback.completed;
  const feesTask = fees.completed;
  const restrictionsTask = restrictions.completed;
  useEffect(() => {
    const usable = (task: typeof quote) => task && ["succeeded", "partial", "failed"].includes(task.status) ? task.job_id : "";
    const newQuote = usable(quote);
    const newFeedback = usable(feedbackTask);
    const newFees = usable(feesTask);
    const newRestrictions = usable(restrictionsTask);
    if (!newQuote && !newFeedback && !newFees && !newRestrictions) return;
    setJobs(previous => ({
      pricing: newQuote && !previous.pricing.includes(newQuote) ? [...previous.pricing, newQuote].slice(-6) : previous.pricing,
      feedback_job: newFeedback || previous.feedback_job,
      fees_job: newFees || previous.fees_job,
      restrictions_job: newRestrictions || previous.restrictions_job,
    }));
  }, [quote, feedbackTask, feesTask, restrictionsTask]);

  const hasJobs = jobs.pricing.length > 0 || jobs.feedback_job || jobs.fees_job || jobs.restrictions_job;
  const keyword = initial.query.keyword;
  const catalogJobId = initial.job_id;
  useEffect(() => {
    if (!hasJobs && !retry) return;
    const abort = new AbortController();
    const query = new URLSearchParams();
    if (opportunityId) query.set("opportunity_id", opportunityId);
    for (const pricingJob of jobs.pricing) query.append("pricing_jobs", pricingJob);
    if (jobs.feedback_job) query.set("feedback_job", jobs.feedback_job);
    if (jobs.fees_job) query.set("fees_job", jobs.fees_job);
    if (jobs.restrictions_job) query.set("restrictions_job", jobs.restrictions_job);
    setReading(true);
    setReadError("");
    apiRequest<PoolResult>(`${catalogUrl}/pool?${query}`, { signal: abort.signal })
      .then(data => {
        if (abort.signal.aborted) return;
        if (data.job_id !== catalogJobId || data.query.keyword !== keyword) throw new Error("Unexpected opportunity pool");
        setReceived(data);
        setReadAt(Date.now());
        try { sessionStorage.setItem(key, JSON.stringify(jobs)); } catch { /* In-memory results remain available. */ }
      })
      .catch(error => {
        if (!abort.signal.aborted) setReadError(opportunityError(error, "暂时无法更新证据，已取得的结果仍可查看。"));
      })
      .finally(() => { if (!abort.signal.aborted) setReading(false); });
    return () => abort.abort();
  }, [catalogUrl, catalogJobId, opportunityId, jobs, key, keyword, hasJobs, retry]);

  return {
    result: received?.job_id === initial.job_id ? received : initial,
    quotes, feedback, fees, restrictions, readError, readAt, reading,
    refresh: () => setRetry(value => value + 1),
  };
}
