"use client";

import { create } from "zustand";
import { ApiError, apiFetch as fetch } from "@/lib/api";

interface User {
  id: string;
  email: string;
  display_name: string;
  is_owner?: boolean;
  setup_required?: boolean;
}

interface AuthStore {
  user: User | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<{ success: boolean; error?: string; setup_required?:boolean }>;
  register: (email: string, password: string, displayName: string) => Promise<{ success: boolean; error?: string; setup_required?:boolean }>;
  changePassword: (currentPassword:string, newPassword:string) => Promise<{success:boolean;error?:string}>;
  requirePasswordChange: () => void;
  logout: () => void;
  expireSession: () => void;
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
        user.setup_required = Boolean(data.data.setup_required ?? user.setup_required);
        localStorage.setItem("token", access_token);
        set({ user, token: access_token, loading: false });
        return { success: true, setup_required: user.setup_required };
      }
      return { success: false, error: typeof data.detail === "string" ? data.detail : "登录失败" };
    } catch (error) {
      return { success: false, error: error instanceof ApiError ? error.message : "网络错误，请检查后端是否启动" };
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
      if (data.success && data.data) {
        const {access_token,user}=data.data;
        user.setup_required=Boolean(data.data.setup_required ?? user.setup_required);
        localStorage.setItem("token",access_token);
        set({user,token:access_token,loading:false});
        return {success:true,setup_required:user.setup_required};
      }
      return { success: false, error: typeof data.detail === "string" ? data.detail : "注册失败" };
    } catch (error) {
      return { success: false, error: error instanceof ApiError ? error.message : "网络错误" };
    }
  },

  changePassword: async (currentPassword,newPassword) => {
    try {
      const res=await fetch("/api/v1/auth/change-password",{method:"POST",body:JSON.stringify({current_password:currentPassword,new_password:newPassword})});
      const data=await res.json();
      if (!data.success || !data.data) return {success:false,error:"密码修改未完成，请核对当前密码和新密码要求。"};
      const {access_token,user}=data.data;
      user.setup_required=Boolean(data.data.setup_required ?? user.setup_required);
      localStorage.setItem("token",access_token);set({user,token:access_token,loading:false});
      return {success:true};
    } catch {return {success:false,error:"密码修改未完成，请核对当前密码和新密码要求后重试。"};}
  },
  requirePasswordChange: () => set(state => ({user:state.user ? {...state.user,setup_required:true} : null})),

  expireSession: () => {
    localStorage.removeItem("token");
    set({ user: null, token: null, loading: false });
  },

  logout: () => {
    try {
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith("ps:pending:v1:")) sessionStorage.removeItem(key);
      }
    } catch { /* storage may already be unavailable */ }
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
