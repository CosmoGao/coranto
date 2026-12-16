import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import type { User } from "../src/api/accounts";
import type {
  CLIUpdates,
  EmbeddingProvider,
  LLMProvider,
  RunnerCapabilities,
  UsagePage,
} from "../src/api/ai";
import type { ApiKey } from "../src/api/apiKeys";
import type { ClusterDetail, ClusterView } from "../src/api/clusters";
import type { ExternalIdentity, OAuthProvider, PublicOAuthProvider } from "../src/api/oauth";
import type { ProcessingQueueItem, ProcessingQueueSummary } from "../src/api/processingQueue";
import type { ArticleDetail, Tag } from "../src/api/reader";
import type { Report, Template } from "../src/api/reports";
import type { PackDetail, SourcePack } from "../src/api/sharing";
import type { Provider, Source } from "../src/api/sources";
import type {
  SourceHealth,
  WallCard,
  WallColumns,
  WallLayoutView,
  WallOverview,
  WallTrends,
} from "../src/api/wall";
import type { BridgeProvider } from "../src/api/wechat";

type ThemeMode = "light" | "dark";

const VIEWPORTS: readonly [number, number][] = [
  [1440, 900],
  [1024, 768],
  [768, 1024],
  [390, 844],
  [320, 720],
];

const THEMES: readonly ThemeMode[] = ["light", "dark"];

const TIME = "2026-12-15T08:00:00Z";
const TIME_PREV = "2026-12-14T08:00:00Z";
const TIME_WAITING = new Date(Date.now() - 4 * 60_000).toISOString();

const USER_ID = "019c1001-0000-7000-8000-000000000001";
const MEMBER_ID = "019c1001-0000-7000-8000-000000000002";
const GROUP_TECH = "019c1002-0000-7000-8000-000000000001";
const GROUP_ENERGY = "019c1002-0000-7000-8000-000000000002";
const SRC_SEMI = "019c1003-0000-7000-8000-000000000001";
const SRC_GRID = "019c1003-0000-7000-8000-000000000002";
const SRC_SANDBOX = "019c1003-0000-7000-8000-000000000003";
const SRC_WECHAT_SINGLE = "019c1003-0000-7000-8000-000000000004";
const PACK_ID = "019c1003-1000-7000-8000-000000000001";
const TAG_AI = "019c1004-0000-7000-8000-000000000001";
const TAG_CHIP = "019c1004-0000-7000-8000-000000000002";
const TAG_CPO = "019c1004-0000-7000-8000-000000000003";
const TAG_ENERGY = "019c1004-0000-7000-8000-000000000004";
const ART_1 = "019c1005-0000-7000-8000-000000000001";
const ART_2 = "019c1005-0000-7000-8000-000000000002";
const ART_3 = "019c1005-0000-7000-8000-000000000003";
const ART_4 = "019c1005-0000-7000-8000-000000000004";
const CLUSTER_1 = "019c1006-0000-7000-8000-000000000001";
const REPORT_ID = "019c1007-0000-7000-8000-000000000001";
const TPL_ID = "019c1008-0000-7000-8000-000000000001";
const LLM_HTTP_ID = "019c1009-0000-7000-8000-000000000001";
const LLM_CLI_ID = "019c1009-0000-7000-8000-000000000002";
const EMBED_ID = "019c1009-0000-7000-8000-000000000003";
const SEARCH_ID = "019c100a-0000-7000-8000-000000000001";
const BRIDGE_ID = "019c100b-0000-7000-8000-000000000001";
const OAUTH_DB_ID = "019c100c-0000-7000-8000-000000000001";
const OAUTH_ENV_ID = "env:oidc";

const LONG_SOURCE_TITLE =
  "International Consortium for Next-Generation Silicon Photonics & Co-Packaged Optical Interconnect Standards Quarterly";

const BASE_USER: User = {
  id: USER_ID,
  username: "chief-editor",
  email: "editor@coranto.example.test",
  display_name: "值班主编",
  role: "admin",
  is_active: true,
  has_local_password: true,
  daily_token_quota: 200_000,
  used_today: 42_500,
  theme_preference: "system",
  preferred_lang: "zh-CN",
  tag_auto_create_mode: "match_only",
  created_at: TIME_PREV,
  updated_at: TIME,
  last_login_at: TIME,
};

const SECOND_USER: User = {
  id: MEMBER_ID,
  username: "research-analyst",
  email: "analyst@coranto.example.test",
  display_name: "能源研究员",
  role: "member",
  is_active: true,
  has_local_password: true,
  daily_token_quota: 100_000,
  used_today: 18_200,
  theme_preference: "system",
  preferred_lang: "zh-CN",
  tag_auto_create_mode: "auto_flat",
  created_at: TIME_PREV,
  updated_at: TIME,
  last_login_at: TIME_PREV,
};

const PUBLIC_OAUTH_PROVIDERS: PublicOAuthProvider[] = [
  { slug: "feishu", provider_type: "feishu", display_name: "飞书" },
  { slug: "corp-oidc", provider_type: "oidc", display_name: "企业统一单点登录 OIDC" },
  { slug: "research-sso", provider_type: "oidc", display_name: "投研实验室身份平台" },
  { slug: "partner-sso", provider_type: "oidc", display_name: "外部协作研究网络" },
];

const ADMIN_OAUTH_PROVIDERS: OAuthProvider[] = [
  {
    id: OAUTH_DB_ID,
    slug: "feishu",
    provider_type: "feishu",
    display_name: "飞书",
    source: "database",
    is_enabled: true,
    client_id: "cli_example_feishu",
    credential_configured: true,
    credential_updated_at: TIME_PREV,
    issuer_url: null,
    authorize_url: null,
    token_url: null,
    userinfo_url: null,
    jwks_uri: null,
    scopes: "contact:user.email:readonly",
    redirect_uri: "https://coranto.example.test/api/v1/auth/oauth/feishu/callback",
    auto_register: false,
    default_role: "member",
    allowed_email_domains: ["coranto.example.test"],
    auto_link_by_verified_email: false,
  },
  {
    id: OAUTH_ENV_ID,
    slug: "corp-oidc",
    provider_type: "oidc",
    display_name: "企业统一单点登录 OIDC",
    source: "environment",
    is_enabled: true,
    client_id: "coranto-web",
    credential_configured: true,
    credential_updated_at: TIME_PREV,
    issuer_url: "https://idp.coranto.example.test",
    authorize_url: null,
    token_url: null,
    userinfo_url: null,
    jwks_uri: null,
    scopes: "openid email profile",
    redirect_uri: "https://coranto.example.test/api/v1/auth/oauth/corp-oidc/callback",
    auto_register: false,
    default_role: "member",
    allowed_email_domains: [],
    auto_link_by_verified_email: true,
  },
];

const EXTERNAL_IDENTITIES: ExternalIdentity[] = [
  {
    id: "ident-feishu-1",
    provider_slug: "feishu",
    provider_type: "feishu",
    external_subject: "ou_coranto_editor_01",
    external_email: "editor@coranto.example.test",
    external_name: "值班主编（飞书）",
    created_at: TIME_PREV,
    last_login_at: TIME,
  },
];

const API_KEYS: ApiKey[] = [
  {
    id: "key-mcp-1",
    name: "编辑台 MCP 客户端",
    key_prefix: "crk_live_9a2f",
    scopes: ["read:articles", "read:reports", "mcp"],
    status: "active",
    created_at: TIME_PREV,
    expires_at: "2027-06-15T08:00:00Z",
    last_used_at: TIME,
    last_used_ip: "127.0.0.1",
    revoked_at: null,
  },
  {
    id: "key-cli-old",
    name: "旧版命令行归档脚本",
    key_prefix: "crk_live_1d4b",
    scopes: ["read:sources"],
    status: "expired",
    created_at: TIME_PREV,
    expires_at: TIME_PREV,
    last_used_at: null,
    last_used_ip: null,
    revoked_at: null,
  },
];

const SEARCH_PROVIDERS: Provider[] = [
  {
    id: SEARCH_ID,
    provider_type: "searxng",
    name: "内网 SearXNG 检索节点",
    base_url: "http://searxng.internal.test",
    is_enabled: true,
    is_default: true,
    credential_configured: true,
    credential_updated_at: TIME_PREV,
    config_json: { language: "zh", engines: "google,bing", safe_search: "moderate" },
  },
];

const LLM_PROVIDERS: LLMProvider[] = [
  {
    id: LLM_HTTP_ID,
    provider_type: "openai_compatible",
    cli_engine: null,
    cli_config: null,
    name: "OpenAI 兼容主力网关",
    base_url: "https://llm.coranto.example.test/v1",
    light_model: "editorial-light-v2",
    reasoning_model: "editorial-reasoning-v2",
    light_thinking_mode: "off",
    light_reasoning_effort: null,
    reasoning_thinking_mode: "on",
    reasoning_reasoning_effort: "medium",
    max_context_tokens: 128_000,
    is_default: true,
    is_enabled: true,
    credential_configured: true,
    credential_updated_at: TIME_PREV,
  },
  {
    id: LLM_CLI_ID,
    provider_type: "cli_native",
    cli_engine: "codex",
    cli_config: { max_concurrency: 2, timeout_seconds: 180, daily_call_limit: 500 },
    name: "Codex 原生订阅通道",
    base_url: "",
    light_model: "gpt-5.4-mini",
    reasoning_model: "gpt-5.4",
    light_thinking_mode: "default",
    light_reasoning_effort: null,
    reasoning_thinking_mode: "on",
    reasoning_reasoning_effort: "high",
    max_context_tokens: 128_000,
    is_default: false,
    is_enabled: true,
    credential_configured: true,
    credential_updated_at: TIME,
  },
];

const EMBEDDING_PROVIDERS: EmbeddingProvider[] = [
  {
    id: EMBED_ID,
    name: "OpenRouter 向量索引服务",
    base_url: "https://openrouter.example.test/api/v1",
    embedding_model: "openai/text-embedding-3-small",
    is_default: true,
    is_enabled: true,
    credential_configured: true,
    credential_updated_at: TIME_PREV,
    updated_at: TIME,
  },
];

const RUNNER_CAPABILITIES: RunnerCapabilities = {
  enabled: true,
  healthy: true,
  max_concurrency: 2,
  engines: [
    { engine: "codex", installed: true, version: "0.177.3" },
    { engine: "agy", installed: true, version: "1.5.29" },
    { engine: "codebuddy", installed: true, version: "2.191.0" },
    { engine: "grok_build", installed: true, version: "1.0.106" },
  ],
};

const CLI_UPDATES: CLIUpdates = {
  healthy: true,
  engines: [
    {
      engine: "codex",
      current_version: "0.177.3",
      target_version: "0.178.0",
      update_available: true,
      check_error: null,
      upgrade: {
        status: "idle",
        previous_version: null,
        current_version: "0.177.3",
        target_version: "0.178.0",
        error_message: null,
      },
    },
    {
      engine: "agy",
      current_version: "1.5.29",
      target_version: "1.5.29",
      update_available: false,
      check_error: null,
      upgrade: {
        status: "up_to_date",
        previous_version: null,
        current_version: "1.5.29",
        target_version: "1.5.29",
        error_message: null,
      },
    },
  ],
};

const LLM_USAGE_PAGE: UsagePage = {
  items: [
    {
      id: "usage-1",
      provider_id: LLM_HTTP_ID,
      embedding_provider_id: null,
      user_id: USER_ID,
      billed_scope: "user",
      task_type: "report_direct",
      model_tier: "reasoning",
      model_name: "editorial-reasoning-v2",
      source_id: null,
      prompt_tokens: 5_420,
      completion_tokens: 1_480,
      total_tokens: 6_900,
      status: "ok",
      latency_ms: 2_310,
      created_at: TIME,
    },
    {
      id: "usage-2",
      provider_id: null,
      embedding_provider_id: EMBED_ID,
      user_id: null,
      billed_scope: "system_shared",
      task_type: "embed",
      model_tier: "embedding",
      model_name: "openai/text-embedding-3-small",
      source_id: SRC_SEMI,
      prompt_tokens: 1_200,
      completion_tokens: 0,
      total_tokens: 1_200,
      status: "ok",
      latency_ms: 195,
      created_at: TIME_PREV,
    },
  ],
  total: 2,
  page: 1,
  page_size: 20,
  has_next: false,
  timezone: "Asia/Shanghai",
  usage_date: "2026-12-16",
  summary: {
    prompt_tokens: 6_620,
    completion_tokens: 1_480,
    total_tokens: 8_100,
    calls: 2,
    errors: 0,
    quota_blocked: 0,
  },
  groups: [
    {
      day: "2026-12-15",
      user_id: USER_ID,
      billed_scope: "user",
      task_type: "report_direct",
      model_tier: "reasoning",
      prompt_tokens: 5_420,
      completion_tokens: 1_480,
      total_tokens: 6_900,
      calls: 1,
      errors: 0,
      quota_blocked: 0,
    },
  ],
};

const WECHAT_BRIDGES: BridgeProvider[] = [
  {
    id: BRIDGE_ID,
    name: "团队 WeWe-RSS 桥接",
    provider_type: "wewe_rss",
    base_url: "http://wewe-rss.internal.test:4000",
    auth_mode: "bearer",
    auth_header_name: null,
    is_enabled: true,
    is_default: true,
    credential_configured: true,
    credential_updated_at: TIME_PREV,
    config_json: { feed_format: "atom", query_param_name: null },
  },
];

const TAGS: Tag[] = [
  { id: TAG_AI, parent_id: null, name: "人工智能基础设施", slug: "ai-infra", color_token: null, sort_order: 1, article_count: 14 },
  { id: TAG_CHIP, parent_id: TAG_AI, name: "硅光互连", slug: "silicon-photonics", color_token: null, sort_order: 2, article_count: 8 },
  { id: TAG_CPO, parent_id: TAG_CHIP, name: "共封装光学 CPO", slug: "cpo", color_token: null, sort_order: 3, article_count: 5 },
  { id: TAG_ENERGY, parent_id: null, name: "算力与电网", slug: "grid-compute", color_token: null, sort_order: 4, article_count: 11 },
];

const SOURCES: Source[] = [
  {
    id: SRC_SEMI,
    source_type: "rss",
    visibility: "shared",
    title: "Semiconductor & Photonics Dispatch",
    site_url: "https://photonics.example.test",
    feed_url: "https://photonics.example.test/rss.xml",
    config_json: {},
    fetch_interval_minutes: 30,
    health_status: "healthy",
    drift_state: "none",
    consecutive_empty_runs: 0,
    last_parse_rate: 0.98,
    active_alert: null,
    credential_configured: false,
    credential_updated_at: null,
    last_error_summary: null,
    last_success_at: TIME,
    last_fetched_at: TIME,
    article_count: 42,
    unread_count: 11,
    auto_enrich_mode: "inherit",
    effective_auto_enrich: true,
    subscription: {
      id: "sub-semi",
      source_id: SRC_SEMI,
      group_id: GROUP_TECH,
      custom_title: "全球半导体与硅光周刊",
      auto_translate_full: true,
      is_muted: false,
    },
  },
  {
    id: SRC_GRID,
    source_type: "ai_declarative",
    visibility: "shared",
    title: "Nordic Grid & Compute Bulletin",
    site_url: "https://grid.example.test/news",
    feed_url: null,
    config_json: {},
    fetch_interval_minutes: 60,
    health_status: "degraded",
    drift_state: "alerting",
    consecutive_empty_runs: 0,
    last_parse_rate: 0.25,
    active_alert: {
      id: "alert-grid-1",
      status: "open",
      signal_type: "parse_rate_drop",
      severity: "warning",
    },
    credential_configured: false,
    credential_updated_at: null,
    last_error_summary: "解析率由 96% 降至 25%，检测到站点版式变化。",
    last_success_at: TIME_PREV,
    last_fetched_at: TIME,
    article_count: 31,
    unread_count: 24,
    auto_enrich_mode: "enabled",
    effective_auto_enrich: true,
    subscription: {
      id: "sub-grid",
      source_id: SRC_GRID,
      group_id: GROUP_ENERGY,
      custom_title: "北欧电网与算力简报",
      auto_translate_full: false,
      is_muted: false,
    },
  },
  {
    id: SRC_SANDBOX,
    source_type: "ai_sandbox",
    visibility: "private",
    title: "动态公告与研报沙箱源",
    site_url: "https://dynamic.example.test/announcements",
    feed_url: null,
    config_json: {},
    fetch_interval_minutes: 120,
    health_status: "healthy",
    drift_state: "none",
    consecutive_empty_runs: 0,
    last_parse_rate: 0.95,
    active_alert: null,
    credential_configured: true,
    credential_updated_at: TIME_PREV,
    last_error_summary: null,
    last_success_at: TIME,
    last_fetched_at: TIME,
    article_count: 16,
    unread_count: 5,
    auto_enrich_mode: "inherit",
    effective_auto_enrich: true,
    subscription: {
      id: "sub-sandbox",
      source_id: SRC_SANDBOX,
      group_id: GROUP_TECH,
      custom_title: null,
      auto_translate_full: false,
      is_muted: false,
    },
  },
  {
    id: SRC_WECHAT_SINGLE,
    source_type: "wechat_bridge",
    visibility: "private",
    title: "公众号单篇导入归档",
    site_url: null,
    feed_url: null,
    config_json: { mode: "single_import" },
    fetch_interval_minutes: 60,
    health_status: "healthy",
    drift_state: "none",
    consecutive_empty_runs: 0,
    last_parse_rate: 1,
    active_alert: null,
    credential_configured: false,
    credential_updated_at: null,
    last_error_summary: null,
    last_success_at: TIME,
    last_fetched_at: TIME,
    article_count: 8,
    unread_count: 2,
    auto_enrich_mode: "inherit",
    effective_auto_enrich: true,
    subscription: {
      id: "sub-wechat-single",
      source_id: SRC_WECHAT_SINGLE,
      group_id: null,
      custom_title: null,
      auto_translate_full: false,
      is_muted: false,
    },
  },
];

const SOURCE_PACKS: SourcePack[] = [
  {
    id: PACK_ID,
    slug: "ai-infra-briefing",
    name: "算力与基础设施精选源包",
    description: "聚合芯片封装、光互连与欧洲电网规则动态的团队推荐源包。",
    category: "基础设施",
    is_official: true,
    created_by_user_id: USER_ID,
    owner_display_name: "值班主编",
    can_edit: true,
    source_count: 2,
    created_at: TIME_PREV,
    updated_at: TIME,
  },
];

const PACK_DETAIL: PackDetail = {
  ...SOURCE_PACKS[0],
  items: [
    {
      id: SRC_SEMI,
      title: "Semiconductor & Photonics Dispatch",
      source_type: "rss",
      site_url: "https://photonics.example.test",
      feed_url: "https://photonics.example.test/rss.xml",
      health_status: "healthy",
      note: "覆盖封装与硅光产业链一手披露。",
      already_subscribed: true,
    },
    {
      id: "019c1003-0000-7000-8000-000000000099",
      title: "European Grid Interconnection Digest",
      source_type: "rss",
      site_url: "https://eu-grid.example.test",
      feed_url: "https://eu-grid.example.test/feed.xml",
      health_status: "healthy",
      note: "欧洲输电运营商月度并网队列跟踪。",
      already_subscribed: false,
    },
  ],
};

function createArticles(): ArticleDetail[] {
  return [
    {
      id: ART_1,
      source_id: SRC_SEMI,
      source_title: LONG_SOURCE_TITLE,
      title: "Co-Packaged Silicon Photonics Crosses 4 Tbps/mm Interconnect Density",
      title_translated: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值",
      one_liner: "多家晶圆代工与交换机厂商公布 2027 年量产路线，机柜级光互连能耗有望降低约 38%。",
      importance_score: 5,
      published_at: TIME,
      fetched_at: TIME,
      tags: [
        { id: TAG_AI, name: "人工智能基础设施", origin: "ai" },
        { id: TAG_CHIP, name: "硅光互连", origin: "manual" },
      ],
      state: { is_read: false, is_starred: true, read_at: null, starred_at: TIME, note: null },
      cluster: { id: CLUSTER_1, source_count: 2, article_count: 2, collapsed_duplicates: 0 },
      enrichment_summary: {
        status: "completed",
        billed_scope: "system_shared",
        failure_version: null,
        can_retry: false,
      },
      can_generate_enrichment: false,
      author: "Dr. Elena Rostova",
      language: "en",
      original_url: "https://photonics.example.test/articles/cpo-4tbps",
      content_markdown: [
        "Co-packaged optics (CPO) moved from laboratory demonstrations into pre-production rack validation this quarter, achieving 4.2 Tbps/mm shoreline bandwidth at 3.1 pJ/bit.",
        "## 封装架构与良率进展",
        "微环调制器与 2.5D 硅中介层协同设计显著降低了热调谐功耗与耦合损耗。",
        "### 交换机背板验证",
        "首批 51.2T 机箱连续 72 小时满载压测零丢包。",
      ].join("\n\n"),
      enrichment: {
        status: "completed",
        billed_scope: "system_shared",
        failure_version: null,
        can_retry: false,
        target_lang: "zh-CN",
        title_translated: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值",
        one_liner: "多家晶圆代工与交换机厂商公布 2027 年量产路线，机柜级光互连能耗有望降低约 38%。",
        importance_score: 5,
        key_points: [
          "实测岸线带宽密度达到 4.2 Tbps/mm，单位比特能耗降至 3.1 pJ/bit。",
          "外置可插拔光源（ELS）显著降低维护停机风险。",
        ],
        suggested_tags: ["数据中心交换机"],
        error_message: null,
        previous_error_message: null,
        retry_id: null,
      },
      translation: {
        status: "not_requested",
        target_lang: "zh-CN",
        segments_json: [],
        translated_markdown: null,
        completed_parts: 0,
        error_code: null,
        error_message: null,
      },
    },
    {
      id: ART_2,
      source_id: SRC_GRID,
      source_title: "北欧电网与算力简报",
      title: "Nordic Transmission Operators Revise High-Density AI Data Center Queue Rules",
      title_translated: "北欧输电运营商修订高密度算力中心并网排队机制",
      one_liner: "新规优先批准具备峰谷柔性负荷与余热回收承诺的算力园区，缩短审批周期约 6 个月。",
      importance_score: 4,
      published_at: TIME,
      fetched_at: TIME,
      tags: [{ id: TAG_ENERGY, name: "算力与电网", origin: "ai" }],
      state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
      cluster: { id: CLUSTER_1, source_count: 2, article_count: 2, collapsed_duplicates: 0 },
      enrichment_summary: {
        status: "completed",
        billed_scope: "system_shared",
        failure_version: null,
        can_retry: false,
      },
      can_generate_enrichment: false,
      author: "Henrik Lind",
      language: "en",
      original_url: "https://grid.example.test/news/nordic-grid-queue",
      content_markdown: "Nordic grid operators introduced a fast-track interconnection tier for flexible AI loads.",
      enrichment: {
        status: "completed",
        billed_scope: "system_shared",
        failure_version: null,
        can_retry: false,
        target_lang: "zh-CN",
        title_translated: "北欧输电运营商修订高密度算力中心并网排队机制",
        one_liner: "新规优先批准具备峰谷柔性负荷与余热回收承诺的算力园区，缩短审批周期约 6 个月。",
        importance_score: 4,
        key_points: ["冬季高峰期承诺 20% 柔性降载的项目进入快速并网通道。"],
        suggested_tags: [],
        error_message: null,
        previous_error_message: null,
        retry_id: null,
      },
      translation: {
        status: "not_requested",
        target_lang: "zh-CN",
        segments_json: [],
        translated_markdown: null,
        completed_parts: 0,
        error_code: null,
        error_message: null,
      },
    },
    {
      id: ART_3,
      source_id: SRC_SANDBOX,
      source_title: "动态公告与研报沙箱源",
      title: "开源推理引擎发布 FP8 稀疏注意力内核与 KV Cache 压缩基准",
      title_translated: null,
      one_liner: "长上下文 128K 场景下吞吐提升 1.6 倍，显存占用下降约 34%。",
      importance_score: 3,
      published_at: TIME_PREV,
      fetched_at: TIME_PREV,
      tags: [{ id: TAG_AI, name: "人工智能基础设施", origin: "manual" }],
      state: { is_read: true, is_starred: false, read_at: TIME, starred_at: null, note: null },
      cluster: null,
      enrichment_summary: {
        status: "failed",
        billed_scope: "system_shared",
        retry_billed_scope: "system_shared",
        failure_version: "fv-art-3",
        can_retry: true,
      },
      can_generate_enrichment: false,
      author: "编辑部",
      language: "zh",
      original_url: "https://dynamic.example.test/posts/fp8-sparse",
      content_markdown: "新一版开源推理引擎针对长上下文 KV Cache 引入块级稀疏索引与 FP8 量化融合算子。",
      enrichment: {
        status: "failed",
        billed_scope: "system_shared",
        retry_billed_scope: "system_shared",
        failure_version: "fv-art-3",
        can_retry: true,
        target_lang: "zh-CN",
        title_translated: null,
        one_liner: "长上下文 128K 场景下吞吐提升 1.6 倍，显存占用下降约 34%。",
        importance_score: 3,
        key_points: [],
        suggested_tags: [],
        error_message: "上游模型服务限流（429），可稍后重试。",
        previous_error_message: null,
        retry_id: null,
      },
      translation: {
        status: "already_target_language",
        target_lang: "zh-CN",
        segments_json: [],
        translated_markdown: null,
        completed_parts: 0,
        error_code: null,
        error_message: null,
      },
    },
    {
      id: ART_4,
      source_id: SRC_WECHAT_SINGLE,
      source_title: "公众号单篇导入归档",
      title: "液冷机柜二次侧快接头标准化进展与运维实测记录",
      title_translated: null,
      one_liner: "多厂商互换性测试通过率提升至 94%，漏液检测响应缩短至 3 秒内。",
      importance_score: 4,
      published_at: TIME_PREV,
      fetched_at: TIME_PREV,
      tags: [{ id: TAG_ENERGY, name: "算力与电网", origin: "manual" }],
      state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
      cluster: null,
      enrichment_summary: {
        status: "completed",
        billed_scope: "user",
        failure_version: null,
        can_retry: false,
      },
      can_generate_enrichment: false,
      author: "数据中心设施组",
      language: "zh",
      original_url: "https://mp.weixin.qq.com/s/example-liquid-cooling",
      content_markdown: "标准委员会公布了新一代液冷快接头公差规范与压力循环测试数据。",
      enrichment: {
        status: "completed",
        billed_scope: "user",
        failure_version: null,
        can_retry: false,
        target_lang: "zh-CN",
        title_translated: null,
        one_liner: "多厂商互换性测试通过率提升至 94%，漏液检测响应缩短至 3 秒内。",
        importance_score: 4,
        key_points: ["互换性测试覆盖 6 家主流快接头供应商。"],
        suggested_tags: [],
        error_message: null,
        previous_error_message: null,
        retry_id: null,
      },
      translation: {
        status: "already_target_language",
        target_lang: "zh-CN",
        segments_json: [],
        translated_markdown: null,
        completed_parts: 0,
        error_code: null,
        error_message: null,
      },
    },
  ];
}

const TEMPLATE_DAILY: Template = {
  id: TPL_ID,
  is_system: true,
  slug: "editorial-daily-brief",
  visibility: "system",
  owner_user_id: null,
  owner_display_name: null,
  can_edit: false,
  forked_from_id: null,
  name: "每日情报早报",
  description: "按技术突破、基础设施与风险信号汇总当日高价值情报。",
  system_prompt: "你是一名资深情报编辑，所有结论必须附带可核验行内引用。",
  user_prompt_template: "基于选材文章生成结构化日报。",
  output_structure_hint: "核心研判 / 关键动态 / 风险提示",
  default_language: "zh-CN",
  model_tier: "reasoning",
};

const REPORT_DETAIL: Report = {
  id: REPORT_ID,
  title: "算力互连与电网基础设施情报简报（2026 年 12 月第 2 期）",
  template_id: TPL_ID,
  template_name: "每日情报早报",
  template_snapshot: {
    name: TEMPLATE_DAILY.name,
    description: TEMPLATE_DAILY.description,
    system_prompt: TEMPLATE_DAILY.system_prompt,
    user_prompt_template: TEMPLATE_DAILY.user_prompt_template,
    output_structure_hint: TEMPLATE_DAILY.output_structure_hint,
    default_language: TEMPLATE_DAILY.default_language,
    model_tier: TEMPLATE_DAILY.model_tier,
  },
  status: "completed",
  generation_attempt: 1,
  synthesis_strategy: "direct",
  article_count: 2,
  created_at: TIME,
  completed_at: TIME,
  schedule_id: "sched-1",
  trigger_mode: "scheduled",
  extra_instructions: "重点对比机柜级光互连能耗变化与北欧电网并网排队约束。",
  filter_snapshot: { min_importance: 4 },
  content_markdown: [
    "## 核心研判",
    "硅光共封装方案在预量产机柜中跨过每毫米 4 Tbps 门槛[1]，与此同时欧洲高密度算力中心以柔性负荷承诺换取并网审批提速[2]。",
    "### 光互连与封装路线",
    "外置可插拔光源（ELS）在热预算与现场可维护性之间取得了更平衡的工程折中[1]。",
  ].join("\n\n"),
  citations: {
    "1": {
      article_id: ART_1,
      title: "Co-Packaged Silicon Photonics Crosses 4 Tbps/mm Interconnect Density",
      title_translated: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值",
      source_name: LONG_SOURCE_TITLE,
      original_url: "https://photonics.example.test/articles/cpo-4tbps",
      published_at: TIME,
      one_liner: "多家晶圆代工与交换机厂商公布 2027 年量产路线，机柜级光互连能耗有望降低约 38%。",
      key_points: ["实测岸线带宽密度达到 4.2 Tbps/mm。"],
    },
    "2": {
      article_id: ART_2,
      title: "Nordic Transmission Operators Revise High-Density AI Data Center Queue Rules",
      title_translated: "北欧输电运营商修订高密度算力中心并网排队机制",
      source_name: "北欧电网与算力简报",
      original_url: "https://grid.example.test/news/nordic-grid-queue",
      published_at: TIME,
      one_liner: "新规优先批准具备峰谷柔性负荷与余热回收承诺的算力园区。",
      key_points: ["冬季高峰期承诺 20% 柔性降载进入快速通道。"],
    },
  },
  model_used: "editorial-reasoning-v2",
  prompt_tokens: 5_420,
  completion_tokens: 1_480,
  invalid_citations_stripped: 0,
  error_code: null,
  error_message: null,
};

const QUEUE_SUMMARY: ProcessingQueueSummary = {
  counts: {
    pending: 2,
    waiting_slot: 1,
    processing: 1,
    failed: 1,
    active: 3,
    by_type: {
      enrich: { pending: 1, waiting_slot: 1, processing: 0, failed: 1, active: 1 },
      translate: { pending: 1, waiting_slot: 0, processing: 1, failed: 0, active: 2 },
      embed: { pending: 0, waiting_slot: 0, processing: 0, failed: 0, active: 0 },
    },
  },
  runtime: {
    provider_mode: "cli_native",
    embedding_configured: true,
    cli_slots: {
      available: true,
      global_active: 1,
      global_limit: 2,
      provider_active: 1,
      provider_limit: 2,
      degraded_reason: null,
    },
  },
  can_write: true,
};

const QUEUE_ITEMS: ProcessingQueueItem[] = [
  {
    id: "q-failed-1",
    task_type: "enrich",
    article_id: ART_3,
    article_title: "开源推理引擎发布 FP8 稀疏注意力内核与 KV Cache 压缩基准",
    source_title: "动态公告与研报沙箱源",
    article_accessible: true,
    target_lang: "zh-CN",
    status: "failed",
    queue_state: "failed",
    billed_scope: "system_shared",
    retry_billed_scope: "system_shared",
    failure_version: "fv-art-3",
    waiting_since: null,
    defer_count: 1,
    error_code: "UPSTREAM_RATE_LIMITED",
    error_message: "上游模型服务限流（429），可稍后重试。",
    can_retry: true,
    can_cancel: false,
    action_hint: "可点重试重新入队。",
    created_at: TIME_PREV,
    updated_at: TIME,
  },
  {
    id: "q-waiting-2",
    task_type: "enrich",
    article_id: ART_4,
    article_title: "液冷机柜二次侧快接头标准化进展与运维实测记录",
    source_title: "公众号单篇导入归档",
    article_accessible: true,
    target_lang: "zh-CN",
    status: "pending",
    queue_state: "waiting_slot",
    billed_scope: "user",
    retry_billed_scope: null,
    failure_version: null,
    waiting_since: TIME_WAITING,
    defer_count: 2,
    error_code: null,
    error_message: null,
    can_retry: false,
    can_cancel: true,
    action_hint: null,
    created_at: TIME,
    updated_at: TIME,
  },
  {
    id: "q-processing-3",
    task_type: "translate",
    article_id: ART_2,
    article_title: "北欧输电运营商修订高密度算力中心并网排队机制",
    source_title: "北欧电网与算力简报",
    article_accessible: true,
    target_lang: "zh-CN",
    status: "processing",
    queue_state: "processing",
    billed_scope: "user",
    retry_billed_scope: null,
    failure_version: null,
    waiting_since: TIME,
    defer_count: 0,
    error_code: null,
    error_message: null,
    can_retry: false,
    can_cancel: false,
    action_hint: null,
    created_at: TIME,
    updated_at: TIME,
  },
];

const DEFAULT_WALL_LAYOUT: WallLayoutView = {
  schema_version: 1,
  is_default: true,
  presentation: { refresh_interval_seconds: 60, show_clock: true, density: "comfortable" },
  widgets: [
    { id: "w-overview", type: "overview", title: null, span: "full", visible: true, config: {} },
    { id: "w-clusters", type: "clusters", title: null, span: "wide", visible: true, config: { window: "72h", limit: 6, multi_source_only: true } },
    { id: "w-stream", type: "stream", title: null, span: "narrow", visible: true, config: { limit: 6 } },
    { id: "w-columns", type: "columns", title: null, span: "wide", visible: true, config: { group_by: "tag", limit_per_col: 6 } },
    { id: "w-trends", type: "trends", title: null, span: "narrow", visible: true, config: { window: "24h", view: "chart" } },
    { id: "w-health", type: "source_health", title: null, span: "narrow", visible: true, config: { limit: 6, unhealthy_only: false } },
  ],
};

function toWallCard(article: ArticleDetail, inBasket: boolean): WallCard {
  return {
    id: article.id,
    source_id: article.source_id,
    source_title: article.source_title,
    title: article.title,
    title_translated: article.title_translated,
    one_liner: article.one_liner,
    importance_score: article.importance_score,
    published_at: article.published_at,
    fetched_at: article.fetched_at,
    tags: article.tags,
    enrichment_summary: article.enrichment_summary,
    state: { is_read: article.state.is_read, is_starred: article.state.is_starred },
    in_basket: inBasket,
  };
}

function parseCssSeconds(value: string): number {
  const first = value.split(",")[0]?.trim() ?? "";
  if (first.endsWith("ms")) return parseFloat(first) / 1000;
  if (first.endsWith("s")) return parseFloat(first);
  return 0;
}

async function saveShot(page: Page, info: TestInfo, name: string) {
  const customDir = process.env.CORANTO_EDITORIAL_SCREENSHOT_DIR;
  if (customDir) {
    await mkdir(customDir, { recursive: true });
    await page.screenshot({ path: path.join(customDir, `${name}.png`), animations: "disabled" });
    return;
  }
  await page.screenshot({ path: info.outputPath(`${name}.png`), animations: "disabled" });
}

async function auditAxe(page: Page, context: string) {
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const summary = result.violations.map(({ id, impact, nodes }) => ({
    id,
    impact,
    targets: nodes.map(({ target }) => target),
  }));
  expect(summary, `axe WCAG 2.1 AA 违规 (${context})`).toEqual([]);
}

async function assertNoOverflowAndFixedShell(page: Page, viewportWidth: number, label: string) {
  const geometry = await page.evaluate(() => {
    const docOverflow = document.documentElement.scrollWidth - window.innerWidth;
    const htmlOverflowY = getComputedStyle(document.documentElement).overflowY;
    const bodyOverflowY = getComputedStyle(document.body).overflowY;
    const main = document.querySelector<HTMLElement>("main");
    const mainOverflow = main ? main.scrollWidth - main.clientWidth : 0;
    const sidebarBrand = document.querySelector<HTMLElement>(".sidebar-brand");
    const mobileHeader = document.querySelector<HTMLElement>(".mobile-header");
    const publicHeader = document.querySelector<HTMLElement>(".public-header");
    const fixedEl = [sidebarBrand, mobileHeader, publicHeader].find(
      (el) => el && el.getBoundingClientRect().height > 0,
    );
    const beforeTop = fixedEl ? fixedEl.getBoundingClientRect().top : null;
    const scroller = [
      document.querySelector<HTMLElement>(".reader-detail"),
      document.querySelector<HTMLElement>(".reader-list"),
      document.querySelector<HTMLElement>(".source-form-scroll"),
      document.querySelector<HTMLElement>(".public-main"),
      main,
    ].find((el) => el && el.scrollHeight > el.clientHeight + 20);
    if (scroller) scroller.scrollTop = Math.min(240, scroller.scrollHeight - scroller.clientHeight);
    const afterTop = fixedEl ? fixedEl.getBoundingClientRect().top : null;
    const foreignScrollTop = document.scrollingElement?.scrollTop ?? window.scrollY;
    if (scroller) scroller.scrollTop = 0;
    return { docOverflow, htmlOverflowY, bodyOverflowY, foreignScrollTop, mainOverflow, beforeTop, afterTop };
  });
  expect(geometry.docOverflow, `${label} 文档横向溢出 (${viewportWidth}px)`).toBeLessThanOrEqual(1);
  expect(geometry.mainOverflow, `${label} 主内容横向溢出 (${viewportWidth}px)`).toBeLessThanOrEqual(1);
  expect(geometry.htmlOverflowY, `${label} html 不应出现外层滚动条 (${viewportWidth}px)`).toBe("hidden");
  expect(geometry.bodyOverflowY, `${label} body 不应出现第二套纵向滚动条 (${viewportWidth}px)`).toBe("hidden");
  expect(geometry.foreignScrollTop, `${label} 滚动内容时文档根不应跟随滚动 (${viewportWidth}px)`).toBe(0);
  if (geometry.beforeTop !== null && geometry.afterTop !== null) {
    expect(Math.abs(geometry.afterTop - geometry.beforeTop), `${label} 固定壳位置随滚动偏移`).toBeLessThanOrEqual(1);
  }
}

async function assertNoDarkLeak(page: Page, label: string) {
  const leakedWhite = await page.evaluate(() => {
    const isNearWhite = (rgb: string) => {
      const match = /^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)$/.exec(rgb);
      if (!match) return false;
      const alpha = match[4] === undefined ? 1 : parseFloat(match[4]);
      if (alpha < 0.5) return false;
      return Number(match[1]) > 235 && Number(match[2]) > 235 && Number(match[3]) > 235;
    };
    const targets = Array.from(
      document.querySelectorAll<HTMLElement>(
        "body, main, .card, .control, table, th, td, .overlay-panel, .menu-popover, .select-popover",
      ),
    );
    return targets
      .filter((el) => el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0)
      .filter((el) => isNearWhite(getComputedStyle(el).backgroundColor))
      .map((el) => `${el.tagName}.${el.className}`);
  });
  expect(leakedWhite, `${label} 深色主题不得出现白底漏白`).toEqual([]);
}

async function assertNoLegacyTabClasses(page: Page, label: string) {
  const legacyCount = await page
    .locator(".source-tabs, .source-tab-panel, .admin-tabs, .admin-sections, .settings-tabs, .settings-tab-panel")
    .count();
  expect(legacyCount, `${label} 不得残留旧版 Tab 样式类`).toBe(0);
}

async function assertHeadingHierarchy(page: Page, label: string) {
  const headings = await page.evaluate(() => {
    const main = document.querySelector("main") ?? document.body;
    return Array.from(main.querySelectorAll<HTMLElement>("h1, h2, h3, h4, h5, h6"))
      .filter((el) => {
        const rect = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        return rect.width > 0 && rect.height > 0 && style.visibility !== "hidden" && style.display !== "none";
      })
      .map((el) => ({
        level: Number(el.tagName.slice(1)),
        text: el.textContent?.trim() ?? "",
      }));
  });
  const h1s = headings.filter((item) => item.level === 1);
  expect(h1s.length, `${label} 必须有且仅有一个 h1`).toBe(1);
  expect(headings[0]?.level, `${label} 首个可见标题应为 h1`).toBe(1);
  for (let index = 1; index < headings.length; index += 1) {
    const prev = headings[index - 1];
    const curr = headings[index];
    expect(
      curr.level,
      `${label} 标题层级跳级：h${prev.level}(${prev.text}) → h${curr.level}(${curr.text})`,
    ).toBeLessThanOrEqual(prev.level + 1);
  }
}

type MockOptions = {
  authenticated?: boolean;
  initialized?: boolean;
  multiOAuth?: boolean;
  delayMs?: Partial<Record<string, number>>;
};

type MockState = {
  authenticated: boolean;
  initialized: boolean;
  multiOAuth: boolean;
  delayMs: Partial<Record<string, number>>;
};

async function setupPhase2Mocks(page: Page, options: MockOptions = {}): Promise<MockState> {
  const state: MockState = {
    authenticated: options.authenticated ?? true,
    initialized: options.initialized ?? true,
    multiOAuth: options.multiOAuth ?? true,
    delayMs: options.delayMs ?? {},
  };
  const user: User = { ...BASE_USER };
  const articles = createArticles();
  let basketIds = [ART_1, ART_2];

  const wallCards = articles.map((a) => toWallCard(a, basketIds.includes(a.id)));
  const clusters: ClusterView[] = [
    {
      id: CLUSTER_1,
      title: "共封装硅光互连量产与算力中心并网规则同步演进",
      summary: "多源动态显示，机柜级光互连降耗与区域电网柔性并网正共同重塑 2027 年智算中心建设节奏。",
      lead_article_id: ART_1,
      max_importance: 5,
      source_count: 2,
      article_count: 2,
      collapsed_duplicates: 0,
      first_seen_at: TIME_PREV,
      last_seen_at: TIME,
    },
  ];
  const clusterDetail: ClusterDetail = {
    ...clusters[0],
    articles: articles.slice(0, 2).map((a, idx) => ({
      id: a.id,
      source_id: a.source_id,
      source_title: a.source_title,
      title: a.title,
      title_translated: a.title_translated,
      one_liner: a.one_liner,
      published_at: a.published_at,
      fetched_at: a.fetched_at,
      similarity: idx === 0 ? 1 : 0.89,
      is_primary: idx === 0,
      is_near_duplicate: false,
    })),
  };
  const overview: WallOverview = {
    ingested_24h: 38,
    high_importance_24h: 9,
    unread_total: 42,
    unhealthy_sources_count: 1,
    window_24h: { start: TIME_PREV, end: TIME },
    definitions: {
      ingested_24h: "近 24 小时新入库文章数",
      high_importance_24h: "近 24 小时重要度 ≥4 文章数",
      unread_total: "当前全部未读文章数",
      unhealthy_sources_count: "当前降级或连续失败信息源数",
    },
  };
  const columns: WallColumns = {
    group_by: "tag",
    columns: [
      { id: TAG_AI, title: "人工智能基础设施", items: [wallCards[0], wallCards[2]] },
      { id: TAG_ENERGY, title: "算力与电网", items: [wallCards[1], wallCards[3]] },
    ],
  };
  const trends: WallTrends = {
    window: "24h",
    current: { start: TIME_PREV, end: TIME },
    previous: { start: "2026-12-13T08:00:00Z", end: TIME_PREV },
    items: [
      { tag_id: TAG_AI, name: "人工智能基础设施", article_count: 14, previous_count: 9, change: 5 },
      { tag_id: TAG_ENERGY, name: "算力与电网", article_count: 11, previous_count: 8, change: 3 },
    ],
  };
  const sourceHealth: SourceHealth[] = [
    {
      source_id: SRC_GRID,
      source_type: "ai_declarative",
      title: "北欧电网与算力简报",
      health_status: "degraded",
      last_success_at: TIME_PREV,
      consecutive_failures: 0,
      last_error_summary: "解析率降至 25%",
      drift_state: "alerting",
      last_parse_rate: 0.25,
      active_alert: SOURCES[1].active_alert,
    },
    {
      source_id: SRC_SEMI,
      source_type: "rss",
      title: "全球半导体与硅光周刊",
      health_status: "healthy",
      last_success_at: TIME,
      consecutive_failures: 0,
      last_error_summary: null,
      drift_state: "none",
      last_parse_rate: 0.98,
      active_alert: null,
    },
  ];
  const basketPayload = () => ({
    items: basketIds
      .map((id) => articles.find((item) => item.id === id))
      .filter((item): item is ArticleDetail => Boolean(item))
      .map((article) => ({ id: "b-" + article.id, article, added_at: TIME })),
    limit: 200,
  });

  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const apiPath = url.pathname.slice("/api/v1".length);
    const method = req.method();
    const wait = state.delayMs[apiPath];
    if (wait && wait > 0) {
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
    if (page.isClosed()) return;
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data });

    if (apiPath === "/version") return json({ version: "0.7.1", commit: "phase2e" });
    if (apiPath === "/auth/setup-status") return json({ initialized: state.initialized });
    if (apiPath === "/auth/oauth/providers") {
      return json(state.multiOAuth ? PUBLIC_OAUTH_PROVIDERS : [PUBLIC_OAUTH_PROVIDERS[0]]);
    }
    if (apiPath === "/auth/me") {
      return state.authenticated
        ? json(user)
        : json({ error: { code: "UNAUTHORIZED", message: "请先登录。" } }, 401);
    }
    if (apiPath === "/auth/me/preferences" && method === "PATCH") {
      Object.assign(user, req.postDataJSON());
      return json(user);
    }

    if (apiPath === "/processing-queue/summary") return json(QUEUE_SUMMARY);
    if (apiPath === "/processing-queue/items") {
      return json({ items: QUEUE_ITEMS, total: QUEUE_ITEMS.length, page: 1, page_size: 20, has_next: false });
    }
    if (apiPath === "/processing-queue/batches") {
      return json({
        items: [
          {
            batch_id: "batch-1",
            total: 2,
            queued: 1,
            succeeded: 1,
            failed: 0,
            skipped: 0,
            remaining: 1,
            created_at: TIME,
            updated_at: TIME,
            entries: [],
          },
        ],
      });
    }

    if (apiPath === "/basket" && method === "GET") return json(basketPayload());
    if (apiPath === "/basket" && method === "DELETE") {
      basketIds = [];
      return json(basketPayload());
    }
    if (apiPath === "/basket/items" && method === "POST") {
      const { article_id } = req.postDataJSON() as { article_id: string };
      if (!basketIds.includes(article_id)) basketIds.push(article_id);
      return json(basketPayload());
    }
    if (apiPath === "/basket/items/batch" && method === "POST") {
      const { article_ids } = req.postDataJSON() as { article_ids: string[] };
      for (const id of article_ids) {
        if (!basketIds.includes(id)) basketIds.push(id);
      }
      return json(basketPayload());
    }
    if (apiPath.startsWith("/basket/items/") && method === "DELETE") {
      const removeId = apiPath.slice("/basket/items/".length);
      basketIds = basketIds.filter((id) => id !== removeId);
      return json(basketPayload());
    }

    if (apiPath === "/subscription-groups") {
      return json([
        { id: GROUP_TECH, name: "前沿科技", sort_order: 0 },
        { id: GROUP_ENERGY, name: "能源与算力", sort_order: 1 },
      ]);
    }
    if (apiPath === "/sources/studio/capabilities") {
      return json({ sandbox_enabled: true, sandbox_healthy: true });
    }
    if (apiPath === "/sources/search-providers") {
      return json([{ id: SEARCH_ID, name: SEARCH_PROVIDERS[0].name, provider_type: SEARCH_PROVIDERS[0].provider_type, is_default: true }]);
    }
    if (apiPath === "/sources/wechat-bridges") {
      return json([{ id: BRIDGE_ID, name: WECHAT_BRIDGES[0].name, provider_type: WECHAT_BRIDGES[0].provider_type, is_default: true }]);
    }
    if (apiPath === "/sources") {
      return json({ items: SOURCES, total: SOURCES.length, page: 1, page_size: 20, has_next: false });
    }
    const sourceDetailMatch = /^\/sources\/([^/]+)$/.exec(apiPath);
    if (sourceDetailMatch) {
      const found = SOURCES.find((item) => item.id === sourceDetailMatch[1]);
      return found
        ? json({
            ...found,
            job_runs: [
              { id: "run-1", status: "succeeded", attempt: 1, items_new: 4, started_at: TIME, error_summary: null },
            ],
          })
        : json({ error: { code: "NOT_FOUND", message: "未找到信息源" } }, 404);
    }
    if (/^\/sources\/[^/]+\/articles$/.test(apiPath)) {
      return json({ items: [], total: 0, page: 1, page_size: 20, has_next: false });
    }
    if (/^\/sources\/[^/]+\/extractor-specs$/.test(apiPath)) {
      return json([]);
    }
    if (apiPath === "/source-packs") {
      return json({ items: SOURCE_PACKS, total: SOURCE_PACKS.length, page: 1, page_size: 20, has_next: false });
    }
    if (apiPath === `/source-packs/${PACK_ID}`) {
      return json(PACK_DETAIL);
    }

    if (apiPath === "/tags") return json(TAGS);

    if (apiPath === "/articles") {
      return json({ items: articles, total: articles.length, page: 1, page_size: 20, has_next: false });
    }
    const articleDetailMatch = /^\/articles\/([^/]+)$/.exec(apiPath);
    if (articleDetailMatch) {
      const found = articles.find((a) => a.id === articleDetailMatch[1]);
      return found ? json(found) : json({ error: { code: "NOT_FOUND", message: "未找到文章" } }, 404);
    }
    if (/^\/articles\/[^/]+\/related$/.test(apiPath)) {
      return json({ embedding_available: true, cluster: null, items: [] });
    }
    if (/^\/articles\/[^/]+\/state$/.test(apiPath) && method === "PATCH") {
      return json(articles[0].state);
    }

    if (apiPath === "/report-templates") return json([TEMPLATE_DAILY]);
    if (apiPath === "/reports") {
      return json({ items: [REPORT_DETAIL], total: 1, page: 1, page_size: 20, has_next: false });
    }
    if (apiPath === `/reports/${REPORT_ID}`) return json(REPORT_DETAIL);
    if (apiPath === `/reports/${REPORT_ID}/deliveries`) {
      return json({ items: [], total: 0, page: 1, page_size: 20, has_next: false });
    }
    if (apiPath === "/report-schedules") return json([]);
    if (apiPath === "/notification-channels") return json([]);

    if (apiPath === "/wall/layout") return json(DEFAULT_WALL_LAYOUT);
    if (apiPath === "/wall/overview") return json(overview);
    if (apiPath === "/wall/columns") return json(columns);
    if (apiPath === "/wall/clusters") return json({ window: url.searchParams.get("window") ?? "72h", items: clusters });
    if (apiPath === "/wall/stream") return json({ items: wallCards, next_since: null });
    if (apiPath === "/wall/trending-tags") return json(trends);
    if (apiPath === "/wall/source-health") return json(sourceHealth);
    if (apiPath === `/clusters/${CLUSTER_1}`) return json(clusterDetail);

    if (apiPath === "/api-keys") return json(API_KEYS);
    if (apiPath === "/auth/oauth/identities") return json(EXTERNAL_IDENTITIES);

    if (apiPath === "/admin/quota-timezone") {
      return json({
        timezone: "Asia/Shanghai",
        usage_date: "2026-12-16",
        utc_offset: "+08:00",
        source: "environment",
        env_default_timezone: "Asia/Shanghai",
        updated_at: null,
        updated_by: null,
      });
    }
    if (apiPath === "/admin/shared-quota") {
      return json({
        mode: "limited",
        daily_token_quota: 2_000_000,
        used_today: 12_450,
        usage_date: "2026-12-16",
        timezone: "Asia/Shanghai",
        usage_date_utc: "2026-12-15",
        source: "environment",
        env_default_mode: "limited",
        env_default_quota: 2_000_000,
        updated_at: null,
        updated_by: null,
      });
    }
    if (apiPath === "/admin/users") {
      return json({ items: [user, SECOND_USER], total: 2, page: 1, page_size: 20, has_next: false });
    }
    if (apiPath === "/admin/search-providers") return json(SEARCH_PROVIDERS);
    if (apiPath === "/admin/system-settings") return json({ auto_enrich_enabled: true });
    if (apiPath === "/admin/cli-runner/capabilities") return json(RUNNER_CAPABILITIES);
    if (apiPath === "/admin/cli-runner/updates") return json(CLI_UPDATES);
    if (apiPath === "/admin/llm-providers") return json(LLM_PROVIDERS);
    if (apiPath === `/admin/llm-providers/${LLM_CLI_ID}/cli-auth/status`) {
      return json({ installed: true, version: "0.177.3", authenticated: true });
    }
    if (apiPath === "/admin/embedding-providers") return json(EMBEDDING_PROVIDERS);
    if (apiPath === "/admin/llm-usage") return json(LLM_USAGE_PAGE);
    if (apiPath === "/admin/wechat-bridges") return json(WECHAT_BRIDGES);
    if (apiPath === "/admin/oauth-providers") return json(ADMIN_OAUTH_PROVIDERS);

    return json([]);
  });
  return state;
}

test.describe("Editorial Gazette 二期全站 10 路由与核心抽屉验收套件", () => {
  test("1. 信息源管理（/sources、/sources/new、/sources/:id/edit）与 AI 抓取器工作室（/sources/studio）二期专项验收", async ({ page }, info) => {
    const pageErrors: string[] = [];
    const externalRequests: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("request", (req) => {
      const reqUrl = req.url();
      if (!reqUrl.startsWith("http://127.0.0.1") && !reqUrl.startsWith("http://localhost") && !reqUrl.startsWith("data:")) {
        externalRequests.push(reqUrl);
      }
    });

    await setupPhase2Mocks(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await page.goto("/sources");

    await expect(page.getByRole("heading", { level: 1, name: "信息源" })).toBeVisible();
    await expect(page.locator(".tabs .tabs-list")).toBeVisible();
    await assertNoLegacyTabClasses(page, "/sources");
    await assertHeadingHierarchy(page, "/sources");

    // 页顶三级动作：仅 1 个主按钮（新增信息源）+ AI 抓取器工作室 + 更多操作菜单
    const topBar = page.locator(".source-panel-bar");
    await expect(topBar.locator('[data-variant="primary"]')).toHaveCount(1);
    await expect(topBar.locator('[data-variant="primary"]')).toHaveText(/新增信息源/);
    await expect(topBar.getByRole("link", { name: "AI 抓取器工作室" })).toHaveAttribute("data-variant", "secondary");
    const moreBtn = topBar.getByRole("button", { name: "更多操作" });
    await expect(moreBtn).toHaveAttribute("aria-haspopup", "menu");

    // 纯键盘验证页顶「更多操作」菜单：Enter 打开 → ArrowDown 移动 → Escape 关闭并回焦
    await moreBtn.focus();
    await page.keyboard.press("Enter");
    const topMenu = page.getByRole("menu", { name: "更多操作" });
    await expect(topMenu).toBeVisible();
    await expect(topMenu.getByRole("menuitem", { name: "订阅分组" })).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(topMenu.getByRole("menuitem", { name: "导入公众号文章" })).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(topMenu.getByRole("menuitem", { name: "OPML 导入" })).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(topMenu.getByRole("menuitem", { name: "OPML 导出" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(topMenu).toBeHidden();
    await expect(moreBtn).toBeFocused();

    // 从菜单打开「订阅分组」弹窗，校验删除分组 danger-ghost，按 Escape 关闭后焦点回到「更多操作」
    await page.keyboard.press("Enter");
    await expect(topMenu.getByRole("menuitem", { name: "订阅分组" })).toBeFocused();
    await page.keyboard.press("Enter");
    const groupDialog = page.getByRole("dialog", { name: "订阅分组" });
    await expect(groupDialog).toBeVisible();
    await expect(groupDialog.getByRole("button", { name: "删除分组 前沿科技" })).toHaveAttribute(
      "data-variant",
      "danger-ghost",
    );
    await page.keyboard.press("Escape");
    await expect(groupDialog).toBeHidden();
    await expect(moreBtn).toBeFocused();

    // 表格行操作收拢验证：常规源 / 漂移告警源 / 单篇导入源 + ⋯ 菜单危险项
    const desktopTable = page.locator(".desktop-source-list");
    const regularRow = desktopTable.locator("tbody tr").filter({ hasText: "全球半导体与硅光周刊" });
    await expect(regularRow.getByRole("button", { name: "查看原文 全球半导体与硅光周刊" })).toBeVisible();
    await expect(regularRow.getByRole("button", { name: "立即抓取 全球半导体与硅光周刊" })).toBeVisible();
    await expect(regularRow.getByRole("button", { name: /诊断与修复/ })).toHaveCount(0);

    const driftRow = desktopTable.locator("tbody tr").filter({ hasText: "北欧电网与算力简报" });
    await expect(driftRow.getByRole("button", { name: "诊断与修复 北欧电网与算力简报" })).toBeVisible();
    await expect(driftRow.getByRole("button", { name: "查看原文 北欧电网与算力简报" })).toBeVisible();
    await expect(driftRow.getByRole("button", { name: /立即抓取/ })).toHaveCount(0);

    const driftMore = driftRow.getByRole("button", { name: "更多操作 北欧电网与算力简报" });
    await driftMore.focus();
    await page.keyboard.press("Enter");
    const driftMenu = page.getByRole("menu", { name: "北欧电网与算力简报 更多操作" });
    await expect(driftMenu).toBeVisible();
    await expect(driftMenu.getByRole("menuitem", { name: "立即抓取 北欧电网与算力简报" })).toBeVisible();
    await expect(driftMenu.getByRole("menuitem", { name: "版本历史 北欧电网与算力简报" })).toBeVisible();
    await expect(driftMenu.getByRole("menuitem", { name: "取消订阅 北欧电网与算力简报" })).toHaveAttribute(
      "data-tone",
      "danger",
    );
    await page.keyboard.press("Escape");
    await expect(driftMenu).toBeHidden();
    await expect(driftMore).toBeFocused();

    const singleImportRow = desktopTable.locator("tbody tr").filter({ hasText: "公众号单篇导入归档" });
    await expect(singleImportRow.getByRole("button", { name: "查看原文 公众号单篇导入归档" })).toBeVisible();
    await expect(singleImportRow.getByRole("button", { name: /立即抓取/ })).toHaveCount(0);

    // 「最近采集」列单行不折行（以文本 Range 实测行数，避免被同行多行名称列拉高 td 盒高误判）
    const fetchedMetrics = await desktopTable.locator("tbody td.source-last-fetched").evaluateAll((cells) =>
      cells.map((el) => {
        const style = getComputedStyle(el);
        const range = document.createRange();
        range.selectNodeContents(el);
        const rects = range.getClientRects();
        const textRect = range.getBoundingClientRect();
        const lineHeight = parseFloat(style.lineHeight) || 22;
        return {
          text: el.textContent?.trim() ?? "",
          whiteSpace: style.whiteSpace,
          rectCount: rects.length,
          height: textRect.height,
          maxAllowedHeight: lineHeight * 1.4,
        };
      }),
    );
    expect(fetchedMetrics.length).toBe(4);
    for (const metric of fetchedMetrics) {
      expect(metric.whiteSpace, `最近采集(${metric.text}) 须 nowrap`).toBe("nowrap");
      expect(metric.rectCount, `最近采集(${metric.text}) 须为单行渲染`).toBe(1);
      expect(metric.height, `最近采集(${metric.text}) 文本高度不得超单行`).toBeLessThanOrEqual(metric.maxAllowedHeight);
    }

    // 浅/深双主题截图 + axe-core + 暗色零漏白（/sources、团队共享源包、/sources/new、/sources/:id/edit、/sources/studio）
    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await assertNoOverflowAndFixedShell(page, 1440, `/sources-${theme}`);
      await auditAxe(page, `sources-1440-${theme}`);
      if (theme === "dark") await assertNoDarkLeak(page, "/sources-dark");
      await saveShot(page, info, `phase2-sources-${theme}-1440`);
    }

    // 切换至「团队共享源包」Tab 并核验源包详情抽屉中的 danger-ghost「删除源包」
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await page.getByRole("tab", { name: "团队共享源包" }).click();
    await expect(page.getByRole("heading", { level: 2, name: "源包列表" })).toBeVisible();
    await assertHeadingHierarchy(page, "/sources?tab=packs");
    await page.getByRole("button", { name: "查看源包 算力与基础设施精选源包" }).click();
    const packDrawer = page.getByRole("dialog", { name: "算力与基础设施精选源包" });
    await expect(packDrawer).toBeVisible();
    await expect(packDrawer.getByRole("button", { name: "删除源包" })).toHaveAttribute("data-variant", "danger-ghost");
    await auditAxe(page, "source-packs-drawer-1440-light");
    await page.keyboard.press("Escape");
    await expect(packDrawer).toBeHidden();

    // /sources/new、/sources/:id/edit、/sources/studio 双主题核验
    const subRoutes: readonly { key: string; url: string; h1: string }[] = [
      { key: "sources-new", url: "/sources/new", h1: "新增信息源" },
      { key: "sources-edit", url: `/sources/${SRC_SEMI}/edit`, h1: "编辑信息源" },
      { key: "sources-studio", url: "/sources/studio", h1: "AI 抓取器工作室" },
    ];
    for (const item of subRoutes) {
      await page.goto(item.url);
      await expect(page.getByRole("heading", { level: 1, name: item.h1 })).toBeVisible();
      await assertHeadingHierarchy(page, item.url);
      for (const theme of THEMES) {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await assertNoOverflowAndFixedShell(page, 1440, `${item.url}-${theme}`);
        await auditAxe(page, `${item.key}-1440-${theme}`);
        if (theme === "dark") await assertNoDarkLeak(page, `${item.url}-dark`);
        if (item.key !== "sources-edit") {
          await saveShot(page, info, `phase2-${item.key}-${theme}-1440`);
        }
      }
    }

    expect(externalRequests, "严禁发起任何外部 CDN 请求").toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test("2. 系统管理台（/admin 6 Tab）、标签管理（/tags）与个人设置（/settings 3 Tab）二期专项验收", async ({ page }, info) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await setupPhase2Mocks(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });

    // /admin 架构对齐：公共 Tabs、唯一 h1 在 tablist 上方、自动方向键切换、6 个 Tab 均为 h2 且无跳级
    await page.goto("/admin");
    const adminH1 = page.getByRole("heading", { level: 1, name: "系统管理" });
    await expect(adminH1).toBeVisible();
    await expect(page.locator(".tabs .tabs-list")).toBeVisible();
    await assertNoLegacyTabClasses(page, "/admin");

    const tablist = page.getByRole("tablist", { name: "系统管理" });
    const h1Box = (await adminH1.boundingBox())!;
    const tablistBox = (await tablist.boundingBox())!;
    expect(h1Box.y + h1Box.height, "系统管理 h1 必须位于 6 个 Tab 上方").toBeLessThanOrEqual(tablistBox.y + 1);

    // 验证 activationMode="automatic"：右方向键直接切换至 Search Provider 配置
    const usersTab = page.getByRole("tab", { name: "用户与日配额" });
    await usersTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Search Provider 配置" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("heading", { level: 2, name: "Search Provider 配置" })).toBeVisible();

    const adminTabs: readonly {
      slug: string;
      tabLabel: string;
      h2: string;
      dangerButtons?: string[];
      capture?: boolean;
    }[] = [
      { slug: "users", tabLabel: "用户与日配额", h2: "用户与日配额", capture: true },
      {
        slug: "search-providers",
        tabLabel: "Search Provider 配置",
        h2: "Search Provider 配置",
        dangerButtons: ["删除 内网 SearXNG 检索节点"],
      },
      {
        slug: "llm-providers",
        tabLabel: "LLM Provider 配置",
        h2: "LLM Provider 配置",
        dangerButtons: [
          "删除 OpenAI 兼容主力网关",
          "删除 Codex 原生订阅通道",
          "注销凭据",
          "删除向量服务 OpenRouter 向量索引服务",
        ],
        capture: true,
      },
      { slug: "llm-usage", tabLabel: "Token 用量审计", h2: "Token 用量审计", capture: true },
      {
        slug: "wechat-bridges",
        tabLabel: "公众号桥接配置",
        h2: "公众号桥接配置",
        dangerButtons: ["删除 团队 WeWe-RSS 桥接"],
      },
      {
        slug: "oauth-providers",
        tabLabel: "单点登录配置",
        h2: "单点登录配置",
        dangerButtons: ["删除 飞书"],
      },
    ];

    for (const tabSpec of adminTabs) {
      await page.getByRole("tab", { name: tabSpec.tabLabel }).click();
      await expect(page.getByRole("heading", { level: 2, name: tabSpec.h2 })).toBeVisible();
      await assertHeadingHierarchy(page, `/admin?tab=${tabSpec.slug}`);
      for (const btnName of tabSpec.dangerButtons ?? []) {
        await expect(page.getByRole("button", { name: btnName })).toHaveAttribute("data-variant", "danger-ghost");
      }
      for (const theme of THEMES) {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await assertNoOverflowAndFixedShell(page, 1440, `/admin-${tabSpec.slug}-${theme}`);
        await auditAxe(page, `admin-${tabSpec.slug}-1440-${theme}`);
        if (theme === "dark") await assertNoDarkLeak(page, `/admin-${tabSpec.slug}-dark`);
        if (tabSpec.capture) {
          await saveShot(page, info, `phase2-admin-${tabSpec.slug}-${theme}-1440`);
        }
      }
    }

    // /tags 嵌套标签树与 danger-ghost 删除按钮
    await page.goto("/tags");
    await expect(page.getByRole("heading", { level: 1, name: "标签管理" })).toBeVisible();
    await assertHeadingHierarchy(page, "/tags");
    await expect(page.getByRole("button", { name: "删除 人工智能基础设施" })).toHaveAttribute(
      "data-variant",
      "danger-ghost",
    );
    await expect(page.getByRole("button", { name: "删除 共封装光学 CPO" })).toHaveAttribute(
      "data-variant",
      "danger-ghost",
    );
    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await assertNoOverflowAndFixedShell(page, 1440, `/tags-${theme}`);
      await auditAxe(page, `tags-1440-${theme}`);
      if (theme === "dark") await assertNoDarkLeak(page, "/tags-dark");
      await saveShot(page, info, `phase2-tags-${theme}-1440`);
    }

    // /settings 3 个 Tab + 公共 Tabs + danger-ghost（吊销/解绑）
    await page.goto("/settings");
    await expect(page.getByRole("heading", { level: 1, name: "个人设置" })).toBeVisible();
    await expect(page.locator(".tabs .tabs-list")).toBeVisible();
    await assertNoLegacyTabClasses(page, "/settings");

    const settingsTabs: readonly { slug: string; label: string; h2: string; dangerBtn?: string }[] = [
      { slug: "profile", label: "个人资料与密码", h2: "个人资料" },
      { slug: "api-keys", label: "API Key 与接入", h2: "API Key", dangerBtn: "吊销 编辑台 MCP 客户端" },
      { slug: "connections", label: "外部账号绑定", h2: "外部账号绑定", dangerBtn: "解绑 飞书" },
    ];
    for (const tabSpec of settingsTabs) {
      await page.getByRole("tab", { name: tabSpec.label }).click();
      await expect(page.getByRole("heading", { level: 2, name: tabSpec.h2 })).toBeVisible();
      await assertHeadingHierarchy(page, `/settings?tab=${tabSpec.slug}`);
      if (tabSpec.dangerBtn) {
        await expect(page.getByRole("button", { name: tabSpec.dangerBtn })).toHaveAttribute(
          "data-variant",
          "danger-ghost",
        );
      }
      for (const theme of THEMES) {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await assertNoOverflowAndFixedShell(page, 1440, `/settings-${tabSpec.slug}-${theme}`);
        await auditAxe(page, `settings-${tabSpec.slug}-1440-${theme}`);
        if (theme === "dark") await assertNoDarkLeak(page, `/settings-${tabSpec.slug}-dark`);
        if (tabSpec.slug === "api-keys" || tabSpec.slug === "profile") {
          await saveShot(page, info, `phase2-settings-${tabSpec.slug}-${theme}-1440`);
        }
      }
    }

    expect(pageErrors).toEqual([]);
  });

  test("3. 加工队列抽屉、选材篮抽屉降噪与登录/初始化页（/login、/setup）品牌质感验收", async ({ page }, info) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    const mocks = await setupPhase2Mocks(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await page.goto(`/reader?article=${ART_1}`);
    await expect(page.getByRole("heading", { name: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值" })).toBeVisible();

    // 加工队列抽屉：单条仅 1 枚 .badge + 点分隔元信息 + 选中态 selected-surface & 3px 指示条
    const queueTrigger = page.getByTestId("queue-trigger-sidebar");
    await queueTrigger.click();
    const queueDialog = page.getByRole("dialog", { name: "加工队列" });
    await expect(queueDialog).toBeVisible();
    const queueItems = queueDialog.locator(".queue-item");
    await expect(queueItems).toHaveCount(3);

    const itemBadgeAudit = await queueItems.evaluateAll((els) =>
      els.map((el) => ({
        badgeCount: el.querySelectorAll(".badge").length,
        metaText: el.querySelector(".queue-item-eyebrow-meta")?.textContent?.trim() ?? "",
      })),
    );
    for (const row of itemBadgeAudit) {
      expect(row.badgeCount, "加工队列每条任务仅允许 1 枚状态徽标（胶囊减少 75%）").toBe(1);
      expect(row.metaText, "点分隔元信息行须包含 · 分隔符").toContain("·");
    }
    await expect(
      queueDialog.getByRole("button", { name: "取消排队 液冷机柜二次侧快接头标准化进展与运维实测记录" }),
    ).toHaveAttribute("data-variant", "danger-ghost");

    // 勾选一项任务，验证 Editorial Gazette selected-surface 选中态与 3px 指示条
    await queueDialog.getByRole("checkbox", { name: /开源推理引擎发布/ }).click();
    const selectedItem = queueDialog.locator('.queue-item[data-selected="true"]');
    await expect(selectedItem).toHaveCount(1);
    const unselectedItem = queueDialog.locator(".queue-item:not([data-selected])").first();
    const selectedVisual = await page.evaluate(() => {
      const sel = document.querySelector<HTMLElement>('.queue-item[data-selected="true"]')!;
      const unsel = document.querySelector<HTMLElement>(".queue-item:not([data-selected])")!;
      return {
        selBg: getComputedStyle(sel).backgroundColor,
        unselBg: getComputedStyle(unsel).backgroundColor,
        indicatorWidth: parseFloat(getComputedStyle(sel, "::before").width),
      };
    });
    expect(selectedVisual.selBg).not.toBe(selectedVisual.unselBg);
    expect(selectedVisual.indicatorWidth).toBe(3);
    await expect(unselectedItem).toBeVisible();
    await expect(queueDialog.getByRole("button", { name: /取消所选/ })).toHaveAttribute("data-variant", "danger-ghost");

    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await auditAxe(page, `queue-drawer-1440-${theme}`);
      if (theme === "dark") await assertNoDarkLeak(page, "queue-drawer-dark");
      await saveShot(page, info, `phase2-queue-drawer-${theme}-1440`);
    }
    await page.keyboard.press("Escape");
    await expect(queueDialog).toBeHidden();
    await expect(queueTrigger).toBeFocused();

    // 选材篮抽屉：danger-ghost 清空 + 二次确认焦点初始落在「保留选材」
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    const basketTrigger = page.locator(".sidebar .basket-trigger");
    await basketTrigger.click();
    const basketDialog = page.getByRole("dialog", { name: "报告选材篮" });
    await expect(basketDialog).toBeVisible();
    const clearBtn = basketDialog.getByRole("button", { name: "清空", exact: true });
    await expect(clearBtn).toHaveAttribute("data-variant", "danger-ghost");

    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await auditAxe(page, `basket-drawer-1440-${theme}`);
      if (theme === "dark") await assertNoDarkLeak(page, "basket-drawer-dark");
      await saveShot(page, info, `phase2-basket-drawer-${theme}-1440`);
    }

    await clearBtn.click();
    await expect(basketDialog.locator('.basket-drawer-actions[data-confirming="true"]')).toBeVisible();
    const keepBasketBtn = basketDialog.getByRole("button", { name: "保留选材" });
    await expect(keepBasketBtn).toBeFocused();
    await auditAxe(page, "basket-drawer-confirm-1440-dark");
    await saveShot(page, info, "phase2-basket-confirm-dark-1440");
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await auditAxe(page, "basket-drawer-confirm-1440-light");
    await saveShot(page, info, "phase2-basket-confirm-light-1440");
    await page.keyboard.press("Escape");
    await expect(basketDialog).toBeHidden();
    await expect(basketTrigger).toBeFocused();

    // /login 品牌质感、多 OAuth 列表、顶栏紧凑主题切换三态与 max-height: 430px 零溢出
    mocks.authenticated = false;
    mocks.initialized = true;
    mocks.multiOAuth = true;
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/login");
    await expect(page.getByRole("heading", { level: 1, name: "登录邸报" })).toBeVisible();
    await expect(page.locator(".auth-form .auth-seal")).toBeVisible();
    await expect(page.locator(".auth-tagline")).toHaveText("AI Native 多用户信息聚合与情报简报台");
    await expect(page.locator(".auth-external a.button")).toHaveCount(4);

    // 顶栏紧凑主题切换 combobox 三态可用且向下弹出（data-side="bottom"）
    const themeCombo = page.locator(".public-header").getByRole("combobox", { name: "界面主题" });
    await expect(themeCombo).toBeVisible();
    await themeCombo.click();
    const themeListbox = page.locator(".theme-select-popover");
    await expect(themeListbox).toBeVisible();
    await expect(themeListbox).toHaveAttribute("data-side", "bottom");
    await page.getByRole("option", { name: "深色" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await themeCombo.click();
    await page.getByRole("option", { name: "浅色" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await themeCombo.click();
    await page.getByRole("option", { name: "跟随系统" }).click();

    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await assertNoOverflowAndFixedShell(page, 1440, `/login-${theme}`);
      await auditAxe(page, `login-1440-${theme}`);
      if (theme === "dark") await assertNoDarkLeak(page, "/login-dark");
      await saveShot(page, info, `phase2-login-${theme}-1440`);
    }

    // max-height: 430px 小高度视口 + 多 OAuth 外部按钮列表无横向溢出、可滚动达标
    for (const [w, h] of [[800, 420], [390, 420]] as const) {
      await page.setViewportSize({ width: w, height: h });
      await assertNoOverflowAndFixedShell(page, w, `/login-${w}x${h}`);
      const submitBtn = page.getByRole("button", { name: "登录", exact: true });
      await submitBtn.scrollIntoViewIfNeeded();
      await expect(submitBtn).toBeVisible();
      const lastOAuth = page.locator(".auth-external a.button").last();
      await lastOAuth.scrollIntoViewIfNeeded();
      await expect(lastOAuth).toBeVisible();
    }

    // /setup 初始化引导页品牌质感 + 双主题对比截图
    mocks.authenticated = false;
    mocks.initialized = false;
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/setup");
    await expect(page.getByRole("heading", { level: 1, name: "创建管理员" })).toBeVisible();
    await expect(page.locator(".auth-form .auth-seal")).toBeVisible();
    await expect(page.locator(".auth-tagline")).toHaveText("AI Native 多用户信息聚合与情报简报台");
    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await assertNoOverflowAndFixedShell(page, 1440, `/setup-${theme}`);
      await auditAxe(page, `setup-1440-${theme}`);
      if (theme === "dark") await assertNoDarkLeak(page, "/setup-dark");
      await saveShot(page, info, `phase2-setup-${theme}-1440`);
    }

    expect(pageErrors).toEqual([]);
  });

  test("4. 微过渡动效（120–180ms）、形态化骨架屏、prefers-reduced-motion、forced-colors 与一期结转 2 项回归", async ({ page }, info) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));

    // A. reducedMotion: no-preference 下的统一 120–180ms 动效 + 形态化骨架屏
    const delayMs: Record<string, number> = { "/sources": 600 };
    await setupPhase2Mocks(page, { delayMs });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "no-preference" });
    await page.goto("/sources");

    // 表格骨架屏（variant="table"）在 no-preference 下展示柔和呼吸动画
    const tableSkeleton = page.locator('.skeleton[data-variant="table"]');
    await expect(tableSkeleton).toBeVisible();
    await expect(tableSkeleton).toHaveAttribute("role", "status");
    await expect(tableSkeleton).toHaveAttribute("aria-busy", "true");
    const skeletonAnimNormal = await tableSkeleton.locator("[data-skeleton-block]").first().evaluate((el) => ({
      name: getComputedStyle(el).animationName,
      duration: getComputedStyle(el).animationDuration,
    }));
    expect(skeletonAnimNormal.name).toBe("coranto-skeleton-pulse");
    expect(parseCssSeconds(skeletonAnimNormal.duration)).toBeGreaterThan(0);

    // 列表加载完成后取消 /sources 延迟，避免后续页面后台轮询触发无谓等待
    await expect(page.locator(".desktop-source-list tbody tr").first()).toBeVisible();
    delayMs["/sources"] = 0;

    // ActionMenu
    await page.locator(".source-panel-bar").getByRole("button", { name: "更多操作" }).click();
    const menuDuration = await page.locator('.menu-popover[data-state="open"]').evaluate((el) =>
      getComputedStyle(el).animationDuration,
    );
    expect(parseCssSeconds(menuDuration), "ActionMenu 动效时长").toBeGreaterThanOrEqual(0.12);
    expect(parseCssSeconds(menuDuration), "ActionMenu 动效时长").toBeLessThanOrEqual(0.18);

    // Dialog
    await page.getByRole("menuitem", { name: "订阅分组" }).click();
    const dialogDurations = await page.evaluate(() => ({
      backdrop: getComputedStyle(document.querySelector('.overlay-backdrop[data-state="open"]')!).animationDuration,
      dialog: getComputedStyle(document.querySelector('.dialog[data-state="open"]')!).animationDuration,
    }));
    expect(parseCssSeconds(dialogDurations.backdrop)).toBeGreaterThanOrEqual(0.12);
    expect(parseCssSeconds(dialogDurations.backdrop)).toBeLessThanOrEqual(0.18);
    expect(parseCssSeconds(dialogDurations.dialog)).toBeGreaterThanOrEqual(0.12);
    expect(parseCssSeconds(dialogDurations.dialog)).toBeLessThanOrEqual(0.18);
    await page.keyboard.press("Escape");

    // Select Popover
    await page.getByRole("combobox", { name: "按分组筛选" }).click();
    const selectDuration = await page.locator('.select-popover[data-state="open"]').evaluate((el) =>
      getComputedStyle(el).animationDuration,
    );
    expect(parseCssSeconds(selectDuration)).toBeGreaterThanOrEqual(0.12);
    expect(parseCssSeconds(selectDuration)).toBeLessThanOrEqual(0.18);
    await page.keyboard.press("Escape");

    // Drawer
    await page.getByTestId("queue-trigger-sidebar").click();
    const drawerDuration = await page.locator('.drawer[data-state="open"]').evaluate((el) =>
      getComputedStyle(el).animationDuration,
    );
    expect(parseCssSeconds(drawerDuration)).toBeGreaterThanOrEqual(0.12);
    expect(parseCssSeconds(drawerDuration)).toBeLessThanOrEqual(0.18);
    await page.keyboard.press("Escape");

    // Reader Popover
    await page.goto(`/reader?article=${ART_1}`);
    await page.getByRole("button", { name: /来源与标签/ }).click();
    const popoverDuration = await page.locator('.reader-filter-popover[data-state="open"]').evaluate((el) =>
      getComputedStyle(el).animationDuration,
    );
    expect(parseCssSeconds(popoverDuration)).toBeGreaterThanOrEqual(0.12);
    expect(parseCssSeconds(popoverDuration)).toBeLessThanOrEqual(0.18);
    await page.keyboard.press("Escape");

    // B. reducedMotion: reduce 下所有弹层与骨架屏均零动画零过渡
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await page.getByRole("button", { name: /来源与标签/ }).click();
    const popoverReduced = await page.locator('.reader-filter-popover[data-state="open"]').evaluate((el) => ({
      animationName: getComputedStyle(el).animationName,
      animationDuration: getComputedStyle(el).animationDuration,
    }));
    expect(popoverReduced.animationName === "none" || popoverReduced.animationDuration === "0s").toBe(true);
    await page.keyboard.press("Escape");

    await page.getByTestId("queue-trigger-sidebar").click();
    const drawerReduced = await page.locator('.drawer[data-state="open"]').evaluate((el) => ({
      animationName: getComputedStyle(el).animationName,
      animationDuration: getComputedStyle(el).animationDuration,
    }));
    expect(drawerReduced.animationName === "none" || drawerReduced.animationDuration === "0s").toBe(true);
    await page.keyboard.press("Escape");

    // 延迟文章详情校验 article 骨架屏在 reducedMotion: reduce 下完全静止
    delayMs[`/articles/${ART_2}`] = 600;
    await page.goto(`/reader?article=${ART_2}`);
    const articleSkeleton = page.locator('.skeleton[data-variant="article"]');
    await expect(articleSkeleton).toBeVisible();
    const skeletonReduced = await articleSkeleton.locator("[data-skeleton-block]").first().evaluate((el) => ({
      animationName: getComputedStyle(el).animationName,
      animationDuration: getComputedStyle(el).animationDuration,
    }));
    expect(skeletonReduced.animationName === "none" || skeletonReduced.animationDuration === "0s").toBe(true);
    await expect(page.getByRole("heading", { name: "北欧输电运营商修订高密度算力中心并网排队机制" })).toBeVisible();
    delayMs[`/articles/${ART_2}`] = 0;

    // C. 一期结转 1：390×844 视口极长来源名下 .reader-unread-label 单行不折行
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/reader");
    const unreadLabel = page.locator(".reader-row").first().locator(".reader-unread-label");
    await expect(unreadLabel).toBeVisible();
    const unreadMetrics = await unreadLabel.evaluate((el) => {
      const style = getComputedStyle(el);
      const rects = el.getClientRects();
      const lineHeight = parseFloat(style.lineHeight) || 24;
      return {
        text: el.textContent?.trim() ?? "",
        whiteSpace: style.whiteSpace,
        rectCount: rects.length,
        height: el.getBoundingClientRect().height,
        maxHeight: lineHeight * 1.4,
      };
    });
    expect(unreadMetrics.text).toContain("未读");
    expect(unreadMetrics.whiteSpace).toBe("nowrap");
    expect(unreadMetrics.rectCount).toBe(1);
    expect(unreadMetrics.height).toBeLessThanOrEqual(unreadMetrics.maxHeight);
    await saveShot(page, info, "phase2-reader-long-source-unread-390");

    // D. 一期结转 2：静态资源 site.webmanifest 有效直出（Nginx Content-Type 另由 docker-check 容器实测验证）
    const manifestResp = await page.request.get("/site.webmanifest");
    expect(manifestResp.status()).toBe(200);
    const manifestJson = JSON.parse(await manifestResp.text()) as { name?: string; short_name?: string };
    expect(manifestJson.name).toBe("邸报 Coranto");
    expect(manifestJson.short_name).toBe("Coranto");

    // E. forced-colors: active 系统可见轮廓验证（ActionMenu、Tabs、加工队列选中项、选材篮确认框、主按钮与焦点环）
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "light", forcedColors: "active", reducedMotion: "reduce" });
    await page.goto("/sources");
    await expect(page.locator('.tabs-trigger[data-state="active"]')).toHaveCSS("outline-style", "solid");
    await expect(page.locator('.source-panel-bar [data-variant="primary"]')).toHaveCSS("border-top-style", "solid");
    await page.locator(".source-panel-bar").getByRole("button", { name: "更多操作" }).click();
    await expect(page.locator(".menu-popover")).toHaveCSS("border-top-style", "solid");
    await page.keyboard.press("Escape");

    await page.getByTestId("queue-trigger-sidebar").click();
    await page.getByRole("dialog", { name: "加工队列" }).getByRole("checkbox", { name: /开源推理引擎发布/ }).click();
    await expect(page.locator('.queue-item[data-selected="true"]')).toHaveCSS("outline-style", "solid");
    await page.keyboard.press("Escape");

    await page.locator(".sidebar .basket-trigger").click();
    await page.getByRole("dialog", { name: "报告选材篮" }).getByRole("button", { name: "清空", exact: true }).click();
    await expect(page.locator(".basket-clear-confirm")).toHaveCSS("border-left-width", "3px");
    await page.keyboard.press("Escape");

    await page.emulateMedia({ forcedColors: "none" });
    expect(pageErrors).toEqual([]);
  });

  test("5. 全站 10 路由五档视口（1440/1024/768/390/320）× 浅深双主题零溢出与无障碍终检", async ({ page }, info) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));

    // 先验证公开路由 /login 与 /setup 五档视口 × 双主题
    const mocks = await setupPhase2Mocks(page, { authenticated: false, initialized: true, multiOAuth: true });
    const publicSpecs: readonly { key: string; initialized: boolean; path: string; readyText: string }[] = [
      { key: "login", initialized: true, path: "/login", readyText: "登录邸报" },
      { key: "setup", initialized: false, path: "/setup", readyText: "创建管理员" },
    ];
    for (const spec of publicSpecs) {
      mocks.authenticated = false;
      mocks.initialized = spec.initialized;
      mocks.multiOAuth = true;
      for (const [width, height] of VIEWPORTS) {
        await page.setViewportSize({ width, height });
        await page.goto(spec.path);
        await expect(page.getByRole("heading", { level: 1, name: spec.readyText })).toBeVisible();
        for (const theme of THEMES) {
          await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
          await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
          await assertNoOverflowAndFixedShell(page, width, `${spec.path}-${width}x${height}-${theme}`);
          if (width === 390 || width === 320) {
            await auditAxe(page, `${spec.key}-${width}x${height}-${theme}`);
          }
          if (theme === "dark" && width === 390) {
            await assertNoDarkLeak(page, `${spec.path}-390-dark`);
          }
          if (width === 390) {
            await saveShot(page, info, `phase2-${spec.key}-${theme}-390`);
          }
        }
      }
    }

    // 认证后 10 条主路由全量覆盖五档视口 × 双主题
    mocks.authenticated = true;
    mocks.initialized = true;

    const authRoutes: readonly {
      key: string;
      path: string;
      readyText: string;
      phase2Focus?: boolean;
    }[] = [
      { key: "reader", path: `/reader?article=${ART_1}`, readyText: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值" },
      { key: "wall", path: "/wall", readyText: "情报大屏" },
      { key: "reports", path: "/reports", readyText: "筛选文章" },
      { key: "report-detail", path: `/reports/${REPORT_ID}`, readyText: REPORT_DETAIL.title },
      { key: "sources", path: "/sources", readyText: "全球半导体与硅光周刊", phase2Focus: true },
      { key: "sources-new", path: "/sources/new", readyText: "新增信息源", phase2Focus: true },
      { key: "sources-studio", path: "/sources/studio", readyText: "AI 抓取器工作室", phase2Focus: true },
      { key: "tags", path: "/tags", readyText: "人工智能基础设施", phase2Focus: true },
      { key: "settings", path: "/settings", readyText: "个人设置", phase2Focus: true },
      { key: "admin", path: "/admin", readyText: "能源研究员", phase2Focus: true },
    ];

    for (const [width, height] of VIEWPORTS) {
      await page.setViewportSize({ width, height });
      for (const routeItem of authRoutes) {
        const targetPath = routeItem.path.startsWith("/reader") && width < 1200 ? "/reader" : routeItem.path;
        await page.goto(targetPath);
        await expect(page.locator("main").getByText(routeItem.readyText).filter({ visible: true }).first()).toBeVisible();
        for (const theme of THEMES) {
          await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
          await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
          await assertNoOverflowAndFixedShell(page, width, `${routeItem.key}-${width}x${height}-${theme}`);
          if (routeItem.phase2Focus && (width === 768 || width === 390 || width === 320)) {
            await auditAxe(page, `${routeItem.key}-${width}x${height}-${theme}`);
            if (theme === "dark") await assertNoDarkLeak(page, `${routeItem.key}-${width}-dark`);
          }
          if (routeItem.phase2Focus && (width === 390 || width === 320) && ["sources", "admin", "tags", "settings"].includes(routeItem.key)) {
            await saveShot(page, info, `phase2-${routeItem.key}-${theme}-${width}`);
          }
        }
      }
    }

    expect(pageErrors).toEqual([]);
  });

  test("6. 200% 与 400% 缩放验证（deviceScaleFactor 2 @ 640×450 & 4 @ 320×720）× 浅深双主题对比截图", async ({ browser }, info) => {
    const baseURL = info.project.use.baseURL ?? process.env.CORANTO_E2E_BASE_URL ?? "http://localhost:8080";
    const zoomProfiles: readonly { label: string; width: number; height: number; dpr: number }[] = [
      { label: "zoom200", width: 640, height: 450, dpr: 2 },
      { label: "zoom400", width: 320, height: 720, dpr: 4 },
    ];

    const zoomAuthRoutes: readonly { key: string; path: string; readyText: string; capture: boolean }[] = [
      { key: "reader", path: "/reader", readyText: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值", capture: true },
      { key: "wall", path: "/wall", readyText: "情报大屏", capture: false },
      { key: "reports", path: "/reports", readyText: "筛选文章", capture: false },
      { key: "report-detail", path: `/reports/${REPORT_ID}`, readyText: REPORT_DETAIL.title, capture: false },
      { key: "sources", path: "/sources", readyText: "全球半导体与硅光周刊", capture: true },
      { key: "sources-new", path: "/sources/new", readyText: "新增信息源", capture: false },
      { key: "sources-studio", path: "/sources/studio", readyText: "AI 抓取器工作室", capture: false },
      { key: "tags", path: "/tags", readyText: "标签管理", capture: false },
      { key: "settings", path: "/settings", readyText: "个人设置", capture: false },
      { key: "admin", path: "/admin", readyText: "能源研究员", capture: true },
    ];

    for (const profile of zoomProfiles) {
      // 公开页 /login 与 /setup
      for (const pub of [
        { key: "login", initialized: true, path: "/login", h1: "登录邸报" },
        { key: "setup", initialized: false, path: "/setup", h1: "创建管理员" },
      ] as const) {
        const context = await browser.newContext({
          baseURL,
          viewport: { width: profile.width, height: profile.height },
          deviceScaleFactor: profile.dpr,
          reducedMotion: "reduce",
        });
        const page = await context.newPage();
        const pageErrors: string[] = [];
        page.on("pageerror", (error) => pageErrors.push(error.message));
        try {
          await setupPhase2Mocks(page, { authenticated: false, initialized: pub.initialized, multiOAuth: true });
          await page.goto(pub.path);
          const heading = page.getByRole("heading", { level: 1, name: pub.h1 });
          await expect(heading).toBeVisible();

          for (const theme of THEMES) {
            await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
            await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
            await assertNoOverflowAndFixedShell(page, profile.width, `${profile.label}-${pub.key}-${theme}`);
            const h1Box = (await heading.boundingBox())!;
            expect(h1Box.x, `${profile.label} ${pub.key} 标题左侧不应裁切`).toBeGreaterThanOrEqual(-1);
            expect(h1Box.x + h1Box.width, `${profile.label} ${pub.key} 标题右侧不应裁切`).toBeLessThanOrEqual(
              profile.width + 1,
            );
            const submit = page.locator('button[type="submit"]');
            await submit.scrollIntoViewIfNeeded();
            const submitBox = (await submit.boundingBox())!;
            expect(submitBox.x + submitBox.width, `${profile.label} ${pub.key} 提交按钮不应裁切`).toBeLessThanOrEqual(
              profile.width + 1,
            );
            await auditAxe(page, `${profile.label}-${pub.key}-${theme}`);
            if (pub.key === "login") {
              await saveShot(page, info, `phase2-${profile.label}-${pub.key}-${theme}`);
            }
          }
          expect(pageErrors).toEqual([]);
        } finally {
          await context.close();
        }
      }

      // 认证主路由 + 加工队列抽屉 + 选材篮抽屉
      const authContext = await browser.newContext({
        baseURL,
        viewport: { width: profile.width, height: profile.height },
        deviceScaleFactor: profile.dpr,
        reducedMotion: "reduce",
      });
      const page = await authContext.newPage();
      const pageErrors: string[] = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      try {
        await setupPhase2Mocks(page, { authenticated: true });
        for (const item of zoomAuthRoutes) {
          await page.goto(item.path);
          await expect(page.locator("main").getByText(item.readyText).filter({ visible: true }).first()).toBeVisible();
          for (const theme of THEMES) {
            await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
            await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
            await assertNoOverflowAndFixedShell(page, profile.width, `${profile.label}-${item.key}-${theme}`);
            const h1 = page.locator("main h1").first();
            if ((await h1.count()) > 0 && (await h1.isVisible())) {
              const h1Box = (await h1.boundingBox())!;
              expect(h1Box.x + h1Box.width, `${profile.label} ${item.key} h1 不得超出视口`).toBeLessThanOrEqual(
                profile.width + 1,
              );
            }
            if (item.capture) {
              await auditAxe(page, `${profile.label}-${item.key}-${theme}`);
              await saveShot(page, info, `phase2-${profile.label}-${item.key}-${theme}`);
            }
          }
        }

        // 缩放态下的加工队列与选材篮抽屉
        await page.goto("/sources");
        await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
        await page.getByTestId("queue-trigger-mobile").click();
        const queueDialog = page.getByRole("dialog", { name: "加工队列" });
        await expect(queueDialog).toBeVisible();
        const queueOverflow = await queueDialog.evaluate((el) => el.scrollWidth - el.clientWidth);
        expect(queueOverflow, `${profile.label} 加工队列抽屉横向溢出`).toBeLessThanOrEqual(1);
        await saveShot(page, info, `phase2-${profile.label}-queue-dark`);
        await page.keyboard.press("Escape");

        await page.locator(".mobile-header .basket-trigger-mobile").click();
        const basketDialog = page.getByRole("dialog", { name: "报告选材篮" });
        await expect(basketDialog).toBeVisible();
        const basketOverflow = await basketDialog.evaluate((el) => el.scrollWidth - el.clientWidth);
        expect(basketOverflow, `${profile.label} 选材篮抽屉横向溢出`).toBeLessThanOrEqual(1);
        await saveShot(page, info, `phase2-${profile.label}-basket-dark`);
        await page.keyboard.press("Escape");

        expect(pageErrors).toEqual([]);
      } finally {
        await authContext.close();
      }
    }
  });
});
