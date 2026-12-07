import { queryOptions } from "@tanstack/react-query";
import { api } from "./client";

export const apiKeyScopes = {
  "read:articles": "读取文章",
  "write:articles": "管理阅读状态、标签与选材",
  "read:sources": "读取信息源",
  "write:sources": "管理信息源",
  "read:reports": "读取报告",
  "write:reports": "生成报告与管理计划",
  mcp: "连接 MCP",
} as const;

export type ApiKeyScope = keyof typeof apiKeyScopes;
export type ApiKey = {
  id: string;
  name: string;
  key_prefix: string;
  scopes: ApiKeyScope[];
  status: "active" | "expired" | "revoked";
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  last_used_ip: string | null;
  revoked_at: string | null;
};

export const apiKeysQuery = (userId: string) => queryOptions({
  queryKey: ["api-keys", userId],
  queryFn: ({ signal }) => api<ApiKey[]>("/api-keys", { signal }),
});

export const createApiKey = (body: { name: string; scopes: ApiKeyScope[]; expires_at: string | null }) =>
  api<ApiKey & { secret_key: string }>("/api-keys", { method: "POST", body });

export const revokeApiKey = (id: string) => api<void>(`/api-keys/${id}`, { method: "DELETE" });
