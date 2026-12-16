# Coranto（邸报）Phase 1（MVP）技术架构方案

> **文档状态**：Phase 1（MVP 核心闭环）权威技术设计基线  
> **上游输入**：[`docs/plan.md`](./plan.md)、[`AGENTS.md`](../AGENTS.md)、[`docs/frontend-standard/`](./frontend-standard/)（固定 `v1.0.0`，commit `d20328e1f79c3aa3243fc48f25a581136d86719d`）  
> **适用规模**：个人与小团队自部署（3–20 人），Docker Compose 一键部署  
> **协议**：Apache License 2.0

---

## 1. 范围与基线对齐

### 1.1 已确认基线（不可偏离）

1. **命名与品牌**：中文名「邸报」、英文名「Coranto」，遵循 `docs/frontend-standard/project-brand.json`（纯文字标识，无未批准图形 logo，零颜色令牌覆盖）。
2. **技术栈**：Python 3.12+（FastAPI + ARQ 异步 Worker）+ React / TypeScript + PostgreSQL 16（含 `pgvector` 与 `pg_trgm`）+ Redis 7 + Nginx（静态资源与反向代理）。
3. **两层数据隔离**：公开源（`visibility = 'shared'`）共享抓取与基础加工；私有源（`visibility = 'private'`）、订阅分组、个人标签树、阅读态、选材篮、自定义提示词模板、历史报告与日配额严格按 `user_id` 隔离。
4. **AI 成本策略**：默认异步单次结构化输出完成「标题译文 + 一句话摘要 + 核心要点 + 建议标签 + 重要度评分」；**全文双语精翻默认关闭，仅在用户按需点击或命中用户开启的源级白名单（`subscriptions.auto_translate_full = true`）时异步执行**。
5. **前端与 VI 基线**：严格遵守 `docs/frontend-standard/`（`FRONTEND-SPEC.md`、`AI-INSTRUCTIONS.md`、`CHECKLIST.md`、`tokens.json`、`tokens.css`、`project-brand.json`），项目安全与业务红线优先级高于视觉规范。

### 1.2 Phase 1 交付范围与非目标（Phase 2–4 预留）

| 能力域 | Phase 1（MVP 交付） | 明确不纳入 Phase 1（仅保留 Schema / 接口扩展位） |
|---|---|---|
| 认证与权限 | 本地账号、Argon2id 密码、HttpOnly 会话、首次初始化向导、`Admin`/`Member` 角色、用户日配额 | 飞书 OAuth / OIDC（Phase 4）、用户级 API Key（Phase 4） |
| 信息源接入 | RSS / Atom（Feed 自动发现、OPML 导入导出、ETag/Last-Modified 增量、正文 Markdown 抽取、URL+内容去重）；网页搜索源（可插拔 Search Provider：SearXNG / Tavily / Brave） | AI 声明式抓取器工作室与漂移自愈（Phase 2）、微信公众号桥接适配器（Phase 2）、Tier 2 Playwright 沙箱抓取器（Phase 3） |
| AI 加工与成本 | 全局 OpenAI 兼容 LLM Provider（加密存储、只写不回显）、轻/强模型路由、异步单次结构化加工、按需/源白名单全文双语精翻、`LLMUsageLog` 审计、日配额熔断 | 跨源向量语义聚类与事件归并（Phase 3，Phase 1 在 `articles` 表预留 `embedding vector(1536)`） |
| 展示视图 | 阅读器列表视图（三栏、双语对照、摘要、打标、按需翻译、选材篮、快捷键）；基础情报大屏视图（中性指标、按标签/来源分栏卡片墙、实时流、热门标签趋势、源健康状态） | 拖拽自定义大屏布局、外部定时推送早报（Phase 3） |
| 筛选与报告 | 多维组合筛选（标签 AND/OR/排除、日期、来源、关键词、已读/收藏）+ 持久化跨筛选选材篮；4 套系统模板 + 用户自定义模板 + 临时要求；SSE 流式生成、Direct/Map-Reduce 分层综合、强制 `[n]` 原文溯源、快照归档、Markdown 导出 | HTML/PDF 导出、定时自动报告推送（Phase 3）、MCP Server / CLI（Phase 4） |

---

## 2. 系统总体架构与目录划分

### 2.1 系统运行拓扑

```mermaid
flowchart TB
  Browser["浏览器客户端\n(React + TS SPA · Light/Dark)"]

  subgraph Edge["入口与静态层 (Docker: web / nginx)"]
    Nginx["Nginx\n• 静态 SPA 资源\n• /api/* 反向代理\n• SSE proxy_buffering off"]
  end

  subgraph App["应用服务层 (Python 3.12+)"]
    API["FastAPI Web API\n• Auth / RBAC / CSRF\n• REST & SSE Endpoints\n• Quota & Audit Guard"]
    Worker["ARQ Async Worker + Cron\n• 定时轮询到期源\n• RSS / Search 抓取与正文抽取\n• 结构化 AI 加工\n• 按需/白名单全文双语精翻"]
  end

  subgraph Guard["共享核心基础层 (app/core)"]
    SSRF["SafeHttpClient (防 SSRF 网关)\nDNS 解析校验 · IP 钉扎 · 重定向每跳复验"]
    Crypto["AES-256-GCM 凭据加解密\nHKDF 子密钥 · AAD 绑定 · 只写不回显"]
    AIRouter["OpenAI 兼容 LLM 客户端\nLight / Reasoning 模型路由 · Token 记账"]
  end

  subgraph Data["存储与队列层"]
    PG["PostgreSQL 16 + pgvector + pg_trgm\n• 共享规范层 (visibility=shared)\n• 用户工作区层 (user_id 强隔离)"]
    Redis["Redis 7\n• ARQ 任务队列与去重锁\n• 会话缓存 / 限流计数 / 报告取消信号"]
  end

  subgraph Ext["外部网络"]
    Feeds["公开/私有 RSS 站点与文章页"]
    SearchAPI["Search Provider\n(SearXNG / Tavily / Brave)"]
    LLMAPI["OpenAI 兼容 LLM API"]
  end

  Browser -->|HTTPS / HTTP| Nginx
  Nginx -->|/api/v1/* & SSE| API
  API --> PG
  API --> Redis
  API --> Crypto
  API --> SSRF
  API --> AIRouter
  Worker --> PG
  Worker --> Redis
  Worker --> Crypto
  Worker --> SSRF
  Worker --> AIRouter
  SSRF --> Feeds
  SSRF --> SearchAPI
  AIRouter --> LLMAPI
```

### 2.2 技术栈选型与取舍

| 层级 | 选型 | 选型依据与取舍 |
|---|---|---|
| Web 框架 | **FastAPI + Uvicorn** | 原生 `asyncio`、Pydantic v2 强类型校验、原生支持 `StreamingResponse` SSE，与 OpenAI/httpx 异步生态无缝协同。 |
| ORM 与迁移 | **SQLAlchemy 2.0 (asyncpg) + Alembic + pgvector** | 强类型异步 ORM，原生支持 PostgreSQL 部分唯一索引、JSONB、GIN/Trigram、`vector(1536)` 与线性迁移管理。 |
| 异步队列与调度 | **ARQ (Redis asyncio)** | 纯 `asyncio`，与 FastAPI 共享同一套 async DB/HTTP/LLM 客户端，内置 cron、幂等 `_job_id`、超时与退避重试；相比 Celery 内存开销极低，契合 3–20 人自部署场景（无需额外 Beat 进程）。 |
| HTTP 与抓取 | **httpx + custom SafeTransport + feedparser + trafilatura + readability-lxml + markdownify** | 所有外网请求强制经 `SafeHttpClient`（禁止 `feedparser.parse(url)` 直连网络），正文抽取优先 `trafilatura`，失败回退 `readability-lxml` + `markdownify` 转规范 Markdown。 |
| 认证与加密 | **Argon2id (`argon2-cffi`) + 服务端不透明会话 Cookie + `cryptography` (AES-256-GCM)** | 避免 JWT 存 `localStorage` 的 XSS 风险，天然支持服务端即时吊销、SSE `EventSource` 与文件下载鉴权，无需在 URL 参数暴露 Token。 |
| 中文与英文检索 | **PostgreSQL `pg_trgm` GIN + `tsvector` + 索引过滤** | 标准 PostgreSQL `simple` 分词不支持中文子串检索；启用内置 `pg_trgm` 扩展可在零额外检索组件（无需 Meilisearch/ES）的前提下支撑中英文子串精确匹配。 |
| 前端框架 | **React 19 + TypeScript 5 + Vite 6 + React Router v7 + TanStack Query v5** | 现代类型安全工程生态；TanStack Query 天然支撑后台静默刷新、局部失败单区重试与列表/详情缓存同步。 |
| UI 样式与无障碍原语 | **Tailwind CSS v4 + Radix UI Primitives + `lucide-react`** | 直接消费 `docs/frontend-standard/tokens.css` 完整 sRGB HEX 变量（禁止 `hsl()` 包装）；Radix 提供符合 WCAG 与 `FRONTEND-SPEC.md` 第 9 节要求的焦点锁定、`inert` 背景、Escape 与方向键协议；`lucide-react` 统一 `1.75px` 线宽线性图标。 |

### 2.3 Monorepo 目录结构

```text
coranto/
├── backend/
│   ├── pyproject.toml                 # 依赖声明、ruff/pytest/mypy 配置
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py                     # 异步 Alembic 环境
│   │   └── versions/                  # 线性版本迁移脚本
│   ├── app/
│   │   ├── main.py                    # FastAPI 工厂、lifespan、中间件与路由挂载
│   │   ├── core/
│   │   │   ├── config.py              # Pydantic Settings，启动强校验关键配置
│   │   │   ├── db.py                  # AsyncEngine / async_sessionmaker / Base
│   │   │   ├── redis.py               # Redis 客户端与 ARQ Pool
│   │   │   ├── crypto.py              # HKDF + AES-256-GCM 凭据加密与密钥版本管理
│   │   │   ├── security.py            # Argon2id、Session Cookie、CSRF Origin 校验、RBAC 依赖
│   │   │   ├── ssrf.py                # SafeHttpClient：DNS 校验、IP 封禁、IP 钉扎、重定向逐跳复验
│   │   │   ├── logging.py             # 结构化 JSON 日志 + 凭据正则脱敏过滤器
│   │   │   └── errors.py              # AppError 与统一 JSON 错误响应处理器
│   │   ├── models/                    # SQLAlchemy 2.0 ORM 模型（按领域拆分）
│   │   ├── schemas/                   # Pydantic v2 请求/响应 DTO
│   │   ├── api/v1/                    # 版本化 REST/SSE 路由
│   │   │   ├── health.py              # /healthz, /readyz
│   │   │   ├── auth.py                # 首次初始化、登录、登出、当前用户与偏好
│   │   │   ├── admin.py               # 用户/配额、LLM Provider、Search Provider、Token 审计
│   │   │   ├── sources.py             # 信息源、订阅、分组、Feed 发现、OPML 导入导出
│   │   │   ├── articles.py            # 阅读器文章流、详情、阅读态、打标、按需全文精翻
│   │   │   ├── tags.py                # 个人标签树 CRUD 与合并
│   │   │   ├── wall.py                # 情报大屏聚合与增量流
│   │   │   ├── basket.py              # 持久化报告选材篮
│   │   │   └── reports.py             # 提示词模板、报告快照、SSE 流式生成、归档与导出
│   │   ├── services/
│   │   │   ├── auth_service.py
│   │   │   ├── source_service.py
│   │   │   ├── ingest/
│   │   │   │   ├── rss.py             # Feed 自动发现、ETag/Last-Modified 增量解析、OPML
│   │   │   │   ├── search.py          # SearchProviderAdapter 协议与 SearXNG/Tavily/Brave/Mock 实现
│   │   │   │   ├── extractor.py       # 正文抽取 Markdown 化、URL 规范化、内容哈希去重
│   │   │   │   └── pipeline.py        # 采集入库编排与两层隔离写入
│   │   │   ├── ai/
│   │   │   │   ├── provider.py        # OpenAI 兼容客户端、模型路由、JSON 结构化输出容错
│   │   │   │   ├── quota.py           # 日配额校验与 LLMUsageLog 记账
│   │   │   │   ├── enricher.py        # 单次结构化加工 + 用户标签对齐
│   │   │   │   ├── translator.py      # 按需/白名单 Markdown 分段双语精翻
│   │   │   │   └── reporter.py        # Direct / Map-Reduce 分层综合 + [n] 引用生成与校验 + SSE
│   │   │   ├── tag_service.py
│   │   │   ├── wall_service.py
│   │   │   └── report_service.py
│   │   └── workers/
│   │       ├── main.py                # ARQ WorkerSettings & Cron 调度配置
│   │       └── jobs.py                # fetch_source / enrich_article / translate_article / poll_due_sources
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── unit/
│   │   └── integration/
│   └── Dockerfile
├── frontend/
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── index.html                     # 首屏渲染前主题初始化脚本（无 FOUC）
│   ├── src/
│   │   ├── styles/
│   │   │   ├── tokens.css             # 直接复用/同步自 docs/frontend-standard/tokens.css
│   │   │   ├── base.css               # 排版、focus-visible、reduced-motion、forced-colors、壳布局
│   │   │   └── components.css         # 语义控件全状态样式
│   │   ├── api/                       # 类型化 fetch 客户端、SSE 消费器、TanStack Query hooks
│   │   ├── components/
│   │   │   ├── ui/                    # 基础语义组件（浅深全状态、无障碍）
│   │   │   ├── layout/                # AppShell、Sidebar、MobileHeader、ThemeToggle、SkipLink
│   │   │   └── domain/                # ArticleCard、BilingualReader、TagTree、BasketDrawer、CitationPopover
│   │   ├── features/                  # 按页面/业务切片组织（auth/reader/wall/sources/tags/reports/admin）
│   │   ├── routes.tsx
│   │   └── main.tsx
│   ├── tests/                         # Vitest 组件单测 + Playwright 浏览器检查脚本
│   └── Dockerfile                     # 多阶段构建（仓库根为 build context，确保 tokens.css 单源）
├── docker/
│   └── nginx.conf
├── .github/workflows/ci.yml
├── docker-compose.yml
├── docker-compose.dev.yml
├── .env.example
└── docs/
    ├── plan.md
    ├── architecture-phase1.md
    └── frontend-standard/
```

---

## 3. 两层数据隔离与 PostgreSQL（`pgvector`）表结构设计

### 3.1 两层数据隔离模型与查询不变量

Coranto 将所有持久化实体明确划分为两层，任何服务层与 SQL 查询必须遵守以下不变量：

1. **共享规范层（Canonical Layer）**：仅适用于 `sources.visibility = 'shared'`（且 `owner_user_id IS NULL`）的公开无鉴权信息源。
   - 底层定时抓取（`sources`）、规范文章（`articles`）、基础结构化加工（`article_enrichments`）及已生成的全文双语精翻缓存（`article_translations`）跨订阅用户复用，消除重复抓取与多倍 Token 浪费。
   - **订阅门控**：用户仅能查看其当前有效订阅（`subscriptions.user_id = :uid AND deleted_at IS NULL`）关联的共享源文章，不得越权遍历未订阅的私有源。
2. **用户工作区层（User Workspace Layer）**：所有私有源（`visibility = 'private'` 且 `owner_user_id = :uid`）、订阅分组（`subscription_groups`）、订阅设置与白名单（`subscriptions`）、个人标签树（`tags` / `article_tags`）、阅读/收藏/笔记状态（`user_article_states`）、报告选材篮（`basket_items`）、用户提示词模板（`report_templates`）、历史报告与快照（`reports` / `report_articles`）以及个人日配额（`users.daily_token_quota` / `llm_usage_logs`）**严格按 `user_id` 隔离**。
3. **文章可见性唯一 SQL 谓词（所有阅读器、搜索、大屏、选材篮、报告生成查询复用同一 Helper）**：
   ```sql
   -- 仅返回当前用户 :uid 有权访问的文章
   EXISTS (
     SELECT 1
     FROM subscriptions s
     WHERE s.source_id = articles.source_id
       AND s.user_id = :uid
       AND s.deleted_at IS NULL
   )
   AND (
     articles.visibility = 'shared'
     OR (articles.visibility = 'private' AND articles.owner_user_id = :uid)
   )
   ```
4. **公开源 vs 私有源强制降级规则**：
   - 创建信息源时，一旦请求包含自定义 `headers` / `cookies` / `auth` 凭据，或 URL 查询参数包含敏感键名（正则匹配 `(?i)(token|key|secret|auth|sig|signature|pass|password|cookie|session)`），系统**强制设置 `visibility = 'private'` 且 `owner_user_id = current_user.id`**，禁止设为 `shared`。
   - 私有源的文章绝不参与共享层的跨源去重检测，避免侧信道暴露私有订阅存在性。
   - 共享源在最后一个有效订阅被取消后（且非 Admin 置顶保留），定时调度器自动停止抓取该源。

### 3.2 PostgreSQL 扩展与基础约定

- 初始化迁移必须启用以下扩展（`pgvector/pgvector:pg16` 镜像内置）：
  ```sql
  CREATE EXTENSION IF NOT EXISTS vector;
  CREATE EXTENSION IF NOT EXISTS pg_trgm;
  ```
- 主键统一使用 `UUID`（应用层生成 UUIDv7，按时间有序减少 B-Tree 页分裂）。
- 所有时间戳统一 `TIMESTAMPTZ`（UTC 存储，前端按用户本地时区展示）。
- 枚举字段采用 `VARCHAR(32)` + 数据库 `CHECK` 约束（便于 Phase 2–4 在线扩展枚举值而不锁表重建 PG `ENUM` 类型）。

### 3.3 核心数据表定义（20 张表）

#### A. 认证、会话与全局 Provider

1. **`users`**
   | 字段 | 类型与约束 | 说明 |
   |---|---|---|
   | `id` | `UUID PRIMARY KEY` | 用户 ID |
   | `email` | `VARCHAR(255) NOT NULL UNIQUE` | 登录邮箱（小写规范化存储） |
   | `username` | `VARCHAR(64) NOT NULL UNIQUE` | 用户名 |
   | `display_name` | `VARCHAR(128) NOT NULL` | 显示名称 |
   | `password_hash` | `TEXT NOT NULL` | Argon2id 哈希 |
   | `role` | `VARCHAR(16) NOT NULL CHECK (role IN ('admin','member'))` | 角色 |
   | `is_active` | `BOOLEAN NOT NULL DEFAULT TRUE` | 禁用后立即拒绝所有会话 |
   | `daily_token_quota` | `BIGINT NOT NULL DEFAULT 200000 CHECK (daily_token_quota >= 0)` | 个人日 Token 配额（`0` 表示不限，仅 Admin 可配） |
   | `preferred_lang` | `VARCHAR(16) NOT NULL DEFAULT 'zh-CN'` | 目标译文语言 |
   | `theme_preference` | `VARCHAR(16) NOT NULL DEFAULT 'system' CHECK (theme_preference IN ('system','light','dark'))` | 主题偏好 |
   | `tag_auto_create_mode` | `VARCHAR(16) NOT NULL DEFAULT 'auto_flat' CHECK (tag_auto_create_mode IN ('auto_flat','match_only'))` | AI 建议标签落地策略 |
   | `external_auth_provider` | `VARCHAR(32) NULL` | Phase 4 预留（`feishu`/`oidc`） |
   | `external_auth_subject` | `VARCHAR(255) NULL` | Phase 4 预留 |
   | `created_at` / `updated_at` / `last_login_at` | `TIMESTAMPTZ` | 审计时间戳 |
   - 索引：`UNIQUE (external_auth_provider, external_auth_subject) WHERE external_auth_provider IS NOT NULL`。

2. **`user_sessions`**
   | 字段 | 类型与约束 | 说明 |
   |---|---|---|
   | `id` | `UUID PRIMARY KEY` | 会话 ID |
   | `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 所属用户 |
   | `token_hash` | `CHAR(64) NOT NULL UNIQUE` | 32 字节随机令牌的 SHA-256 十六进制哈希 |
   | `user_agent` | `VARCHAR(512) NULL` | 登录客户端信息 |
   | `ip_address` | `VARCHAR(64) NULL` | 登录 IP |
   | `expires_at` | `TIMESTAMPTZ NOT NULL` | 绝对过期时间（默认 14 天） |
   | `revoked_at` | `TIMESTAMPTZ NULL` | 登出或管理员吊销时间 |
   | `created_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 创建时间 |
   - 索引：`(user_id, expires_at DESC)`。

3. **`llm_providers`**（全局 OpenAI 兼容模型配置，仅 Admin 读写）
   | 字段 | 类型与约束 | 说明 |
   |---|---|---|
   | `id` | `UUID PRIMARY KEY` | Provider ID |
   | `name` | `VARCHAR(128) NOT NULL UNIQUE` | 配置名称 |
   | `provider_type` | `VARCHAR(32) NOT NULL DEFAULT 'openai_compatible' CHECK (provider_type IN ('openai_compatible'))` | 协议类型 |
   | `base_url` | `VARCHAR(512) NOT NULL` | OpenAI 兼容 API Base URL |
   | `encrypted_api_key` | `TEXT NULL` | AES-256-GCM 密文（允许本地无鉴权模型为 NULL） |
   | `credential_updated_at` | `TIMESTAMPTZ NULL` | 凭据更新时间（API 只返此字段与布尔位） |
   | `light_model` | `VARCHAR(128) NOT NULL` | 轻量模型（加工/Map 摘要/翻译） |
   | `reasoning_model` | `VARCHAR(128) NOT NULL` | 强推理模型（报告综合/Phase 2 抓取器生成） |
   | `embedding_model` | `VARCHAR(128) NULL` | 预留向量模型 |
   | `max_context_tokens` | `INT NOT NULL DEFAULT 128000 CHECK (max_context_tokens >= 4096)` | 上下文窗口大小 |
   | `is_default` | `BOOLEAN NOT NULL DEFAULT FALSE` | 全局默认 Provider（部分唯一索引保证最多 1 个默认） |
   | `is_enabled` | `BOOLEAN NOT NULL DEFAULT TRUE` | 是否启用 |
   | `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL` | 时间戳 |
   - 索引：`UNIQUE (is_default) WHERE is_default = TRUE`。

4. **`search_providers`**（全局可插拔搜索源 Provider，仅 Admin 读写）
   | 字段 | 类型与约束 | 说明 |
   |---|---|---|
   | `id` | `UUID PRIMARY KEY` | Search Provider ID |
   | `name` | `VARCHAR(128) NOT NULL UNIQUE` | 名称 |
   | `provider_type` | `VARCHAR(32) NOT NULL CHECK (provider_type IN ('searxng','tavily','brave','mock'))` | 适配器类型 |
   | `base_url` | `VARCHAR(512) NOT NULL` | 接口地址（SearXNG 自建地址或官方端点） |
   | `encrypted_api_key` | `TEXT NULL` | AES-256-GCM 密文（Tavily/Brave 必填，SearXNG 可选） |
   | `credential_updated_at` | `TIMESTAMPTZ NULL` | 凭据更新时间 |
   | `config_json` | `JSONB NOT NULL DEFAULT '{}'` | 额外配置（默认语言、引擎、安全搜索等） |
   | `is_default` | `BOOLEAN NOT NULL DEFAULT FALSE` | 全局默认 Search Provider |
   | `is_enabled` | `BOOLEAN NOT NULL DEFAULT TRUE` | 是否启用 |
   | `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL` | 时间戳 |
   - 索引：`UNIQUE (is_default) WHERE is_default = TRUE`。

#### B. 信息源、抓取规范扩展位、订阅与分组

5. **`sources`**
   | 字段 | 类型与约束 | 说明 |
   |---|---|---|
   | `id` | `UUID PRIMARY KEY` | 信息源 ID |
   | `source_type` | `VARCHAR(32) NOT NULL CHECK (source_type IN ('rss','search','wechat_bridge','ai_declarative','ai_sandbox'))` | Phase 1 开放 `rss`/`search`，其余为 Phase 2–3 预留 |
   | `visibility` | `VARCHAR(16) NOT NULL CHECK (visibility IN ('shared','private'))` | 共享/私有隔离层标记 |
   | `owner_user_id` | `UUID NULL REFERENCES users(id) ON DELETE CASCADE` | 私有源归属用户 |
   | `created_by_user_id` | `UUID NULL REFERENCES users(id) ON DELETE SET NULL` | 创建人审计 |
   | `title` | `VARCHAR(255) NOT NULL` | 信息源名称 |
   | `site_url` | `VARCHAR(2048) NULL` | 源网站主页 |
   | `feed_url` | `VARCHAR(2048) NULL` | RSS/Atom Feed URL |
   | `canonical_locator` | `VARCHAR(2048) NOT NULL` | 规范化唯一标识（规范 Feed URL 或规范 Search 查询签名） |
   | `config_json` | `JSONB NOT NULL DEFAULT '{}'` | 源配置（搜索源关键词/`site_domains`/`search_provider_id`/`max_results_per_run` 等） |
   | `encrypted_credentials` | `TEXT NULL` | 私有源认证 JSON（headers/cookies）的 AES-256-GCM 密文，**共享源必须为 NULL** |
   | `credential_updated_at` | `TIMESTAMPTZ NULL` | 凭据更新时间 |
   | `fetch_interval_minutes` | `INT NOT NULL DEFAULT 30 CHECK (fetch_interval_minutes >= 10)` | 调度周期（分钟） |
   | `etag` / `last_modified` | `VARCHAR(512) NULL` | HTTP 条件请求增量缓存头 |
   | `last_fetched_at` / `last_success_at` / `next_fetch_at` | `TIMESTAMPTZ NULL` | 调度与健康时间戳 |
   | `consecutive_failures` | `INT NOT NULL DEFAULT 0` | 连续失败次数 |
   | `health_status` | `VARCHAR(16) NOT NULL DEFAULT 'healthy' CHECK (health_status IN ('healthy','degraded','failing','paused'))` | 健康状态（0 失败=`healthy`，1–2=`degraded`，≥3=`failing`） |
   | `last_error_summary` | `VARCHAR(512) NULL` | 脱敏后的最近失败摘要 |
   | `is_pinned_by_admin` | `BOOLEAN NOT NULL DEFAULT FALSE` | Admin 置顶公共源（即使 0 订阅仍可保留目录可见） |
   | `created_at` / `updated_at` / `deleted_at` | `TIMESTAMPTZ` | 软删除与审计 |
   - 核心数据库约束：
     - `CHECK ((visibility = 'private' AND owner_user_id IS NOT NULL) OR (visibility = 'shared' AND owner_user_id IS NULL AND encrypted_credentials IS NULL))`
   - 核心索引：
     - `UNIQUE (source_type, canonical_locator) WHERE visibility = 'shared' AND deleted_at IS NULL`（共享源自动复用核心索引！）
     - `UNIQUE (owner_user_id, source_type, canonical_locator) WHERE visibility = 'private' AND deleted_at IS NULL`（防止同一用户重复创建相同私有源）
     - `INDEX idx_sources_due (next_fetch_at) WHERE deleted_at IS NULL AND health_status <> 'paused'`
     - `INDEX idx_sources_owner (owner_user_id) WHERE owner_user_id IS NOT NULL`

6. **`extractor_specs`**（Phase 2 AI 声明式/沙箱抓取器预留表，按 `docs/plan.md` 提前落表）
   | 字段 | 类型与约束 | 说明 |
   |---|---|---|
   | `id` | `UUID PRIMARY KEY` | 规范 ID |
   | `source_id` | `UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE` | 关联信息源 |
   | `version` | `INT NOT NULL DEFAULT 1` | 版本号 |
   | `tier` | `VARCHAR(32) NOT NULL CHECK (tier IN ('rss','search','declarative_t1','sandbox_t2','wechat_bridge'))` | 抓取层级 |
   | `spec_json` | `JSONB NOT NULL DEFAULT '{}'` | 声明式规则 JSON |
   | `is_active` | `BOOLEAN NOT NULL DEFAULT TRUE` | 当前生效版本 |
   | `created_by_user_id` | `UUID NULL REFERENCES users(id) ON DELETE SET NULL` | 创建人 |
   | `created_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 创建时间 |
   - 索引：`UNIQUE (source_id, version)`。

7. **`subscription_groups`**（用户订阅分组/文件夹）
   | 字段 | 类型与约束 | 说明 |
   |---|---|---|
   | `id` | `UUID PRIMARY KEY` | 分组 ID |
   | `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 所属用户 |
   | `name` | `VARCHAR(128) NOT NULL` | 分组名 |
   | `sort_order` | `INT NOT NULL DEFAULT 0` | 排序 |
   | `created_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 创建时间 |
   - 索引：`UNIQUE (user_id, name)`。

8. **`subscriptions`**（用户订阅关系与全文精翻白名单）
   | 字段 | 类型与约束 | 说明 |
   |---|---|---|
   | `id` | `UUID PRIMARY KEY` | 订阅 ID |
   | `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 所属用户 |
   | `source_id` | `UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE` | 信息源 |
   | `group_id` | `UUID NULL REFERENCES subscription_groups(id) ON DELETE SET NULL` | 所属分组 |
   | `custom_title` | `VARCHAR(255) NULL` | 用户自定义源名称 |
   | `auto_translate_full` | `BOOLEAN NOT NULL DEFAULT FALSE` | **全文双语精翻源级白名单开关** |
   | `is_muted` | `BOOLEAN NOT NULL DEFAULT FALSE` | 是否静默（不出现在大屏实时流） |
   | `created_at` / `deleted_at` | `TIMESTAMPTZ` | 软删除 |
   - 索引：`UNIQUE (user_id, source_id) WHERE deleted_at IS NULL`；`INDEX idx_sub_source_whitelist (source_id) WHERE auto_translate_full = TRUE AND deleted_at IS NULL`。

#### C. 规范文章、AI 加工与按需双语精翻

9. **`articles`**
   | 字段 | 类型与约束 | 说明 |
   |---|---|---|
   | `id` | `UUID PRIMARY KEY` | 文章 ID |
   | `source_id` | `UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE` | 来源信息源 |
   | `visibility` | `VARCHAR(16) NOT NULL CHECK (visibility IN ('shared','private'))` | 冗余自 `sources.visibility`，加速隔离查询 |
   | `owner_user_id` | `UUID NULL REFERENCES users(id) ON DELETE CASCADE` | 冗余自 `sources.owner_user_id` |
   | `external_guid` | `VARCHAR(1024) NULL` | Feed GUID/ID |
   | `original_url` | `VARCHAR(2048) NOT NULL` | 原始链接 |
   | `canonical_url` | `VARCHAR(2048) NOT NULL` | 去追踪参数后的规范链接 |
   | `canonical_url_hash` | `CHAR(64) NOT NULL` | `SHA-256(canonical_url)` |
   | `title` | `VARCHAR(1024) NOT NULL` | 原文标题 |
   | `author` | `VARCHAR(255) NULL` | 作者 |
   | `published_at` | `TIMESTAMPTZ NULL` | 源发布时间 |
   | `fetched_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 入库时间 |
   | `language` | `VARCHAR(16) NULL` | 识别语言（如 `en`, `zh`, `ja`） |
   | `content_markdown` | `TEXT NOT NULL DEFAULT ''` | 清洗后的规范 Markdown 正文 |
   | `content_text` | `TEXT NOT NULL DEFAULT ''` | 纯文本正文（用于摘要估算与搜索） |
   | `content_hash` | `CHAR(64) NOT NULL` | 规范纯文本 SHA-256 去重哈希 |
   | `word_count` | `INT NOT NULL DEFAULT 0` | 字符/词数估算 |
   | `lead_image_url` | `VARCHAR(2048) NULL` | 校验为安全 http/https 的首图链接 |
   | `raw_metadata` | `JSONB NOT NULL DEFAULT '{}'` | 原始 Feed 分类、搜索摘要片段等 |
   | `embedding` | `VECTOR(1536) NULL` | `pgvector` 预留列（Phase 3 跨源语义聚类） |
   | `search_tsv` | `TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple', coalesce(title, '') || ' ' || left(coalesce(content_text, ''), 32768))) STORED` | 英文/分词全文检索生成列（截断前 32K 字符防超长文触发 tsvector 1MB 限制） |
   - 核心约束与索引：
     - `CHECK ((visibility = 'private' AND owner_user_id IS NOT NULL) OR (visibility = 'shared' AND owner_user_id IS NULL))`
     - `UNIQUE (source_id, canonical_url_hash)`（单源 URL 去重）
     - `INDEX idx_articles_source_content_hash (source_id, content_hash)`（同源改 URL 内容去重）
     - `INDEX idx_articles_published_desc (COALESCE(published_at, fetched_at) DESC, id DESC)`
     - `INDEX idx_articles_title_trgm ON articles USING GIN (title gin_trgm_ops)`
     - `INDEX idx_articles_tsv ON articles USING GIN (search_tsv)`

10. **`article_enrichments`**（单次结构化 AI 加工结果）
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `id` | `UUID PRIMARY KEY` | 加工记录 ID |
    | `article_id` | `UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE` | 关联文章 |
    | `target_lang` | `VARCHAR(16) NOT NULL DEFAULT 'zh-CN'` | 目标语言 |
    | `status` | `VARCHAR(16) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','processing','completed','failed'))` | 加工状态 |
    | `title_translated` | `VARCHAR(1024) NULL` | 标题译文 |
    | `one_liner` | `TEXT NULL` | 一句话摘要 |
    | `key_points` | `JSONB NOT NULL DEFAULT '[]'` | 核心要点数组（3–5 条） |
    | `suggested_tags` | `JSONB NOT NULL DEFAULT '[]'` | AI 建议标签数组 |
    | `importance_score` | `SMALLINT NULL CHECK (importance_score BETWEEN 1 AND 5)` | 重要度评分（1–5） |
    | `model_used` | `VARCHAR(128) NULL` | 实际使用模型 |
    | `prompt_version` | `VARCHAR(32) NOT NULL DEFAULT 'v1'` | 提示词版本 |
    | `error_code` / `error_message` | `VARCHAR(64) NULL` / `VARCHAR(512) NULL` | 失败码（如 `QUOTA_EXCEEDED`）与脱敏报错 |
    | `enriched_at` / `created_at` / `updated_at` | `TIMESTAMPTZ` | 时间戳 |
    - 索引：`UNIQUE (article_id, target_lang)`；`GIN (title_translated gin_trgm_ops)`、`GIN (one_liner gin_trgm_ops)`（支持中文译文/摘要检索！）。

11. **`article_translations`**（按需/白名单全文双语精翻结果，段落级对齐）
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `id` | `UUID PRIMARY KEY` | 译文 ID |
    | `article_id` | `UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE` | 关联文章 |
    | `target_lang` | `VARCHAR(16) NOT NULL DEFAULT 'zh-CN'` | 目标语言 |
    | `status` | `VARCHAR(16) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','processing','completed','failed'))` | 翻译状态 |
    | `trigger_mode` | `VARCHAR(24) NOT NULL CHECK (trigger_mode IN ('on_demand','whitelist_auto'))` | 触发来源 |
    | `requested_by_user_id` | `UUID NULL REFERENCES users(id) ON DELETE SET NULL` | 触发/计费用户 |
    | `segments_json` | `JSONB NOT NULL DEFAULT '[]'` | 段落对齐数组：`[{index, original_md, translated_md}]` |
    | `translated_markdown` | `TEXT NULL` | 合并后的完整译文 Markdown |
    | `model_used` | `VARCHAR(128) NULL` | 模型名 |
    | `error_code` / `error_message` | `VARCHAR(64) NULL` / `VARCHAR(512) NULL` | 脱敏报错 |
    | `created_at` / `completed_at` | `TIMESTAMPTZ` | 时间戳 |
    - 索引：`UNIQUE (article_id, target_lang)`。

#### D. 用户个人标签树、阅读态与选材篮

12. **`tags`**
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `id` | `UUID PRIMARY KEY` | 标签 ID |
    | `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 所属用户 |
    | `parent_id` | `UUID NULL REFERENCES tags(id) ON DELETE SET NULL` | 父标签 ID（最多 3 层，服务层校验同 `user_id` 且无环） |
    | `name` | `VARCHAR(64) NOT NULL` | 标签名 |
    | `slug` | `VARCHAR(96) NOT NULL` | 规范化 slug（小写去空格，便于 AI 对齐） |
    | `color_token` | `VARCHAR(16) NULL CHECK (color_token IS NULL OR color_token IN ('chart-1','chart-2','chart-3','chart-4','chart-5','chart-6'))` | 仅限规范批准的图表语义色槽 |
    | `sort_order` | `INT NOT NULL DEFAULT 0` | 排序 |
    | `created_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 创建时间 |
    - 索引：`UNIQUE (user_id, COALESCE(parent_id, '00000000-0000-0000-0000-000000000000'::uuid), slug)`。

13. **`article_tags`**
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 所属用户 |
    | `article_id` | `UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE` | 文章 ID |
    | `tag_id` | `UUID NOT NULL REFERENCES tags(id) ON DELETE CASCADE` | 标签 ID |
    | `origin` | `VARCHAR(16) NOT NULL CHECK (origin IN ('ai','manual'))` | 来源 |
    | `confidence` | `REAL NULL` | AI 置信度 |
    | `created_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 打标时间 |
    - 主键：`PRIMARY KEY (user_id, article_id, tag_id)`；索引：`(user_id, tag_id, created_at DESC)`（支撑大屏热门标签趋势与 AND/OR/NOT 筛选）。

14. **`user_article_states`**
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 所属用户 |
    | `article_id` | `UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE` | 文章 ID |
    | `is_read` | `BOOLEAN NOT NULL DEFAULT FALSE` | 已读标记（无行记录视为未读，避免抓取时写放大） |
    | `read_at` | `TIMESTAMPTZ NULL` | 首次已读时间 |
    | `is_starred` | `BOOLEAN NOT NULL DEFAULT FALSE` | 收藏标记 |
    | `starred_at` | `TIMESTAMPTZ NULL` | 收藏时间 |
    | `note` | `TEXT NULL` | 个人笔记 |
    | `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 更新时间 |
    - 主键：`PRIMARY KEY (user_id, article_id)`；索引：`(user_id, is_starred, starred_at DESC) WHERE is_starred = TRUE`。

15. **`basket_items`**（跨筛选持久化「报告选材篮」）
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `id` | `UUID PRIMARY KEY` | 条目 ID |
    | `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 所属用户 |
    | `article_id` | `UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE` | 选中文章 |
    | `sort_order` | `INT NOT NULL DEFAULT 0` | 排序 |
    | `added_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 加入时间 |
    - 索引：`UNIQUE (user_id, article_id)`；`(user_id, sort_order, added_at)`。单用户选材篮上限建议 200 篇（可配置）。

#### E. 报告模板、报告归档与溯源快照

16. **`report_templates`**
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `id` | `UUID PRIMARY KEY` | 模板 ID |
    | `user_id` | `UUID NULL REFERENCES users(id) ON DELETE CASCADE` | 系统模板为 NULL；用户模板为所属用户 ID |
    | `is_system` | `BOOLEAN NOT NULL DEFAULT FALSE` | 系统预置只读标记 |
    | `slug` | `VARCHAR(64) NULL UNIQUE` | 系统模板稳定标识（便于幂等 seed） |
    | `name` | `VARCHAR(128) NOT NULL` | 模板名称 |
    | `description` | `VARCHAR(512) NOT NULL DEFAULT ''` | 模板用途说明 |
    | `system_prompt` | `TEXT NOT NULL` | 系统角色提示词 |
    | `user_prompt_template` | `TEXT NOT NULL` | 用户提示词模板（占位符：`{{date_range}}`、`{{article_count}}`、`{{extra_requirements}}`、`{{language}}`） |
    | `output_structure_hint` | `TEXT NULL` | 期望章节结构说明 |
    | `default_language` | `VARCHAR(16) NOT NULL DEFAULT 'zh-CN'` | 输出语言 |
    | `model_tier` | `VARCHAR(16) NOT NULL DEFAULT 'reasoning' CHECK (model_tier IN ('light','reasoning'))` | 路由模型档位 |
    | `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL` | 时间戳 |
    - 约束：`CHECK ((is_system = TRUE AND user_id IS NULL) OR (is_system = FALSE AND user_id IS NOT NULL))`。
    - 初始化迁移种子 4 套系统模板：
      1. `daily-brief` — **每日情报早报**：高优先级事件速览 + 按主题要点提炼 + 行动关注项。
      2. `weekly-digest` — **行业动态周报**：本周核心趋势 + 重要进展归类 + 值得跟进的信号。
      3. `deep-synthesis` — **专题深度综述**：背景脉络 + 关键事实拆解 + 影响评估与未解问题。
      4. `viewpoint-matrix` — **多方观点对比矩阵**：议题维度表 + 各方立场与论据对照 + 分歧焦点总结。

17. **`reports`**
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `id` | `UUID PRIMARY KEY` | 报告 ID |
    | `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 所属用户 |
    | `template_id` | `UUID NULL REFERENCES report_templates(id) ON DELETE SET NULL` | 原模板引用 |
    | `template_snapshot` | `JSONB NOT NULL` | 生成时冻结的模板名称与提示词快照 |
    | `title` | `VARCHAR(255) NOT NULL` | 报告标题 |
    | `status` | `VARCHAR(16) NOT NULL CHECK (status IN ('pending','streaming','completed','failed','cancelled'))` | 生成状态 |
    | `extra_instructions` | `TEXT NULL` | 生成时临时追加要求 |
    | `filter_snapshot` | `JSONB NOT NULL DEFAULT '{}'` | 选材时的筛选条件快照 |
    | `synthesis_strategy` | `VARCHAR(16) NOT NULL CHECK (synthesis_strategy IN ('direct','map_reduce'))` | 实际采用的综合策略 |
    | `content_markdown` | `TEXT NOT NULL DEFAULT ''` | 含 `[1]`、`[2]` 行内引用的报告正文 |
    | `citations_json` | `JSONB NOT NULL DEFAULT '{}'` | `{"1": {article_id, title, title_translated, source_name, original_url, published_at}}` |
    | `model_used` | `VARCHAR(128) NULL` | 主综合模型 |
    | `prompt_tokens` / `completion_tokens` | `INT NOT NULL DEFAULT 0` | 本报告总消耗 Token |
    | `error_message` | `VARCHAR(512) NULL` | 失败时的脱敏说明 |
    | `created_at` / `completed_at` | `TIMESTAMPTZ` | 时间戳 |
    - 索引：`(user_id, created_at DESC)`。

18. **`report_articles`**（报告引用的文章冻结快照）
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `report_id` | `UUID NOT NULL REFERENCES reports(id) ON DELETE CASCADE` | 报告 ID |
    | `citation_index` | `INT NOT NULL CHECK (citation_index >= 1)` | 1-based 引用编号（对应 `[1]`） |
    | `article_id` | `UUID NULL REFERENCES articles(id) ON DELETE SET NULL` | 原文章 ID（原文章删除后仍保留快照） |
    | `article_snapshot` | `JSONB NOT NULL` | 冻结：`{title, title_translated, original_url, source_name, published_at, one_liner, key_points}` |
    - 主键：`PRIMARY KEY (report_id, citation_index)`。

#### F. 任务运行日志与 LLM 用量审计

19. **`job_runs`**
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `id` | `UUID PRIMARY KEY` | 任务运行 ID |
    | `job_type` | `VARCHAR(32) NOT NULL CHECK (job_type IN ('fetch_rss','fetch_search','enrich_article','translate_article','generate_report'))` | 任务类型 |
    | `idempotency_key` | `VARCHAR(255) NULL` | 幂等键（用于排重与追踪） |
    | `source_id` / `article_id` / `user_id` | `UUID NULL` | 关联业务对象 |
    | `status` | `VARCHAR(16) NOT NULL CHECK (status IN ('queued','running','succeeded','failed','skipped'))` | 运行结果 |
    | `attempt` | `INT NOT NULL DEFAULT 1` | 重试次数 |
    | `items_fetched` / `items_new` | `INT NOT NULL DEFAULT 0` | 抓取统计 |
    | `duration_ms` | `INT NULL` | 耗时 |
    | `error_code` / `error_summary` | `VARCHAR(64) NULL` / `VARCHAR(512) NULL` | 脱敏错误摘要 |
    | `started_at` / `finished_at` / `created_at` | `TIMESTAMPTZ` | 时间戳 |
    - 索引：`(source_id, created_at DESC)`、`(job_type, status, created_at DESC)`。

20. **`llm_usage_logs`**
    | 字段 | 类型与约束 | 说明 |
    |---|---|---|
    | `id` | `UUID PRIMARY KEY` | 记账 ID |
    | `user_id` | `UUID NULL REFERENCES users(id) ON DELETE SET NULL` | 计费用户（共享源后台加工为 NULL） |
    | `billed_scope` | `VARCHAR(16) NOT NULL CHECK (billed_scope IN ('user','system_shared'))` | 计费归属 |
    | `provider_id` | `UUID NULL REFERENCES llm_providers(id) ON DELETE SET NULL` | LLM Provider |
    | `task_type` | `VARCHAR(32) NOT NULL CHECK (task_type IN ('enrich','translate_full','report_direct','report_map','report_reduce','health_check'))` | 调用类型 |
    | `model_tier` | `VARCHAR(16) NOT NULL CHECK (model_tier IN ('light','reasoning'))` | 路由档位 |
    | `model_name` | `VARCHAR(128) NOT NULL` | 实际模型名 |
    | `article_id` / `report_id` | `UUID NULL` | 业务对象关联 |
    | `prompt_tokens` / `completion_tokens` / `total_tokens` | `INT NOT NULL DEFAULT 0` | Token 用量 |
    | `latency_ms` | `INT NULL` | 接口耗时 |
    | `status` | `VARCHAR(16) NOT NULL CHECK (status IN ('ok','error','quota_blocked'))` | 调用状态 |
    | `created_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 记账时间 |
    - 索引：`(user_id, created_at DESC)`（日配额聚合热路径）、`(billed_scope, created_at DESC)`。

### 3.4 Alembic 迁移策略

- **单初始化基线 + 增量演进**：Stage 2（工程底座）一次性落地包含全部上述核心表、扩展、约束与 4 套内置报告模板种子的初始化迁移 `0001_phase1_core_schema.py`，保证后续各 Stage 共享统一数据基线、避免并行/跨阶段迁移号冲突。
- **迁移纪律**：
  - 严禁修改已合入 `main` 的历史迁移文件；新增字段/索引一律新建线性迁移并检查 `alembic heads` 唯一。
  - 启动顺序：Docker Compose 中 `backend` 启动入口先执行 `alembic upgrade head`（或在独立一次性 init-migrate 命令/启动锁下执行，防止多实例并发迁移冲突），成功后启动 Uvicorn。
  - CI 必须对空 PostgreSQL（`pgvector`）实例执行 `alembic upgrade head` 验证全量迁移可干净通过。

---

## 4. REST 与 SSE API 契约

### 4.1 通用约定

- **版本前缀**：全部接口挂载于 `/api/v1`。
- **认证机制**：
  - 登录成功后服务端下发 `Set-Cookie: coranto_session=<opaque_token>; HttpOnly; SameSite=Lax; Path=/`（生产 HTTPS 自动开启 `Secure`）。
  - 所有变更类请求（`POST`/`PUT`/`PATCH`/`DELETE`）额外执行 `Origin` / `Referer` 同源校验（对比 `CORANTO_ALLOWED_ORIGINS`），防御跨站请求伪造（CSRF）。
- **统一错误信封**：
  ```json
  {
    "error": {
      "code": "QUOTA_EXCEEDED",
      "message": "今日个人 Token 配额已用尽，请联系管理员调整或明日重试。",
      "details": { "daily_quota": 200000, "used_today": 201450 },
      "request_id": "req_01j..."
    }
  }
  ```
  - 关键标准错误码：`UNAUTHORIZED` (401)、`FORBIDDEN` (403)、`NOT_FOUND` (404)、`VALIDATION_ERROR` (422)、`CONFLICT` (409)、`SSRF_BLOCKED` (400)、`QUOTA_EXCEEDED` (429)、`RATE_LIMITED` (429)、`PROVIDER_UNAVAILABLE` (502/503)。
- **分页契约**（对齐 `FRONTEND-SPEC.md` 第 8 节）：
  - 查询参数：`page`（默认 `1`）、`page_size`（默认 `20`，允许 `20`/`50`/`100`，最大 `100`）。
  - 响应结构：`{"items": [...], "total": 128, "page": 1, "page_size": 20, "has_next": true}`。
- **凭据字段安全契约**：
  - 写入时接受明文字段 `api_key` 或 `credentials`（可选）；编辑时不传或传 `null` 表示保留原凭据；传 `clear_credentials: true` 表示显式清空。
  - 响应体**永远不包含** `api_key`、`credentials`、`password_hash` 或任何密钥片段（连末尾 4 位也不回显），只返回 `credential_configured: boolean` 与 `credential_updated_at: string | null`。

### 4.2 端点总览

#### 1. 健康检查与认证 (`/healthz`, `/auth/*`)
| 方法与路径 | 权限 | 说明 |
|---|---|---|
| `GET /api/v1/healthz` | 公开 | 进程存活探针（`200 {"status":"ok"}`） |
| `GET /api/v1/readyz` | 公开 | 校验 PostgreSQL + Redis 连通性 |
| `GET /api/v1/auth/setup-status` | 公开 | 返回 `{"initialized": bool}`；仅当 `users` 为空时为 `false` |
| `POST /api/v1/auth/setup` | 仅未初始化 | 创建首个 `admin` 账号并直接登录；已有用户时永久返回 `403` |
| `POST /api/v1/auth/login` | 公开（限流） | 邮箱/用户名 + 密码登录，下发 HttpOnly Cookie |
| `POST /api/v1/auth/logout` | 已登录 | 吊销当前服务端会话并清除 Cookie |
| `GET /api/v1/auth/me` | 已登录 | 当前用户信息、角色、偏好设置与当日已用/总配额 |
| `PATCH /api/v1/auth/me/preferences` | 已登录 | 更新 `display_name`、`theme_preference`、`preferred_lang`、`tag_auto_create_mode`、修改本人密码 |

#### 2. 管理员配置与审计 (`/admin/*`，仅 `role == 'admin'`)
| 方法与路径 | 说明 |
|---|---|
| `GET /api/v1/admin/users` | 分页用户列表（含当日已用 Token、配额、状态） |
| `POST /api/v1/admin/users` | 创建新用户（指定角色、初始密码、日配额） |
| `PATCH /api/v1/admin/users/{id}` | 修改角色、启停（禁用时同步吊销该用户所有活跃会话）、调整 `daily_token_quota`、重置密码 |
| `GET /api/v1/admin/llm-providers` | 列表（不回显密钥，仅 `credential_configured`） |
| `POST /api/v1/admin/llm-providers` | 新增 OpenAI 兼容 LLM Provider（加密存库） |
| `PATCH /api/v1/admin/llm-providers/{id}` | 更新配置/模型/默认标记/轮换或清空密钥 |
| `DELETE /api/v1/admin/llm-providers/{id}` | 删除 Provider |
| `POST /api/v1/admin/llm-providers/{id}/test` | 发起轻量连通性探测，返回延迟与结果（报错脱敏） |
| `GET/POST/PATCH/DELETE /api/v1/admin/search-providers[/{id}]` | Search Provider CRUD（SearXNG / Tavily / Brave），凭据只写不回显 |
| `POST /api/v1/admin/search-providers/{id}/test` | 探测搜索源可用性 |
| `GET /api/v1/admin/llm-usage` | Token 用量审计日志与按用户/任务类型/日期汇总（支持筛选与分页） |

#### 3. 信息源、订阅与分组 (`/sources/*`, `/subscription-groups/*`, `/subscriptions/*`)
| 方法与路径 | 说明 |
|---|---|
| `POST /api/v1/sources/discover` | 输入站点 URL，经 `SafeHttpClient` 自动发现 RSS/Atom 候选列表 |
| `GET /api/v1/sources` | 当前用户订阅的信息源列表（含分组、健康状态、最近抓取时间、未读数、`auto_translate_full`） |
| `POST /api/v1/sources` | 创建并订阅 RSS 或网页搜索源（按规则处理 `shared`/`private` 复用或隔离；立即入队首次抓取） |
| `GET /api/v1/sources/{id}` | 信息源详情与最近 10 条 `job_runs`（私有源校验 `owner_user_id`） |
| `PATCH /api/v1/sources/{id}` | 更新源配置/抓取周期/凭据（共享源仅 Admin 可改公共属性，Member 可改个人订阅配置） |
| `POST /api/v1/sources/{id}/fetch` | 手动触发立即抓取（幂等限频，返回 `job_id`） |
| `POST /api/v1/sources/opml/import` | 上传 OPML XML 文件，批量建分组、复用/建源并订阅，返回导入汇总 |
| `GET /api/v1/sources/opml/export` | 导出当前用户订阅为 OPML 2.0 XML 文件 |
| `GET/POST/PATCH/DELETE /api/v1/subscription-groups[/{id}]` | 个人订阅分组 CRUD 与排序 |
| `PATCH /api/v1/subscriptions/{id}` | 更新订阅分组、`custom_title`、`auto_translate_full`（白名单开关）、`is_muted` |
| `DELETE /api/v1/subscriptions/{id}` | 取消订阅（私有源若无其他订阅可级联软删除） |

#### 4. 文章流、阅读态、个人标签树与按需精翻 (`/articles/*`, `/tags/*`)
| 方法与路径 | 说明 |
|---|---|
| `GET /api/v1/articles` | 多维组合筛选文章流（分页）：<br>• `source_id`（可多值） / `group_id`<br>• `tag_ids` + `tag_mode=and\|or` + `exclude_tag_ids`（支持 AND/OR/排除）<br>• `date_from` / `date_to` + `date_field=published_at\|fetched_at`<br>• `q`（中英文标题/译文/一句话摘要/正文关键词）<br>• `is_read=true\|false`、`is_starred=true\|false`、`min_importance=1..5`<br>• `in_basket=true\|false`<br>• `sort=published_desc\|fetched_desc\|importance_desc` |
| `GET /api/v1/articles/{id}` | 文章完整详情：原文 Markdown、AI 加工结果（标题译文/一句话摘要/要点/建议标签/评分）、全文双语翻译状态与段落数组（若已生成）、当前用户标签与阅读/收藏/笔记状态 |
| `PATCH /api/v1/articles/{id}/state` | 更新 `is_read`、`is_starred`、`note`（幂等 upsert） |
| `POST /api/v1/articles/batch-state` | 批量标记已读/未读/收藏（按选中 `article_ids` 或筛选条件） |
| `PUT /api/v1/articles/{id}/tags` | 覆盖/调整当前用户对该文章的标签集合（记录 `origin='manual'`） |
| `POST /api/v1/articles/{id}/translate` | **按需触发全文双语精翻**：已存在 `completed` 译文直接返回缓存；原文已是目标语言返回 `already_target_language`；否则校验用户日配额后入队 `translate_article_job` 返回 `202` |
| `GET /api/v1/articles/{id}/translation` | 查询全文双语精翻进度与段落对齐结果 |
| `GET/POST/PATCH/DELETE /api/v1/tags[/{id}]` | 个人标签树（含每标签文章计数）CRUD |
| `POST /api/v1/tags/merge` | 将源标签合并至目标标签（迁移 `article_tags` 去重后删除源标签） |

#### 5. 基础情报大屏 (`/wall/*`)
| 方法与路径 | 说明 |
|---|---|
| `GET /api/v1/wall/overview` | 4 项中性指标（带明确统计口径与时间窗口）：`ingested_24h`、`high_importance_24h`（评分≥4）、`unread_total`、`unhealthy_sources_count` |
| `GET /api/v1/wall/columns` | 按 `group_by=tag\|source` 返回分栏卡片墙（每栏最近 N 条高信号文章，含双语标题、一句话摘要、评分、是否在选材篮） |
| `GET /api/v1/wall/stream` | 实时新情报流，支持 `since`（RFC3339 游标）增量拉取，不重置旧列表 |
| `GET /api/v1/wall/trending-tags` | `window=24h\|7d` 热门标签排行与较上一周期变化量 |
| `GET /api/v1/wall/source-health` | 当前用户订阅源健康状态清单（`healthy`/`degraded`/`failing`/`paused`、最近成功时间、连续失败数、脱敏报错） |

#### 6. 报告选材篮、模板与 SSE 流式引用报告 (`/basket/*`, `/report-templates/*`, `/reports/*`)
| 方法与路径 | 说明 |
|---|---|
| `GET /api/v1/basket` | 获取当前用户持久化选材篮列表（含文章元数据快照） |
| `POST /api/v1/basket/items` | 加入单篇 `{"article_id": "..."}`（校验文章可见性） |
| `POST /api/v1/basket/items/batch` | 批量加入多篇 `{"article_ids": [...]}`（跨筛选分批追加，幂等去重） |
| `DELETE /api/v1/basket/items/{article_id}` | 移出单篇 |
| `DELETE /api/v1/basket` | 清空选材篮 |
| `GET/POST/PATCH/DELETE /api/v1/report-templates[/{id}]` | 查询（系统内置 + 个人自定义）及个人模板 CRUD（禁止修改/删除 `is_system=true` 模板） |
| `POST /api/v1/reports` | 创建报告生成任务：输入 `title`（可选）、`template_id`（可选，或纯临时要求）、`extra_instructions`、`article_ids`（默认取选材篮）、`filter_snapshot`、`clear_basket_after`。<br>校验文章可见性、非空与日配额 → 冻结 `template_snapshot` 与 `report_articles`（编号 `1..N`）→ 计算 `synthesis_strategy`（`direct`/`map_reduce`）→ 返回 `201 {id, status: "pending", synthesis_strategy, citations}` |
| `GET /api/v1/reports/{id}/stream` | **SSE 流式生成端点**（`Content-Type: text/event-stream; charset=utf-8`、`Cache-Control: no-cache`、`X-Accel-Buffering: no`） |
| `POST /api/v1/reports/{id}/cancel` | 通过 Redis 取消键中止正在生成的报告流，落库 `status='cancelled'` |
| `GET /api/v1/reports` | 历史报告归档分页列表 |
| `GET /api/v1/reports/{id}` | 历史报告完整详情（正文、引用字典、文章冻结快照、模板快照、Token 统计） |
| `GET /api/v1/reports/{id}/export?format=markdown` | 导出带标准参考文献尾注的 `.md` 文件（`Content-Disposition: attachment`） |
| `DELETE /api/v1/reports/{id}` | 删除本人历史报告 |

#### SSE 事件协议（`GET /api/v1/reports/{id}/stream`）

```text
event: meta
data: {"report_id":"...","synthesis_strategy":"map_reduce","article_count":28,"citations":{"1":{"article_id":"...","title":"...","title_translated":"...","source_name":"...","original_url":"..."}}}

event: progress
data: {"stage":"map","completed_batches":1,"total_batches":3,"message":"正在分层提炼第 1/3 批文章..."}

event: progress
data: {"stage":"reduce","message":"正在综合全部批次并生成带溯源引用的报告..."}

event: delta
data: {"text":"## 核心进展\n\n本周开源推理引擎迎来关键更新 [1][4]..."}

: ping

event: done
data: {"report_id":"...","status":"completed","prompt_tokens":18420,"completion_tokens":2150,"invalid_citations_stripped":0}
```

- 若发生配额超限或上游超时，发送 `event: error` + `{"code":"...","message":"..."}` 并落库 `status='failed'`。
- 若客户端重连一个已 `completed` 的报告，立即返回 `meta` + 完整文本 `delta` + `done` 后关闭流，不重复消耗 LLM。

---

## 5. 异步采集与 AI 加工管线设计

### 5.1 ARQ 任务队列与可靠性参数

| 任务名 | 幂等键 (`_job_id`) | 超时 | 最大重试 | 退避策略 |
|---|---|---|---|---|
| `poll_due_sources_cron`（每 1 分钟） | Cron 单例 | 30s | — | 扫描 `next_fetch_at <= NOW()` 源并分派 `fetch_source_job` |
| `fetch_source_job(source_id, manual=False)` | `fetch:{source_id}:{minute_bucket}` | 90s | 3 | 指数退避 `30s -> 120s -> 300s`；连续失败≥3 标记 `failing` 并拉长 `next_fetch_at`（退避至最长 6h） |
| `enrich_article_job(article_id, target_lang)` | `enrich:{article_id}:{target_lang}` | 90s | 3 | `15s -> 60s -> 180s`；配额不足直接落 `failed (QUOTA_EXCEEDED)` 不盲目重试 |
| `translate_article_job(article_id, target_lang, user_id, mode)` | `translate:{article_id}:{target_lang}` | 180s | 2 | `30s -> 120s`；按段落分块翻译，单块失败可局部重试 |

### 5.2 RSS / Atom 与网页搜索源采集管线

```mermaid
flowchart LR
  Start["到期调度 / 手动触发"] --> Type{源类型}
  Type -->|rss| RSSFetch["SafeHttpClient\nIf-None-Match / If-Modified-Since"]
  RSSFetch -->|304| MarkOK["更新 last_success_at\n写 job_runs"]
  RSSFetch -->|200| ParseFeed["feedparser.parse(bytes)"]
  Type -->|search| SearchCall["SearchProviderAdapter\n(SearXNG / Tavily / Brave)"]
  ParseFeed --> Norm["URL 规范化 + SHA256\n检查 source_id 内去重"]
  SearchCall --> Norm
  Norm -->|已存在| Skip["跳过"]
  Norm -->|新文章| Extract["正文判断/SafeHttpClient 回抓\ntrafilatura -> readability -> Markdown"]
  Extract --> HashDedup["正文内容哈希去重"]
  HashDedup -->|新内容| Save["写入 articles +\narticle_enrichments(pending)"]
  Save --> Enqueue["入队 enrich_article_job"]
```

- **URL 规范化规则**：统一小写 scheme/host、移除默认端口 `:80`/`:443`、移除 `#fragment`、移除追踪参数（`utm_*`、`fbclid`、`gclid`、`spm`、`ref`、`from`、`igshid`）、对剩余 query 参数按键排序、标准化末尾斜杠。
- **正文抽取规则**：
  - RSS 条目自带 `content:encoded` / `summary` 且纯文本长度 ≥ 600 字符且不含常见截断特征时，直接经 HTML 清洗转规范 Markdown；
  - 否则经 `SafeHttpClient` 回抓 `canonical_url`，使用 `trafilatura.extract(..., output_format="markdown", include_links=True)` 抽取；抽取为空时回退 `readability-lxml` + `markdownify`；若仍失败则降级保存 Feed 摘要并标记 `raw_metadata.extraction_fallback = true`。
  - 严禁在后端或前端渲染未清洗的原始 HTML `<script>`/`<iframe>`/`on*` 属性。

### 5.3 AI 结构化加工与按需全文双语精翻

1. **单次结构化加工（`enricher.py`）**：
   - 使用全局默认 `LLMProvider.light_model`。
   - **输入预算上限**：标题 + 作者 + 来源 + 正文头部最多 `6,000` 字符（超长文章附末尾 `1,000` 字符），防止长文导致单次加工失控。
   - **严格输出 Schema（Pydantic v2）**：
     ```json
     {
       "detected_language": "en",
       "title_translated": "中文标题译文（若原文已为目标语言则保持原意）",
       "one_liner": "不超过 100 字的一句话核心摘要",
       "key_points": ["要点 1", "要点 2", "要点 3"],
       "suggested_tags": ["AI基础设施", "开源模型"],
       "importance_score": 4
     }
     ```
   - **兼容策略**：优先尝试 `response_format={"type": "json_schema", ...}`，若 OpenAI 兼容端点不支持（返回 400），自动降级为 `response_format={"type": "json_object"}` + 系统提示词内联 JSON Schema；JSON 解析失败最多做 1 次格式修复重试。
   - **用户标签树落地**：加工完成后，遍历该文章关联的活跃订阅用户：
     - 先按规范 `slug`（大小写不敏感）匹配该用户已有 `tags`，命中则写入 `article_tags(origin='ai')`；
     - 未命中且用户 `tag_auto_create_mode == 'auto_flat'` 且该用户 AI 自动标签总数 < 50 时，自动创建扁平标签并关联，确保新用户首日即可在阅读器标签树与情报大屏看到有效分类；若用户设为 `match_only`，则仅在详情页展示可一键采纳的建议标签芯片。
   - **白名单自动全文精翻联动**：加工完毕且 `detected_language` 非目标语言时，检查是否存在有效订阅满足 `subscriptions.auto_translate_full = TRUE`；若有，则选取首位当日未超额的订阅者作为触发者入队 `translate_article_job(..., trigger_mode='whitelist_auto')`。

2. **全文双语精翻（`translator.py`）**：
   - 仅在 `POST /api/v1/articles/{id}/translate`（`on_demand`）或上述白名单命中（`whitelist_auto`）时执行。
   - 先将 `content_markdown` 按 Markdown 顶层块结构切分（保留围栏代码块、表格公式原样不破坏），按每批 `1,500–2,000` 字符并发（上限 3）翻译为带序号的对齐段落数组 `segments_json = [{index, original_md, translated_md}]`，同时拼接生成 `translated_markdown`。
   - 对 `visibility = 'shared'` 文章，一旦翻译完成，其他订阅用户直接命中缓存，零额外 LLM 调用。

3. **Token 审计与双层配额熔断（`quota.py`）**：
   - 每次调用 LLM 前按当前生效实例「配额与审计时区」（优先级：系统管理页保存的数据库配置 `quota_timezone` > `CORANTO_QUOTA_TIMEZONE` > `TZ` > `Asia/Shanghai`，按 DST 安全自然日 `[start_utc, end_utc)` 切日，详见 [实例级配额与审计时区架构说明](architecture-quota-timezone.md)）查询当日累计 `SUM(total_tokens)`：
     - 用户触发任务（私有源加工、按需/白名单精翻、报告生成）：校验 `used_today < user.daily_token_quota`（`0` 表示不限）。
     - 共享源后台自动加工：实时读取 `system_settings` 中的 `shared_daily_token_quota`（未自定义时回退环境变量 `CORANTO_SHARED_DAILY_TOKEN_QUOTA`，默认 `2,000,000`），支持「按日限额 / 不限 / 暂停（0）」三种模式并在 `backend` 与 `worker` 间免重启即时生效，详见 [共享加工日配额架构说明](architecture-shared-quota.md)。
   - 每次调用（含成功、失败、配额拦截）均落库 `llm_usage_logs`，可按用户、模型档位、任务类型与日期在 `/admin` 审计。

### 5.4 报告生成：Direct vs Map-Reduce 分层综合与强制引用溯源

为彻底杜绝长上下文下的**静默截断丢文章**问题，报告引擎采用显式双策略判定：

1. **Token 预算计算**：
   - 采用保守估算（中文约 `1.5 chars/token`、英文约 `3.5 chars/token`，统一用 `tiktoken` `cl100k_base` × `1.15` 安全系数）。
   - 单次输入可用素材预算：`material_budget = min(int(provider.max_context_tokens * 0.55), 32_000)` tokens。
2. **Direct 策略（`synthesis_strategy = 'direct'`）**：
   - 触发条件：选中文章数 `N <= 15` **且**全部文章（每篇取标题 + 摘要 + 精炼正文上限 `2,500` tokens）合计 `<= material_budget`。
   - 直接使用 `reasoning_model` 流式综合输出。
3. **Map-Reduce 分层综合策略（`synthesis_strategy = 'map_reduce'`）**：
   - 触发条件：`N > 15` **或**合计超过 `material_budget`。
   - **Map 阶段（`light_model`，并发上限 4）**：将全部 `N` 篇文章按全局引用号 `[1]..[N]` 切分为每批 8–10 篇；每篇提供全局编号 `[k]`、标题、来源、时间、一句话摘要、核心要点及首段摘录，产出结构化批次提要（强制保留 `[k]` 编号并标注需回查正文的高信号篇目），每完成一批向 SSE 发送 `event: progress`。
   - **Reduce 阶段（`reasoning_model`，流式输出）**：将**全部**批次提要 + 高信号篇目正文摘录 + 模板提示词 + 用户临时要求一次性送入强推理模型，确保所有选中文章均参与最终综合、绝不丢篇，并流式推送 `event: delta`。
4. **强溯源引用校验**：
   - 系统提示词硬性要求：每个关键事实/观点后以 `[k]` 标注出处（`1 <= k <= N`），禁止杜撰不存在编号，禁止合并成不可解析区间（如 `[1-5]`，要求写成 `[1][2]`）。
   - 流式结束后服务端运行正则扫描校验全部 `[k]`，记录越界引用数；前端渲染将合法 `[k]` 转为可键盘聚焦的交互引用按钮，点击弹出 `CitationPopover`（显示原文标题、来源、发布时间、一句话摘要），并提供「查看站内原文」按钮跳转 `/reader?article=<article_id>`（若原文章已删除则展示冻结快照）。

---

## 6. 前端架构与 `docs/frontend-standard/`（v1.0.0）映射

### 6.1 规范接入声明（按 `AI-INSTRUCTIONS.md` 第 3 节）

```text
本次范围：Phase 1 全部前端路由（/setup, /login, /reader, /wall, /sources, /sources/new, /sources/:id/edit, /tags, /reports, /reports/:id, /admin）与共享语义组件库
规则来源与优先级：AGENTS.md（安全/隔离/成本红线） → docs/frontend-standard/FRONTEND-SPEC.md (v1.0) & project-brand.json
组件复用：新建 Coranto 语义 UI 基础层（Button / Input / Textarea / Select / Checkbox / Badge / Card / Table / Dialog / Drawer / Toast / Tooltip / EmptyState / Skeleton），基于 Radix UI + tokens.css，供全站各功能切片统一复用
页面模板：列表（/sources, /tags, /reports 归档, /admin 用户/审计）、列表+详情分栏（/reader）、详情（/reports/:id）、新建/编辑表单（/setup, /login, /sources/new, 模板/Provider 表单）、总览（/wall）
品牌：严格读取 docs/frontend-standard/project-brand.json — 纯文字标识「邸报 Coranto」（中文 16/24 600 + 8px + 英文 14/22 500 同基线），不自造图形 logo，不覆盖任何颜色 token（themeOverrides 为空）
差异与冲突：无冲突。唯一业务扩展说明：阅读器三栏视图在 >=1200px 主内容区内使用内部三列独立滚动（主应用壳与左侧 232px 主导航仍完全固定，body 无滚动条），<1200px 折叠为抽屉/单列，完全符合 FRONTEND-SPEC 第 5 节与第 12 节。
验收计划：每个含 UI 的 Stage 均执行 docs/frontend-standard/validate.py 与真实浏览器 CHECKLIST.md 逐条检查（浅/深主题 × 1440/1024/768/390/320px × 200%/400% 缩放 × 键盘全流程 × 空/加载/错误/权限/长内容状态 × 同数据浅深对照截图）
```

### 6.2 令牌单一真源与 CSS 规则

1. **单一真源**：`frontend/src/styles/tokens.css` 与 `docs/frontend-standard/tokens.css` 保持字节一致（前端 Vite 通过别名直接引用 `docs/frontend-standard/tokens.css`，或由 CI 校验 `cmp -s docs/frontend-standard/tokens.css frontend/src/styles/tokens.css`）。
2. **严禁反模式**：
   - 所有颜色通过 `var(--color-*)` 消费，**严禁**在组件中散落 HEX、随意 `color-mix()` 或 `hsl(var(--color-*))`；
   - 必要控件轮廓（输入框、次按钮、复选框、下拉框、深色实心主/危险按钮外轮廓）必须使用 `var(--color-control-border)` 及其 `-hover`/`-active` 状态，**禁止**拿装饰分割线 `var(--color-border)` 代替；
   - `placeholder` 直接使用不透明 `var(--color-text-muted)`，**禁止**叠加 `opacity`；
   - `disabled` 使用 `var(--color-disabled-bg)` / `var(--color-disabled-fg)` / `var(--color-disabled-border)`，**禁止**整组件 `opacity`；
   - 独立错误与状态说明文字使用 `var(--color-danger-text)` / `var(--color-success-text)` / `var(--color-warning-text)` / `var(--color-info-text)`，禁止在深色模式下直接拿实心填色当正文。
3. **无闪烁主题切换**：
   - `frontend/index.html` `<head>` 内联同步脚本，在首次绘制前读取 `localStorage.getItem('coranto-theme')`（回退 `window.matchMedia('(prefers-color-scheme: dark)')`）并设置 `<html data-theme="light|dark">`。
   - 所有样式统一以 `:root[data-theme="dark"]` 为唯一主题真源，不并存独立 `.dark` 体系。
4. **字号与触控密度**：
   - 桌面正文 `14px/22px`，常规控件高度 `36px`，紧凑操作 `32px`，表格单行最小高度 `40px`；
   - 窄屏（`<768px`）及粗指针（`@media (pointer: coarse)`）：正文与输入框 `16px/24px`，主要交互目标点击区 `>= 44px × 44px`；
   - `12px/18px` 仅用于辅助时间戳或次级元信息，不得用于按钮、字段标签或关键正文；
   - 圆角遵循 `radius-control: 8px`、`radius-badge: 6px`、`radius-card: 12px`；卡片 `shadow-card: none`，弹层 `shadow-overlay`。

### 6.3 固定应用壳与导航结构

- 视口锁定壳布局（按 `FRONTEND-SPEC.md` 第 14.1 节）：
  - `.app-shell`：`height: 100vh; height: 100dvh; display: grid; grid-template-columns: var(--sidebar-w) minmax(0, 1fr); overflow: hidden;`；
  - 左侧固定侧栏 `232px`（`<1200px` 折叠为顶部 `56px` 固定栏 + 可关闭 Radix 抽屉导航）：
    - 顶部固定纯文字字标：`邸报` + `Coranto`；
    - 中部独立滚动主导航（`aria-current="page"` + `selected-bg`/`selected-fg` + 字重变化）：
      1. `阅读器` (`/reader`)
      2. `情报大屏` (`/wall`)
      3. `选材与报告` (`/reports`)
      4. `信息源` (`/sources`)
      5. `标签管理` (`/tags`)
      6. `系统管理` (`/admin`，仅 `Admin` 可见)
    - 底部固定操作区：报告选材篮触发按钮（显示实时数量徽标）、主题切换按钮（浅/深/跟随系统）、当前用户与登出按钮；
  - 首聚焦元素为「跳到主内容」链接（`<a href="#main-content">跳到主内容</a>`），焦点可见时展现；
  - 单一当前位置表达：侧栏当前高亮项 + 页面唯一 `<h1>`（`24px/32px 600`），同级不重复面包屑。

### 6.4 路由与四类标准页面模板映射

| 路由 | 页面名称 | 对应规范模板 | 关键布局与交互约束 |
|---|---|---|---|
| `/setup` | 首次初始化管理员 | 表单模板（`<=800px`） | 居中表单卡片，真实 `<label>` + 必填说明 + 固定底栏提交 |
| `/login` | 登录页 | 表单模板 | 居中登录表单，错误绑定 `aria-invalid` / `aria-describedby`，保留已输入邮箱 |
| `/reader` | 阅读器列表视图（默认首页） | 列表 + 详情分栏 | `>=1200px` 主内容区内三栏独立滚动（左：分组/未读/收藏/标签树 `220px`；中：筛选栏 + 双语标题/摘要/标签/复选框文章流 `380–440px`；右：详情阅读区 `max-width: 800px`，支持原文/译文/双语对照切换、AI 摘要要点、手动调标签、按需全文精翻按钮、加入选材篮按钮）。`768–1199px` 子栏抽屉 + 列表 + 详情抽屉；`<768px` 单列流 + 全屏详情。快捷键 `j`/`k`/`m`/`s`/`b`/`t`/`?` 在焦点位于输入框或弹层内时自动禁用。 |
| `/wall` | 基础情报大屏视图 | 总览模板（第 10.4 节） | 主内容区独立滚动：顶部 4 项**中性指标卡**（含明确时间口径，禁止彩色填满 KPI）；视角切换（按主题标签 / 按信息源分栏卡片墙）；实时新情报流（后台轮询静默刷新，保留旧数据并标注刷新中）；热门标签趋势条（`chart-1..6` 固定序 + 直接文字标签 + 可切换数据表）；信息源健康列表；全屏投屏模式切换；点击任意卡片打开详情抽屉或一键加入选材篮。 |
| `/sources` | 信息源与订阅管理 | 列表模板（第 10.1 节） | 页头（唯一主按钮「新增信息源」+ 次按钮「OPML 导入」「OPML 导出」）→ 搜索与筛选工具栏 → 语义 `<table>`（窄屏转卡片，单行 `min-height: 40px`，健康状态带文字+图标）→ 分页。行内支持编辑、立即抓取、切换「自动全文精翻」白名单、取消订阅（破坏确认弹层）。 |
| `/sources/new` `/sources/:id/edit` | 新建/编辑信息源 | 新建/编辑表单模板（第 10.3 节） | 「固定页头 / 可滚动字段区 (`<=800px`) / 非滚动主列底栏（取消 + 保存）」三行 Grid；RSS 模式支持输入网站 URL 一键自动发现；搜索源模式选择 Provider、关键词、站点限定与周期；私有凭据只写不回显。 |
| `/tags` | 个人标签树管理 | 列表 + 抽屉表单 | 个人层级标签树展示、新建、重命名、调整父级、合并与删除确认。 |
| `/reports` | 选材筛选与报告工作台 | 列表 + 表单组合 | 三页签：「筛选与生成」（多维筛选 AND/OR/排除标签、日期、源、关键词、阅读态 + 持久化选材篮侧栏 + 模板/临时要求表单 + SSE 流式预览与进度条）、「提示词模板」（系统预置只读 + 个人模板 CRUD）、「历史报告归档」（语义表 + 分页）。 |
| `/reports/:id` | 报告详情页 | 详情模板（第 10.2 节） | 报告元信息分组（空值用「—」）、正文渲染（合法 `[n]` 渲染为可聚焦引用按钮，点击弹出溯源并可跳转 `/reader?article=...`）、引用文章冻结快照表、Markdown 导出按钮。 |
| `/admin` | 系统管理（仅 Admin） | 分页签列表/表单 | 页签：用户与日配额（列表+新建/编辑抽屉）、LLM Provider（表单+连通测试，凭据不回显）、Search Provider（表单+连通测试，凭据不回显）、Token 用量审计（统计+表格+分页）。普通 Member 访问显示规范无权限态。 |

---

## 7. 不可回退的安全与稳定性护栏

### 7.1 防 SSRF 统一网关（`app/core/ssrf.py`）

所有外部 HTTP 请求分为两类策略，均由 `SafeHttpClient` 强制执行：

1. **内容抓取类（不可绕过，零例外）** — 覆盖 RSS Feed 拉取、Feed 自动发现、文章正文回抓、搜索结果正文回抓：
   - 仅允许 `http` 与 `https` 协议；禁止 `file://`、`gopher://`、`ftp://`、嵌入式 `userinfo@`；
   - 仅允许标准端口 `80`、`443`（禁止访问 `22`/`2375`/`5432`/`6379` 等内网服务端口）；
   - 强制解析目标主机全部 `A` 与 `AAAA` DNS 记录，对**每一个**返回 IP 逐一校验并拒绝：
     - IPv4：`0.0.0.0/8`、`10.0.0.0/8`、`100.64.0.0/10`（CGNAT）、`127.0.0.0/8`、`169.254.0.0/16`（链路本地/云元数据）、`172.16.0.0/12`、`192.0.0.0/24`、`192.168.0.0/16`、`224.0.0.0/4`、`240.0.0.0/4`；
     - IPv6：`::/128`、`::1/128`、`fc00::/7`、`fe80::/10`、`ff00::/8`、`fd00:ec2::254/128`；
     - IPv4-mapped IPv6（如 `::ffff:127.0.0.1`、`::ffff:169.254.169.254`）：先解包 `.ipv4_mapped` 再执行完整 IPv4 校验；
   - **防 DNS Rebinding（IP 钉扎）**：自定义 `httpcore` / `httpx` AsyncHTTPTransport 直接连接校验通过的真实 IP，并保留原始 `Host` 头与 TLS `sni_hostname` 证书主机名校验；
   - **重定向逐跳复验**：关闭自动跟随（`follow_redirects=False`），手工处理 `301/302/303/307/308`（最多 5 跳），每一跳均重新执行 URL 解析、DNS 解析、IP 封禁与 IP 钉扎；
   - **体积与超时上限**：连接超时 10s、读取超时 20s、总超时 30s、响应体流式读取上限 5 MB（超限中止）。
2. **管理员基础设施 Provider 类（`LLMProvider.base_url`、`SearchProvider.base_url`）**：
   - 无条件永久封禁云元数据与链路本地地址（`169.254.0.0/16`、`fe80::/10`、`fd00:ec2::254/128`）；
   - 默认同样阻断私网/环回地址；仅当部署者在宿主机环境变量显式配置 `CORANTO_PROVIDER_HOST_ALLOWLIST`（逗号分隔主机名，如 `ollama,searxng,host.docker.internal`）时，允许 **Admin** 配置的白名单主机用于自托管本地大模型或 SearXNG（该白名单**永不适用于**内容抓取类请求！）。

### 7.2 凭据加密、只写不回显与日志脱敏

- **加密算法（`app/core/crypto.py`）**：
  - 由环境变量 `CORANTO_SECRET_KEY`（启动强校验 ≥32 字节熵）经 HKDF-SHA256 派生独立 32 字节密钥（`info=b"coranto-credential-aead-v1"`）；
  - 使用 **AES-256-GCM** 加密，每次随机生成 12 字节 `nonce`，附带 AAD 上下文（`f"{table}:{record_id}:{field}"`）防跨记录密文替换；
  - 密文存储格式：`v1:<base64url(nonce || ciphertext || tag)>`，预留 `CORANTO_SECRET_KEY_PREVIOUS` 支持无停机密钥轮换。
- **零回显与脱敏（`app/core/logging.py`）**：
  - 严禁将任何 API Key、Cookie、Authorization Header、Session Token、密码明文输出到 API JSON、前端 DOM、异常栈或日志文件；
  - 全局日志 Filter 与异常序列化器对 `Authorization`、`Cookie`、`Set-Cookie`、`api_key`、`token`、`password` 及 `sk-[A-Za-z0-9_-]{10,}` 模式自动替换为 `[REDACTED]`。

### 7.3 内容安全与防 RCE

- 前端渲染文章 Markdown 与报告 Markdown 一律使用安全 AST 渲染器（如 `react-markdown` 关闭原始 HTML 解析 `skipHtml={true}`，或经严格 DOMPurify 白名单过滤），阻断第三方 Feed 注入 XSS；外链统一附加 `rel="noopener noreferrer"` 并限制协议仅 `http`/`https`。
- Nginx 注入安全响应头：`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: strict-origin-when-cross-origin`、`Content-Security-Policy`（禁止内联任意脚本执行，仅允许显式哈希的主题首屏初始化脚本）。
- Phase 2 预留的 `extractor_specs` 明确采用纯数据声明式 JSON，严禁主进程 `eval`/`exec`。

---

## 8. Docker Compose 部署、CI 与验证命令

### 8.1 Docker Compose 服务拓扑

`docker-compose.yml`（一键自部署）：
- **`postgres`**：`pgvector/pgvector:pg16`，持久化卷 `coranto_pgdata`，健康检查 `pg_isready`。
- **`redis`**：`redis:7-alpine`，开启 AOF 持久化卷 `coranto_redisdata`，健康检查 `redis-cli ping`。
- **`backend`**：FastAPI（Uvicorn），依赖 `postgres`/`redis` healthy，启动执行 `alembic upgrade head` 后监听 `:8000`，健康检查 `GET /api/v1/healthz`。
- **`worker`**：复用 `backend` 镜像，入口为 `arq app.workers.main.WorkerSettings`，处理全部异步抓取、AI 加工与按需精翻任务。
- **`web`**：Nginx 多阶段构建镜像（以仓库根目录 `.` 为 build context 便于直接校验/引用 `docs/frontend-standard/tokens.css`），对外暴露 `${CORANTO_PORT:-8080}:80`，代理 `/api/` 至 `backend:8000`，并对 `/api/v1/reports/.*/stream` 显式关闭缓冲：
  ```nginx
  location ~ ^/api/v1/reports/.+/stream$ {
    proxy_pass http://backend:8000;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_cache off;
    chunked_transfer_encoding on;
    proxy_read_timeout 600s;
  }
  ```

`docker-compose.dev.yml`（本地开发覆盖）：暴露 PostgreSQL/Redis 本地端口、挂载 `backend/app` 开启 `uvicorn --reload` 与 Vite 热更新开发服务器。

### 8.2 `.env.example` 环境变量契约（严禁含真实密钥）

| 变量名 | 默认值/示例 | 说明 |
|---|---|---|
| `CORANTO_ENV` | `production` / `development` | 运行环境 |
| `CORANTO_PORT` | `8080` | 对外 HTTP 端口 |
| `CORANTO_ALLOWED_ORIGINS` | `http://localhost:8080` | CSRF Origin 与 CORS 白名单 |
| `CORANTO_SECRET_KEY` | `change-me-generate-at-least-32-random-bytes` | 主密钥（生产启动强制校验不得使用示例占位值且长度 ≥32） |
| `CORANTO_COOKIE_SECURE` | `false`（HTTPS 部署设 `true`） | Session Cookie Secure 标记 |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `coranto` / `change-me` / `coranto` | PostgreSQL 凭据 |
| `DATABASE_URL` | `postgresql+asyncpg://coranto:change-me@postgres:5432/coranto` | 异步数据库连接串 |
| `REDIS_URL` | `redis://redis:6379/0` | Redis 连接串 |
| `TZ` | `Asia/Shanghai` | 容器默认时区，同时作为实例配额与审计时区的环境变量回退值（仅接受标准 IANA 时区名） |
| `CORANTO_QUOTA_TIMEZONE` | ``（空） | 可选：实例配额与审计时区环境变量覆盖（标准 IANA 时区名；优先级：管理页数据库配置 > `CORANTO_QUOTA_TIMEZONE` > `TZ` > `Asia/Shanghai`，详见 [实例级配额与审计时区架构说明](architecture-quota-timezone.md)） |
| `CORANTO_SHARED_DAILY_TOKEN_QUOTA` | `2000000` | 共享源每日全局加工 Token 默认上限（`0` 表示暂停共享加工；系统管理页保存的数据库配置优先并免重启生效，详见 [共享加工日配额架构说明](architecture-shared-quota.md)） |
| `CORANTO_DEFAULT_USER_DAILY_TOKEN_QUOTA` | `200000` | 新建普通用户默认日 Token 配额 |
| `CORANTO_PROVIDER_HOST_ALLOWLIST` | ``（空） | 可选：允许 Admin 配置的私网自托管 Provider 主机名白名单（如 `ollama,searxng`） |
| `CORANTO_WORKER_MAX_JOBS` | `16` | 单 Worker 并发任务数 |

### 8.3 CI 流水线（`.github/workflows/ci.yml`）

每次 PR 与推送至 `main` 自动执行 3 个并行 Job：
1. **`frontend-standard-check`**：
   - 运行 `python3 docs/frontend-standard/validate.py`（断言 166/166 对比度 + 272/272 结构一致）
   - 校验 `git diff --exit-code docs/frontend-standard/`（防止规范原文件被意外篡改）
   - 若 `frontend/src/styles/tokens.css` 为拷贝件，校验 `cmp -s docs/frontend-standard/tokens.css frontend/src/styles/tokens.css`
2. **`backend-ci`**（挂载 `pgvector/pgvector:pg16` 与 `redis:7` service 容器）：
   - `ruff check backend/` 与 `ruff format --check backend/`
   - `alembic upgrade head`（干净建库迁移校验）
   - `pytest backend/tests -v`（覆盖单元 + 集成 + SSRF + 加密 + 隔离 + AI/报告 Mock 测试）
3. **`frontend-ci`**：
   - `npm ci`
   - `npm run typecheck`（`tsc --noEmit`）
   - `npm run lint`
   - `npm run test`（Vitest）
   - `npm run build`（Vite 生产构建）

### 8.4 本地与自部署验证命令

```bash
# 1. 前端规范机器校验
python3 docs/frontend-standard/validate.py

# 2. Docker Compose 一键启动与健康检查
cp .env.example .env
# 在 .env 中填入随机 CORANTO_SECRET_KEY（>=32 字符）
docker compose up -d --build
curl -fsS http://localhost:8080/api/v1/healthz
curl -fsS http://localhost:8080/api/v1/readyz

# 3. 后端静态检查与测试
cd backend && ruff check . && pytest -v

# 4. 前端类型检查、单测与生产构建
cd frontend && npm run typecheck && npm run test && npm run build
```

---

## 9. Phase 1 垂直切片实施路线与风险清单

### 9.1 有序垂直切片（Stage 1–6）

所有实施切片均按**用户可见的端到端垂直能力**切分，确保每个 Stage 独立开发、独立验证、独立由测试审查验收并 `squash` 合并入 `main` 后再推进下一 Stage：

| Stage | 垂直切片 | 核心交付与用户可见闭环 | 独立验证门槛 |
|---|---|---|---|
| **Stage 1** | 技术架构方案（本单） | `docs/architecture-phase1.md` | 文档完整性核对 + `validate.py` |
| **Stage 2** | 工程底座、多用户认证与管理后台闭环 | Docker Compose、Alembic 核心 Schema + 4 套模板种子、CI、加密/SSRF 底层模块与单测、Auth/Session/RBAC/用户配额 API、前端 `tokens.css` + 语义基础组件库 + 固定 `AppShell` + `/setup` `/login` `/admin`（用户管理） | Docker 一键启动健康；CI 全绿；真实浏览器验证初始化→登录→建 Member→越权拒绝 + `CHECKLIST.md` 浅深/五档视口/键盘验收 |
| **Stage 3** | 信息源接入闭环（RSS/Atom + 网页搜索源 + 正文抽取 + 防 SSRF） | Feed 自动发现、OPML 导入导出、ETag/Last-Modified 增量抓取、正文 Markdown 抽取与去重、SearXNG/Tavily/Brave 可插拔搜索源、ARQ 定时调度与健康状态、`shared`/`private` 隔离；前端 `/sources`、`/sources/new`、`/admin` Search Provider 页签 | SSRF/去重/OPML/私有源隔离单测与集成测试；Mock 源全链路入库验证；真实浏览器 `CHECKLIST.md` 验收 |
| **Stage 4** | 异步 AI 加工管线、个人标签树与阅读器列表视图闭环 | LLM Provider（只写不回显、轻/强路由）、`LLMUsageLog` 与日配额、单次结构化加工、按需点击与源白名单全文双语精翻、个人标签树 CRUD；前端完整 `/reader` 三栏阅读器（原文/译文/双语对照、摘要、打标、按需精翻、快捷键）、`/tags`、`/admin` LLM/审计页签 | Mock OpenAI 验证结构化加工、按需/白名单精翻、配额熔断、凭据不回显；真实浏览器验证 `/reader` 三栏与窄屏、浅深主题、键盘快捷键 |
| **Stage 5** | 基础情报大屏视图闭环 | `/wall/*` 聚合与增量流 API（按标签/来源分栏、实时流、24h/7d 热门标签、源健康、中性指标）；前端 `/wall` 情报大屏（无彩色填满 KPI、`chart-1..6`+文字标签+表切换、静默刷新、详情抽屉、全屏投屏） | 聚合与隔离集成测试；真实浏览器验证 `/wall` 空态/有数据/局部失败、浅深主题、全屏与响应式 |
| **Stage 6** | 多维筛选、跨筛选选材篮与 SSE 溯源模板报告闭环 | 多维组合筛选（标签 AND/OR/排除、日期、源、中英文关键词、阅读态）、持久化选材篮、模板 CRUD、Direct/Map-Reduce 分层综合、SSE 流式生成与取消、`[n]` 引用快照与 Markdown 导出；前端选材篮联动、`/reports` 工作台、`/reports/:id` 引用跳原文；同步更新 `README.md`/`README.en.md` | Direct + Map-Reduce（>15 篇无静默截断）+ SSE + 选材篮隔离集成测试；真实浏览器端到端走通筛选→选材→生成→引用跳转→导出全闭环 |

### 9.2 关键风险与缓解措施

| 风险项 | 潜在影响 | 缓解措施 |
|---|---|---|
| **SSRF 绕过（DNS 重绑定 / IPv4-mapped IPv6 / 重定向跳转内网）** | 泄露宿主机内网服务或云元数据凭据 | `SafeHttpClient` 在底层统一解包 IPv4-mapped IPv6、Socket IP 钉扎、禁止自动跳转并逐跳复验；禁止直接调用 `httpx`/`feedparser.parse(url)`；专用安全测试集强制纳入 CI。 |
| **第三方 OpenAI 兼容端点不支持 `json_schema` 或输出非严格 JSON** | 异步加工管线大面积失败 | 自动降级 `json_object` + 提示词内联 Schema + 1 次格式修复重试；失败隔离在 `article_enrichments.status='failed'`，不阻塞原文阅读，支持单篇重试。 |
| **大规模选材（50–100+ 篇）报告生成耗时或触发代理超时** | SSE 连接中断或上下文超限静默截断 | 超阈值自动切换 Map-Reduce 分层综合；Nginx 关闭 `proxy_buffering` 并设 `proxy_read_timeout 600s`；服务端每 15s 发送 `: ping` 心跳与批次 `progress` 事件，支持主动取消与完成后重连读取。 |
| **自托管 Ollama / SearXNG 位于内网被 SSRF 策略拦截** | 私有化部署无法连本地模型/搜索服务 | 将内容抓取与 Admin 基础设施 Provider 分级治理：云元数据永不放行，部署者可通过 `CORANTO_PROVIDER_HOST_ALLOWLIST` 显式放行内网 Provider 主机，不影响内容抓取强隔离。 |
| **中文关键词检索在标准 PostgreSQL `tsvector` 下召回差** | 筛选中文文章搜不到结果 | 初始化即启用 `pg_trgm`，在 `articles.title`、`article_enrichments.title_translated` 与 `one_liner` 建 GIN Trigram 索引，中英文子串检索开箱即用。 |
| **前端实现偏离 `docs/frontend-standard/`（如 `hsl()` 错用、用 `border` 替代 `control-border`、暗色漏白）** | 验收返工、可访问性不达标 | Stage 2 先沉淀统一语义基础组件库与 `tokens.css` 字节级校验；每个含 UI 的 Stage 强制附带 `CHECKLIST.md` 同数据浅深对照截图证据。 |
