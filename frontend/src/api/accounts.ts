import { queryOptions } from "@tanstack/react-query";
import { api, ApiError } from "./client";

export type ThemePreference = "system" | "light" | "dark";
export type Role = "admin" | "member";

export type User = {
  id: string;
  email: string;
  username: string;
  display_name: string;
  role: Role;
  is_active: boolean;
  has_local_password: boolean;
  daily_token_quota: number;
  used_today: number;
  preferred_lang: string;
  theme_preference: ThemePreference;
  tag_auto_create_mode: "auto_flat" | "match_only";
  created_at: string;
  updated_at: string;
  last_login_at: string | null;
};

export type UserPage = {
  items: User[];
  page: number;
  page_size: number;
  total: number;
  has_next: boolean;
};

export const sessionKey = ["auth", "me"] as const;
export const setupKey = ["auth", "setup-status"] as const;
export const adminKey = ["admin", "users"] as const;

export const sessionQuery = queryOptions({
  queryKey: sessionKey,
  queryFn: async ({ signal }) => {
    try {
      return await api<User>("/auth/me", { signal });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return null;
      throw error;
    }
  },
  retry: false,
});

export const setupQuery = queryOptions({
  queryKey: setupKey,
  queryFn: ({ signal }) => api<{ initialized: boolean }>("/auth/setup-status", { signal }),
  retry: false,
});

export const roleLabels = { admin: "管理员", member: "成员" } as const;
