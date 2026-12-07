import { api } from "./client";
import type { FeedCandidate, Source } from "./sources";

export type ScraperTier = "declarative_t1" | "sandbox_t2";
export type SandboxAction =
  | { type: "wait_selector"; selector: string }
  | { type: "scroll"; times: number; delay_ms: number }
  | { type: "click"; selector: string; wait_after_ms: number }
  | { type: "wait_ms"; ms: number };
type SandboxRender = {
  wait_until: "domcontentloaded" | "load" | "networkidle";
  wait_for_selector: string | null;
  extra_wait_ms: number;
  timeout_ms: number;
  actions: SandboxAction[];
  xhr_url_pattern: string | null;
  detail_render: boolean;
};
type SpecFields = { schema_version: 1; entry_url: string } & Record<string, unknown>;
export type ExtractorSpec = SpecFields & (
  | { mode: "html_list" | "json_api" }
  | { mode: "playwright_html" | "playwright_xhr_json"; render: SandboxRender }
);
export type StudioCapabilities = { sandbox_enabled: boolean; sandbox_healthy: boolean };

export type PreviewSample = {
  title: string;
  published_at: string | null;
  link: string | null;
  body_excerpt: string;
};
export type PreviewResult = {
  samples: PreviewSample[];
  diagnostics: { items_matched: number; items_parsed: number; duration_ms: number; warnings: string[] };
};
export type Probe = {
  detected_kind: "rss_available" | "json_api" | "html_dom" | "js_render_likely";
  status_code: number;
  xhr_structure?: string | null;
  discovery: { candidates: FeedCandidate[]; hidden_candidates: number };
};
export type StudioSession = {
  id: string;
  target_url: string | null;
  visibility: Source["visibility"];
  forced_private: boolean;
  scraper_tier: ScraperTier;
  status: "draft" | "saved" | "expired";
  probe_result: Probe;
  current_spec: ExtractorSpec | null;
  messages: { instruction: string | null; summary: string }[];
  last_preview: PreviewResult | null;
  suggested_title: string | null;
  saved_source_id: string | null;
  expires_at: string;
};

export type SpecVersion = {
  version: number;
  is_active: boolean;
  origin: "ai_generated" | "ai_repaired" | "manual_edited" | "rollback";
  parent_version: number | null;
  change_summary: string | null;
  spec_json: ExtractorSpec;
  sample_preview_json: PreviewSample[];
  created_at: string;
};

export const capabilitiesQuery = (userId: string) => ({
  queryKey: ["studio", userId, "capabilities"] as const,
  queryFn: ({ signal }: { signal: AbortSignal }) =>
    api<StudioCapabilities>("/sources/studio/capabilities", { signal }),
  staleTime: 15_000,
  retry: false,
});
export const sessionPath = "/sources/studio/sessions";
export const sessionKey = (userId: string, id: string) => ["studio", userId, "session", id] as const;
export const versionsPath = (sourceId: string) => "/sources/" + sourceId + "/extractor-specs";
export const versionsQuery = (userId: string, sourceId: string) => ({
  queryKey: ["studio", userId, "versions", sourceId] as const,
  queryFn: ({ signal }: { signal: AbortSignal }) => api<SpecVersion[]>(versionsPath(sourceId), { signal }),
  retry: false,
});
export const visibilityOptions = [
  { value: "shared", label: "公开 · 共享采集" }, { value: "private", label: "私有 · 仅自己" },
];
