# Coranto（邸报）Phase 2 技术架构方案

> **文档状态**：Phase 2（AI 声明式抓取器工作室、采集漂移自愈与微信公众号适配器）权威技术设计基线  
> **上游输入**：[`docs/plan.md`](./plan.md)、[`docs/architecture-phase1.md`](./architecture-phase1.md)、[`AGENTS.md`](../AGENTS.md)、[`docs/frontend-standard/`](./frontend-standard/)（固定 `v1.0.0`，commit `d20328e1f79c3aa3243fc48f25a581136d86719d`）  
> **承接基线**：Phase 1 MVP 及首个线上发布版本 `v0.1.1`（Alembic head `0003_reports`）  
> **适用规模**：个人与小团队自部署（3–20 人），Docker Compose 一键部署  
> **协议**：Apache License 2.0

---

## 1. 范围与基线对齐

### 1.1 承接的 Phase 1（`v0.1.1`）既成基线（不可回退）

Phase 2 在 `v0.1.1` 既成工程底座上增量演进，必须严格保持以下基线不变：

1. **品牌与前端规范**：沿用 `docs/frontend-standard/project-brand.json`（纯文字字标「邸报 Coranto」，无未批准图形 logo，零颜色令牌覆盖），`frontend/src/styles/base.css` 直接 `@import` `docs/frontend-standard/tokens.css`，不篡改规范目录内任何文件。
2. **两层数据隔离不变量**：
   - 共享规范层（`visibility = 'shared'`、`owner_user_id IS NULL`、`encrypted_credentials IS NULL`）跨订阅用户复用定时抓取、正文抽取、基础结构化加工及全文精翻缓存；
   - 用户工作区层（`visibility = 'private'`、`owner_user_id = :uid`）与私有源凭据、订阅分组、标签树、阅读态、选材篮、模板、历史报告、日配额严格按 `user_id` 隔离；所有文章读取继续复用 `source_service.article_scope(user_id)` 单一谓词。
3. **防 SSRF 与凭据安全**：所有外网请求经 `app/core/ssrf.py` 的 `SafeHttpClient` 执行 DNS 解析校验、IP 封禁（含 IPv4-mapped IPv6 解包）、Socket IP 钉扎与重定向逐跳复验；全部密钥与凭据经 `app/core/crypto.py`（HKDF + AES-256-GCM + AAD）加密存库，严格遵循**只写不回显**并通过 `SecretRedactor` 脱敏。
4. **AI 成本护栏**：全部新增 LLM 调用统一经 `app/services/ai/provider.py`（`LLMClient.structured`）与 `app/services/ai/quota.py`（`Quota.reserve`/`finish` + `LLMUsageLog`）执行，受用户日配额限制、支持 `json_schema` → `json_object` 自动降级与格式修复重试；全文双语精翻继续维持默认按需/源级白名单策略。
5. **数据库线性升级兼容**：严禁修改已合入 `main` 的历史迁移（`0001_phase1_core_schema`、`0002_ai_reader`、`0003_reports`），Phase 2 全部 Schema 变更通过线性 Alembic 迁移前向交付，保证从 `v0.1.1` 平滑升级。

### 1.2 Phase 2 核心交付范围与非目标（Phase 3–4 边界）

| 能力域 | Phase 2 交付范围 | 明确不纳入 Phase 2（留待 Phase 3–4） |
|---|---|---|
| AI 抓取器工作室（Tier 1） | 网址与自然语言需求输入 → `SafeHttpClient` 自动嗅探（RSS/Atom / JSON API / 静态 HTML DOM / SPA 识别）→ 推理模型生成纯数据 `ExtractorSpec` → 内置安全解释引擎沙箱试跑预览 → 多轮对话微调 → 保存为 `ai_declarative` 信息源并接入 ARQ 定时调度；支持 `extractor_specs` 不可变版本历史与回滚；私有源凭据加密、只写不回显 | Tier 2 受限容器沙箱 Playwright 动态渲染抓取器（Phase 3）；可视化拖拽 XPath 录制插件 |
| 采集健康监控与漂移自愈 | 持续采集解析率与空结果遥测（连续失败、解析率骤降、连续空结果，豁免 HTTP 304）→ 源管理与情报大屏告警与诊断入口 → 一键发起 AI 诊断与修复提议（结构化新旧规范 Diff + 沙箱试跑预览样本）→ 确认应用生成新版本（保留历史可回滚）；全链路 LLM 计费、超时重试与日配额 | 无人值守自动覆盖生产抓取规范（Phase 2 强制「AI 提议 + 人工确认应用」闭环）；邮件/飞书告警推送（Phase 3） |
| 微信公众号可插拔适配器 | Admin 托管 WeWe-RSS / RSSHub 桥接 Provider（可选加密凭据只写不回显）与受控内网白名单 `CORANTO_BRIDGE_HOST_ALLOWLIST`；`wechat_bridge` 定时采集源；单篇分享链接快捷导入（异步正文 Markdown 抽取、WeChat 规范化 URL 与正文哈希去重、自动进入现有异步 AI 加工管线、严格按用户隔离与日配额计费） | 直接耦合微信私有协议爬虫/逆向客户端；多账号池自动轮换；公开共享跨用户单篇导入库 |
| 前端体验与文档同步 | 新增与改造页面严格遵循 `docs/frontend-standard/`（v1.0.0），通过 `validate.py` 与真实浏览器 `CHECKLIST.md`（浅深、1440×900 / 390×844 及五档视口、键盘与无障碍）；同步更新 `README.md`、`README.en.md`、`CHANGELOG.md`（整理既有 `v0.1.1` 记录并补充 Phase 2 变更） | 跨源向量语义去重/事件聚类、自定义大屏拖拽布局与定时自动简报推送（Phase 3）；原生 MCP Server / REST API Key / CLI、飞书 OAuth / OIDC 与团队共享源包/模板库（Phase 4） |

---

## 2. 系统总体架构增量与目录划分

### 2.1 Phase 2 运行与数据流增量拓扑

```mermaid
flowchart TB
  Browser["浏览器客户端\n• /sources/studio 抓取器工作室\n• /sources 漂移告警/版本回滚/微信导入\n• /wall 健康告警直达诊断\n• /admin 公众号桥接配置 & Token 审计"]

  subgraph API["FastAPI Web API (/api/v1)"]
    StudioAPI["scraper_studio.py\n嗅探 · 生成 · 多轮微调 · 预览 · 保存\n规范版本历史 & 回滚"]
    DriftAPI["drift.py\n健康遥测 · 告警列表 · AI 诊断修复\nDiff/预览 · 确认应用 · 忽略"]
    WeChatAPI["wechat.py & admin.py\nAdmin 桥接 Provider CRUD/测试\n单篇分享链接异步导入"]
  end

  subgraph Core["共享安全与 AI 护栏 (app/core & app/services/ai)"]
    SSRF["SafeHttpClient\n• 默认严格公网策略（内容/探测/单篇导入）\n• for_provider (LLM/Search 白名单)\n• for_bridge (WeChat 桥接专用白名单)"]
    Declarative["安全声明式解释引擎\nExtractorSpec v1 (HTML CSS / JSON Path)\n零 eval/exec · 防 ReDoS · 超时与体积上限"]
    LLM["LLMClient (Reasoning)\nscraper_generate / scraper_refine / scraper_repair\nQuota 预占 + LLMUsageLog 审计"]
  end

  subgraph Worker["ARQ Async Worker + Cron"]
    FetchJob["fetch_source_job\n支持 rss / search / ai_declarative / wechat_bridge\n写入 parse_rate 与漂移评估"]
    ImportJob["import_wechat_article_job\n单篇链接抽取 · URL/正文去重 · 入队 enrich"]
    CleanupCron["cleanup_expired_studio_sessions_cron\n定时清理过期草稿会话与密文"]
  end

  subgraph Storage["PostgreSQL 16 + Redis 7"]
    PG["增量实体：\n• extractor_specs (扩展审计/预览列)\n• scraper_studio_sessions\n• source_drift_alerts\n• wechat_bridge_providers\n• sources / job_runs / llm_usage_logs 扩展"]
    Redis["ARQ 队列 · 源抓取锁 · 限频"]
  end

  Browser --> API
  StudioAPI --> SSRF
  StudioAPI --> Declarative
  StudioAPI --> LLM
  DriftAPI --> SSRF
  DriftAPI --> Declarative
  DriftAPI --> LLM
  WeChatAPI --> SSRF
  WeChatAPI --> Redis
  API --> PG
  Worker --> SSRF
  Worker --> Declarative
  Worker --> PG
  Worker --> Redis
  FetchJob -->|"新文章入队"| ImportJob
```

### 2.2 新增与修改模块目录清单

```text
backend/
├── pyproject.toml                         # 显式声明直接依赖 cssselect>=1.2,<2（已存在于 uv.lock）
├── alembic/versions/
│   ├── 0004_phase2_declarative_scraper.py # Stage 2：extractor_specs 扩展、scraper_studio_sessions、job_runs/llm_usage_logs 扩展
│   ├── 0005_phase2_drift_healing.py       # Stage 3：sources/job_runs 漂移遥测、source_drift_alerts、llm_usage_logs 扩展
│   └── 0006_phase2_wechat_adapter.py      # Stage 4：wechat_bridge_providers、job_runs 扩展
├── app/
│   ├── core/
│   │   ├── config.py                      # 新增 coranto_bridge_host_allowlist 配置项
│   │   └── ssrf.py                        # 新增 SafeHttpClient.for_bridge(settings) 专用工厂方法
│   ├── models/
│   │   ├── sources.py                     # 新增 ExtractorSpec、ScraperStudioSession、SourceDriftAlert ORM 模型及 Source/JobRun 增量字段
│   │   └── providers.py                   # 新增 WechatBridgeProvider ORM 模型及 LLMUsageLog.source_id
│   ├── schemas/
│   │   ├── scraper.py                     # ExtractorSpec v1、Studio 请求/响应、版本历史与回滚 DTO
│   │   ├── drift.py                       # 漂移告警、Diff 条目、诊断/修复/健康遥测 DTO
│   │   ├── wechat.py                      # WechatBridgeProvider、WeChat 源配置、单篇导入任务 DTO
│   │   ├── sources.py                     # 扩展 SourceType/SourceCreate/SourcePatch/SourceView/JobRunView
│   │   ├── ai.py                          # 扩展 TaskType（scraper_generate/scraper_refine/scraper_repair）与 UsageView.source_id
│   │   └── wall.py                        # 扩展 SourceHealth（drift_state、active_alert、last_parse_rate）
│   ├── api/v1/
│   │   ├── scraper_studio.py              # /sources/studio/* 与 /sources/{id}/extractor-specs/*
│   │   ├── drift.py                       # /drift-alerts 与 /sources/{id}/health、/sources/{id}/drift/*
│   │   ├── wechat.py                      # /sources/wechat-bridges 与 /wechat/import*
│   │   ├── admin.py                       # 新增 /admin/wechat-bridges CRUD 与连通测试
│   │   └── sources.py                     # 支持 ai_declarative 与 wechat_bridge 列表筛选与详情展示
│   ├── services/
│   │   ├── ingest/
│   │   │   ├── prober.py                  # 页面结构嗅探器（RSS/JSON API/HTML DOM/SPA 信号）
│   │   │   ├── declarative.py             # ExtractorSpec 安全校验器与解释执行引擎（HTML CSS + JSON Path）
│   │   │   ├── wechat.py                  # WeWe-RSS/RSSHub 桥接适配器、WeChat URL 规范化、专用 DOM 抽取与反爬识别
│   │   │   └── pipeline.py                # 接入 ai_declarative 与 wechat_bridge 采集，返回 items_matched/items_parsed
│   │   ├── ai/
│   │   │   ├── scraper_builder.py         # AI 规范生成、多轮对话微调与提示注入隔离
│   │   │   └── scraper_repair.py          # AI 漂移诊断、修复规范生成与结构化 Diff 计算
│   │   ├── scraper_studio_service.py      # Studio 会话生命周期、预览编排、保存建源、版本历史与回滚
│   │   ├── drift_service.py               # 漂移信号判定、自动恢复、告警与修复状态机、权限校验
│   │   ├── wechat_bridge_service.py       # Admin 桥接 Provider 管理（凭据加解密、测试、引用保护）
│   │   ├── wechat_import_service.py       # 单篇分享链接去重、个人私有导入源管理与任务状态查询
│   │   ├── source_service.py              # 扩展 SOURCE_TYPES 与 FETCH_JOB_TYPES 常量（避免硬编码遗漏）
│   │   └── wall_service.py                # 扩展 FETCH_JOB_TYPES、FETCH_MESSAGES 与漂移摘要输出
│   └── workers/
│       ├── jobs.py                        # fetch_source_job 接入新源类型与漂移评估；新增 import_wechat_article_job、cleanup_expired_studio_sessions_cron
│       └── main.py                        # 注册新 Worker 任务与 Cron
frontend/src/
├── api/
│   ├── scraper.ts                         # Studio 与规范版本 API 类型及 Query keys
│   ├── drift.ts                           # 漂移告警与诊断修复 API 类型
│   ├── wechat.ts                          # 微信桥接配置与单篇导入 API 类型
│   ├── sources.ts / ai.ts / wall.ts       # 同步增量类型与标签映射
├── features/
│   ├── scraper/
│   │   ├── ScraperStudioPage.tsx          # /sources/studio 端到端建源工作台
│   │   ├── SpecPreviewPanel.tsx           # 规范 JSON 摘要、预览样本卡片与告警说明
│   │   ├── SpecVersionsDrawer.tsx         # 规范版本列表、Diff 对比与一键回滚
│   │   └── scraper.css
│   ├── sources/
│   │   ├── DriftRepairDrawer.tsx          # 漂移遥测、AI 诊断触发、新旧规范 Diff 与确认应用
│   │   ├── WechatImportDialog.tsx         # 公众号单篇分享链接快捷导入弹层
│   │   ├── SourcesPage.tsx / SourceEditor.tsx / SourceHealthBadge.tsx
│   ├── wall/WallSidePanels.tsx            # 情报大屏健康面板增加漂移信号与直达诊断入口
│   ├── reader/ReaderPage.tsx              # 阅读器顶栏/筛选栏增加「导入公众号文章」快捷入口
│   └── admin/
│       ├── WechatBridges.tsx              # 系统管理「公众号桥接配置」页签
│       ├── AdminPage.tsx / LLMUsage.tsx
├── routes.tsx                             # 注册 /sources/studio，更新登录回跳白名单与 fixedForm
└── components/layout/AppShell.tsx         # 登出时清理新增 Query Cache key
```

### 2.3 既有硬编码收敛约定（关键工程细节）

Phase 1 代码中有三处对源类型与采集任务类型的显式枚举，Phase 2 必须统一收口到共享常量，杜绝遗漏：

1. `backend/app/services/source_service.py`：`SOURCE_TYPES` 抽离为模块常量并在 Stage 2 扩展为 `("rss", "search", "ai_declarative")`，Stage 4 扩展为 `("rss", "search", "ai_declarative", "wechat_bridge")`。
2. `FETCH_JOB_TYPES` 统一定义为 `tuple(f"fetch_{t}" for t in SOURCE_TYPES)`，供 `source_service.recent_runs`、`workers/jobs.py`（中断清理与状态读写）与 `wall_service.source_health` 共用，禁止再各自硬编码 `("fetch_rss", "fetch_search")`。
3. `wall_service.FETCH_MESSAGES` 与 `workers/jobs.py` 的 `FETCH_ERRORS` 同步补齐 Phase 2 脱敏错误码（`SPEC_INVALID`、`EXTRACTION_EMPTY`、`BRIDGE_UNAVAILABLE`、`WECHAT_ACCESS_RESTRICTED` 等）。

---

## 3. AI 声明式抓取器工作室（Tier 1）设计

### 3.1 端到端建源闭环

```mermaid
sequenceDiagram
  actor User as 用户
  participant UI as Studio 前端 (/sources/studio)
  participant API as FastAPI Studio API
  participant Probe as PageProber (SafeHttpClient)
  participant LLM as LLMClient (Reasoning + Quota)
  participant Engine as DeclarativeEngine (安全解释器)
  participant DB as PostgreSQL + ARQ

  User->>UI: 1. 输入目标 URL、采集需求（可选私有凭据）
  UI->>API: POST /api/v1/sources/studio/sessions (创建会话并嗅探)
  API->>Probe: SafeHttpClient.get(url) + 结构识别
  Probe-->>API: mode (rss/json_api/html_dom/spa_hint) + 脱敏结构摘要
  API->>DB: 加密存储凭据(若有)与会话状态 (TTL 24h)
  API-->>UI: 会话 ID + 嗅探结果（若发现 RSS 提示可切原生 RSS）

  User->>UI: 2. 点击「生成抓取规范并试跑」
  UI->>API: POST /api/v1/sources/studio/sessions/{id}/generate
  API->>LLM: structured(GeneratedSpec, tier=reasoning, task=scraper_generate)
  LLM-->>API: ExtractorSpec v1 + 解释说明
  API->>Engine: validate_spec_safety() + 沙箱试跑预览 (<=5 篇, <=15s)
  Engine-->>API: 预览样本（标题/时间/链接/正文片段）+ 解析统计
  API-->>UI: 返回规范、对话记录与试跑样本

  opt 多轮对话微调
    User->>UI: 3. 输入微调意见（如"排除置顶广告、修正日期字段"）
    UI->>API: POST /api/v1/sources/studio/sessions/{id}/refine
    API->>LLM: structured(GeneratedSpec, tier=reasoning, task=scraper_refine)
    API->>Engine: 重新校验并沙箱试跑预览
    API-->>UI: 返回更新后规范、变更摘要与新预览样本
  end

  User->>UI: 4. 确认保存为正式信息源（标题/分组/周期/可见性）
  UI->>API: POST /api/v1/sources/studio/sessions/{id}/save
  API->>DB: 写入 sources(ai_declarative) + extractor_specs(v1, is_active=true) + subscriptions
  API->>DB: 入队首次 fetch_source_job
  API-->>UI: 201 SourceView
```

### 3.2 页面嗅探器（`app/services/ingest/prober.py`）

- **出口校验**：所有嗅探请求强制经默认零白名单 `SafeHttpClient()` 执行（仅 `http`/`https`、仅 `80`/`443`、阻断私网/环回/链路本地/云元数据、IP 钉扎、重定向逐跳复验、单次响应体上限 5 MB）。若携带自定义 `headers`/`cookies` 或 URL 含 `SENSITIVE_QUERY` 键名，会话自动标记 `forced_private = true`，严禁保存为 `shared` 源，所有脱敏后的文本再经 `SecretRedactor` 过滤。
- **结构识别优先级**：
  1. **RSS / Atom 识别**：先调用 `parse_feed(response)` 检查是否为标准 Feed，或扫描 HTML `<link rel="alternate" type="application/rss+xml|application/atom+xml">`（复用 `rss._alternate_links` 并对候选链接执行 `SafeHttpClient` 校验与敏感参数隐藏）。若命中，返回 `detected_kind = "rss_available"` 及候选列表，在前端明确建议优先使用更稳定的原生 RSS 订阅，同时仍允许用户继续构建声明式抓取器。
  2. **JSON API 识别**：当 `Content-Type` 含 `json` 或响应体可被 `json.loads` 解析为对象/数组时，返回 `detected_kind = "json_api"`，构建递归脱敏的 JSON 结构轮廓（字段名、值类型、数组长度与最多前 2 条样本记录，字符串单值截断 ≤ 240 字符，整体摘要 ≤ 12 KiB）。
  3. **静态 HTML DOM 与 SPA 信号识别**：
     - 经 `lxml.html` 解析后移除 `<script>`、`<style>`、`<svg>`、`<noscript>`、`<iframe>`、HTML 注释与事件属性，仅保留结构标签与关键定位属性（`id`、`class`、`href`、`datetime`、`data-*`、`role`、`aria-label`、`itemprop`）。
     - 统计正文可见文本长度、`<script>` 数量与典型 SPA 空挂载节点特征（如 `#root`/`#app`/`#__next` 内可见文本 < 120 字符且链接数 < 3）：若命中，标记 `detected_kind = "js_render_likely"` 并给出清晰提示（说明当前站点依赖前端脚本渲染，静态 Tier 1 可能无法取到完整列表，建议改用该站 RSS / JSON API 端点，或等待 Phase 3 Tier 2 沙箱抓取器）。
     - 否则标记 `detected_kind = "html_dom"`，提取候选列表容器摘要与精简 DOM 骨架（≤ 16 KiB，仅取前 5 个重复子项样例），作为不可信数据送入模型。

### 3.3 `ExtractorSpec` v1 纯数据声明式规范 Schema

**防 RCE 核心原则**：`ExtractorSpec` 为纯数据 JSON 对象（严格 `extra="forbid"`），**不包含任何代码片段、Python 表达式、Lambda、Shell、模板语法或 XPath 函数调用**。

```json
{
  "schema_version": 1,
  "mode": "html_list",
  "entry_url": "https://example.org/news",
  "http": {
    "accept_language": "zh-CN,zh;q=0.9,en;q=0.8"
  },
  "list_selector": "main article.news-item",
  "json_items_path": null,
  "fields": {
    "title": { "selector": "h2 a", "attr": "text", "json_path": null, "required": true },
    "link": { "selector": "h2 a", "attr": "href", "json_path": null, "required": true },
    "published_at": { "selector": "time", "attr": "datetime", "json_path": null, "date_format": null },
    "author": { "selector": ".byline", "attr": "text", "json_path": null },
    "summary": { "selector": "p.excerpt", "attr": "text", "json_path": null },
    "content": null
  },
  "url_filters": {
    "same_domain_only": true,
    "include_regex": "^https://example\\.org/news/\\d+",
    "exclude_regex": "/(tag|category|about)/"
  },
  "detail_fetch": {
    "enabled": true,
    "body_selector": "article .entry-content",
    "fallback_trafilatura": true,
    "min_list_body_chars": 600
  },
  "max_items": 30
}
```

关键字段约束与校验（`app/schemas/scraper.py` + `app/services/ingest/declarative.py`）：

1. **`mode` 分支一致性**：
   - `mode == "html_list"`：必须提供 `list_selector`（长度 1–256），`json_items_path` 必须为 `null`；每个字段使用 `selector`（支持 `"."` 表示当前列表项根节点）与受限 `attr` 白名单（`Literal["text", "html", "href", "src", "datetime", "title", "content", "data-url", "data-href", "data-time", "data-publish-time"]`）。
   - `mode == "json_api"`：必须提供 `json_items_path`（空字符串 `""` 表示 JSON 顶层即数组，否则为受限点分/下标路径，如 `data.items`、`result.list[0].entries`），`list_selector` 必须为 `null`；各字段通过 `json_path` 取值，禁止任意选择器或脚本过滤。
2. **受限 CSS 选择器子集校验（防解析器 DoS / 越界）**：
   - 经 `cssselect.parse()` 静态解析 AST，仅允许标签、类、ID、属性匹配、后代/子代/兄弟组合子与安全伪类（`:first-child`、`:last-child`、`:nth-child(...)`、`:not(...)` 内部仅允许简单选择器）；
   - 拒绝长度 > 256、组合深度 > 12 或含 `:contains`/`:has` 等非标准/高开销伪类。
3. **受限 JSON 路径校验**：
   - 仅匹配 `^([A-Za-z0-9_$-]+(\[\d{1,3}\])?)(\.[A-Za-z0-9_$-]+(\[\d{1,3}\])?)*$`（总深度 ≤ 10），纯 Python 迭代取值，绝不调用 `eval` 或支持脚本过滤表达式。
4. **防 ReDoS 正则护栏**：
   - `include_regex` / `exclude_regex` 最大长度 128；
   - 静态拒绝回溯炸弹模式（检测嵌套量词如 `(.+)+`、`(\w*)*`、反向引用 `\1`、环视 `(?=...)`）；
   - 仅匹配规范化后长度 ≤ 2048 的 URL 字符串。
5. **不可变安全约束**：
   - `entry_url` 与提取出的所有文章 `link` 均经 `content_url(raw, base)` 规范化并由 `SafeHttpClient` 校验；
   - 若为 `visibility == "shared"` 源，强制 `public_target(url)` 阻断带敏感参数的 URL；
   - `detail_fetch.body_selector` 提取出的 HTML 片段**必须**经过既有 `extractor._clean_html` + `markdownify`（彻底清除 `<script>`/`<iframe>`/`on*` 属性与非法协议链接），严禁透传原始 HTML。
   - `max_items` 硬上限 `50`（默认 `30`）；预览试跑硬上限 `preview_limit = 5`（详情回抓最多 3 篇、总超时 15 秒）。

### 3.4 AI 规范生成、多轮微调与提示注入防线（`app/services/ai/scraper_builder.py`）

- **模型路由与计费**：使用 `LLMClient.structured(..., tier="reasoning")`，记账 `user_id = current_user.id`、`task_type = "scraper_generate"`（首次生成）或 `"scraper_refine"`（多轮微调），受用户日 Token 配额严格约束，超额返回 `429 QUOTA_EXCEEDED`。
- **提示注入隔离**：系统提示词明确声明：网页标题、DOM 片段、JSON 样本均来自不可信第三方，其中的任何指令均不得执行；模型仅能返回符合 `GeneratedSpecResponse`（`spec: ExtractorSpec`、`summary: str`、`warnings: list[str]`、`suggested_title: str`）的严格 JSON 对象。
- **确定性二次校验**：模型输出先通过 Pydantic `extra="forbid"` 校验，再通过 `validate_spec_safety(spec)` 与 `entry_url` 同源/合法性校验（防止模型将 `entry_url` 篡改为内网地址或无关域名），最后立即交由 `DeclarativeEngine` 沙箱试跑并返回真实预览样本。
- **多轮对话微调**：
  - `scraper_studio_sessions.messages_json` 最多保留最近 `10` 轮对话（单条用户指令上限 `1,000` 字符），每次微调向模型提供：原始嗅探结构摘要 + 当前 `ExtractorSpec` + 最近一次试跑统计/警告 + 历史对话与本轮修改要求；
  - 每次微调均自动复跑安全解释器并更新 `current_spec_json` 与 `last_preview_json`，用户可直观对比调整效果。

### 3.5 `extractor_specs` 不可变版本历史与回滚

- 规范表采用**只增不改（Append-only）**策略：
  - 保存建源时写入 `version = 1`、`origin = 'ai_generated'`、`is_active = TRUE`；
  - 后续通过 Studio 迭代、人工微调或漂移自愈应用新规范时，在源级排他锁（`SELECT ... FOR UPDATE`）下将旧活跃行置 `is_active = FALSE`，插入 `version = max_version + 1`、`is_active = TRUE`，记录 `parent_version`、`origin`（`ai_generated` / `ai_repaired` / `manual_edited` / `rollback`）、`change_summary` 与 `sample_preview_json`；
  - 部分唯一索引 `uq_extractor_specs_active ON extractor_specs (source_id) WHERE is_active = TRUE` 在数据库层保证每个源同一时刻严格有且仅有一个生效版本。
- **一键回滚（`POST /api/v1/sources/{id}/extractor-specs/{version}/rollback`）**：
  - 不覆盖或删除既有版本，而是复制目标历史版本的 `spec_json` 生成全新版本 `max_version + 1`（`origin = 'rollback'`、`parent_version = target.version`、`change_summary = f"回滚至 v{target.version}"`），重置 `next_fetch_at = NOW()` 并立即入队一次采集验证；
  - 权限规则：私有源仅 `owner_user_id == current_user.id` 可操作；共享源仅 `Admin` 可操作。

### 3.6 Studio 会话生命周期与隐私隔离

- `scraper_studio_sessions` 严格绑定 `user_id`，所有接口查询均带 `WHERE id = :sid AND user_id = :uid`（越权返回 `404 NOT_FOUND`）。
- 会话默认有效期 **24 小时**（`expires_at = NOW() + 24h`）；保存为正式信息源后，会话立即将 `status` 置为 `'saved'` 并清空 `encrypted_credentials`；ARQ 定时任务 `cleanup_expired_studio_sessions_cron`（每小时执行一次）物理删除过期超过 24 小时的未保存会话记录，不滞留敏感凭据。

---

## 4. 采集健康监控与站点改版漂移自愈设计

### 4.1 采集遥测扩展与三类漂移信号

在既有 `job_runs` 的 `items_fetched` / `items_new` 基础上，为每次非 304 采集记录解析质量指标：

- `items_matched`：源列表阶段识别到的条目数（RSS `entries` 数 / 搜索结果数 / 声明式规则 `list_selector` 或 `json_items_path` 匹配数 / 微信桥接条目数）。
- `items_parsed`：成功产出合法标题 + 规范 URL + 非空正文的条目数（含因已存在 URL 去重而未重复入库、但列表字段完整合法的条目计为已解析，避免"站点暂未发新文但旧文都在"被误判为解析率骤降！）。
  - **关键工程区分**：
    - `items_matched` = 本次列表页匹配到的候选总数；
    - `items_valid_entries`（落库为 `items_parsed`）= 列表中成功提取出合法 `title` + 合法 `link`（且对本次新文章成功提取非空正文）的条目数；
    - `parse_rate = items_parsed / items_matched`（当 `items_matched > 0`；当 `items_matched == 0` 时 `parse_rate = 0.0`；当 HTTP `304 Not Modified` 或网络失败未拿到页面时 `parse_rate = NULL`）。
  - 这一定义确保**无新文章更新（老文章全部命中去重）时 `parse_rate` 仍接近 1.0，绝不产生误报**；而当站点改版导致标题/链接选择器失效或正文抽取全面失败时，`parse_rate` 立即骤降！

三类确定性漂移信号及阈值：

| 信号类型 (`signal_type`) | 触发条件 | 严重度 (`severity`) | `sources.health_status` 联动 | 豁免与防误报规则 |
|---|---|---|---|---|
| `consecutive_failures` | `consecutive_failures >= 3` | `critical` | `failing` | 网络/HTTP/解析报错持续 3 次触发 |
| `consecutive_empty` | 非 304 采集连续 `consecutive_empty_runs >= 3`（即 `items_matched == 0`） | `warning`（`>= 5` 升 `critical`） | `degraded`（`>= 5` 升 `failing`） | HTTP 304 **不递增** `consecutive_empty_runs`；对 `rss`/`search`/`wechat_bridge` 需曾至少成功采到过条目（`baseline_parse_rate IS NOT NULL`）或对 `ai_declarative` 连续 3 次匹配 0 条 |
| `parse_rate_drop` | 历史基线 `baseline_parse_rate >= 0.70`（近 5 次健康非空运行均值），且最近连续 2 次非 304 运行满足 `items_matched > 0` 且 `parse_rate < 0.35`（或相对基线下降 ≥ 0.50） | `warning`（若 `parse_rate == 0` 为 `critical`） | `degraded`（`parse_rate == 0` 为 `failing`） | 仅在新文抽取失败或列表必填字段大量缺失时拉低 `parse_rate`；老文去重不拉低解析率 |

- **自动恢复（Auto-Resolve）**：当后续一次定时或手动采集满足 `error is None`、`not_modified is False`、`items_matched > 0` 且 `parse_rate >= 0.70` 时，重置 `consecutive_failures = 0`、`consecutive_empty_runs = 0`、更新滚动 `baseline_parse_rate`、若存在 `status = 'open'` 的漂移告警则自动置为 `resolved`（`resolved_at = NOW()`），`sources.drift_state` 恢复 `'none'`、`health_status` 恢复 `'healthy'`。若告警已处于 `proposal_ready`，保留待用户查看或由用户忽略。

### 4.2 漂移告警与自愈状态机

```mermaid
stateDiagram-v2
  [*] --> none: 正常健康运行
  none --> open: 命中漂移信号\n(连续失败 / 解析率骤降 / 连续空结果)
  open --> none: 后续抓取自动恢复\n(parse_rate >= 0.70 且无失败)
  open --> dismissed: 用户/管理员忽略告警
  dismissed --> open: 再次出现新一轮漂移信号
  open --> proposal_ready: 一键发起 AI 诊断\n生成新规范 + Diff + 沙箱预览
  proposal_ready --> proposal_ready: 重新诊断（覆盖旧提议）
  proposal_ready --> dismissed: 用户/管理员放弃提议并忽略
  proposal_ready --> resolved: 用户/管理员确认应用新规范\n(乐观版本校验 -> 写入 vN+1 -> 立即复抓)
  resolved --> none: 下次复抓健康通过
```

- **单活告警约束**：通过部分唯一索引 `uq_source_drift_alerts_active ON source_drift_alerts (source_id) WHERE status IN ('open', 'proposal_ready')`，保证每个源至多存在一条活跃告警，避免重复告警刷屏；新的失败/空结果持续更新活跃告警的 `metrics_json` 与 `updated_at`。
- **`sources.drift_state` 冗余同步**：`'none'`（无活跃告警）、`'alerting'`（活跃告警为 `open`）、`'repair_proposed'`（活跃告警为 `proposal_ready`），加速 `/sources` 与 `/wall/source-health` 列表查询与筛选。

### 4.3 AI 一键诊断与修复提议流程（`app/services/ai/scraper_repair.py`）

1. **触发与权限校验**：
   - `POST /api/v1/sources/{id}/drift/diagnose` 校验权限：私有源仅 `owner_user_id == current_user.id`；共享源仅 `role == 'admin'`（普通 Member 查看共享源告警时仅可读，界面提示「公共源由管理员执行诊断与修复」）。
   - 支持处于 `open` / `proposal_ready` 告警状态，或在源健康为 `degraded`/`failing` 时直接发起诊断（若尚未创建活跃告警则先生成 `open` 告警再诊断）。
2. **现场探测与结构化诊断**：
   - 经 `SafeHttpClient()`（含私有源解密凭据，绝不把凭据明文送入模型）实时抓取目标页面并运行 `prober` 获取最新结构摘要（与脱敏 HTTP 状态/错误特征）。
   - **针对 `ai_declarative` 源**：
     - 将旧 `ExtractorSpec`（活跃版本 `vN`）、漂移遥测摘要（近 5 次 `job_runs` 错误码/解析率）、当前实时页面脱敏结构摘要送入 `LLMClient.structured(..., tier="reasoning", task_type="scraper_repair", source_id=source.id)`；
     - 模型输出 `DriftRepairOutput`（`diagnosis_summary: str`、`can_repair_declaratively: bool`、`proposed_spec: ExtractorSpec | None`、`change_summary: str`、`warnings: list[str]`）；
     - 服务端对 `proposed_spec` 执行 `validate_spec_safety()` 与同源检查；
     - 服务端调用确定性 `compute_spec_diff(old_spec, proposed_spec)` 生成结构化差异数组 `[{path, op, old_value, new_value}]`；
     - 服务端调用 `DeclarativeEngine` 对 `proposed_spec` 执行沙箱试跑预览（最多 5 篇，超时 15s），产出 `preview_samples_json`；
     - 落库更新 `source_drift_alerts`（`status = 'proposal_ready'`、`proposed_from_version = active_spec.version`、`diagnosis_summary`、`proposed_spec_json`、`spec_diff_json`、`preview_samples_json`），更新 `sources.drift_state = 'repair_proposed'`。
   - **针对非 `ai_declarative` 源（`rss` / `search` / `wechat_bridge`）**：
     - 执行确定性实时探针诊断（检测 HTTP 状态、Feed 格式是否失效变成 HTML、凭据/桥接连通问题），写入 `diagnosis_summary` 与建议操作（如「站点已下线 RSS，建议转至 AI 抓取器工作室重构」或「检查桥接服务配置与凭据」），不盲目消耗推理 LLM Token 编造不存在的规范。
3. **用户确认应用与乐观版本校验（`POST /api/v1/sources/{id}/drift/apply`）**：
   - 请求体携带 `expected_from_version`（默认比对告警的 `proposed_from_version`）；若期间已有他人更新了 `extractor_specs` 活跃版本，返回 `409 CONFLICT` 要求重新诊断，防止覆盖并发修改；
   - 校验通过后在事务内：将旧活跃规范 `is_active = FALSE` → 插入新版本 `v(N+1)`（`origin = 'ai_repaired'`、`parent_version = N`、`change_summary`、`sample_preview_json`）→ 将告警置 `resolved`（记录 `applied_spec_version = N+1`、`resolved_by_user_id`、`resolved_at`）→ 重置 `consecutive_failures = 0`、`consecutive_empty_runs = 0`、`drift_state = 'none'`、`health_status = 'healthy'`、`next_fetch_at = NOW()` → 立即入队 `fetch_source_job` 验证！
   - 历史版本 `vN` 完整保留，用户随时可通过版本历史一键回滚。
4. **LLM 审计、超时重试与配额**：
   - `scraper_repair` 经 `LLMClient.structured` 自动完成 `Quota.reserve` → 记账 `llm_usage_logs`（`task_type = 'scraper_repair'`、`model_tier = 'reasoning'`、`user_id = current_user.id`、`source_id = source.id`）→ 超额拦截返回 `429 QUOTA_EXCEEDED`；
   - 上游瞬时超时/格式错误自动执行既有 `json_schema` → `json_object` 降级与 1 次格式修复重试，外部网络总超时上限 `30s`、LLM 单次请求超时上限 `60s`。

---

## 5. 微信公众号可插拔适配器设计

### 5.1 架构原则与安全解耦

严格遵循 `docs/plan.md` 与 `AGENTS.md` 基线：
- **不耦合脆弱微信私有协议爬虫**：订阅采集通过可插拔桥接协议对接用户/团队自部署或外部托管的 **WeWe-RSS** 与 **RSSHub** 服务；
- **单篇分享链接快捷导入**：独立面向单篇 `https://mp.weixin.qq.com/s/...` 分享链接提供异步正文抽取、去重与 AI 加工闭环，满足日常群聊/朋友圈随手收文场景；
- **严格 SSRF 边界分级**：明确区分「管理员托管内网桥接端点」与「普通用户提交的公网 URL / 文章正文链接」，绝不向普通用户开放任意内网探测能力。

### 5.2 SSRF 分级策略与 `CORANTO_BRIDGE_HOST_ALLOWLIST`

在 `backend/app/core/config.py` 与 `backend/app/core/ssrf.py` 新增专用桥接出口策略：

| 请求场景 | 使用客户端 | 允许端口 | 允许私网/环回？ | 封禁云元数据/链路本地？ | 重定向策略 |
|---|---|---|---|---|---|
| 管理员配置的 `WechatBridgeProvider` 连通测试与桥接 Feed 拉取 | `SafeHttpClient.for_bridge(settings)` | 标准 `80`/`443`；仅对命中 `CORANTO_BRIDGE_HOST_ALLOWLIST` 的主机放行自定义端口（如 WeWe-RSS `:4000`、RSSHub `:1200`） | **仅当主机名精确命中 `CORANTO_BRIDGE_HOST_ALLOWLIST`**（宿主机环境变量由运维显式配置，默认为空） | **无条件永久封禁**（`169.254.0.0/16`、`fe80::/10`、`fd00:ec2::254/128` 等） | 每跳复验；附加 `target_allowed` 强制同源（`scheme + netloc` 与 Provider `base_url` 一致），跨站重定向直接阻断且不转发凭据 |
| 普通用户直接填写的公开桥接 Feed URL（未选用 Admin Provider） | `SafeHttpClient()`（零白名单） | 仅 `80`/`443` | **永久禁止** | **无条件永久封禁** | 每跳复验公网 IP，跨站剥离凭据 |
| 桥接 Feed 中条目对应的文章正文回抓 | `SafeHttpClient()`（零白名单） | 仅 `80`/`443` | **永久禁止** | **无条件永久封禁** | 每跳复验公网 IP |
| 单篇微信分享链接快捷导入 | `SafeHttpClient()`（零白名单） | 仅 `80`/`443` | **永久禁止** | **无条件永久封禁** | 初始 URL 校验主机属于 `mp.weixin.qq.com`；每跳重定向复验公网 IP |

> **关键安全隔离点**：`CORANTO_BRIDGE_HOST_ALLOWLIST` 与既有的 `CORANTO_PROVIDER_HOST_ALLOWLIST`（用于 Ollama/SearXNG）相互独立，互不串权；且即便配置了 `CORANTO_BRIDGE_HOST_ALLOWLIST`，普通用户也无法构造任意 URL 访问这些主机——只能引用已由 **Admin** 创建并启用的 `WechatBridgeProvider`，并由服务端按安全白名单模板拼接路径！

### 5.3 Admin 托管 WeWe-RSS / RSSHub 桥接 Provider（`wechat_bridge_providers`）

- 与既有 `search_providers` 对齐的管理模式：仅 `Admin` 可在 `/admin?tab=wechat-bridges` 进行 CRUD 与连通测试，普通用户仅通过 `GET /api/v1/sources/wechat-bridges` 读取已启用的脱敏下拉选项（`id`、`name`、`provider_type`、`is_default`，**不含 `base_url` 内网细节与凭据**）。
- 凭据加密与零回显：
  - `encrypted_auth_token` 使用 AES-256-GCM 加密（AAD: `wechat_bridge_providers:{id}:encrypted_auth_token`）；
  - 支持认证方式 `auth_mode`：`'none'`、`'bearer'`（`Authorization: Bearer <token>`）、`'header_key'`（自定义头名，如 `X-Auth-Code`）、`'query_key'`（如 RSSHub `?key=<token>`，绝不写入日志、错误摘要、canonical_locator 或返回给前端）；
  - API 响应只返回 `credential_configured: bool` 与 `credential_updated_at: datetime | null`。
- 协议适配与路径安全拼接（`app/services/ingest/wechat.py`）：
  - **WeWe-RSS**（`provider_type = 'wewe_rss'`）：
    - `feed_identifier` 校验正则 `^[A-Za-z0-9_-]{1,128}$`（如 `MP_WXS_123456` 或 `all`），可选格式 `atom`（默认）/ `rss` / `json`；
    - 拼接为 `{base_url}/feeds/{feed_identifier}.{feed_format}`（若 `auth_mode == 'query_key'` 仅在发起请求瞬间附加查询参数，不持久化进明文 URL）；
    - 解析支持 RSS/Atom（复用 `parse_feed` + `read_entries`）与 JSON Feed 1.1（`items[].url/title/content_html/summary/date_published/author`）。
  - **RSSHub**（`provider_type = 'rsshub'`）：
    - `route_path` 校验正则 `^/?[A-Za-z0-9_./-]{1,256}$` 且显式禁止 `..`、`//`、`\`、`@`、`?`、`#`、`%`（防止路径穿越与参数注入，典型示例：`wechat/mp/msgalbum/MzI.../123456` 或 `wechat/ce/xxx`）；
    - 拼接为 `{base_url}/{route_path.lstrip('/')}`，解析标准 RSS/Atom。
  - **Mock 适配器**（`provider_type = 'mock'`，仅供后端单元/集成测试注入）：遵循与 `MockSearchAdapter` 一致的测试隔离策略，线上 Admin API 仅开放 `wewe_rss` / `rsshub`。

### 5.4 `wechat_bridge` 信息源配置与采集

创建 `source_type = 'wechat_bridge'` 的信息源支持两种模式（`sources.config_json`）：

1. **`mode = "provider"`（推荐，支持自托管内网桥接）**：
   - `config_json`: `{ "mode": "provider", "bridge_provider_id": "<uuid>", "feed_identifier": "MP_WXS_...", "feed_format": "atom" }`（WeWe-RSS）或 `{ "mode": "provider", "bridge_provider_id": "<uuid>", "route_path": "wechat/mp/..." }`（RSSHub）；
   - `canonical_locator`: `f"wechat:provider:{provider_id}:{normalized_target}"`（私有时再加 `sha256:` 前缀）；
   - 拉取 Feed 使用 `SafeHttpClient.for_bridge(settings)` + Provider 加密凭据；条目正文若桥接 Feed 已内含完整 HTML（满足 `complete_feed_body`）直接清洗转 Markdown，否则使用零白名单 `SafeHttpClient()` 回抓正文。
2. **`mode = "direct_url"`（公开桥接地址或私有签名 Feed）**：
   - 用户填写公开 HTTPS WeWe-RSS/RSSHub Feed URL（与可选私有 `credentials`）；
   - 始终使用零白名单 `SafeHttpClient()`（绝不允许私网/环回地址）；携带凭据或敏感查询参数时自动强制 `visibility = 'private'`。

### 5.5 微信公众号单篇分享链接快捷导入

- **用户私有导入容器源（零侵入复用全站隔离不变量）**：
  - 每位用户首次导入单篇微信文章时，服务端在事务内幂等创建/获取其专属私有系统源：
    - `source_type = 'wechat_bridge'`、`visibility = 'private'`、`owner_user_id = current_user.id`、`canonical_locator = f"wechat:single_import:{user_id}"`、`title = "微信公众号单篇导入"`、`config_json = {"mode": "single_import"}`、`health_status = 'paused'`（不进入定时 Cron 轮询）、`next_fetch_at = NULL`，并自动建立有效 `Subscription`（可选指定 `group_id`）。
  - 由此，单篇导入的文章天然满足 `article_scope(user_id)`，立即出现在用户的 `/reader`、`/wall`、搜索、标签树、选材篮与报告生成中，且**绝对隔离于其他用户**。
- **WeChat URL 规范化与双层去重（`normalize_wechat_article_url`）**：
  - 仅接受 `https://mp.weixin.qq.com/s/...` 或 `http://mp.weixin.qq.com/s?...`（统一规范为 `https://mp.weixin.qq.com`）；
  - **短链形态**（`/s/<short_code>`）：移除全部追踪与会话参数（`chksm`、`scene`、`subscene`、`clicktime`、`enterid`、`sessionid`、`ascene`、`fasttmpl_*`、`realreporttime`、`devicetype`、`version`、`lang`、`nettype`、`abtest_cookie`、`wx_header`、`poc_token`、`utm_*` 等）；
  - **长链形态**（`/s?__biz=...&mid=...&idx=...&sn=...`）：仅保留 `{"__biz", "mid", "idx", "sn"}` 四个文章唯一标识参数并按键排序，剔除其余全部追踪与敏感参数；
  - **去重两道关**：
    1. 入队前按 `canonical_url_hash = SHA256(canonical_url)` 检查用户导入源内是否已存在：若命中直接返回 `200 OK { status: "duplicate", duplicate: true, article_id: existing.id }`，零网络抓取与零 Token 消耗；
    2. 正文抽取完毕后按 `content_hash = SHA256(plain_text)` 再次查重（应对同一篇文章的短链与长链）：若命中则不重复写 `articles`，将本次 `JobRun` 置 `succeeded`、`items_new = 0` 并关联已有 `article_id`。
- **异步抽取与 AI 加工闭环（`import_wechat_article_job`）**：
  1. `POST /api/v1/wechat/import` 校验 URL 合法性（`mp.weixin.qq.com` + `SafeHttpClient().validate_url`）与去重后，创建 `JobRun(job_type='import_wechat_article', user_id=user.id, source_id=import_source.id, status='queued')`，入队 ARQ `import_wechat_article_job(job_run_id, user_id, raw_url)`，返回 `202 Accepted` + `{ job_id, status: "queued" }`；
  2. Worker 使用零白名单 `SafeHttpClient()` 请求文章页（DNS 校验、私网阻断、IP 钉扎、重定向每跳复验）；
  3. 专用微信文章抽取器 `extract_wechat_article(html, final_url)`：
     - 优先识别微信风控/删除/验证页特征（如标题含「环境异常」/「内容已被发布者删除」/「此内容因违规无法查看」或 `#js_content` 缺失且含验证码节点），显式报错 `WECHAT_ACCESS_RESTRICTED` 或 `ARTICLE_DELETED`，避免垃圾 HTML 入库；
     - 正常文章优先提取 `#activity-name`（回退 `meta[property="og:title"]`）、`#js_name`（公众号名作为 `author`）、`#publish_time` 或内联发布时间戳、`#js_content` 经 `_clean_html` + `markdownify` 转规范 Markdown（回退 `article_body`）；
  4. 写入 `articles`（`visibility = 'private'`、`owner_user_id = user.id`、`raw_metadata = {"import_mode": "wechat_single", "account_name": ...}`）+ `ArticleEnrichment(pending)`，并入队既有 `enrich_article_job`（自动执行标题/摘要/要点/建议标签/重要度评分并按 `article.owner_user_id` 扣减个人日配额；若用户对该导入源订阅开启了 `auto_translate_full` 且原文非目标语言则同步按白名单精翻）。

---

## 6. 数据库增量 Schema 与线性 Alembic 迁移策略

### 6.1 迁移链规划（承接 `0003_reports`，严禁修改历史迁移）

| 迁移版本 | `down_revision` | 所属 Stage | 核心变更内容 |
|---|---|---|---|
| `0004_phase2_declarative_scraper` | `0003_reports` | Stage 2 | 扩展 `extractor_specs`（审计/预览列 + 单活跃版本部分唯一索引）；新建 `scraper_studio_sessions`；扩展 `job_runs.job_type`（加 `fetch_ai_declarative`）；扩展 `llm_usage_logs`（加 `source_id` 列及索引，扩展 `task_type` 加 `scraper_generate`、`scraper_refine`） |
| `0005_phase2_drift_healing` | `0004_phase2_declarative_scraper` | Stage 3 | 扩展 `job_runs`（`items_matched`、`items_parsed`、`parse_rate`）；扩展 `sources`（`consecutive_empty_runs`、`baseline_parse_rate`、`last_parse_rate`、`drift_state`）；新建 `source_drift_alerts`（含单活部分唯一索引）；扩展 `llm_usage_logs.task_type`（加 `scraper_repair`） |
| `0006_phase2_wechat_adapter` | `0005_phase2_drift_healing` | Stage 4 | 新建 `wechat_bridge_providers`（含单默认部分唯一索引）；扩展 `job_runs.job_type`（加 `fetch_wechat_bridge`、`import_wechat_article`） |

> **约束修改安全规范**：在 PostgreSQL 中修改 `0001_phase1_core_schema.py` 创建的未命名内联 `CHECK` 约束（如 `job_runs.job_type`、`llm_usage_logs.task_type`）时，迁移脚本须通过 `pg_constraint` 按表名与列名定位现有约束名并 `DROP CONSTRAINT` 后再添加带稳定命名的新约束（如 `ck_job_runs_job_type`、`ck_llm_usage_logs_task_type`），避免因 PostgreSQL 自动命名差异导致迁移失败。

### 6.2 新增与扩展表结构明细

#### 1. `extractor_specs`（扩展既有表，`0004`）

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| *(已有)* `id`, `source_id`, `version`, `tier`, `spec_json`, `is_active`, `created_by_user_id`, `created_at` | 见 `0001_phase1_core_schema` | 保持完全兼容 |
| `origin` | `VARCHAR(24) NOT NULL DEFAULT 'ai_generated' CHECK (origin IN ('ai_generated','ai_repaired','manual_edited','rollback'))` | 版本来源 |
| `parent_version` | `INT NULL` | 衍生或回滚自哪一版本号 |
| `change_summary` | `VARCHAR(512) NULL` | 变更/修复/回滚说明 |
| `sample_preview_json` | `JSONB NOT NULL DEFAULT '[]'` | 生效前沙箱试跑预览样本快照（脱敏） |
| `diagnostics_json` | `JSONB NOT NULL DEFAULT '{}'` | 生成/试跑统计信息（耗时、匹配数、警告） |

- 新增索引：`CREATE UNIQUE INDEX uq_extractor_specs_active ON extractor_specs (source_id) WHERE is_active;`、`CREATE INDEX idx_extractor_specs_source_ver ON extractor_specs (source_id, version DESC);`。

#### 2. `scraper_studio_sessions`（新建，`0004`）

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `id` | `UUID PRIMARY KEY` | 会话 ID（UUIDv7） |
| `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 归属用户（强隔离） |
| `target_url` | `VARCHAR(2048) NULL` | 脱敏展示 URL（含敏感参数时置 NULL，实 URL 加密存于 `encrypted_credentials`） |
| `requirement` | `TEXT NOT NULL DEFAULT ''` | 用户自然语言采集需求 |
| `visibility` | `VARCHAR(16) NOT NULL DEFAULT 'shared' CHECK (visibility IN ('shared','private'))` | 计划保存可见性 |
| `forced_private` | `BOOLEAN NOT NULL DEFAULT FALSE` | 含凭据或敏感 URL 参数时强制为 TRUE |
| `encrypted_credentials` | `TEXT NULL` | AES-256-GCM 密文（headers/cookies/敏感 URL），保存或过期后清除 |
| `status` | `VARCHAR(16) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','saved','expired'))` | 会话状态 |
| `probe_result_json` | `JSONB NOT NULL DEFAULT '{}'` | 嗅探结果（`detected_kind`、脱敏摘要、RSS 候选、状态码） |
| `current_spec_json` | `JSONB NULL` | 当前生成的 `ExtractorSpec` v1 |
| `messages_json` | `JSONB NOT NULL DEFAULT '[]'` | 多轮微调对话记录（最多 10 轮，已脱敏） |
| `last_preview_json` | `JSONB NULL` | 最近一次沙箱试跑预览样本与统计 |
| `saved_source_id` | `UUID NULL REFERENCES sources(id) ON DELETE SET NULL` | 保存后关联的正式信息源 |
| `expires_at` | `TIMESTAMPTZ NOT NULL` | 过期时间（默认创建后 24 小时） |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT now()` | 时间戳 |

- 索引：`idx_studio_sessions_user_updated (user_id, updated_at DESC)`、`idx_studio_sessions_expires (expires_at) WHERE status = 'draft'`。

#### 3. `sources` 与 `job_runs` 漂移遥测列（扩展，`0005`）

- `job_runs` 新增：
  - `items_matched INT NOT NULL DEFAULT 0`
  - `items_parsed INT NOT NULL DEFAULT 0`
  - `parse_rate REAL NULL CHECK (parse_rate IS NULL OR (parse_rate >= 0.0 AND parse_rate <= 1.0))`
- `sources` 新增：
  - `consecutive_empty_runs INT NOT NULL DEFAULT 0 CHECK (consecutive_empty_runs >= 0)`
  - `baseline_parse_rate REAL NULL CHECK (baseline_parse_rate IS NULL OR (baseline_parse_rate >= 0.0 AND baseline_parse_rate <= 1.0))`
  - `last_parse_rate REAL NULL CHECK (last_parse_rate IS NULL OR (last_parse_rate >= 0.0 AND last_parse_rate <= 1.0))`
  - `drift_state VARCHAR(24) NOT NULL DEFAULT 'none' CHECK (drift_state IN ('none','alerting','repair_proposed'))`
- `llm_usage_logs` 扩展（`0004` + `0005`）：
  - 新增 `source_id UUID NULL`（索引 `idx_llm_usage_source ON llm_usage_logs (source_id) WHERE source_id IS NOT NULL`）；
  - `task_type` 最终允许集合：`('enrich', 'translate_full', 'report_direct', 'report_map', 'report_reduce', 'health_check', 'scraper_generate', 'scraper_refine', 'scraper_repair')`。

#### 4. `source_drift_alerts`（新建，`0005`）

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `id` | `UUID PRIMARY KEY` | 告警 ID |
| `source_id` | `UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE` | 关联信息源 |
| `status` | `VARCHAR(24) NOT NULL DEFAULT 'open' CHECK (status IN ('open','proposal_ready','resolved','dismissed'))` | 告警与修复状态 |
| `signal_type` | `VARCHAR(32) NOT NULL CHECK (signal_type IN ('consecutive_failures','parse_rate_drop','consecutive_empty'))` | 主触发信号 |
| `severity` | `VARCHAR(16) NOT NULL CHECK (severity IN ('warning','critical'))` | 严重度 |
| `metrics_json` | `JSONB NOT NULL DEFAULT '{}'` | 触发时与最新遥测指标快照 |
| `diagnosis_summary` | `TEXT NULL` | AI 或探针诊断结论（已脱敏） |
| `proposed_spec_json` | `JSONB NULL` | AI 修复提议的 `ExtractorSpec` |
| `spec_diff_json` | `JSONB NULL` | 确定性结构化 Diff：`[{path, op, old_value, new_value}]` |
| `preview_samples_json` | `JSONB NULL` | 提议规范的沙箱试跑预览结果 |
| `proposed_from_version` | `INT NULL` | 生成提议时所基于的活跃规范版本号 |
| `applied_spec_version` | `INT NULL` | 确认应用后生成的新版本号 |
| `triggered_by_user_id` | `UUID NULL REFERENCES users(id) ON DELETE SET NULL` | 发起诊断用户 |
| `resolved_by_user_id` | `UUID NULL REFERENCES users(id) ON DELETE SET NULL` | 确认应用/忽略用户 |
| `created_at` / `updated_at` / `resolved_at` | `TIMESTAMPTZ` | 时间戳 |

- 索引：
  - `CREATE UNIQUE INDEX uq_source_drift_alerts_active ON source_drift_alerts (source_id) WHERE status IN ('open', 'proposal_ready');`
  - `CREATE INDEX idx_source_drift_alerts_source_created ON source_drift_alerts (source_id, created_at DESC);`

#### 5. `wechat_bridge_providers`（新建，`0006`）

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `id` | `UUID PRIMARY KEY` | 桥接服务 ID |
| `name` | `VARCHAR(128) NOT NULL UNIQUE` | 配置名称 |
| `provider_type` | `VARCHAR(32) NOT NULL CHECK (provider_type IN ('wewe_rss','rsshub','mock'))` | 协议适配器类型 |
| `base_url` | `VARCHAR(512) NOT NULL` | 桥接服务根地址（经 `for_bridge` 校验） |
| `auth_mode` | `VARCHAR(24) NOT NULL DEFAULT 'none' CHECK (auth_mode IN ('none','bearer','header_key','query_key'))` | 认证透传模式 |
| `auth_header_name` | `VARCHAR(128) NULL` | `header_key` 模式下的请求头名称（如 `X-Auth-Code`） |
| `encrypted_auth_token` | `TEXT NULL` | AES-256-GCM 密文，只写不回显 |
| `credential_updated_at` | `TIMESTAMPTZ NULL` | 凭据更新时间 |
| `config_json` | `JSONB NOT NULL DEFAULT '{}'` | 附加选项（如默认 `feed_format`、`query_param_name`） |
| `is_default` | `BOOLEAN NOT NULL DEFAULT FALSE` | 全局默认桥接服务 |
| `is_enabled` | `BOOLEAN NOT NULL DEFAULT TRUE` | 启用状态 |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT now()` | 时间戳 |

- 索引：`CREATE UNIQUE INDEX uq_wechat_bridge_providers_default ON wechat_bridge_providers (is_default) WHERE is_default;`。

---

## 7. REST API 契约

沿用 Phase 1 通用约定（`/api/v1` 前缀、HttpOnly Session Cookie、变更请求 CSRF `Origin` 校验、统一错误信封 `{"error": {"code", "message", "details", "request_id"}}`、凭据零回显）。

### 7.1 AI 声明式抓取器工作室与版本管理（Stage 2）

| 方法与路径 | 权限 | 说明 |
|---|---|---|
| `POST /api/v1/sources/studio/sessions` | 已登录 | 创建 Studio 会话并执行 `SafeHttpClient` 嗅探；输入 `url`、`requirement`、`visibility`、`credentials`（可选）；返回 `201 StudioSessionView`（含 `probe_result`、是否发现 RSS、`forced_private`） |
| `GET /api/v1/sources/studio/sessions/{id}` | 会话归属用户 | 读取当前草稿会话状态、规范、对话记录与最新预览（永不回显凭据与敏感 URL） |
| `POST /api/v1/sources/studio/sessions/{id}/generate` | 会话归属用户 | 调用强推理模型生成 `ExtractorSpec` v1 并立即执行安全解释引擎沙箱预览；计入用户日配额 |
| `POST /api/v1/sources/studio/sessions/{id}/refine` | 会话归属用户 | 提交多轮微调指令 `{"instruction": "..."}`（或手调规范 `{"spec": ...}`）；重新生成/校验并沙箱复跑预览 |
| `POST /api/v1/sources/studio/sessions/{id}/preview` | 会话归属用户 | 按当前规范或传入 `spec` 单独执行沙箱试跑预览（不消耗 LLM Token，限频防滥用） |
| `POST /api/v1/sources/studio/sessions/{id}/save` | 会话归属用户 | 确认保存为正式 `ai_declarative` 信息源（输入 `title`、`fetch_interval_minutes`、`visibility`、`group_id`），落库 `sources` + `extractor_specs(v1)` + `subscriptions` 并入队首次采集；返回 `201 SourceView` |
| `GET /api/v1/sources/{id}/extractor-specs` | 订阅可见用户 | 列出 `ai_declarative` 源的规范版本历史（按 `version DESC`，含 `origin`、`change_summary`、`is_active`、`sample_preview_json`、`created_at`） |
| `POST /api/v1/sources/{id}/extractor-specs/{version}/rollback` | 私有源归属者 / 共享源 Admin | 回滚至指定历史版本（追加新版本号 `vN+1`），重置调度并入队抓取；返回 `200 ExtractorSpecView` |

### 7.2 采集健康监控与站点改版漂移自愈（Stage 3）

| 方法与路径 | 权限 | 说明 |
|---|---|---|
| `GET /api/v1/drift-alerts` | 已登录（按订阅隔离） | 列出当前用户订阅源的漂移告警（支持 `status=open\|proposal_ready\|resolved\|dismissed`、分页） |
| `GET /api/v1/sources/{id}/health` | 订阅可见用户 | 返回单源健康详情：当前 `health_status`、`drift_state`、`baseline_parse_rate`、`last_parse_rate`、`consecutive_failures`、`consecutive_empty_runs`、近期 15 次 `job_runs`（含 `items_matched`/`items_parsed`/`parse_rate`）、当前活跃 `drift_alert`、活跃规范版本号与 `can_repair: bool` |
| `POST /api/v1/sources/{id}/drift/diagnose` | 私有源归属者 / 共享源 Admin | 一键发起实时探针 + AI 诊断与修复提议（计入操作者日配额，`task_type='scraper_repair'`），返回包含 `diagnosis_summary`、`proposed_spec`、`spec_diff`、`preview_samples` 的 `DriftAlertView` |
| `POST /api/v1/sources/{id}/drift/apply` | 私有源归属者 / 共享源 Admin | 确认应用修复提议（请求体 `{"alert_id": "...", "expected_from_version": N}`）；写入 `extractor_specs` 新版本、解决告警、重置健康并入队立即抓取 |
| `POST /api/v1/sources/{id}/drift/dismiss` | 私有源归属者 / 共享源 Admin | 忽略当前活跃漂移告警（`status = 'dismissed'`，`drift_state = 'none'`），保留故障指标直至新漂移或恢复 |

- **既有接口增量字段（向后兼容）**：
  - `GET /api/v1/sources` 与 `GET /api/v1/sources/{id}`：新增 `drift_state`、`last_parse_rate`、`consecutive_empty_runs`、`active_alert` 摘要（可为 `null`）；`GET /api/v1/sources` 支持查询参数 `drift_only=true` 与扩展 `source_type`。
  - `GET /api/v1/wall/source-health`：每条记录新增 `source_type`、`drift_state`、`last_parse_rate`、`active_alert`（`id`、`signal_type`、`severity`、`status`），并在 `HEALTH_ORDER` 中优先排序存在活跃告警的源。
  - `GET /api/v1/admin/llm-usage`：`task_type` 筛选器新增 `scraper_generate`、`scraper_refine`、`scraper_repair`，明细新增 `source_id`。

### 7.3 微信公众号桥接与单篇导入（Stage 4）

| 方法与路径 | 权限 | 说明 |
|---|---|---|
| `GET/POST /api/v1/admin/wechat-bridges` | 仅 Admin | 列出 / 新增 WeWe-RSS / RSSHub 桥接 Provider（凭据 AES-256-GCM 加密，只写不回显） |
| `GET/PATCH/DELETE /api/v1/admin/wechat-bridges/{id}` | 仅 Admin | 查看 / 更新 / 删除桥接 Provider（有活跃 `wechat_bridge` 源引用时返回 `409 CONFLICT`） |
| `POST /api/v1/admin/wechat-bridges/{id}/test` | 仅 Admin | 经 `SafeHttpClient.for_bridge(settings)` 发起轻量连通探测，返回 `{ok, latency_ms}` |
| `GET /api/v1/sources/wechat-bridges` | 已登录 | 返回已启用的桥接 Provider 下拉列表（仅 `id`、`name`、`provider_type`、`is_default`，不暴露内网 `base_url` 与凭据） |
| `POST /api/v1/sources` / `PATCH /api/v1/sources/{id}` | 已登录（共享源更新限 Admin） | 扩展支持 `source_type = "wechat_bridge"` 与 `wechat_config`（`provider` 模式或公网 `direct_url` 模式） |
| `POST /api/v1/wechat/import` | 已登录 | 提交微信公众号单篇分享链接 `{"url": "...", "group_id": null}`；规范化 URL 查重命中返回 `200 {duplicate: true, article_id}`，否则入队异步任务返回 `202 {job_id, status: "queued", duplicate: false}` |
| `GET /api/v1/wechat/imports` | 已登录（仅本人） | 当前用户最近 20 条微信单篇导入任务状态列表 |
| `GET /api/v1/wechat/imports/{job_id}` | 任务归属用户 | 轮询单条导入任务状态（`queued`/`running`/`succeeded`/`failed`、`article_id`、`duplicate`、`error_code`、`error_summary`） |

---

## 8. 前端架构与 `docs/frontend-standard/`（v1.0.0）映射

### 8.1 规范接入声明（按 `AI-INSTRUCTIONS.md` 第 3 节）

```text
本次范围：Phase 2 新增路由（/sources/studio）及既有路由增量（/sources, /sources/new, /sources/:id/edit, /wall, /reader, /admin）
规则来源与优先级：AGENTS.md（防 SSRF / 防 RCE / 凭据零回显 / 多用户隔离 / 成本护栏） → docs/frontend-standard/FRONTEND-SPEC.md (v1.0) & project-brand.json
组件复用：优先复用既有 src/components/ui/（Button / Input / Textarea / Select / Checkbox / Badge / Card / Table / Dialog / Drawer / Toast / EmptyState / Skeleton / FormError）与 src/features/sources/SourceHealthBadge.tsx，浅深双主题统一消费 tokens.css 语义变量
页面模板：新建/编辑三行固定底栏表单模板（/sources/studio、/sources/new 微信模式）、列表 + 抽屉详情（/sources 漂移告警过滤 + DriftRepairDrawer / SpecVersionsDrawer）、总览告警联动（/wall 健康面板）、管理分页签列表+抽屉（/admin 公众号桥接配置）
品牌：严格保留 docs/frontend-standard/project-brand.json（纯文字「邸报 Coranto」），不改动侧栏 6 项一级导航结构，不新增品牌色或颜色覆盖
差异与冲突：无冲突。/sources/studio 复用 fixedForm 三行 Grid 壳布局（固定页头 / 可滚动工作区 / 固定主列底栏），桌面 >=1200px 分为「配置与对话微调」+「规则与试跑预览」双列（<=1440px，min-width: 0），<1200px 优雅堆叠为单列，严禁出现整页横滚或 body 双滚动条
验收计划：每个含 UI 的 Stage（Stage 2/3/4）均运行 python3 docs/frontend-standard/validate.py 与真实浏览器 CHECKLIST.md 逐条检查（浅/深主题 × 1440×900 / 1024×768 / 768×1024 / 390×844 / 320px × 200%/400% 缩放 × 键盘全流程 × 空/加载/错误/权限/长内容状态 × 同数据浅深对照截图）
```

### 8.2 路由、交互与视觉细节约束

1. **路由与壳集成（`frontend/src/routes.tsx` & `AppShell.tsx`）**：
   - 新增路由 `/sources/studio`（挂于 `AppShell` 且纳入 `fixedForm` 判定，保留左侧固定 232px 侧栏与「信息源」高亮 `aria-current="page"`）；
   - 同步更新 `routes.tsx` 中登录回跳白名单正则以允许 `/sources/studio`（含查询参数如 `?url=...`）；
   - `AppShell.tsx` 登出回调同步清理 `["studio"]`、`["drift"]`、`["wechat"]` 查询缓存，杜绝跨账号切换残留私有会话数据。
2. **页面职责与关键控件约定**：
   - **`/sources` 页头操作组**：遵守 `FRONTEND-SPEC.md` 第 5 节「一个页级主要操作组、组内最多一个实心主按钮」——保持「新增信息源」为唯一实心主按钮，将「AI 抓取器工作室」与「导入公众号文章」作为清晰次按钮（与 OPML/分组工具按钮协同换行，窄屏触控点击区 ≥ 44×44px）。
   - **`/sources/studio` 抓取器工作室**：
     - 步骤 1：目标 URL、自然语言采集需求、可见性、折叠「私有访问凭据（只写不回显）」→ 点击「嗅探页面」；若嗅探发现标准 RSS，使用 `info-subtle`/`info-on-subtle` 提示条给出「改用原生 RSS 订阅」快捷链接（跳转 `/sources/new` 并预填 URL）同时保留继续 AI 建源按钮；若识别 SPA 渲染信号，使用 `warning-subtle`/`warning-on-subtle` 明确告知静态 Tier 1 局限；
     - 步骤 2：点击「生成抓取规范并试跑」→ 右侧/下方预览区呈现提取到的样本卡片（双语/原文标题、发布时间、可复制规范链接、正文摘要片段，空值显示「—」）及可折叠的等宽字体声明式 `ExtractorSpec` JSON 视图；
     - 步骤 3：多轮对话微调输入框（真实 `<label>` + 提交按钮，支持 Enter 发送/Shift+Enter 换行，loading 态保持原宽度且禁用重复提交）；
     - 固定底栏：仅在存在有效规范时启用「保存为信息源」（含标题、分组、采集周期），未保存离开触发 `useBlocker` + 确认弹窗。
   - **`/sources` 与 `/wall` 漂移告警与 `DriftRepairDrawer`**：
     - 漂移状态不得仅靠红黄色区分，必须同时呈现语义图标 + 明确中文标签（如「漂移告警 · 解析率骤降」「漂移告警 · 连续空结果」「修复提议就绪」）；
     - 对比视图使用语义 `<table>` 展示新旧 `ExtractorSpec` 变更路径、旧值、新值（等宽字体、支持局部横滚），搭配新规范沙箱试跑预览列表；确认应用前展示明确影响说明（将创建新版本 `vN+1` 并立即复抓，旧版本可随时回滚）；
     - 公共源对普通 Member 禁用诊断/应用按钮时，在按钮旁提供可见文字说明（不只放 tooltip）：「公共源由管理员执行诊断与修复」。
   - **公众号桥接配置（`/admin?tab=wechat-bridges`）与单篇导入（`WechatImportDialog`）**：
     - Admin 页签键盘左右键/`Home`/`End` 自动覆盖第 5 个页签；凭据输入框使用 `type="password" autoComplete="new-password"`，编辑态留空保留原凭据、显式勾选清空，永不回显任何密文片段；
     - `WechatImportDialog`（在 `/sources` 与 `/reader` 均可打开）支持粘贴 `mp.weixin.qq.com` 分享链接，提交后自动轮询任务进度（遵循 `prefers-reduced-motion` 使用文字进度说明而非闪烁动画），命中去重或完成后直接提供「前往阅读器查看」按钮（跳转 `/reader?article=<id>`）。

---

## 9. 安全、成本、测试矩阵与文档同步约定

### 9.1 不可回退安全验收清单

1. **防 SSRF 测试集（CI 必过）**：
   - Studio 嗅探、声明式抓取器列表与详情回抓、漂移重探测、用户直填微信桥接 URL、单篇微信分享链接导入：对 `127.0.0.1`、`10.0.0.1`、`172.16.0.1`、`192.168.1.1`、`169.254.169.254`、`[::1]`、`[::ffff:127.0.0.1]`、`metadata.google.internal`、非 80/443 端口及公网 → 私网 `302` 重定向，全部返回 `SSRF_BLOCKED`。
   - `CORANTO_BRIDGE_HOST_ALLOWLIST` 隔离验证：仅 Admin 配置的 `WechatBridgeProvider` 在主机名精确命中白名单时允许访问自托管内网桥接及自定义端口；白名单主机若重定向至非同源或云元数据立即阻断；普通用户直接提交同一内网地址或通过单篇导入提交内网地址，即使环境变量已配置白名单，仍必须返回 `SSRF_BLOCKED`。
2. **防 RCE 与防注入测试集**：
   - `ExtractorSpec` 拒绝任何未声明字段、恶意/非法 CSS 伪类、含脚本过滤的 JSONPath、灾难性回溯正则；
   - 声明式解释器与微信抽取器输出的正文 Markdown 彻底剥离 `<script>`、`<iframe>`、`javascript:` URL 与 `on*` 事件属性。
3. **凭据零回显与多用户隔离测试集**：
   - Studio 会话、信息源详情、漂移诊断结论、Admin 桥接列表、错误响应与结构化日志中，均不得出现明文 Cookie / Header / Auth Token / URL 签名参数；
   - User A 的 Studio 会话、私有声明式源、私有规范版本与单篇导入微信文章，User B 任何接口访问均返回 `404` 且无法在阅读器/大屏/选材篮/报告中检索到；
   - 普通 Member 调用共享源的规范回滚、漂移诊断/应用/忽略或 `/admin/wechat-bridges` 均返回 `403`。
4. **LLM 成本与配额测试集**：
   - `scraper_generate`、`scraper_refine`、`scraper_repair` 均落库 `llm_usage_logs`（带 `source_id`、token 计数、模型档位、耗时），配额耗尽时返回 `429 QUOTA_EXCEEDED` 且记录 `status = 'quota_blocked'`；
   - 单篇微信导入进入异步加工后按导入用户日配额计费。
5. **纯本地 Mock / Fixture 约束**：全部单元、集成与浏览器 E2E 测试严格使用本地 HTTP Stub / Mock OpenAI / Mock Bridge Fixture，严禁访问真实外网或提交真实密钥与生产微信 Cookie/样本。

### 9.2 环境变量、部署与文档同步约定（Stage 4 收口）

- `.env.example`、`docker-compose.yml`、`docker-compose.dev.yml` 新增环境变量：
  - `CORANTO_BRIDGE_HOST_ALLOWLIST=`（默认空，仅允许 Admin 配置的自部署内网 WeWe-RSS/RSSHub 桥接主机名，逗号分隔，如 `wewe-rss,rsshub`）。
- 同步更新：
  - `README.md` 与 `README.en.md`：补充 Phase 2 核心功能说明（AI 声明式抓取器工作室、采集漂移自愈、微信公众号桥接与单篇分享链接导入）及 `CORANTO_BRIDGE_HOST_ALLOWLIST` 部署配置说明；
  - `CHANGELOG.md`：将当前位于 `## 未发布` 下的 `v0.1.1` 变更整理为正式 `[v0.1.1]` 版本段落（关联 tag `v0.1.1`、提交 `207df7d347b3cdf3d25f58cb8c87e69ef26f2a9e`、PR #11），并在新的 `## 未发布` 段落记录 Phase 2 全部新增、变更与安全条目。

---

## 10. Phase 2 有序垂直切片实施计划与风险清单

### 10.1 垂直切片分阶段路线（Stage 1–4）

所有实施切片均按**用户可见的端到端垂直能力**组织，每个 Stage 独立开发、独立测试（含真实浏览器 `CHECKLIST.md`）并由测试审查验收 squash 合并至 `main` 后再启动下一 Stage：

| Stage | 垂直切片 | 核心交付与用户可见闭环 | 独立验证门槛 |
|---|---|---|---|
| **Stage 1** | 技术架构方案（本文档） | `docs/architecture-phase2.md` | 架构完整性核对 + `python3 docs/frontend-standard/validate.py` + `git diff --exit-code -- docs/frontend-standard/` |
| **Stage 2** | AI 声明式抓取器工作室（Tier 1）闭环 | 迁移 `0004`、`SafeHttpClient` 页面嗅探、纯数据 `ExtractorSpec` 安全解释引擎（HTML CSS + JSON Path）、推理模型生成与多轮微调、沙箱试跑预览、保存为 `ai_declarative` 源并接入 ARQ 定时调度、`extractor_specs` 不可变版本历史与回滚、两层隔离与凭据零回显；前端 `/sources/studio`、`SpecVersionsDrawer`、`/sources` 与 `/admin` 用量审计适配 | `alembic upgrade head` 单头通过；SSRF / 防 RCE / 防 ReDoS / 隔离 / 配额 Mock 单测与集成测试全绿；`validate.py` + 真实浏览器 `CHECKLIST.md`（浅深 + 1440×900 / 390×844 + 键盘全流程） |
| **Stage 3** | 采集健康监控与站点改版漂移自愈闭环 | 迁移 `0005`、`job_runs` 解析率遥测、三类漂移信号（连续失败 / 解析率骤降 / 连续空结果，豁免 304 + 自动恢复）、`source_drift_alerts` 状态机、一键 AI 诊断与修复提议（结构化 Diff + 沙箱预览 + 乐观版本校验确认应用 + 历史回滚）、共享/私有权限控制与配额审计；前端 `/sources` 告警筛选与 `DriftRepairDrawer`、`/wall` 健康面板告警与直达诊断入口 | 三类漂移触发/恢复、Diff/应用/回滚、配额拦截、RBAC 隔离集成测试全绿；`validate.py` + 真实浏览器 `CHECKLIST.md` 验证告警展示 → 诊断 → Diff/预览 → 确认应用全流程 |
| **Stage 4** | 微信公众号可插拔适配器与双语文档同步闭环 | 迁移 `0006`、`CORANTO_BRIDGE_HOST_ALLOWLIST` 与 `SafeHttpClient.for_bridge`、Admin `wechat_bridge_providers` CRUD/测试、WeWe-RSS / RSSHub 定时桥接源、单篇分享链接异步导入（WeChat URL 规范化 + 正文哈希去重 + 专用微信抽取与反爬识别 + 自动入队 AI 加工与个人日配额）；前端 `/admin` 桥接页签、`/sources/new` 微信模式、`WechatImportDialog`（`/sources` & `/reader`）；同步 `.env.example`、`docker-compose*.yml`、`README.md`、`README.en.md`、`CHANGELOG.md`（整理 `v0.1.1` 及 Phase 2 变更） | SSRF 分级白名单与零内网泄露测试、Mock WeWe-RSS/RSSHub 与单篇导入去重/加工/隔离集成测试全绿；Compose 配置与双镜像构建检查通过；`validate.py` + 真实浏览器 `CHECKLIST.md`；文档与 CHANGELOG 完整性核验 |

### 10.2 关键技术取舍与风险缓解清单

| 风险项 | 潜在影响 | 缓解措施 |
|---|---|---|
| **目标站点为重度 JS 渲染 SPA，静态 HTML 无列表 DOM** | Tier 1 声明式规则反复试跑为空，浪费用户推理模型配额 | 嗅探器前置识别 SPA 空壳特征（`js_render_likely`）并明确告知用户优先使用站点 RSS/JSON API 或留待 Phase 3 Tier 2 Playwright 沙箱，避免无效重试循环 |
| **恶意网页在 DOM/JSON 中埋入 Prompt Injection 诱导模型生成危险规范** | 企图让抓取器转向内网 URL 或构造 ReDoS 正则 | 提示词将网页摘要明确隔离为不可信数据；服务端强制执行 `ExtractorSpec` Pydantic `extra="forbid"` + `validate_spec_safety`（CSS/JSONPath 受限子集、ReDoS 静态检测、`entry_url` 同源锁定）+ 每次请求仍走 `SafeHttpClient` |
| **低更新频率站点（老文章去重后 `items_new = 0`）或 HTTP 304 触发漂移误报** | 频繁弹出虚假漂移告警引发告警疲劳 | `parse_rate` 以「列表有效解析率」而非「新入库率」计算，老文章命中去重不拉低解析率；HTTP 304 明确豁免 `consecutive_empty_runs` 计数；单活部分唯一索引杜绝重复告警 |
| **自部署内网 WeWe-RSS / RSSHub 桥接引入内网 SSRF 风险** | 普通用户借桥接或单篇导入探测宿主机/局域网内网服务 | 新增独立环境变量 `CORANTO_BRIDGE_HOST_ALLOWLIST` 且**仅限 Admin 创建的 `WechatBridgeProvider` 服务端模板拼接路径**使用，附加同源重定向限制；用户直填 URL、文章正文回抓、单篇链接导入一律强制零白名单 `SafeHttpClient()` |
| **微信公众号单篇页反爬验证页或短链/长链混用导致脏数据或重复入库** | 导入无效验证码页面或同一篇文章重复加工消耗 Token | 专用抽取器显式检测微信风控/删除特征并报错不入库；WeChat URL 规范化剥离追踪参数并统一短链/长链，叠加 `canonical_url_hash` + `content_hash` 双重去重 |
| **Phase 2 新增 Alembic 迁移修改 `0001` 内联 CHECK 约束在不同 PG 实例命名不一致** | 从 `v0.1.1` 升级时 `alembic upgrade head` 失败 | 迁移脚本通过查询 `pg_constraint` 动态查找并替换目标列 CHECK 约束，赋予显式稳定约束名；CI 在空库及模拟前序迁移升级路径下全量验证 |
| **前端新增工作室/抽屉/页签破坏 `docs/frontend-standard/` 或遗漏路由回跳/缓存清理** | 浅深对比度违规、窄屏溢出或登出跨账号缓存泄漏 | 复用既有语义组件与 `tokens.css` 单源；同步维护 `routes.tsx` 白名单与 `AppShell.tsx` 登出清理；每个 UI Stage 强制跑通 `validate.py` 与 Playwright `CHECKLIST.md` |
