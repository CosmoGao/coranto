import type { User } from "../../src/api/accounts";
import type { DriftAlert, DriftHealth } from "../../src/api/drift";
import type { ExtractorSpec, SpecVersion } from "../../src/api/scraper";
import type { Source } from "../../src/api/sources";

export const SOURCE_ID = "019abc01-2222-7123-a123-444455556666";
export const ALERT_ID = "019abc02-2222-7123-a123-444455556666";
export const TITLE = "轨道观测公报";
export const TIME = "2026-12-07T04:30:00Z";
export const SITE_URL = "https://observatory.example.test/news";
export const OLD_SELECTOR = "main > article.observation";
export const NEW_SELECTOR = "main > section[data-layout=observation] article";
export const FIXTURE_USER: User = {
  id: "019abc03-2222-7123-a123-444455556666", username: "fixture-editor",
  email: "editor@example.test", display_name: "值班编辑", role: "admin", is_active: true, has_local_password: true,
  daily_token_quota: 200_000, used_today: 0, theme_preference: "system", preferred_lang: "zh-CN",
  tag_auto_create_mode: "match_only", created_at: TIME, updated_at: TIME, last_login_at: null,
};
const original = {
  schema_version: 1, mode: "html_list", entry_url: SITE_URL,
  list_selector: OLD_SELECTOR, fields: { title: { selector: "h2" }, link: { selector: "a", attr: "href" } },
} satisfies ExtractorSpec;
const repaired: ExtractorSpec = {
  ...original, list_selector: NEW_SELECTOR, fields: { ...original.fields, title: { selector: "h3 a" } },
};
export const OPEN_ALERT: DriftAlert = {
  id: ALERT_ID, status: "open", signal_type: "parse_rate_drop", severity: "warning",
  diagnosis_summary: null, change_summary: null, warnings: [], studio_url: null,
  proposed_spec: null, spec_diff: [], preview_samples: [], proposed_from_version: null,
  applied_spec_version: null, diagnosed_at: null,
};
export const PROPOSAL: DriftAlert = {
  ...OPEN_ALERT, status: "proposal_ready", diagnosis_summary: "站点改版后，新闻列表移到了新的区块。",
  change_summary: "更新列表容器和标题选择器。", proposed_spec: repaired, proposed_from_version: 1, diagnosed_at: TIME,
  spec_diff: [
    { path: "fields.title.selector", op: "replace", old_value: "h2", new_value: "h3 a" },
    { path: "list_selector", op: "replace", old_value: OLD_SELECTOR, new_value: NEW_SELECTOR },
  ],
  preview_samples: [{
    title: "观测计划公开新一轮测量记录", published_at: TIME,
    link: SITE_URL + "/catalogue", body_excerpt: "观测组发布了本周的测量日志和数据复核结果。",
  }],
};
export const FIXTURE_HEALTH: DriftHealth = {
  source_id: SOURCE_ID, source_title: TITLE, source_type: "ai_declarative", health_status: "degraded",
  drift_state: "alerting", baseline_parse_rate: 0.95, last_parse_rate: 0.2, consecutive_empty_runs: 0,
  consecutive_failures: 0, drift_alert: OPEN_ALERT, active_spec_version: 1, can_repair: true,
  job_runs: [
    { id: "run1", status: "succeeded", attempt: 1, items_fetched: 8, items_new: 1, items_matched: 8,
      items_parsed: 2, parse_rate: 0.25, error_code: null, error_summary: null, started_at: TIME },
    { id: "run2", status: "skipped", attempt: 1, items_fetched: 0, items_new: 0, items_matched: 0,
      items_parsed: 0, parse_rate: null, error_code: null, error_summary: null, started_at: TIME },
  ],
};
export const FIXTURE_SOURCE: Source = {
  auto_enrich_mode: "inherit", effective_auto_enrich: true,
  id: SOURCE_ID, source_type: "ai_declarative", visibility: "shared", title: TITLE, site_url: SITE_URL,
  config_json: {}, fetch_interval_minutes: 30, feed_url: null, health_status: "degraded",
  drift_state: "alerting", consecutive_empty_runs: 0, last_parse_rate: 0.2, active_alert: OPEN_ALERT,
  credential_configured: false, credential_updated_at: null, last_error_summary: null, last_success_at: TIME,
  last_fetched_at: TIME, article_count: 14, unread_count: 4,
  subscription: {
    id: "fixture-subscription", source_id: SOURCE_ID, group_id: null, custom_title: null,
    auto_translate_full: false, is_muted: false,
  },
};
export const ORIGINAL_VERSION: SpecVersion = {
  version: 1, is_active: true, origin: "ai_generated", parent_version: null, change_summary: "初次建源",
  spec_json: original, sample_preview_json: [], created_at: TIME,
};
