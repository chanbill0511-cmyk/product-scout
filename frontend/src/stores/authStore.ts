"use client";

import { create } from "zustand";

interface User {
  id: string;
  email: string;
  display_name: string;
}

interface AuthStore {
  user: User | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<{ success: boolean; error?: string }>;
  register: (email: string, password: string, displayName: string) => Promise<{ success: boolean; error?: string }>;
  logout: () => void;
  checkAuth: () => Promise<void>;
}

export const useAuthStore = create<AuthStore>((set, get) => ({
  user: null,
  token: null,
  loading: true,

  login: async (email: string, password: string) => {
    try {
      const res = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const data = await res.json();
      if (data.success && data.data) {
        const { access_token, user } = data.data;
        localStorage.setItem("token", access_token);
        set({ user, token: access_token, loading: false });
        return { success: true };
      }
      return { success: false, error: data.detail || "登录失败" };
    } catch {
      return { success: false, error: "网络错误，请检查后端是否启动" };
    }
  },

  register: async (email: string, password: string, displayName: string) => {
    try {
      const res = await fetch("/api/v1/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password, display_name: displayName }),
      });
      const data = await res.json();
      if (data.success) {
        return { success: true };
      }
      return { success: false, error: data.detail || "注册失败" };
    } catch {
      return { success: false, error: "网络错误" };
    }
  },

  logout: () => {
    localStorage.removeItem("token");
    set({ user: null, token: null, loading: false });
  },

  checkAuth: async () => {
    const token = localStorage.getItem("token");
    if (!token) {
      set({ loading: false });
      return;
    }
    try {
      const res = await fetch("/api/v1/auth/me", {
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await res.json();
      if (data.success && data.data) {
        set({ user: data.data, token, loading: false });
      } else {
        localStorage.removeItem("token");
        set({ user: null, token: null, loading: false });
      }
    } catch {
      set({ loading: false });
    }
  },
}));