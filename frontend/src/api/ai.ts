import type { Page } from "./sources";

export type SystemSettings = { auto_enrich_enabled: boolean };
export type SharedQuotaMode = "limited" | "unlimited" | "disabled";
export type SharedQuotaSource = "database" | "environment";
export type SharedQuotaEnvDefaultMode = "limited" | "disabled";
export type SharedQuotaOperator = {
  id: string;
  display_name: string;
  username: string;
};
export type SharedQuotaView = {
  mode: SharedQuotaMode;
  daily_token_quota: number | null;
  used_today: number;
  usage_date: string;
  timezone: string;
  /** @deprecated 保留真实 UTC 自然日以向后兼容；请改用 usage_date 与 timezone。 */
  usage_date_utc?: string;
  source: SharedQuotaSource;
  env_default_mode: SharedQuotaEnvDefaultMode;
  env_default_quota: number;
  updated_at: string | null;
  updated_by: SharedQuotaOperator | null;
};
export type SharedQuotaUpdate = {
  mode: SharedQuotaMode;
  daily_token_quota: number | null;
};
export const sharedQuotaKey = ["admin", "shared-quota"] as const;
export type QuotaTimezoneSource = "database" | "environment";
export type QuotaTimezoneView = {
  timezone: string;
  usage_date: string;
  utc_offset: string;
  source: QuotaTimezoneSource;
  env_default_timezone: string;
  updated_at: string | null;
  updated_by: SharedQuotaOperator | null;
};
export type QuotaTimezoneUpdate = {
  timezone: string;
};
export const quotaTimezoneKey = ["admin", "quota-timezone"] as const;
export type ThinkingMode = "default" | "off" | "on";
export type ReasoningEffort = "low" | "medium" | "high";

export const CLI_ENGINES = ["codex", "agy", "codebuddy", "grok_build"] as const;
export const CLI_ENGINE_LABELS = {
  codex: "OpenAI Codex", agy: "Google Antigravity (agy)", codebuddy: "腾讯 CodeBuddy", grok_build: "xAI Grok Build",
} as const;
export type CLIEngine = typeof CLI_ENGINES[number];
export type RunnerCapabilities = {
  enabled: boolean; healthy: boolean; max_concurrency?: number | null; code?: string | null;
  engines: { engine: CLIEngine; installed: boolean; version: string | null }[];
};
export function validRunnerConcurrency(value?: number | null): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1;
}
export type LLMProvider = {
  provider_type: "openai_compatible" | "cli_native";
  cli_engine?: CLIEngine | null;
  cli_config?: { max_concurrency: number; timeout_seconds: number; daily_call_limit: number | null } | null;
  id: string;
  name: string;
  base_url: string;
  light_model: string;
  reasoning_model: string;
  light_thinking_mode: ThinkingMode;
  light_reasoning_effort: ReasoningEffort | null;
  reasoning_thinking_mode: ThinkingMode;
  reasoning_reasoning_effort: ReasoningEffort | null;
  max_context_tokens: number;
  is_default: boolean;
  is_enabled: boolean;
  credential_configured: boolean;
  credential_updated_at: string | null;
};
export type LLMProviderPreset = { id: string; name: string; base_url: string };
export type UsageTask = "enrich" | "translate_full" | "report_direct" | "report_map" | "report_reduce"
  | "health_check" | "scraper_generate" | "scraper_refine" | "scraper_repair" | "embed";
export type UsageTier = "light" | "reasoning" | "embedding";
export type LLMProviderProbe = { ok: boolean; latency_ms: number };
export type EmbeddingProvider = {
  id: string;
  name: string;
  base_url: string;
  embedding_model: string;
  is_default: boolean;
  is_enabled: boolean;
  credential_configured: boolean;
  credential_updated_at: string | null;
  updated_at: string;
};
export type EmbeddingProbeStatus = "ok" | "unsupported" | "dimension_mismatch" | "rate_limited" | "auth_failed" | "error";
export type EmbeddingProviderProbe = {
  ok: boolean;
  status: EmbeddingProbeStatus;
  latency_ms: number;
  dimensions: number | null;
  message: string | null;
};
export type UsageScope = "user" | "system_shared";
type UsageBucket = {
  user_id: string | null;
  billed_scope: UsageScope;
  task_type: UsageTask;
  model_tier: UsageTier;
};
type TokenCounts = { prompt_tokens: number; completion_tokens: number; total_tokens: number };
type UsageTotals = TokenCounts & { calls: number; errors: number; quota_blocked: number };
export type UsageEntry = UsageBucket & TokenCounts & {
  id: string;
  provider_id: string | null;
  embedding_provider_id: string | null;
  model_name: string;
  source_id: string | null;
  status: "running" | "ok" | "error" | "quota_blocked";
  latency_ms: number | null;
  created_at: string;
};
export type UsagePage = Page<UsageEntry> & {
  summary: UsageTotals;
  groups: (UsageBucket & UsageTotals & { day: string })[];
  timezone: string;
  usage_date: string;
};

export type CLIAuthStatus = { installed: boolean; version: string | null; authenticated: boolean };
export const cliAuthStatusKey = (userId: string, providerId?: string, engine?: CLIEngine | null, stagingId?: string) =>
  ["admin", "cli-auth", userId, providerId, engine, ...(stagingId ? [stagingId] : [])] as const;

export type CLIUpgrade = {
  status: "idle" | "running" | "up_to_date" | "succeeded" | "failed";
  previous_version: string | null;
  current_version: string | null;
  target_version: string | null;
  error_message: string | null;
};
export type CLIUpdateRow = {
  engine: CLIEngine;
  current_version: string | null;
  target_version: string | null;
  update_available: boolean;
  check_error: string | null;
  upgrade: CLIUpgrade;
};
export type CLIUpdates = { healthy: boolean; code?: string | null; engines: CLIUpdateRow[] };
