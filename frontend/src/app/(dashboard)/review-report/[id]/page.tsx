"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import CloudReviewReportView, { reportApi, type Report } from "@/components/candidate/CloudReviewReportView";
import { apiRequest } from "@/lib/api";

export default function ArchivedReviewReport() {
  const params = useParams<{id: string}>();
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<Report>(`${reportApi}/${encodeURIComponent(params.id)}`, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setReport(data);
    }).catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => controller.abort();
  }, [params.id]);
  if (error) return <p role="alert">无法读取此评论报告，请从机会内的分析记录重新打开。</p>;
  if (!report) return <p role="status">正在读取归档报告…</p>;
  const subject = report.subject;
  return <main className="mx-auto max-w-[1240px]">
    {subject.opportunity_id && <Link className="mb-4 inline-block text-sm text-teal-800 underline print:hidden"
      href={`/opportunities/${encodeURIComponent(subject.opportunity_id)}?workspace=references&review_asin=${subject.asin}`}>返回市场与竞品</Link>}
    <CloudReviewReportView report={report} key={report.id} full />
  </main>;
}
