"use client";

import { create } from "zustand";

interface Product {
  id: string; asin: string; title: string; brand: string;
  category: string; price: number; rating: number;
  review_count: number; bsr_rank: number; image_url: string;
}

interface ProductStore {
  library: Product[];
  addToLibrary: (product: Product) => void;
  removeFromLibrary: (id: string) => void;
  isInLibrary: (id: string) => boolean;
}

export const useProductStore = create<ProductStore>((set, get) => ({
  library: [],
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
}));