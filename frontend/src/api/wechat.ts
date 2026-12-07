import { api } from "./client";

export const bridgeNames = { wewe_rss: "WeWe-RSS", rsshub: "RSSHub" } as const;
export type BridgeType = keyof typeof bridgeNames;
export type BridgeMode = "provider" | "direct_url";
export type FeedFormat = "atom" | "rss" | "json";
export type BridgeAuthMode = "none" | "bearer" | "header_key" | "query_key";
export type BridgeChoice = { id: string; name: string; provider_type: BridgeType; is_default: boolean };
export type BridgeProvider = BridgeChoice & {
  base_url: string;
  auth_mode: BridgeAuthMode;
  auth_header_name: string | null;
  is_enabled: boolean;
  credential_configured: boolean;
  credential_updated_at: string | null;
  config_json: { feed_format?: FeedFormat | null; query_param_name?: string | null };
};

export type WechatSourceFields = {
  mode: BridgeMode | "single_import";
  bridge_provider_id: string;
  feed_identifier: string;
  feed_format: FeedFormat;
  route_path: string;
};

export type WechatImport = {
  job_id?: string | null;
  status: "queued" | "running" | "succeeded" | "failed" | "duplicate";
  duplicate: boolean;
  article_id?: string | null;
  error_code?: string | null;
  error_summary?: string | null;
};

export const wechatKey = (userId: string) => ["wechat", userId] as const;
export const BRIDGES_PATH = "/admin/wechat-bridges";
export const bridgeChoicesQuery = (userId: string) => ({
  queryKey: [...wechatKey(userId), "choices"],
  queryFn: ({ signal }: { signal: AbortSignal }) => api<BridgeChoice[]>("/sources/wechat-bridges", { signal }),
  retry: false,
});

export const feedFormats = [
  { value: "atom", label: "Atom" },
  { value: "rss", label: "RSS" },
  { value: "json", label: "JSON Feed" },
];
