import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import type { User } from "../src/api/accounts";
import type { ClusterDetail, ClusterView } from "../src/api/clusters";
import type { ProcessingQueueItem, ProcessingQueueSummary } from "../src/api/processingQueue";
import type { ArticleDetail, Tag } from "../src/api/reader";
import type { Report, Template } from "../src/api/reports";
import type { Source } from "../src/api/sources";
import type { SourceHealth, WallCard, WallColumns, WallLayoutView, WallOverview, WallTrends } from "../src/api/wall";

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

const USER_ID = "019c0001-0000-7000-8000-000000000001";
const MEMBER_ID = "019c0001-0000-7000-8000-000000000002";
const GROUP_TECH = "019c0002-0000-7000-8000-000000000001";
const GROUP_ENERGY = "019c0002-0000-7000-8000-000000000002";
const SRC_SEMI = "019c0003-0000-7000-8000-000000000001";
const SRC_GRID = "019c0003-0000-7000-8000-000000000002";
const SRC_POLICY = "019c0003-0000-7000-8000-000000000003";
const TAG_AI = "019c0004-0000-7000-8000-000000000001";
const TAG_CHIP = "019c0004-0000-7000-8000-000000000002";
const TAG_ENERGY = "019c0004-0000-7000-8000-000000000003";
const ART_1 = "019c0005-0000-7000-8000-000000000001";
const ART_2 = "019c0005-0000-7000-8000-000000000002";
const ART_3 = "019c0005-0000-7000-8000-000000000003";
const ART_4 = "019c0005-0000-7000-8000-000000000004";
const CLUSTER_1 = "019c0006-0000-7000-8000-000000000001";
const CLUSTER_2 = "019c0006-0000-7000-8000-000000000002";
const REPORT_ID = "019c0007-0000-7000-8000-000000000001";
const TPL_ID = "019c0008-0000-7000-8000-000000000001";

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

const TAGS: Tag[] = [
  { id: TAG_AI, parent_id: null, name: "人工智能基础设施", slug: "ai-infra", color_token: null, sort_order: 1, article_count: 14 },
  { id: TAG_CHIP, parent_id: TAG_AI, name: "硅光互连", slug: "silicon-photonics", color_token: null, sort_order: 2, article_count: 8 },
  { id: TAG_ENERGY, parent_id: null, name: "算力与电网", slug: "grid-compute", color_token: null, sort_order: 3, article_count: 11 },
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
    id: SRC_POLICY,
    source_type: "wechat_bridge",
    visibility: "private",
    title: "亚太前沿产业观察",
    site_url: "https://policy.example.test",
    feed_url: "https://policy.example.test/feed",
    config_json: {},
    fetch_interval_minutes: 120,
    health_status: "healthy",
    drift_state: "none",
    consecutive_empty_runs: 0,
    last_parse_rate: 1,
    active_alert: null,
    credential_configured: true,
    credential_updated_at: TIME_PREV,
    last_error_summary: null,
    last_success_at: TIME,
    last_fetched_at: TIME,
    article_count: 19,
    unread_count: 6,
    auto_enrich_mode: "inherit",
    effective_auto_enrich: true,
    subscription: {
      id: "sub-policy",
      source_id: SRC_POLICY,
      group_id: null,
      custom_title: null,
      auto_translate_full: false,
      is_muted: false,
    },
  },
];

function createArticles(): ArticleDetail[] {
  return [
    {
      id: ART_1,
      source_id: SRC_SEMI,
      source_title: "全球半导体与硅光周刊",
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
      cluster: { id: CLUSTER_1, source_count: 3, article_count: 4, collapsed_duplicates: 1 },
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
        "Co-packaged optics (CPO) moved from laboratory demonstrations into pre-production rack validation this quarter, achieving 4.2 Tbps/mm shoreline bandwidth at 3.1 pJ/bit. See the [benchmark appendix](https://photonics.example.test/benchmarks) for full test telemetry.",
        "## 封装架构与良率进展",
        "代工联盟通过将微环调制器与 2.5D 硅中介层协同设计，使热调谐功耗相比上一代方案下降 31%，并降低了激光器外置维护的耦合损耗。",
        "### 交换机背板验证",
        "首批 51.2T 机箱在连续 72 小时满载压测下保持零丢包，单端口光模块链路延迟降低约 18%。",
        "#### 热管理与运维边界",
        "独立可插拔外置光源（ELS）成为主流折中方案，便于数据中心运维人员在不中断业务板卡的前提下更换激光源。",
        "> 行业普遍认为，2027 年下半年起 102.4T 交换芯片将把共封装光学从可选项变为默认配置。",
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
          "外置可插拔光源（ELS）设计显著降低了数据中心维护停机风险。",
        ],
        suggested_tags: ["数据中心交换机", "先进封装"],
        error_message: null,
        previous_error_message: null,
        retry_id: null,
      },
      translation: {
        status: "completed",
        target_lang: "zh-CN",
        segments_json: [
          {
            index: 0,
            original_md: "Co-packaged optics (CPO) moved from laboratory demonstrations into pre-production rack validation this quarter, achieving 4.2 Tbps/mm shoreline bandwidth at 3.1 pJ/bit.",
            translated_md: "本季度共封装光学（CPO）已从实验室样机推进至预量产机柜验证阶段，实测岸线带宽密度达到每毫米 4.2 Tbps，单位比特能耗降至 3.1 皮焦。",
          },
          {
            index: 1,
            original_md: "External laser sources (ELS) simplify thermal budgets and allow field replacement without pulling the primary switch ASIC tray.",
            translated_md: "外置光源（ELS）有效缓解了热预算压力，并允许运维人员在不拔出主交换芯片托盘的情况下完成现场更换。",
          },
        ],
        translated_markdown: "本季度共封装光学（CPO）已从实验室样机推进至预量产机柜验证阶段。\n\n外置光源（ELS）有效缓解了热预算压力。",
        completed_parts: 2,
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
      cluster: { id: CLUSTER_1, source_count: 3, article_count: 4, collapsed_duplicates: 1 },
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
      content_markdown: "Nordic grid operators introduced a fast-track interconnection tier for flexible AI loads capable of 20% curtailment during winter peaks.",
      enrichment: {
        status: "completed",
        billed_scope: "system_shared",
        failure_version: null,
        can_retry: false,
        target_lang: "zh-CN",
        title_translated: "北欧输电运营商修订高密度算力中心并网排队机制",
        one_liner: "新规优先批准具备峰谷柔性负荷与余热回收承诺的算力园区，缩短审批周期约 6 个月。",
        importance_score: 4,
        key_points: ["冬季高峰期承诺 20% 柔性降载的项目将进入快速并网通道。"],
        suggested_tags: ["柔性负荷"],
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
      source_id: SRC_POLICY,
      source_title: "亚太前沿产业观察",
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
      original_url: "https://policy.example.test/posts/fp8-sparse",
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
      source_id: SRC_SEMI,
      source_title: "全球半导体与硅光周刊",
      title: "High-NA EUV Metrology Vendors Standardize Wafer-Edge Defect Telemetry",
      title_translated: "高数值孔径 EUV 量测设备商统一晶圆边缘缺陷遥测接口",
      one_liner: "跨厂量测数据格式统一，缩短 2nm 试产阶段良率爬坡定位时间。",
      importance_score: 4,
      published_at: TIME_PREV,
      fetched_at: TIME_PREV,
      tags: [{ id: TAG_CHIP, name: "硅光互连", origin: "ai" }],
      state: { is_read: false, is_starred: false, read_at: null, starred_at: null, note: null },
      cluster: { id: CLUSTER_2, source_count: 2, article_count: 2, collapsed_duplicates: 0 },
      enrichment_summary: {
        status: "completed",
        billed_scope: "system_shared",
        failure_version: null,
        can_retry: false,
      },
      can_generate_enrichment: false,
      author: "Kenji Sato",
      language: "en",
      original_url: "https://photonics.example.test/articles/euv-metrology",
      content_markdown: "Metrology vendors finalized an open telemetry schema for wafer-edge defect classification.",
      enrichment: {
        status: "completed",
        billed_scope: "system_shared",
        failure_version: null,
        can_retry: false,
        target_lang: "zh-CN",
        title_translated: "高数值孔径 EUV 量测设备商统一晶圆边缘缺陷遥测接口",
        one_liner: "跨厂量测数据格式统一，缩短 2nm 试产阶段良率爬坡定位时间。",
        importance_score: 4,
        key_points: ["新标准覆盖主流晶圆边缘缺陷分类字段。"],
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
  article_count: 3,
  created_at: TIME,
  completed_at: TIME,
  schedule_id: "sched-1",
  trigger_mode: "scheduled",
  extra_instructions: "重点对比机柜级光互连能耗变化与北欧电网并网排队约束。",
  filter_snapshot: { min_importance: 4 },
  content_markdown: [
    "## 核心研判",
    "本周期人工智能基础设施演进呈现出**互连密度的物理跃升**与**区域电网接入规则重构**双线并行特征。硅光共封装方案在预量产机柜中跨过每毫米 4 Tbps 门槛，使高速交换芯片的能耗瓶颈出现实质缓解[1]；与此同时，欧洲高密度算力中心建设开始以柔性负荷承诺换取并网审批提速[2]。",
    "### 光互连与封装路线",
    "随着 51.2T 向 102.4T 交换架构过渡，传统可插拔光模块在电通道损耗上的边际收益递减。采用外置可插拔光源（ELS）的共封装方案在热预算与现场可维护性之间取得了更平衡的工程折中[1]。",
    "#### 数据中心运维影响",
    "机房运维团队无需在激光器老化时整板下线交换芯片，预计可降低大规模训练集群的非计划中断频率[1]。",
    "### 电网约束与园区选址",
    "北欧输电运营商明确将 20% 冬季高峰柔性降载与余热回收纳入快速通道前置条件，倒逼算力园区在规划阶段前置储能与调度系统投资[2]。",
  ].join("\n\n"),
  citations: {
    "1": {
      article_id: ART_1,
      title: "Co-Packaged Silicon Photonics Crosses 4 Tbps/mm Interconnect Density",
      title_translated: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值",
      source_name: "全球半导体与硅光周刊",
      original_url: "https://photonics.example.test/articles/cpo-4tbps",
      published_at: TIME,
      one_liner: "多家晶圆代工与交换机厂商公布 2027 年量产路线，机柜级光互连能耗有望降低约 38%。",
      key_points: ["实测岸线带宽密度达到 4.2 Tbps/mm，单位比特能耗降至 3.1 pJ/bit。"],
    },
    "2": {
      article_id: ART_2,
      title: "Nordic Transmission Operators Revise High-Density AI Data Center Queue Rules",
      title_translated: "北欧输电运营商修订高密度算力中心并网排队机制",
      source_name: "北欧电网与算力简报",
      original_url: "https://grid.example.test/news/nordic-grid-queue",
      published_at: TIME,
      one_liner: "新规优先批准具备峰谷柔性负荷与余热回收承诺的算力园区，缩短审批周期约 6 个月。",
      key_points: ["冬季高峰期承诺 20% 柔性降载的项目将进入快速并网通道。"],
    },
  },
  model_used: "reasoning-editorial-v2",
  prompt_tokens: 5_420,
  completion_tokens: 1_480,
  invalid_citations_stripped: 0,
  error_code: null,
  error_message: null,
};

const QUEUE_SUMMARY_WITH_FAILURES: ProcessingQueueSummary = {
  counts: {
    pending: 2,
    waiting_slot: 1,
    processing: 1,
    failed: 2,
    active: 3,
    by_type: {
      enrich: { pending: 1, waiting_slot: 1, processing: 0, failed: 2, active: 1 },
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
    id: "q-1",
    task_type: "enrich",
    article_id: ART_3,
    article_title: "开源推理引擎发布 FP8 稀疏注意力内核与 KV Cache 压缩基准",
    source_title: "亚太前沿产业观察",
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
    id: "q-2",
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
    const fixedEl = [sidebarBrand, mobileHeader, publicHeader].find((el) => el && el.getBoundingClientRect().height > 0);
    const beforeTop = fixedEl ? fixedEl.getBoundingClientRect().top : null;
    const scroller = [
      document.querySelector<HTMLElement>(".reader-detail"),
      document.querySelector<HTMLElement>(".reader-list"),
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

async function setupEditorialMocks(page: Page, options: { authenticated?: boolean } = {}) {
  const authenticated = options.authenticated ?? true;
  const user: User = { ...BASE_USER };
  const articles = createArticles();
  let basketIds = [ART_1, ART_2];

  const wallCards = articles.map((a) => toWallCard(a, basketIds.includes(a.id)));
  const streamItems: WallCard[] = [
    ...wallCards,
    {
      ...wallCards[0],
      id: "019c0005-0000-7000-8000-000000000005",
      title: "European Subsea Cable Consortium Adds Redundant Baltic Fiber Path",
      title_translated: "欧洲海缆联盟新增波罗的海冗余光纤主干通道",
      importance_score: 4,
    },
    {
      ...wallCards[1],
      id: "019c0005-0000-7000-8000-000000000006",
      title: "Grid-Scale Liquid Cooling Heat Exchange Standard Enters Draft Review",
      title_translated: "电网级液冷余热交换接入标准进入草案评审阶段",
      importance_score: 3,
    },
  ];

  const clusters: ClusterView[] = [
    {
      id: CLUSTER_1,
      title: "共封装硅光互连量产与算力中心并网规则同步演进",
      summary: "来自 3 个来源的 4 篇报道显示，高速机柜光互连降耗与区域电网柔性并网正共同重塑 2027 年智算中心建设节奏。",
      lead_article_id: ART_1,
      max_importance: 5,
      source_count: 3,
      article_count: 4,
      collapsed_duplicates: 1,
      first_seen_at: TIME_PREV,
      last_seen_at: TIME,
    },
    {
      id: CLUSTER_2,
      title: "先进制程量测数据接口走向跨厂标准化",
      summary: "主要量测与晶圆厂合作推动边缘缺陷遥测统一格式。",
      lead_article_id: ART_4,
      max_importance: 4,
      source_count: 2,
      article_count: 2,
      collapsed_duplicates: 0,
      first_seen_at: TIME_PREV,
      last_seen_at: TIME,
    },
  ];

  const clusterDetail: ClusterDetail = {
    ...clusters[0],
    articles: [
      {
        id: ART_1,
        source_id: SRC_SEMI,
        source_title: "全球半导体与硅光周刊",
        title: articles[0].title,
        title_translated: articles[0].title_translated,
        one_liner: articles[0].one_liner,
        published_at: TIME,
        fetched_at: TIME,
        similarity: 1,
        is_primary: true,
        is_near_duplicate: false,
      },
      {
        id: ART_2,
        source_id: SRC_GRID,
        source_title: "北欧电网与算力简报",
        title: articles[1].title,
        title_translated: articles[1].title_translated,
        one_liner: articles[1].one_liner,
        published_at: TIME,
        fetched_at: TIME,
        similarity: 0.89,
        is_primary: false,
        is_near_duplicate: false,
      },
    ],
  };

  const overview: WallOverview = {
    ingested_24h: 38,
    high_importance_24h: 9,
    unread_total: 41,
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
      { tag_id: TAG_CHIP, name: "硅光互连", article_count: 8, previous_count: 6, change: 2 },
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

  await page.route("**/api/v1/**", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const apiPath = url.pathname.slice("/api/v1".length);
    const method = req.method();
    const json = (data: unknown, status = 200) => route.fulfill({ status, json: data });

    if (apiPath === "/version") return json({ version: "0.7.0", commit: "5c4afde" });
    if (apiPath === "/auth/setup-status") return json({ initialized: true });
    if (apiPath === "/auth/oauth/providers") {
      return json([{ slug: "feishu", provider_type: "feishu", display_name: "飞书" }]);
    }
    if (apiPath === "/auth/me") {
      return authenticated
        ? json(user)
        : json({ error: { code: "UNAUTHORIZED", message: "请先登录。" } }, 401);
    }
    if (apiPath === "/auth/me/preferences" && method === "PATCH") {
      Object.assign(user, req.postDataJSON());
      return json(user);
    }
    if (apiPath === "/processing-queue/summary") return json(QUEUE_SUMMARY_WITH_FAILURES);
    if (apiPath === "/processing-queue/items") {
      return json({ items: QUEUE_ITEMS, total: QUEUE_ITEMS.length, page: 1, page_size: 20, has_next: false });
    }
    if (apiPath === "/processing-queue/batches") return json({ items: [] });

    if (apiPath === "/basket" && method === "GET") return json(basketPayload());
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
    if (apiPath === "/sources") {
      return json({ items: SOURCES, total: SOURCES.length, page: 1, page_size: 100, has_next: false });
    }
    if (apiPath === "/tags") return json(TAGS);

    if (apiPath === "/articles") {
      let filtered = [...articles];
      const q = url.searchParams.get("q")?.trim().toLowerCase();
      const isRead = url.searchParams.get("is_read");
      const isStarred = url.searchParams.get("is_starred");
      const minImportance = url.searchParams.get("min_importance");
      const enrichStatus = url.searchParams.get("enrichment_status");
      const sourceIds = url.searchParams.getAll("source_id");
      const tagIds = url.searchParams.getAll("tag_ids");
      if (q) {
        filtered = filtered.filter((a) =>
          `${a.title} ${a.title_translated ?? ""} ${a.one_liner ?? ""} ${a.content_markdown}`.toLowerCase().includes(q),
        );
      }
      if (isRead === "false") filtered = filtered.filter((a) => !a.state.is_read);
      if (isRead === "true") filtered = filtered.filter((a) => a.state.is_read);
      if (isStarred === "true") filtered = filtered.filter((a) => a.state.is_starred);
      if (minImportance) filtered = filtered.filter((a) => (a.importance_score ?? 0) >= Number(minImportance));
      if (enrichStatus === "failed") filtered = filtered.filter((a) => a.enrichment_summary?.status === "failed");
      if (sourceIds.length) filtered = filtered.filter((a) => sourceIds.includes(a.source_id));
      if (tagIds.length) filtered = filtered.filter((a) => a.tags.some((t) => tagIds.includes(t.id)));
      return json({ items: filtered, total: filtered.length, page: 1, page_size: 20, has_next: false });
    }

    const detailMatch = /^\/articles\/([^/]+)$/.exec(apiPath);
    if (detailMatch) {
      const found = articles.find((a) => a.id === detailMatch[1]);
      return found ? json(found) : json({ error: { code: "NOT_FOUND", message: "未找到文章" } }, 404);
    }
    const relatedMatch = /^\/articles\/([^/]+)\/related$/.exec(apiPath);
    if (relatedMatch) {
      const others = relatedMatch[1] === ART_1 ? [articles[1]] : relatedMatch[1] === ART_2 ? [articles[0]] : [];
      return json({
        embedding_available: true,
        cluster: others.length ? { id: CLUSTER_1, source_count: 3, article_count: 4, collapsed_duplicates: 1 } : null,
        items: others.map((a) => ({
          id: a.id,
          source_id: a.source_id,
          source_title: a.source_title,
          title: a.title,
          title_translated: a.title_translated,
          one_liner: a.one_liner,
          published_at: a.published_at,
          fetched_at: a.fetched_at,
          similarity: 0.89,
        })),
      });
    }
    const stateMatch = /^\/articles\/([^/]+)\/state$/.exec(apiPath);
    if (stateMatch && method === "PATCH") {
      const found = articles.find((a) => a.id === stateMatch[1])!;
      Object.assign(found.state, req.postDataJSON());
      return json(found.state);
    }

    if (apiPath === "/report-templates") return json([TEMPLATE_DAILY]);
    if (apiPath === "/reports") {
      return json({ items: [REPORT_DETAIL], total: 1, page: 1, page_size: 20, has_next: false });
    }
    if (apiPath === "/reports/" + REPORT_ID) return json(REPORT_DETAIL);
    if (apiPath === `/reports/${REPORT_ID}/deliveries`) {
      return json({
        items: [{
          id: "del-1",
          report_id: REPORT_ID,
          channel_id: "ch-1",
          channel_name_snapshot: "值班编辑飞书群",
          channel_type: "feishu",
          status: "succeeded",
          attempt: 1,
          max_attempts: 3,
          error_summary: null,
          next_retry_at: null,
          sent_at: TIME,
          created_at: TIME,
        }],
        total: 1,
        page: 1,
        page_size: 20,
        has_next: false,
      });
    }
    if (apiPath === "/report-schedules") return json([]);
    if (apiPath === "/notification-channels") return json([]);

    if (apiPath === "/wall/layout") return json(DEFAULT_WALL_LAYOUT);
    if (apiPath === "/wall/overview") return json(overview);
    if (apiPath === "/wall/columns") return json(columns);
    if (apiPath === "/wall/clusters") return json({ window: url.searchParams.get("window") ?? "72h", items: clusters });
    if (apiPath === "/wall/stream") return json({ items: streamItems, next_since: null });
    if (apiPath === "/wall/trending-tags") return json(trends);
    if (apiPath === "/wall/source-health") return json(sourceHealth);
    if (apiPath === "/clusters/" + CLUSTER_1) return json(clusterDetail);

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
    if (apiPath === "/api-keys") return json([]);
    if (apiPath === "/auth/oauth/identities") return json([]);

    return json([]);
  });
}

test.describe("Editorial Gazette 一期全量综合验收套件", () => {
  test("1. 品牌静态资产、零外部 CDN 请求、侧栏精简与 P0 组件基线（含 failed > 0 队列 WCAG 2.1 AA）", async ({ page }, info) => {
    const pageErrors: string[] = [];
    const externalRequests: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("request", (req) => {
      const reqUrl = req.url();
      if (!reqUrl.startsWith("http://127.0.0.1") && !reqUrl.startsWith("http://localhost") && !reqUrl.startsWith("data:")) {
        externalRequests.push(reqUrl);
      }
    });

    // 公开登录页 Brand 印徽 + DOM 声明的全部静态图标/清单直出检查
    await setupEditorialMocks(page, { authenticated: false });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "登录邸报" })).toBeVisible();

    const publicMark = page.locator(".public-header .brand-mark");
    await expect(publicMark).toBeVisible();
    await expect(publicMark).toHaveAttribute("viewBox", "0 0 64 64");
    const publicMarkBox = (await publicMark.boundingBox())!;
    expect(publicMarkBox.width).toBeGreaterThanOrEqual(24);
    expect(publicMarkBox.height).toBeGreaterThanOrEqual(24);

    // 校验页面 <link rel="icon"> / apple-touch-icon / manifest 指向的静态资源以及品牌 SVG/PNG 全部直出（非 text/html）
    const linkedAssets = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLLinkElement>('link[rel="icon"], link[rel="apple-touch-icon"], link[rel="manifest"]'))
        .map((link) => ({ rel: link.rel, href: link.getAttribute("href") ?? "" })),
    );
    expect(linkedAssets.length).toBeGreaterThanOrEqual(5);
    const assetChecks = [
      ...linkedAssets.map(({ href }) => href),
      "/brand/mark.svg",
      "/brand/logo-light.svg",
      "/brand/logo-dark.svg",
      "/icon-192.png",
      "/icon-512.png",
    ];
    for (const assetPath of new Set(assetChecks)) {
      const response = await page.request.get(assetPath);
      expect(response.status(), `静态资源 ${assetPath} 状态码`).toBe(200);
      const contentType = response.headers()["content-type"] ?? "";
      expect(contentType, `静态资源 ${assetPath} 不得回落 text/html`).not.toContain("text/html");
      if (assetPath.endsWith(".svg")) expect(contentType, assetPath).toContain("image/svg+xml");
      if (assetPath.endsWith(".png")) expect(contentType, assetPath).toContain("image/png");
      if (assetPath.endsWith(".webmanifest")) {
        const manifest = JSON.parse(await response.text()) as { name?: string; icons?: unknown[] };
        expect(manifest.name).toBeTruthy();
        expect(Array.isArray(manifest.icons) && manifest.icons.length >= 2).toBe(true);
      }
    }

    // 浅色实心主按钮无灰边（透明 border-color）
    const loginSubmit = page.getByRole("button", { name: "登录", exact: true });
    await expect(loginSubmit).toHaveCSS("border-top-color", "rgba(0, 0, 0, 0)");

    // 认证后主壳检查：侧栏品牌印徽、侧栏底部高度、failed > 0 队列入口、ghost/text 悬停、Badge 12px、reader-count 单行
    await page.unroute("**/api/v1/**");
    await setupEditorialMocks(page, { authenticated: true });
    await page.goto(`/reader?article=${ART_1}`);
    await expect(page.getByRole("heading", { name: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值" })).toBeVisible();

    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);

      const sidebarMark = page.locator(".sidebar .brand-mark");
      await expect(sidebarMark).toBeVisible();
      const sidebarMarkBox = (await sidebarMark.boundingBox())!;
      expect(sidebarMarkBox.width).toBeGreaterThanOrEqual(24);
      expect(sidebarMarkBox.height).toBeGreaterThanOrEqual(24);

      // 1440×900 侧栏底部高度落在 100–140px（目标 ~110–130px）
      const footerHeight = await page.evaluate(() => {
        const actions = document.querySelector(".sidebar .account-actions");
        const version = document.querySelector(".sidebar .build-version");
        if (!actions || !version) return 0;
        return Math.round(actions.getBoundingClientRect().height + version.getBoundingClientRect().height);
      });
      expect(footerHeight, `${theme} 侧栏底部高度`).toBeGreaterThanOrEqual(100);
      expect(footerHeight, `${theme} 侧栏底部高度`).toBeLessThanOrEqual(140);

      // failed > 0 桌面侧栏入口 + 整页 axe WCAG 2.1 AA 零违规
      const queueBtn = page.getByTestId("queue-trigger-sidebar");
      await expect(queueBtn).toBeVisible();
      await expect(queueBtn).toHaveAccessibleName("加工队列，3 项活跃，2 项失败");
      await expect(queueBtn.locator(".queue-trigger-failed-dot")).toBeVisible();
      await auditAxe(page, `sidebar-failed-queue-1440-${theme}`);

      // ghost 按钮悬停后 borderColor 保持透明
      const logoutBtn = page.getByRole("button", { name: "退出登录" });
      await logoutBtn.hover();
      await expect(logoutBtn).toHaveCSS("border-top-color", "rgba(0, 0, 0, 0)");

      // .badge 计算字号 12px / 行高 18px
      const badge = page.locator(".badge").first();
      await expect(badge).toBeVisible();
      await expect(badge).toHaveCSS("font-size", "12px");
      await expect(badge).toHaveCSS("line-height", "18px");

      // 侧栏对比截图
      const sidebarBox = (await page.locator(".sidebar").boundingBox())!;
      const customDir = process.env.CORANTO_EDITORIAL_SCREENSHOT_DIR;
      const sidebarShotPath = customDir
        ? path.join(customDir, `editorial-sidebar-${theme}-1440.png`)
        : info.outputPath(`editorial-sidebar-${theme}-1440.png`);
      if (customDir) await mkdir(customDir, { recursive: true });
      await page.screenshot({ path: sidebarShotPath, clip: sidebarBox, animations: "disabled" });
    }

    // .reader-count 两位数（11、24）单行不折行
    await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
    await page.getByRole("button", { name: /来源与标签/ }).click();
    const filterPopover = page.getByRole("dialog", { name: "来源与标签" });
    await expect(filterPopover).toBeVisible();
    const countMetrics = await filterPopover.locator(".reader-count").evaluateAll((elements) =>
      elements.map((el) => {
        const style = getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        const lineHeight = parseFloat(style.lineHeight) || 18;
        return {
          text: el.textContent?.trim() ?? "",
          whiteSpace: style.whiteSpace,
          height: rect.height,
          maxHeight: lineHeight * 1.4,
        };
      }),
    );
    expect(countMetrics.some((item) => item.text.startsWith("11"))).toBe(true);
    expect(countMetrics.some((item) => item.text.startsWith("24"))).toBe(true);
    for (const metric of countMetrics) {
      expect(metric.whiteSpace, `计数 ${metric.text} 不得折行`).toBe("nowrap");
      expect(metric.height, `计数 ${metric.text} 保持单行高度`).toBeLessThanOrEqual(metric.maxHeight);
    }
    await page.keyboard.press("Escape");

    // text 按钮悬停后 borderColor 保持透明，且浅色实心主按钮无灰边（/tags）
    await page.goto("/tags");
    await expect(page.getByRole("heading", { name: "标签管理" })).toBeVisible();
    await expect(page.getByRole("button", { name: "新建标签" })).toHaveCSS("border-top-color", "rgba(0, 0, 0, 0)");
    const deleteTextBtn = page.getByRole("button", { name: "删除 人工智能基础设施" });
    await deleteTextBtn.hover();
    await expect(deleteTextBtn).toHaveCSS("border-top-color", "rgba(0, 0, 0, 0)");

    // 移动端 390×844 failed > 0 顶栏入口整页 axe WCAG 2.1 AA 零违规
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/reader");
    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      const mobileQueue = page.getByTestId("queue-trigger-mobile");
      await expect(mobileQueue).toBeVisible();
      await expect(mobileQueue).toHaveAccessibleName("加工队列，3 项活跃，2 项失败");
      await expect(mobileQueue.locator(".queue-trigger-failed-dot")).toBeVisible();
      await auditAxe(page, `mobile-failed-queue-390-${theme}`);
    }

    expect(externalRequests, "严禁发起任何外部 CDN 请求").toEqual([]);
    expect(pageErrors).toEqual([]);
  });

  test("2. 阅读器（/reader）：画布占比、首屏直达正文、双语沉浸、h2/h3/h4 递减与移动端减负", async ({ page }, info) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await setupEditorialMocks(page);

    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto(`/reader?article=${ART_1}`);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);

      const list = page.getByRole("region", { name: "文章列表" });
      const detail = page.getByRole("region", { name: "文章详情" });
      await expect(detail.getByRole("heading", { name: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值" })).toBeVisible();

      // 画布占比 >= 55%，首屏直达正文第一段，h2/h3/h4 语义与字号递减
      const readerMetrics = await page.evaluate(() => {
        const detailEl = document.querySelector<HTMLElement>(".reader-detail")!;
        const firstParagraph = detailEl.querySelector<HTMLElement>(".reader-content .article-markdown > p")!;
        const h2 = detailEl.querySelector<HTMLElement>(".reader-content .article-markdown h2")!;
        const h3 = detailEl.querySelector<HTMLElement>(".reader-content .article-markdown h3")!;
        const h4 = detailEl.querySelector<HTMLElement>(".reader-content .article-markdown h4")!;
        return {
          canvasRatio: detailEl.getBoundingClientRect().width / window.innerWidth,
          firstParagraphTop: firstParagraph.getBoundingClientRect().top,
          h2Size: parseFloat(getComputedStyle(h2).fontSize),
          h3Size: parseFloat(getComputedStyle(h3).fontSize),
          h4Size: parseFloat(getComputedStyle(h4).fontSize),
        };
      });
      expect(readerMetrics.canvasRatio).toBeGreaterThanOrEqual(0.55);
      expect(readerMetrics.firstParagraphTop).toBeLessThan(900);
      expect(readerMetrics.h2Size).toBeGreaterThan(readerMetrics.h3Size);
      expect(readerMetrics.h3Size).toBeGreaterThan(readerMetrics.h4Size);

      await auditAxe(page, `reader-1440-${theme}`);
      await saveShot(page, info, `editorial-reader-${theme}-1440`);

      // 双语对照 + 沉浸阅读展开与退出恢复
      await detail.getByRole("button", { name: "双语对照", exact: true }).click();
      await expect(detail.locator(".reader-segment")).toHaveCount(2);
      const normalDetailWidth = (await detail.boundingBox())!.width;

      await detail.getByRole("button", { name: "沉浸阅读", exact: true }).click();
      await expect(page.locator(".reader-grid")).toHaveAttribute("data-immersive", "true");
      await expect(list).toBeHidden();
      const immersiveDetailWidth = (await detail.boundingBox())!.width;
      expect(immersiveDetailWidth).toBeGreaterThan(normalDetailWidth + 200);
      await auditAxe(page, `reader-bilingual-immersive-1440-${theme}`);
      await saveShot(page, info, `editorial-reader-bilingual-immersive-${theme}-1440`);

      const exitBtn = detail.getByRole("button", { name: "展开列表", exact: true });
      await expect(exitBtn).toBeFocused();
      await exitBtn.click();
      await expect(page.locator(".reader-grid")).not.toHaveAttribute("data-immersive");
      await expect(list).toBeVisible();
      await expect(detail.getByRole("button", { name: "沉浸阅读", exact: true })).toBeFocused();

      // 390×844 隐藏快捷键，首屏可见文章列表
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto("/reader");
      await expect(page.locator(".reader-shortcuts")).toHaveCount(0);
      const firstRowBox = (await list.locator(".reader-row").first().boundingBox())!;
      expect(firstRowBox.y).toBeLessThan(520);
      expect(firstRowBox.y + 40).toBeLessThan(844);
      await auditAxe(page, `reader-390-${theme}`);
      await saveShot(page, info, `editorial-reader-${theme}-390`);
    }

    expect(pageErrors).toEqual([]);
  });

  test("阅读器单栏的工具栏、标题、摘要与正文对齐，原文与短译文用满可读宽度", async ({ page }, info) => {
    await setupEditorialMocks(page);
    const detail = page.locator(".reader-detail");
    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.goto(`/reader?article=${ART_1}`);
      for (const width of [2188, 1440, 1200]) {
        await page.setViewportSize({ width, height: 900 });
        for (const label of ["原文", "译文"]) {
          const toggle = detail.getByRole("button", { name: label, exact: true });
          await toggle.click();
          await expect(toggle).toHaveAttribute("aria-pressed", "true");
          const layout = await detail.evaluate((pane) => {
            const tokens = getComputedStyle(pane);
            const gutter = parseFloat(tokens.getPropertyValue("--space-5"));
            const cap = parseFloat(tokens.getPropertyValue("--form-max"));
            const expectedWidth = Math.min(pane.clientWidth - 2 * gutter, cap);
            const expectedLeft = pane.getBoundingClientRect().left + (pane.clientWidth - expectedWidth) / 2;
            const box = (selector: string) => pane.querySelector(selector)!.getBoundingClientRect();
            return {
              overflow: pane.scrollWidth - pane.clientWidth,
              toolbarOffset: box(".reader-view-switch").left - expectedLeft,
              blocks: [".reader-article-header", ".reader-summary", ".reader-content .article-markdown"].map((selector) => ({
                selector, offset: box(selector).left - expectedLeft, widthDiff: box(selector).width - expectedWidth,
              })),
            };
          });
          expect(layout.overflow).toBeLessThanOrEqual(1);
          expect(Math.abs(layout.toolbarOffset)).toBeLessThanOrEqual(1);
          for (const block of layout.blocks) {
            const context = `${theme} ${width}px ${label} ${block.selector}`;
            expect(Math.abs(block.widthDiff), context).toBeLessThanOrEqual(1);
            expect(Math.abs(block.offset), context).toBeLessThanOrEqual(1);
          }
          if (width === 2188 && label === "原文") await saveShot(page, info, `editorial-reader-${theme}-2188`);
        }
      }
    }
  });

  test("3. 选材与报告（/reports & /reports/:id）：分层筛选计数、居中出版物版心与引用弹窗回焦", async ({ page }, info) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await setupEditorialMocks(page);

    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto("/reports");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);

      // 1440×900 初始高级筛选收起、左栏首屏可见文章列表
      const advancedToggle = page.getByRole("button", { name: /^高级筛选/ });
      await expect(advancedToggle).toHaveAttribute("aria-expanded", "false");
      const firstRow = page.getByRole("list", { name: "筛选结果" }).getByRole("listitem").first();
      await expect(firstRow).toBeVisible();
      const firstRowBox = (await firstRow.boundingBox())!;
      expect(firstRowBox.y + firstRowBox.height).toBeLessThan(900);
      await auditAxe(page, `reports-workbench-1440-${theme}`);
      await saveShot(page, info, `editorial-reports-${theme}-1440`);

      // 展开高级筛选勾选条件后收起，显示激活条件数
      await advancedToggle.click();
      await expect(advancedToggle).toHaveAttribute("aria-expanded", "true");
      await page.getByRole("button", { name: "高重要度 ≥4", exact: true }).click();
      await page.getByRole("button", { name: "仅未读", exact: true }).click();
      await advancedToggle.click();
      await expect(advancedToggle).toHaveAttribute("aria-expanded", "false");
      await expect(advancedToggle).toHaveText(/高级筛选\s*\(2\)/);
      await page.getByRole("button", { name: "重置筛选", exact: true }).click();
      await expect(advancedToggle).toHaveText("高级筛选");

      // 报告详情：正文首屏置顶、居中版心合理、生成详情默认折叠、h2/h3/h4 递减、行内引用 [1] 上标微胶囊与键盘回焦
      await page.goto(`/reports/${REPORT_ID}`);
      await expect(page.getByRole("heading", { name: REPORT_DETAIL.title, exact: true })).toBeVisible();
      const detailsToggle = page.getByRole("button", { name: "生成详情", exact: true });
      await expect(detailsToggle).toHaveAttribute("aria-expanded", "false");
      await expect(page.locator("#report-generation-details")).toBeHidden();

      const reportGeometry = await page.evaluate(() => {
        const content = document.querySelector<HTMLElement>(".content")!;
        const pub = document.querySelector<HTMLElement>(".report-publication")!;
        const readingCard = document.querySelector<HTMLElement>(".report-reading")!;
        const body = document.querySelector<HTMLElement>(".report-reading .article-markdown")!;
        const refsCard = document.querySelector<HTMLElement>(".report-references-card")!;
        const h2 = body.querySelector<HTMLElement>("h2")!;
        const h3 = body.querySelector<HTMLElement>("h3")!;
        const h4 = body.querySelector<HTMLElement>("h4")!;
        const probe = document.createElement("span");
        probe.textContent = "0";
        probe.style.visibility = "hidden";
        probe.style.position = "absolute";
        body.appendChild(probe);
        const chPx = probe.getBoundingClientRect().width;
        probe.remove();
        const contentRect = content.getBoundingClientRect();
        const pubRect = pub.getBoundingClientRect();
        const leftMargin = pubRect.left - contentRect.left;
        const rightMargin = contentRect.right - pubRect.right;
        return {
          readingTop: readingCard.getBoundingClientRect().top,
          refsTop: refsCard.getBoundingClientRect().top,
          bodyCh: body.getBoundingClientRect().width / chPx,
          centeringDiff: Math.abs(leftMargin - rightMargin),
          h2Size: parseFloat(getComputedStyle(h2).fontSize),
          h3Size: parseFloat(getComputedStyle(h3).fontSize),
          h4Size: parseFloat(getComputedStyle(h4).fontSize),
        };
      });
      expect(reportGeometry.readingTop).toBeLessThan(400);
      expect(reportGeometry.readingTop).toBeLessThan(reportGeometry.refsTop);
      expect(reportGeometry.bodyCh).toBeGreaterThanOrEqual(68);
      expect(reportGeometry.bodyCh).toBeLessThanOrEqual(72);
      expect(reportGeometry.centeringDiff, "出版物版心应水平居中，无右侧 ~350px 偏斜空白").toBeLessThanOrEqual(4);
      expect(reportGeometry.h2Size).toBeGreaterThan(reportGeometry.h3Size);
      expect(reportGeometry.h3Size).toBeGreaterThan(reportGeometry.h4Size);

      await auditAxe(page, `report-detail-1440-${theme}`);
      await saveShot(page, info, `editorial-report-detail-${theme}-1440`);

      // 行内引用 [1] 上标微胶囊 + Enter/Escape 弹窗回焦
      const citation = page.getByRole("button", { name: "查看引用 [1]", exact: true }).first();
      const citeMetrics = await citation.evaluate((el) => ({
        width: el.getBoundingClientRect().width,
        height: el.getBoundingClientRect().height,
        fontSize: getComputedStyle(el).fontSize,
        verticalAlign: getComputedStyle(el).verticalAlign,
      }));
      expect(citeMetrics.fontSize).toBe("11px");
      expect(citeMetrics.verticalAlign).toBe("super");
      expect(citeMetrics.width).toBeLessThan(32);
      expect(citeMetrics.height).toBeLessThan(20);

      await citation.focus();
      await page.keyboard.press("Enter");
      const popover = page.getByRole("dialog", { name: "引用 [1]", exact: true });
      await expect(popover).toBeVisible();
      await expect(popover.getByRole("link", { name: "跳转站内原文" })).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(popover).toBeHidden();
      await expect(citation).toBeFocused();
    }

    expect(pageErrors).toEqual([]);
  });

  test("4. 情报大屏（/wall）：独立双列流式布局零断层、KPI 28–32px 与异常高亮、热点事件去套娃与信号层级", async ({ page }, info) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await setupEditorialMocks(page);

    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto("/wall");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);

      const clusters = page.getByRole("region", { name: "热点事件" });
      const columns = page.getByRole("region", { name: "卡片墙" });
      await expect(clusters.locator("button.wall-cluster-card").first()).toBeVisible();
      await expect(columns.locator(".wall-article").first()).toBeVisible();

      // 1440×900 热点事件与卡片墙垂直间距 <= 48px（零 ~400px 断层）
      const clusterBox = (await clusters.boundingBox())!;
      const columnBox = (await columns.boundingBox())!;
      const verticalGap = columnBox.y - (clusterBox.y + clusterBox.height);
      expect(verticalGap).toBeGreaterThanOrEqual(0);
      expect(verticalGap).toBeLessThanOrEqual(48);

      // KPI 字号 28–32px 且异常源高亮 + 5/5 emphasis 与 4/5 warning 区别于普通标签 + 热点事件整卡一体去套娃
      const wallSignals = await page.evaluate(() => {
        const metricValues = Array.from(document.querySelectorAll<HTMLElement>(".wall-metric-value"));
        const fontSizes = metricValues.map((el) => parseFloat(getComputedStyle(el).fontSize));
        const normalMetricColor = getComputedStyle(metricValues[0]).color;
        const alertMetricCard = document.querySelector<HTMLElement>('.wall-metric[data-alert="true"]');
        const alertMetricValue = alertMetricCard?.querySelector<HTMLElement>(".wall-metric-value");
        const alertBarWidth = alertMetricCard ? parseFloat(getComputedStyle(alertMetricCard, "::before").width) : 0;

        const fiveBadge = document.querySelector<HTMLElement>('.wall-board .badge[data-tone="emphasis"]');
        const fourBadge = document.querySelector<HTMLElement>('.wall-board .badge[data-tone="warning"]');
        const neutralBadge = document.querySelector<HTMLElement>('.wall-board .badge[data-tone="neutral"]');
        const readColors = (el: HTMLElement | null) => el ? { bg: getComputedStyle(el).backgroundColor, fg: getComputedStyle(el).color } : null;

        const clusterCard = document.querySelector<HTMLElement>("button.wall-cluster-card");
        const nestedButtons = clusterCard ? clusterCard.querySelectorAll("button").length : -1;
        const clusterBorderColor = clusterCard ? getComputedStyle(clusterCard).borderTopColor : "";

        return {
          fontSizes,
          normalMetricColor,
          alertMetricColor: alertMetricValue ? getComputedStyle(alertMetricValue).color : null,
          alertBarWidth,
          fiveColors: readColors(fiveBadge),
          fourColors: readColors(fourBadge),
          neutralColors: readColors(neutralBadge),
          nestedButtons,
          clusterBorderColor,
        };
      });

      expect(wallSignals.fontSizes.length).toBe(4);
      for (const size of wallSignals.fontSizes) {
        expect(size).toBeGreaterThanOrEqual(28);
        expect(size).toBeLessThanOrEqual(32);
      }
      expect(wallSignals.alertMetricColor).not.toBeNull();
      expect(wallSignals.alertMetricColor).not.toBe(wallSignals.normalMetricColor);
      expect(wallSignals.alertBarWidth).toBe(3);

      expect(wallSignals.fiveColors).not.toBeNull();
      expect(wallSignals.fourColors).not.toBeNull();
      expect(wallSignals.neutralColors).not.toBeNull();
      expect(wallSignals.fiveColors!.bg).not.toBe(wallSignals.neutralColors!.bg);
      expect(wallSignals.fourColors!.bg).not.toBe(wallSignals.neutralColors!.bg);
      expect(wallSignals.fiveColors!.bg).not.toBe(wallSignals.fourColors!.bg);

      expect(wallSignals.nestedButtons).toBe(0);
      expect(wallSignals.clusterBorderColor).toBe("rgba(0, 0, 0, 0)");

      await auditAxe(page, `wall-1440-${theme}`);
      await saveShot(page, info, `editorial-wall-${theme}-1440`);
    }

    expect(pageErrors).toEqual([]);
  });

  test("5. 五档视口 × 浅深双主题零溢出与固定壳滚动稳定 + forced-colors 焦点与选中可见", async ({ page }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await setupEditorialMocks(page);

    const coreRoutes: readonly { path: string; readyText: string }[] = [
      { path: `/reader?article=${ART_1}`, readyText: "共封装硅光互连突破每毫米 4 Tbps 传输密度阈值" },
      { path: "/reports", readyText: "筛选文章" },
      { path: `/reports/${REPORT_ID}`, readyText: REPORT_DETAIL.title },
      { path: "/wall", readyText: "情报大屏" },
    ];

    for (const [width, height] of VIEWPORTS) {
      await page.setViewportSize({ width, height });
      for (const routeItem of coreRoutes) {
        const targetPath = routeItem.path.startsWith("/reader") && width < 1200 ? "/reader" : routeItem.path;
        await page.goto(targetPath);
        await expect(page.locator("main").getByText(routeItem.readyText).first()).toBeVisible();
        for (const theme of THEMES) {
          await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
          await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
          await assertNoOverflowAndFixedShell(page, width, `${targetPath}-${theme}`);
          if (width === 1440 || width === 768 || width === 390 || width === 320) {
            await auditAxe(page, `${targetPath}-${width}x${height}-${theme}`);
          }
        }
      }
    }

    // forced-colors: active 下焦点环、实心按钮边框、选中指示与大屏高优先级卡片仍清晰可见
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "light", forcedColors: "active", reducedMotion: "reduce" });

    await page.goto(`/reader?article=${ART_1}`);
    const currentRow = page.locator(".reader-row[data-current]");
    await expect(currentRow).toBeVisible();
    await expect(currentRow).toHaveCSS("outline-style", "solid");
    // 键盘触发 :focus-visible 验证系统焦点环
    await page.keyboard.press("Tab");
    const focusOutlineStyle = await page.evaluate(() => {
      const active = document.activeElement as HTMLElement | null;
      return active ? getComputedStyle(active).outlineStyle : "none";
    });
    expect(focusOutlineStyle).toBe("solid");

    await page.goto("/tags");
    await expect(page.getByRole("button", { name: "新建标签" })).toHaveCSS("border-top-style", "solid");

    await page.goto("/wall");
    await expect(page.locator("button.wall-cluster-card").first()).toHaveCSS("border-top-style", "solid");
    await expect(page.locator('.wall-metric[data-alert="true"]')).toHaveCSS("border-left-width", "3px");
    await expect(page.locator('.wall-board .badge[data-tone="emphasis"]').first()).toHaveCSS("border-top-style", "solid");

    await page.emulateMedia({ forcedColors: "none" });
    expect(pageErrors).toEqual([]);
  });

  test("6. 未改次级页（/sources /tags /settings /admin /login）浅深双主题零漏白与无障碍无回归抽查", async ({ page }, info) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));

    const secondaryAuthRoutes: readonly { key: string; path: string; heading: string; text: string }[] = [
      { key: "sources", path: "/sources", heading: "信息源", text: "全球半导体与硅光周刊" },
      { key: "tags", path: "/tags", heading: "标签管理", text: "人工智能基础设施" },
      { key: "settings", path: "/settings", heading: "个人设置", text: "值班主编" },
      { key: "admin", path: "/admin", heading: "用户与日配额", text: "能源研究员" },
    ];

    await setupEditorialMocks(page, { authenticated: true });
    for (const item of secondaryAuthRoutes) {
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.goto(item.path);
      await expect(page.getByRole("heading", { name: item.heading })).toBeVisible();
      await expect(page.getByText(item.text).first()).toBeVisible();

      for (const theme of THEMES) {
        await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        await assertNoOverflowAndFixedShell(page, 1440, `${item.path}-${theme}`);
        await auditAxe(page, `secondary-${item.key}-1440-${theme}`);
        await saveShot(page, info, `editorial-secondary-${item.key}-${theme}-1440`);

        if (theme === "dark") {
          // 核验深色主题无白底漏白，且正文相对表面可读
          const leakedWhite = await page.evaluate(() => {
            const isNearWhite = (rgb: string) => {
              const match = /^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)$/.exec(rgb);
              if (!match) return false;
              const alpha = match[4] === undefined ? 1 : parseFloat(match[4]);
              if (alpha < 0.5) return false;
              return Number(match[1]) > 235 && Number(match[2]) > 235 && Number(match[3]) > 235;
            };
            const targets = Array.from(document.querySelectorAll<HTMLElement>("body, main, .card, .control, table, th, td"));
            return targets
              .filter((el) => el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0)
              .filter((el) => isNearWhite(getComputedStyle(el).backgroundColor))
              .map((el) => `${el.tagName}.${el.className}`);
          });
          expect(leakedWhite, `${item.path} 深色主题不得出现白底漏白`).toEqual([]);
        }
      }

      // 窄屏 320px 下次级页无横向溢出
      await page.setViewportSize({ width: 320, height: 720 });
      await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
      await assertNoOverflowAndFixedShell(page, 320, `${item.path}-dark-320`);
    }

    // /login 公开页浅/深双主题回归与无暗色漏白抽查
    await page.unroute("**/api/v1/**");
    await setupEditorialMocks(page, { authenticated: false });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "登录邸报" })).toBeVisible();
    for (const theme of THEMES) {
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await assertNoOverflowAndFixedShell(page, 1440, `/login-${theme}`);
      await auditAxe(page, `secondary-login-1440-${theme}`);
      await saveShot(page, info, `editorial-secondary-login-${theme}-1440`);
      if (theme === "dark") {
        const bg = await page.evaluate(() => ({
          body: getComputedStyle(document.body).backgroundColor,
          card: getComputedStyle(document.querySelector(".auth-form")!).backgroundColor,
        }));
        expect(bg.body).not.toBe("rgb(255, 255, 255)");
        expect(bg.card).not.toBe("rgb(255, 255, 255)");
      }
    }
    await page.setViewportSize({ width: 320, height: 720 });
    await assertNoOverflowAndFixedShell(page, 320, "/login-dark-320");

    expect(pageErrors).toEqual([]);
  });
});
