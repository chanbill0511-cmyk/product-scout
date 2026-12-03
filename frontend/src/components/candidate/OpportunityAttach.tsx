"use client";
import { useState } from "react";
import Link from "next/link";
import { apiRequest } from "@/lib/api";
export default function OpportunityAttach({
  captureTaskId,
  detailTaskId,
  offerId,
  url,
}: {
  captureTaskId?: string;
  detailTaskId?: string;
  offerId?: string;
  url?: string;
}) {
  const [open, setOpen] = useState(false),
    [items, setItems] = useState<any[]>([]),
    [error, setError] = useState("");
  const show = async () => {
    setOpen(true);
    try {
      const x = await apiRequest<{ opportunities: any[] }>(
        "/api/v1/opportunities",
      );
      setItems(
        x.opportunities.filter(
          (item) => item.status === "active" || item.status === "watch",
        ),
      );
    } catch {
      setError("机会列表读取失败");
    }
  };
  const params = new URLSearchParams();
  if (captureTaskId && offerId) {
    params.set("capture_task_id", captureTaskId);
    if (detailTaskId) params.set("detail_task_id", detailTaskId);
    params.set("offer_id", offerId);
  } else if (url) params.set("offer_url", url);
  return (
    <div className="mt-2">
      {!open ? (
        <button
          className="text-xs text-blue-700 underline"
          onClick={() => void show()}
        >
          关联市场机会
        </button>
      ) : (
        <div className="rounded-lg border p-3 text-xs">
          <p>选择已有机会，再选择匹配的方案版本。</p>
          {error && <p role="alert">{error}</p>}
          {items.map((item) => (
            <Link
              key={item.opportunity_id}
              className="mt-2 block text-blue-700 underline"
              href={`/opportunities/${item.opportunity_id}?${params.toString()}`}
            >
              {item.presentation?.name_zh || item.keyword}
            </Link>
          ))}
          <Link
            className="mt-2 block text-blue-700 underline"
            href={`/opportunities?${params.toString()}`}
          >
            新建机会
          </Link>
        </div>
      )}
    </div>
  );
}
