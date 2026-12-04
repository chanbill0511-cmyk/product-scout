"use client";

import { create } from "zustand";
import { useAuthStore } from "./authStore";
import { apiFetch as fetch } from "@/lib/api";

interface Product {
  id: string; asin: string; title: string; brand: string;
  category: string; price: number; rating: number;
  review_count: number; bsr_rank: number; image_url: string;
  listing_url: string;  // 产品链接（Amazon/1688）
  status: string;       // watching | planned | launched | dropped
  library_id?: string;  // ProductLibrary 记录 ID，用于删除
}

interface ProductStore {
  library: Product[];
  loading: boolean;
  addToLibrary: (product: Product) => void;
  removeFromLibrary: (id: string) => void;
  isInLibrary: (id: string) => boolean;
  fetchLibrary: () => Promise<void>;
  removeFromLibraryApi: (id: string) => Promise<void>;
  updateStatus: (productId: string, newStatus: string) => Promise<void>;
}

export const useProductStore = create<ProductStore>((set, get) => ({
  library: [],
  loading: false,

  addToLibrary: (product) => {
    const { library } = get();
    if (!library.find(p => p.id === product.id)) {
      set({ library: [...library, product] });
    }
  },

  removeFromLibrary: (id) => {
    set({ library: get().library.filter(p => p.id !== id) });
  },

  isInLibrary: (id) => get().library.some(p => p.id === id),

  fetchLibrary: async () => {
    set({ loading: true });
    try {
      const token = useAuthStore.getState().token;
      const headers: Record<string, string> = {};
      if (token) headers["Authorization"] = `Bearer ${token}`;
      const res = await fetch("/api/v1/library", { headers });
      const json = await res.json();
      if (json.success && json.data) {
        const products: Product[] = json.data.map((item: any) => ({
          id: item.product_id,
          library_id: item.id,  // ProductLibrary 记录 ID，用于删除
          asin: item.asin || "",
          title: item.title || "",
          brand: item.brand || "",
          category: item.category || "",
          price: item.price || 0,
          rating: item.rating || 0,
          review_count: item.review_count || 0,
          bsr_rank: item.bsr_rank || 0,
          image_url: item.image_url || "",
          listing_url: item.listing_url || "",
          status: item.status || "watching",
        }));
        set({ library: products });
      }
    } catch (e) {
      console.error("fetchLibrary failed:", e);
    } finally {
      set({ loading: false });
    }
  },

  removeFromLibraryApi: async (id: string) => {
    try {
      const token = useAuthStore.getState().token;
      const headers: Record<string, string> = {};
      if (token) headers["Authorization"] = `Bearer ${token}`;
      await fetch(`/api/v1/library/${id}`, { method: "DELETE", headers });
    } catch (e) {
      console.error("removeFromLibraryApi failed:", e);
    }
  },

  updateStatus: async (productId: string, newStatus: string) => {
    // 先乐观更新本地状态
    const { library } = get();
    set({
      library: library.map(p =>
        p.id === productId ? { ...p, status: newStatus } : p
      ),
    });
    // 调用后端 API
    try {
      const token = useAuthStore.getState().token;
      const libId = get().library.find(p => p.id === productId)?.library_id;
      const idForApi = libId || productId;
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (token) headers["Authorization"] = `Bearer ${token}`;
      await fetch(`/api/v1/library/${idForApi}`, {
        method: "PATCH",
        headers,
        body: JSON.stringify({ status: newStatus }),
      });
    } catch (e) {
      console.error("updateStatus failed:", e);
    }
  },
}));
