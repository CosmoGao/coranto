import { api, ApiError } from "./client";
import type { DriftAlertSummary, DriftState } from "./drift";
import type { WechatSourceFields } from "./wechat";

export type SourceType = "rss" | "search" | "ai_declarative" | "ai_sandbox" | "wechat_bridge";
export type Health = "healthy" | "degraded" | "failing" | "paused";
export type ProviderType = "searxng" | "tavily" | "brave";

export type Group = { id: string; name: string; sort_order: number };
export type Subscription = {
  id: string;
  source_id: string;
  group_id: string | null;
  custom_title: string | null;
  auto_translate_full: boolean;
  is_muted: boolean;
};
type CredentialsStatus = {
  credential_configured: boolean;
  credential_updated_at: string | null;
};
export type SearchConfig = {
  keywords: string;
  site_domains: string[];
  search_provider_id: string | null;
  max_results_per_run: number;
};
export type AutoEnrichMode = "inherit" | "enabled" | "disabled";
export type Source = CredentialsStatus & {
  auto_enrich_mode: AutoEnrichMode;
  effective_auto_enrich: boolean;
  id: string;
  source_type: SourceType;
  visibility: "shared" | "private";
  title: string;
  site_url: string | null;
  feed_url: string | null;
  config_json: Partial<SearchConfig & WechatSourceFields>;
  fetch_interval_minutes: number;
  health_status: Health;
  consecutive_empty_runs: number;
  drift_state: DriftState;
  last_parse_rate: number | null;
  active_alert: DriftAlertSummary | null;
  last_error_summary: string | null;
  last_fetched_at: string | null;
  last_success_at: string | null;
  subscription: Subscription;
  article_count: number;
  unread_count: number;
};
export type JobRun = {
  id: string;
  status: "queued" | "running" | "succeeded" | "failed" | "skipped";
  attempt: number;
  items_fetched: number;
  items_new: number;
  items_matched: number;
  items_parsed: number;
  parse_rate: number | null;
  error_code: string | null;
  error_summary: string | null;
  started_at: string | null;
};
export type SourceDetail = Source & { job_runs: JobRun[] };
export type Preview = { id: string; title: string; preview: string; fetched_at: string };
export type Page<T> = { items: T[]; total: number; page: number; page_size: number; has_next: boolean };
export type Choice = { id: string; name: string; provider_type: ProviderType; is_default: boolean };
export type Provider = Choice & CredentialsStatus & {
  base_url: string;
  is_enabled: boolean;
  config_json: { language?: string; engines?: string; safe_search?: "off" | "moderate" | "strict" };
};
export type FeedCandidate = {
  title: string;
  format: "rss" | "atom";
  feed_url: string | null;
  use_input_url: boolean;
};

export const providerNames: Record<ProviderType, string> = {
  searxng: "SearXNG", tavily: "Tavily", brave: "Brave",
};
export const sourceNames: Record<SourceType, string> = {
  rss: "RSS / Atom", search: "网页搜索", ai_declarative: "AI 声明式抓取器",
  ai_sandbox: "AI 沙箱抓取器", wechat_bridge: "微信公众号",
};

export const isScraperSource = (type: SourceType) => type === "ai_declarative" || type === "ai_sandbox";

export function parseSourceCredentials(values: { headers: string; cookies: string }) {
  const credentials: Record<string, Record<string, string>> = {};
  for (const [key, raw] of Object.entries(values)) {
    if (!raw.trim()) continue;
    try {
      const value: unknown = JSON.parse(raw);
      if (!value || typeof value !== "object" || Array.isArray(value)
          || Object.values(value).some((item) => typeof item !== "string")) throw new Error();
      credentials[key] = value as Record<string, string>;
    } catch {
      throw new ApiError(422, "VALIDATION_ERROR", "请检查凭据格式。", { [key]: "请输入键和值均为字符串的 JSON 对象。" });
    }
  }
  return Object.keys(credentials).length ? credentials : undefined;
}
export const sourcesKey = (userId: string) => ["sources", userId] as const;
export const groupQuery = (userId: string) => ({
  queryKey: [...sourcesKey(userId), "groups"],
  queryFn: ({ signal }: { signal: AbortSignal }) => api<Group[]>("/subscription-groups", { signal }),
  retry: false,
});
export const sourceQuery = (userId: string, id: string, poll = false) => ({
  queryKey: [...sourcesKey(userId), "detail", id],
  queryFn: ({ signal }: { signal: AbortSignal }) => api<SourceDetail>("/sources/" + id, { signal }),
  refetchInterval: poll ? 3000 : false as const,
  retry: false,
});
const dateTime = new Intl.DateTimeFormat("zh-CN", { dateStyle: "short", timeStyle: "short", hour12: false });
const zonedDateTimeCache = new Map<string, Intl.DateTimeFormat>();

export function formatTime(value: string | null) {
  return value ? dateTime.format(new Date(value)) : "—";
}

export function formatTimeInTimeZone(value: string | null, timeZone?: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  const trimmed = timeZone?.trim();
  if (!trimmed) return dateTime.format(parsed);
  let formatter = zonedDateTimeCache.get(trimmed);
  if (!formatter) {
    try {
      formatter = new Intl.DateTimeFormat("zh-CN", {
        dateStyle: "short",
        timeStyle: "short",
        hour12: false,
        timeZone: trimmed,
      });
      zonedDateTimeCache.set(trimmed, formatter);
    } catch {
      return dateTime.format(parsed);
    }
  }
  return formatter.format(parsed);
}
