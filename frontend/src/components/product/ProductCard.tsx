"use client";

import React from "react";
import Link from "next/link";
import { Star, TrendingUp, Shield } from "lucide-react";

interface ProductCardProps {
  id: string;
  asin: string;
  title: string;
  brand: string;
  category: string;
  price: number;
  rating: number;
  review_count: number;
  bsr_rank: number;
  image_url?: string;
  onAddToLibrary?: () => void;
  inLibrary?: boolean;
}

export default function ProductCard({ id, asin, title, brand, category, price, rating, review_count, bsr_rank, onAddToLibrary, inLibrary }: ProductCardProps) {
  return (
    <div className="bg-white rounded-xl border border-slate-200 p-5 hover:shadow-md hover:border-primary/30 transition-all group cursor-pointer">
      <h3 className="font-semibold text-slate-900 mb-2 line-clamp-2 group-hover:text-primary transition-colors">{title}</h3>
      <div className="flex items-center gap-2 text-sm text-slate-500 mb-3">
        <span className="px-2 py-0.5 bg-slate-100 rounded text-xs">{category}</span>
        <span>{brand}</span>
      </div>
      <div className="flex items-center justify-between">
        <span className="text-xl font-bold text-primary">${price}</span>
        <div className="flex items-center gap-1 text-amber-500">
          <Star size={16} fill="currentColor" />
          <span className="text-sm font-medium">{rating}</span>
          <span className="text-xs text-slate-400">({review_count})</span>
        </div>
      </div>
      <div className="mt-3 flex items-center justify-between">
        <div className="flex items-center gap-3 text-xs text-slate-400">
          <span className="flex items-center gap-1"><TrendingUp size={13} /> BSR #{bsr_rank}</span>
          <Link href={`/risk?asin=${asin}`} className="flex items-center gap-1 hover:text-primary"><Shield size={13} /> 风险</Link>
        </div>
        {onAddToLibrary && (
          <button
            onClick={(e) => { e.preventDefault(); onAddToLibrary(); }}
            className={`text-xs px-3 py-1 rounded-lg border transition ${
              inLibrary
                ? "bg-primary text-white border-primary"
                : "border-slate-200 text-slate-500 hover:border-primary hover:text-primary"
            }`}
          >
            {inLibrary ? "已收藏" : "收藏"}
          </button>
        )}
      </div>
    </div>
  );
}