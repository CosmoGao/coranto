# Coranto（邸报）Phase 3 技术架构方案

> **文档状态**：Phase 3（Tier 2 受限沙箱 Playwright 抓取器、跨源语义聚类、自定义大屏与定时自动简报）权威技术设计基线  
> **上游输入**：[`docs/plan.md`](./plan.md)、[`docs/architecture-phase1.md`](./architecture-phase1.md)、[`docs/architecture-phase2.md`](./architecture-phase2.md)、[`AGENTS.md`](../AGENTS.md)、[`docs/frontend-standard/`](./frontend-standard/)（固定 `v1.0.0`，commit `d20328e1f79c3aa3243fc48f25a581136d86719d`）  
> **承接基线**：Phase 2 完成后的 `main` 主干（Alembic head `0006_phase2_wechat_adapter`，提交 `f03e8b4`）  
> **适用规模**：个人与小团队自部署（3–20 人），Docker Compose / Portainer Stack 一键部署  
> **协议**：Apache License 2.0

---

## 1. 范围与 Phase 2 基线对齐

### 1.1 承接的既有工程基线（不可回退）

Phase 3 在 Phase 1（`v0.1.1`）与 Phase 2（`0006_phase2_wechat_adapter`）既成底座上增量演进，必须保持以下全部不变量：

1. **品牌与前端规范**：保留 `docs/frontend-standard/project-brand.json`（纯文字字标「邸报 Coranto」，无未批准图形 logo，零颜色令牌覆盖），`frontend/src/styles/base.css` 直接 `@import` `docs/frontend-standard/tokens.css`，不篡改 `docs/frontend-standard/` 内任何文件，不改动侧栏 6 项一级导航结构（阅读器、情报大屏、选材与报告、信息源、标签管理、系统管理）。
2. **两层数据隔离不变量**：
   - 共享规范层（`visibility = 'shared'`、`owner_user_id IS NULL`、`encrypted_credentials IS NULL`）跨订阅用户复用定时抓取、正文抽取、基础结构化加工、向量嵌入与全文精翻缓存；
   - 用户工作区层（`visibility = 'private'`、`owner_user_id = :uid`）与私有源凭据、订阅、标签、阅读态、事件聚类、大屏布局、定时简报计划、推送通道凭据及历史报告严格按 `user_id` 隔离；所有文章可见性查询继续统一复用 `source_service.article_scope(user_id)` 与 `article_service.visible_articles(user_id)`。
3. **防 SSRF、防 RCE 与凭据只写不回显**：
   - 全部外网抓取、链接导入与 Webhook 推送必须经 DNS 解析校验、IP 封禁（含 IPv4-mapped IPv6 解包）、Socket IP 钉扎与重定向阻断/逐跳复验；
   - 全部密钥与凭据经 `app/core/crypto.py`（HKDF + AES-256-GCM + AAD）加密存库，遵循**只写不回显**并通过 `SecretRedactor` 脱敏；
   - 严禁在主服务进程或沙箱进程中对 AI 生成内容执行 `eval`/`exec`/任意脚本代码。
4. **AI 成本护栏**：全部模型调用（含新增的 Embeddings 向量化与定时报告综合）均经 `LLMClient` + `Quota.reserve/finish` 记入 `llm_usage_logs` 并受用户日配额与共享加工日预算管控；全文双语精翻继续维持默认按需/源级白名单策略；报告综合延续 Direct / Map-Reduce 分层与强制 `[n]` 原文溯源。
5. **数据库线性升级兼容**：严禁修改已合入 `main` 的 `0001`–`0006` 历史迁移；Phase 3 通过 `0007` → `0008` → `0009` → `0010` 线性前向迁移交付，保障从 `0006_phase2_wechat_adapter` 及空库平滑升级。

### 1.2 Phase 3 核心交付范围与非目标（Phase 4 边界）

| 能力域 | Phase 3 交付范围 | 明确不纳入 Phase 3（留待 Phase 4） |
|---|---|---|
| **Tier 2 受限沙箱 Playwright 抓取器** | 独立隔离容器服务 `sandbox`（`ghcr.io/cosmogao/coranto-sandbox`）：无宿主机挂载、无 DB/Redis/LLM 密钥环境变量、非 root `10001:10001`、只读根文件系统、CPU/内存/PID/并发/超时硬限、独立网络 `sandbox_net` 隔离、内嵌本地防 SSRF 正向代理（IP 钉扎 + `--host-resolver-rules`）；纯数据受限 Playwright 渲染与交互计划（`SandboxExtractorSpec`）+ 复用安全声明式提取引擎；整合 `/sources/studio` 渲染嗅探/试跑预览、ARQ `fetch_ai_sandbox` 定时采集、版本回滚与漂移诊断修复；同步 `docker-compose*.yml`、`.github/workflows/ci.yml`（三镜像校验与多架构 GHCR 发布）、`docs/releasing.md` 与双语 README | 在沙箱内直接执行 AI 生成的任意 Python/JS 代码；验证码自动破解/打码平台接入；常驻多浏览器会话池维持登录态 |
| **跨源语义去重与事件聚类聚合** | 在 LLM Provider 配置中启用可选 `embedding_model`（OpenAI 兼容 `/embeddings`，自动适配 `dimensions=1536` 并兼容忽略降级；未配置或服务商不支持时优雅降级不影响主流程）；利用 `articles.embedding vector(1536)` 建 HNSW 余弦索引；异步 `embed_article_job` 纳入 `llm_usage_logs`（`task_type='embed'`、`model_tier='embedding'`）与日配额管控；严格按 `user_id` 隔离的增量事件聚类与跨源近似去重（`event_clusters` / `event_cluster_articles`），在 `/reader`（折叠近似重复 + 关联事件多源报道）与 `/wall`（热点事件聚类组件与多源对比抽屉）展示 | 跨用户的公共全局语义聚类池；向量混合重排搜索 DSL；外部向量数据库（Milvus/Qdrant） |
| **自定义情报大屏布局与投屏模式** | `user_wall_layouts` 按 `user_id` 持久化布局配置；支持 8 类组件（情报概览、分栏卡片墙、事件聚类、实时流、热门标签趋势、源健康状态、指定标签聚焦流、指定信息源聚焦流）增删、显隐、宽度与键盘/指针排序、一键恢复默认；增强全屏投屏模式（清晰层级、投屏顶栏快速切换浅深主题、可配置后台静默刷新与最后同步时间、遵循 `prefers-reduced-motion`） | 团队共享大屏模板与跨账号发布公开免登录大屏链接（Phase 4） |
| **定时自动化报告与多通道推送** | `report_schedules`（日报/周报/Cron + IANA 时区 + 回看窗口组合筛选 + 模板与附加要求 + 空结果跳过）；ARQ Worker 幂等定时生成带 `[n]` 原文溯源的报告并归档至 `reports`；`notification_channels`（飞书机器人 Webhook 含可选 HMAC-SHA256 加签、邮件 SMTP 含防 SSRF 与 IP 钉扎、通用 Webhook 含 HMAC 签名），全凭据 AES-256-GCM 加密只写不回显；`report_deliveries` 推送历史、状态、指数退避重试与手动试跑/重推；测试全部使用本地 Mock Webhook / Mock SMTP | 原生 MCP Server / REST API Key / CLI；飞书 OAuth / OIDC 登录与飞书群机器人双向交互；团队共享源包与共享模板库 |

---

## 2. 系统总体架构增量与目录划分

### 2.1 三镜像与双网络运行拓扑

```mermaid
flowchart TB
  Browser["浏览器客户端\n• /sources/studio (Tier 1 + Tier 2 沙箱)\n• /reader (跨源去重 + 关联事件)\n• /wall (自定义大屏 + 事件聚类 + 增强投屏)\n• /reports (筛选成稿 + 定时简报 + 推送通道)"]

  subgraph InternalNet["Docker 网络: internal (核心应用与数据面)"]
    Web["web (ghcr.io/cosmogao/coranto-web)\nNginx SPA + /api/* 反代 + SSE"]
    API["backend (ghcr.io/cosmogao/coranto-backend)\nFastAPI REST/SSE API\n• clusters / wall layout / schedules / channels"]
    Worker["worker (ghcr.io/cosmogao/coranto-backend)\nARQ Async Worker + Cron\n• fetch_ai_sandbox\n• embed_article + 用户隔离聚类\n• poll_due_report_schedules / deliver_report"]
    PG["postgres (pgvector/pgvector:pg16)\n• articles.embedding (HNSW)\n• event_clusters / user_wall_layouts\n• report_schedules / notification_channels"]
    Redis["redis (redis:7-alpine)\nARQ 队列 · 分布式锁 · 限频"]
  end

  subgraph SandboxNet["Docker 网络: sandbox_net (隔离沙箱控制面)"]
    Sandbox["sandbox (ghcr.io/cosmogao/coranto-sandbox)\n• 非 root 10001:10001 · 只读根FS · 无宿主机卷\n• 零 DB/Redis/LLM 密钥环境变量\n• Playwright Chromium + 本地防 SSRF 正向代理\n• CPU/RAM/PID/并发/超时硬限制"]
  end

  subgraph External["外部网络 (统一出口防 SSRF 校验)"]
    Sites["动态 JS 站点 (仅公网 80/443)"]
    LLM["OpenAI 兼容 Chat + Embeddings API"]
    Push["飞书 Webhook / SMTP 邮件 / 通用 Webhook"]
  end

  Browser --> Web --> API
  API --> PG
  API --> Redis
  Worker --> PG
  Worker --> Redis
  API -.->|"仅内网调用 CORANTO_SANDBOX_URL"| Sandbox
  Worker -.->|"仅内网调用 CORANTO_SANDBOX_URL"| Sandbox
  Sandbox -->|"本地防 SSRF 代理 (IP 钉扎)"| Sites
  API -->|"SafeHttpClient.for_provider"| LLM
  Worker -->|"SafeHttpClient.for_provider"| LLM
  Worker -->|"SafeHttpClient() / SafeSmtpSender"| Push
```

> **双网络纵深隔离说明**：`postgres`、`redis` 与 `web` 仅挂载在 `internal` 网络；`sandbox` 仅挂载在 `sandbox_net` 网络；只有 `backend` 与 `worker` 同时桥接两张网络。即使 Chromium 渲染器遭遇未知 0-day 漏洞，沙箱容器在网络层也完全无法路由至 PostgreSQL 或 Redis，且本地防 SSRF 代理会封禁全部私网/环回/链路本地/云元数据 IP（含 `backend:8000`）。

### 2.2 新增与修改模块目录清单

```text
coranto/
├── sandbox/                                       # Stage 2 新增：独立 Tier 2 Playwright 沙箱服务
│   ├── Dockerfile                                 # python:3.12-slim + Playwright Chromium + non-root 10001
│   ├── pyproject.toml                             # 独立锁定依赖（fastapi/uvicorn/playwright/pydantic/httpx）
│   ├── uv.lock
│   ├── app/
│   │   ├── main.py                                # /healthz、/v1/render（可选 X-Sandbox-Token 鉴权）
│   │   ├── config.py                              # 仅含并发/超时/体积上限与可选内部令牌，零业务密钥
│   │   ├── schemas.py                             # RenderRequest / RenderAction / RenderResponse (extra=forbid)
│   │   ├── egress.py                              # 内嵌本地防 SSRF HTTP/CONNECT 正向代理（DNS 校验 + IP 钉扎）
│   │   └── renderer.py                            # Chromium 生命周期、单次独立 BrowserContext、动作执行、XHR 捕获
│   └── tests/
│       ├── test_egress.py                         # 环回/私网/云元数据/IPv4-mapped IPv6/非80-443/重定向/子请求阻断
│       └── test_renderer.py                       # 动作校验、超时/体积硬限、凭据同源约束与脱敏
├── docker-compose.yml                             # Stage 2：新增 sandbox 服务与 internal/sandbox_net 双网络
├── docker-compose.build.yml                       # Stage 2：新增 sandbox 本地源码构建覆盖
├── docker-compose.dev.yml                         # Stage 2：新增 sandbox 开发构建与环境变量覆盖
├── .env.example                                   # Stage 2 & 5：CORANTO_SANDBOX_*、CORANTO_SMTP_HOST_ALLOWLIST
├── .github/workflows/ci.yml                       # Stage 2：新增 sandbox 单测、三镜像 docker-check 与多架构 publish
├── docs/
│   ├── architecture-phase3.md                     # Stage 1（本文档）
│   └── releasing.md                               # Stage 2：同步三镜像（backend/web/sandbox）发布与核验规范
├── backend/
│   ├── pyproject.toml                             # Stage 3 新增 pgvector>=0.3,<1；Stage 5 新增 croniter>=6,<7、aiosmtplib>=4,<5
│   ├── alembic/versions/
│   │   ├── 0007_phase3_sandbox_scraper.py         # Stage 2：studio tier、job_runs fetch_ai_sandbox
│   │   ├── 0008_phase3_semantic_clusters.py       # Stage 3：articles embedding 状态与 HNSW 索引、event_clusters*、embed 审计
│   │   ├── 0009_phase3_wall_layouts.py            # Stage 4：user_wall_layouts
│   │   └── 0010_phase3_scheduled_reports.py       # Stage 5：notification_channels、report_schedules*、report_deliveries、reports 扩展
│   └── app/
│       ├── core/config.py                         # coranto_sandbox_url、coranto_sandbox_token、coranto_smtp_host_allowlist
│       ├── core/ssrf.py                           # 复用 IP 校验辅助函数（validate_public_address）供 SafeSmtpSender 共用
│       ├── main.py                                # 注册新路由并同步扩展 Cache-Control: no-store 路径前缀
│       ├── models/
│       │   ├── sources.py                         # Article.embedding/embedding_status/embedding_model/embedded_at、Studio.scraper_tier
│       │   ├── clusters.py                        # Stage 3：EventCluster、EventClusterArticle
│       │   ├── wall.py                            # Stage 4：UserWallLayout
│       │   └── schedules.py                       # Stage 5：NotificationChannel、ReportSchedule、ReportScheduleChannel、ReportScheduleRun、ReportDelivery
│       ├── schemas/
│       │   ├── scraper.py                         # SandboxRenderConfig、SandboxAction、SandboxExtractorSpec、StudioCapabilities
│       │   ├── clusters.py                        # ClusterView、ClusterDetail、RelatedArticleView、RelatedResponse
│       │   ├── wall.py                            # WallLayoutConfig、WallWidget、PresentationSettings、WallFeedQuery
│       │   └── schedules.py                       # ChannelCreate/Patch/View、ScheduleCreate/Patch/View、ScheduleRunView、DeliveryView
│       ├── api/v1/
│       │   ├── scraper_studio.py                  # /sources/studio/capabilities、/sessions/{id}/probe-sandbox、支持 sandbox_t2
│       │   ├── clusters.py                        # /clusters、/clusters/{id}
│       │   ├── articles.py                        # /articles（加 dedupe_clusters）、/articles/{id}/related
│       │   ├── wall.py                            # /wall/clusters、/wall/layout (GET/PUT/DELETE)、/wall/feed
│       │   ├── schedules.py                       # /notification-channels*、/report-schedules*、/report-deliveries*
│       │   └── reports.py                         # /reports/{id}/deliveries、/reports/{id}/deliver
│       ├── services/
│       │   ├── ingest/
│       │   │   ├── sandbox_client.py              # Stage 2：与内部 sandbox 服务通信、错误码映射与脱敏
│       │   │   └── sandbox_extractor.py           # Stage 2：SandboxExtractorSpec 校验、渲染编排与 DeclarativeEngine 复用
│       │   ├── ai/
│       │   │   ├── provider.py                    # Stage 3：LLMClient.embed()、probe_embedding()
│       │   │   └── embedder.py                    # Stage 3：规范化文本构造、异步向量化与优雅降级
│       │   ├── clustering_service.py              # Stage 3：按 user_id 强隔离的增量事件聚类、近重折叠与相似文章检索
│       │   ├── wall_layout_service.py             # Stage 4：用户大屏布局读写、校验、失效引用收敛与组件文章流查询
│       │   ├── notify/
│       │   │   ├── base.py                        # Stage 5：NotificationPayload、Notifier 协议与统一脱敏错误映射
│       │   │   ├── feishu.py                      # Stage 5：飞书机器人卡片渲染、HMAC-SHA256 加签与 SafeHttpClient 发送
│       │   │   ├── smtp.py                        # Stage 5：SafeSmtpSender（DNS 校验 + IP 钉扎 + TLS SNI + CRLF 防护）
│       │   │   └── webhook.py                     # Stage 5：通用 Webhook JSON 负载、X-Coranto-Signature 签名与 SafeHttpClient 发送
│       │   └── schedule_service.py                # Stage 5：渠道凭据加密 CRUD、计划调度计算（zoneinfo/croniter）、定时成稿与投递重试
│       └── workers/
│           ├── main.py                            # 注册 embed_article_job、run_scheduled_report_job、deliver_report_job 及新 Cron
│           ├── ai_jobs.py                         # embed_article_job、recover_ai_queue_cron 纳入待嵌入文章恢复
│           └── schedule_jobs.py                   # poll_due_report_schedules_cron、run_scheduled_report_job、deliver_report_job、recover_deliveries_cron
└── frontend/src/
    ├── api/
    │   ├── clusters.ts                            # Stage 3：事件聚类与关联报道类型/Query
    │   ├── wall.ts                                # Stage 3 & 4：扩展聚类、布局与自定义 Feed API
    │   └── schedules.ts                           # Stage 5：定时简报、推送通道与投递历史 API
    ├── features/
    │   ├── scraper/ScraperStudioPage.tsx          # Stage 2：Tier 1 / Tier 2 选择与 SPA 一键切沙箱嗅探
    │   ├── admin/LLMProviders.tsx & LLMUsage.tsx  # Stage 3：可选 Embedding 模型配置与 embed 审计筛选
    │   ├── reader/ReaderPage.tsx & ArticleDetails.tsx # Stage 3：近重折叠开关、事件簇标记、关联多源报道区块
    │   ├── wall/
    │   │   ├── WallPage.tsx & wall.css            # Stage 3 & 4：动态网格渲染、事件聚类卡片、增强全屏投屏顶栏
    │   │   ├── WallClusterPanel.tsx               # Stage 3：事件聚类列表与多源对比抽屉
    │   │   ├── WallCustomFeedPanel.tsx            # Stage 4：自定义标签/信息源聚焦流组件
    │   │   ├── WallLayoutDrawer.tsx               # Stage 4：组件显隐、新增、配置、键盘上下移动/拖拽排序与重置
    │   │   └── usePresentation.ts                 # Stage 4：静默刷新、时钟、快捷键与 reduced-motion 协同
    │   └── reports/
    │       ├── ReportsPage.tsx & ReportDetail.tsx # Stage 5：新增「定时简报」「推送通道」页签及单报告推送历史/重推
    │       ├── ReportSchedules.tsx                # Stage 5：定时简报列表、新建/编辑抽屉、运行历史与立即试跑
    │       └── NotificationChannels.tsx           # Stage 5：飞书/SMTP/Webhook 通道配置（凭据只写不回显）与测试推送
    └── components/layout/AppShell.tsx             # 登出清理全部新增 Query Cache Key
```

---

## 3. Tier 2 受限沙箱 Playwright 抓取器设计

### 3.1 防 RCE 与防 SSRF 纵深安全边界

Tier 2 面对的是高度不可信的第三方动态网页（恶意脚本、恶意跳转、DNS Rebinding、资源炸弹）以及 AI 生成的提取配置，设计遵循**五层纵深隔离**：

| 防线层级 | 强制约束与实现细节 | 防御威胁 |
|---|---|---|
| **1. 零任意代码执行（防 RCE）** | AI 与用户均**不能**提交任意 Python 或 JavaScript 代码；`SandboxExtractorSpec` 是严格 `extra="forbid"` 的纯数据 JSON 规范，仅支持有限白名单浏览器动作（`wait_selector`、`scroll`、`click`、`wait_ms`），禁止 `page.evaluate` 执行外部代码字符串；页面提取全部回到后端 `DeclarativeEngine`（`cssselect` + `_clean_html` + `markdownify`）。 | 杜绝模型提示注入或恶意配置在沙箱/主进程触发 RCE |
| **2. 容器强隔离（零宿主/零密钥）** | `sandbox` 独立容器：`user: "10001:10001"`、`read_only: true`、`cap_drop: ["ALL"]`、`security_opt: ["no-new-privileges:true"]`、`tmpfs: ["/tmp:rw,noexec,nosuid,size=256m", "/dev/shm:rw,nosuid,nodev,size=256m"]`；**严禁挂载任何宿主机卷**；环境变量**严禁**注入 `DATABASE_URL`、`REDIS_URL`、`CORANTO_SECRET_KEY` 或任何 LLM/Search/Push 密钥。 | 即使 Chromium 渲染器失陷，攻击者零数据/零凭据/零宿主机逃逸面 |
| **3. 网络拓扑隔离** | `sandbox` 仅位于 `sandbox_net`（不接入 `internal`），不暴露任何宿主机 `ports`；与 PostgreSQL、Redis 在 Docker 网络层物理隔离；与 `backend`/`worker` 间支持可选内部令牌 `CORANTO_SANDBOX_TOKEN`（`X-Sandbox-Token` 常量时间比对 `hmac.compare_digest`）。 | 阻断横向移动访问数据库/缓存 |
| **4. 浏览器出口强制防 SSRF（`sandbox/app/egress.py`）** | 沙箱进程启动内嵌本地 HTTP/CONNECT 正向代理（监听 `127.0.0.1:<ephemeral_port>`），Chromium 强制携带 `--proxy-server=http://127.0.0.1:<port>`、`--proxy-bypass-list=<-loopback>`、`--host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"`、`--disable-quic`、`--webrtc-ip-handling-policy=disable_non_proxied_udp`。代理对**每一跳主文档请求、HTTP 重定向、XHR/Fetch、iframe、子资源**均执行：<br>① 仅允许 `http`（80）/ `https`（443）；<br>② 阻断 `METADATA_HOSTS` 与非法主机名；<br>③ 单次 DNS 解析并校验**全部**返回 IP（含 IPv4-mapped IPv6 解包）必须为公网全局单播地址（无条件封禁 `127.0.0.0/8`、`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`、`100.64.0.0/10`、`169.254.0.0/16`、`::1`、`fc00::/7`、`fe80::/10`、`fd00:ec2::254/128` 等）；<br>④ 直接向**已校验的钉扎 IP** 建立 TCP 连接（消除 DNS Rebinding TOCTOU）；<br>⑤ Playwright `context.route("**/*")` 额外拦截非 `http`/`https` 协议（`file://`、`chrome://`、`ftp://` 等）与重型媒体资源（`image`/`media`/`font`）。 | 彻底封死初始 URL、302 跳转、JS `fetch()`、WebRTC/QUIC、DNS Rebinding、内网端口扫描与云元数据 SSRF |
| **5. 资源硬限制与请求隔离** | Compose 层施加 `cpus: 1.0`、`mem_limit: 1024m`、`pids_limit: 256`；应用层施加并发信号量 `CORANTO_SANDBOX_MAX_CONCURRENCY`（默认 `2`，队列超时返回 `503 SANDBOX_BUSY`）、单次渲染硬超时上限 `25s`（默认 `15s`）、子请求数上限 `120`、响应 DOM/XHR 体积上限 `5 MiB`；每次请求创建全新 `BrowserContext` 并在 `finally` 销毁；私有 `headers`/`cookies` 仅在严格同源（`origin(req) == origin(entry_url)`）下附加，绝不向跨站资源或跳转透传，且不写入日志或响应体。 | 防内存/CPU/进程耗尽 DoS 与跨用户 Cookie/Storage 串漏 |

### 3.2 `SandboxExtractorSpec` 纯数据规范 Schema

在既有 `ExtractorSpec`（`schema_version: 1`，`mode: "html_list" | "json_api"`）基础上，为 `tier = 'sandbox_t2'` 定义结构化 `SandboxExtractorSpec`（复用完全一致的 `fields`、`url_filters`、`detail_fetch`、`max_items`）：

```json
{
  "schema_version": 1,
  "mode": "playwright_html",
  "entry_url": "https://spa.example.org/news",
  "http": {
    "accept_language": "zh-CN,zh;q=0.9,en;q=0.8"
  },
  "render": {
    "wait_until": "networkidle",
    "wait_for_selector": "main article.card",
    "extra_wait_ms": 800,
    "timeout_ms": 15000,
    "actions": [
      { "type": "scroll", "times": 2, "delay_ms": 600 },
      { "type": "click", "selector": "button.load-more", "wait_after_ms": 1000 }
    ],
    "xhr_url_pattern": null,
    "detail_render": false
  },
  "list_selector": "main article.card",
  "json_items_path": null,
  "fields": {
    "title": { "selector": "h2 a", "attr": "text", "json_path": null, "required": true },
    "link": { "selector": "h2 a", "attr": "href", "json_path": null, "required": true },
    "published_at": { "selector": "time", "attr": "datetime", "json_path": null, "date_format": null },
    "author": null,
    "summary": { "selector": "p.desc", "attr": "text", "json_path": null },
    "content": null
  },
  "url_filters": {
    "same_domain_only": true,
    "include_regex": null,
    "exclude_regex": null
  },
  "detail_fetch": {
    "enabled": true,
    "body_selector": "article.post-body",
    "fallback_trafilatura": true,
    "min_list_body_chars": 600
  },
  "max_items": 20
}
```

关键校验规则：
1. `mode` 支持 `"playwright_html"`（提取沙箱返回的渲染后 DOM HTML，须配 `list_selector`）与 `"playwright_xhr_json"`（提取沙箱捕获的匹配 `xhr_url_pattern` 的 JSON 响应体，须配 `json_items_path` 与防 ReDoS 校验的 `xhr_url_pattern`）。
2. `render.wait_for_selector` 与 `actions[*].selector` 均须通过既有 `declarative._css_steps()` 受限 CSS 子集校验；`actions` 上限 `8` 步；`scroll.times` 上限 `5`；单次 `delay_ms`/`wait_after_ms`/`ms` 上限 `3000`；`extra_wait_ms` 上限 `5000`；`timeout_ms` 区间 `[3000, 25000]`。
3. `detail_render = true` 时，定时采集单轮沙箱渲染详情上限 `10` 篇，Studio 预览上限 `2` 篇（总预算 25s）；默认 `detail_render = false` 时详情页优先走轻量 `SafeHttpClient()` 静态抓取，降低沙箱资源消耗。
4. `max_items` 上限 `30`（默认 `20`）。

### 3.3 与抓取器工作室、定时采集及漂移自愈的整合

1. **按需启用与优雅感知**：
   - `backend/app/core/config.py` 新增 `coranto_sandbox_url: str = ""`（`docker-compose.yml` 默认注入 `http://sandbox:8090`；本地未启动沙箱且未配置时自动视为未启用）、`coranto_sandbox_token: SecretStr | None = None`、`coranto_sandbox_timeout_seconds: int = Field(30, ge=5, le=60)`。
   - 新增 `GET /api/v1/sources/studio/capabilities` 返回 `{"sandbox_enabled": bool, "sandbox_healthy": bool}`（健康探测结果在 Redis/内存缓存 15s 避免高频打沙箱）。
2. **Studio 嗅探与升级路径**：
   - `POST /api/v1/sources/studio/sessions` 增加可选 `tier: Literal["declarative_t1", "sandbox_t2"] = "declarative_t1"`；
   - 当 Tier 1 嗅探识别出 `detected_kind == "js_render_likely"` 时，前端在 warning 提示条中直接提供「切换到 Tier 2 沙箱渲染嗅探」按钮，调用 `POST /api/v1/sources/studio/sessions/{id}/probe-sandbox`，将当前会话切换为 `scraper_tier = 'sandbox_t2'` 并通过沙箱渲染后重新提取 DOM 骨架与捕获的公开 JSON XHR 摘要（经 `SecretRedactor` 脱敏），随后沿用同一套 `generate` → `refine` → `preview` → `save` 工作流。
3. **定时采集与漂移自愈复用**：
   - `source_service.SOURCE_TYPES` 扩展为 `("rss", "search", "ai_declarative", "ai_sandbox", WECHAT_BRIDGE)`，`FETCH_JOB_TYPES` 自动纳入 `"fetch_ai_sandbox"`；
   - `active_spec_query(source_id, tier=...)` 根据 `source.source_type` 自动选择 `declarative_t1` 或 `sandbox_t2`；
   - `drift_service.py`、`SpecVersionsDrawer` 与 `DriftRepairDrawer` 原生支持 `ai_sandbox` 源：监控相同三类漂移信号、支持历史版本一键回滚、支持一键 AI 诊断（调用沙箱实时渲染最新 DOM → 推理模型生成修复版 `SandboxExtractorSpec` → 结构化 Diff → 沙箱试跑预览 → 确认应用写入 `vN+1`）；
   - `FETCH_ERRORS` 与 `wall_service.FETCH_MESSAGES` 补充 `SANDBOX_DISABLED`、`SANDBOX_UNAVAILABLE`、`SANDBOX_BUSY`、`SANDBOX_TIMEOUT`、`SANDBOX_RENDER_FAILED`。

### 3.4 部署、Portainer 兼容与三镜像 CI/发布同步规范

1. **`docker-compose.yml`（Portainer Stack 开箱兼容）**：
   - 顶层定义 `networks: { internal: {}, sandbox_net: {} }`；
   - `postgres`、`redis`、`web` 仅连 `internal`；`backend`、`worker` 同时连 `internal` 与 `sandbox_net`；`sandbox` 仅连 `sandbox_net`；
   - `sandbox` 服务配置：
     - `image: ghcr.io/cosmogao/coranto-sandbox:${CORANTO_VERSION:-latest}`
     - `restart: unless-stopped`、`init: true`（及时回收 Chromium 僵尸子进程）
     - `user: "10001:10001"`、`read_only: true`、`cap_drop: ["ALL"]`、`security_opt: ["no-new-privileges:true"]`
     - `tmpfs: ["/tmp:rw,noexec,nosuid,size=256m", "/dev/shm:rw,nosuid,nodev,size=256m"]`
     - `cpus: 1.0`、`mem_limit: 1024m`、`pids_limit: 256`（标准 Compose 顶层键，兼容 Docker Standalone 与 Portainer Stack 无需 Swarm 模式！）
     - `environment` 仅含 `CORANTO_SANDBOX_TOKEN`、`CORANTO_SANDBOX_MAX_CONCURRENCY`、`TZ`，绝不引入 `<<: *app` 锚点（杜绝业务密钥泄露至沙箱！）；
     - `healthcheck`: HTTP GET `http://127.0.0.1:8090/healthz`；`backend`/`worker` 不强依赖 `sandbox` 健康即可启动。
2. **`docker-compose.build.yml` 与 `docker-compose.dev.yml`**：同步添加 `sandbox` 本地源码构建（`context: ./sandbox`）。
3. **`.github/workflows/ci.yml` 与 `docs/releasing.md`**：
   - 新增 `sandbox-ci`（或并入 `backend-ci` 独立步骤）：运行 `sandbox` 的 `ruff check`、`ruff format --check`、`pytest -v`；
   - `docker-check`：校验三份 Compose 配置；构建 `coranto-backend`、`coranto-web` 与 `coranto-sandbox` 三个镜像；对 `coranto-sandbox` 执行冒烟校验（验证非 root UID `10001`、`buildinfo.json` 权限 `0444`、Chromium 可执行文件存在、以及断言 `docker-compose.yml` 中 `sandbox` 服务不包含任何敏感环境变量或宿主卷挂载）；
   - `publish`：推送 `ghcr.io/cosmogao/coranto-backend`、`ghcr.io/cosmogao/coranto-web`、`ghcr.io/cosmogao/coranto-sandbox` 三个多架构（`linux/amd64,linux/arm64`）镜像并保持统一标签策略（`main`/`sha-<7>` 与 `vX.Y.Z`/`X.Y`/`latest`）；
   - `docs/releasing.md` 同步更新为三镜像清单、digest 固定说明与匿名拉取核验清单。

---

## 4. 跨源语义去重与事件聚类聚合设计

### 4.1 Embeddings 接入、维度兼容与优雅降级

1. **Provider 配置复用与扩展**：
   - 复用 Phase 1 预留的 `llm_providers.embedding_model VARCHAR(128) NULL`；
   - Admin 界面 `/admin?tab=llm-providers` 增加可选字段「向量模型（Embedding）」（留空即关闭向量化与语义聚类，不报错、不影响既有文章采集/摘要/翻译/报告全链路）；
   - `POST /api/v1/admin/llm-providers/{id}/test` 在测试完 Chat 模型后，若配置了 `embedding_model`，额外发起一次轻量单句 `/embeddings` 探测并返回扩展字段 `embedding_status: Literal["not_configured", "ok", "unsupported", "dimension_mismatch", "error"]`（Chat 通过且 Embedding 不支持时，返回明确提示而不破坏基础连通测试）。
2. **`LLMClient.embed()` 与 `vector(1536)` 兼容**：
   - 请求 `POST {base_url}/embeddings`（经 `SafeHttpClient.for_provider(settings)`，`max_redirects = 0`），请求体为 `{"model": embedding_model, "input": text, "dimensions": 1536}`；
   - 若上游返回 HTTP `400` 且拒绝未知参数 `dimensions`，自动无 `dimensions` 重试一次；
   - 校验返回向量为长度恰好 `1536` 的有限浮点数数组并执行 L2 归一化（`vec / ||vec||`）；若上游返回 HTTP `404`/`405`/`501` 或返回维度 `!= 1536`，返回结构化状态 `EMBEDDING_UNSUPPORTED` / `EMBEDDING_DIMENSION_MISMATCH`，将文章 `embedding_status` 置为 `'skipped'`，**不反复重试、不污染向量列、不影响正常阅读**。
3. **Token 审计与日配额**：
   - `llm_usage_logs.task_type` 新增 `'embed'`，`llm_usage_logs.model_tier` 新增 `'embedding'`；
   - `embed_article_job` 调用 `Quota.reserve/finish`：共享源文章计入 `system_shared` 共享加工预算，私有源文章计入 `article.owner_user_id` 个人日配额；
   - 若命中 `QUOTA_EXCEEDED`，记账 `status = 'quota_blocked'` 并将 `articles.embedding_status = 'failed'`，文章本身与摘要保持完整可读。

### 4.2 异步向量化与 `pgvector` 索引设计

1. **触发时机与文本构建（`app/services/ai/embedder.py`）**：
   - 在 `enrich_article_job` 成功提交结构化加工后入队 `embed_article_job(article_id)`（若默认 Provider 未配置 `embedding_model`，跳过入队或迅速标记 `'skipped'`）；
   - 利用结构化加工后的中文统一语义构造嵌入文本（显著提升中英文跨源事件召回率）：
     - `title_translated`（若无则 `title`）+ `\n` + `one_liner` + `\n` + `key_points`（至多 5 条）+ `\n` + `content_text` 首段节选，总长截断至 `1500` 字符（单篇成本极低，约 300–600 tokens）；
   - `recover_ai_queue_cron` 定期恢复 `embedding_status = 'pending'` 或超时的 `'processing'` 记录（仅在默认 Provider 配置了 `embedding_model` 时扫描入队）。
2. **PostgreSQL `pgvector` 索引（迁移 `0008`）**：
   - 依赖引入 `pgvector>=0.3,<1`（使用 `pgvector.sqlalchemy.Vector(1536)` + `asyncpg` 编解码）；
   - `CREATE INDEX idx_articles_embedding_hnsw ON articles USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64) WHERE embedding IS NOT NULL;`
   - `CREATE INDEX idx_articles_embed_window ON articles (visibility, owner_user_id, fetched_at DESC) WHERE embedding IS NOT NULL;`
   - 共享源文章的 `embedding` **全系统只计算一次**，落库在 `articles.embedding`，所有订阅该源的用户复用同一向量，绝不重复消耗 Embedding Token。

### 4.3 严格多用户数据隔离的事件聚类与跨源近重去重

```mermaid
flowchart LR
  A["新文章完成 embedding\n(articles.embedding)"] --> B{"文章可见性?"}
  B -->|"private (owner=User A)"| C["仅针对 User A 执行\ncluster_article_for_user(User A)"]
  B -->|"shared (owner=NULL)"| D["查询该源活跃订阅者\n(3–20 人)"]
  D --> E["逐用户独立执行\ncluster_article_for_user(uid)"]
  C --> F["仅匹配 User A 自身\n近 72h 聚类与可见文章"]
  E --> G["仅匹配 uid 自身\n近 72h 聚类与可见文章"]
  F --> H["写入 event_clusters\n(user_id = User A)"]
  G --> I["写入 event_clusters\n(user_id = uid)"]
```

**多用户零泄露核心不变量**：
1. `event_clusters` 与 `event_cluster_articles` **强制绑定 `user_id NOT NULL`**，不存在跨用户共享聚类记录。
2. 私有源文章（`visibility = 'private', owner_user_id = A`）只触发 `cluster_article_for_user(db, A, article)`；其他任何用户 B 的聚类、质心向量、文章计数与相似文章检索永远不会接触到 A 的私有文章。
3. 读时双重守卫：所有聚类详情与相似文章接口在 `user_id = current_user.id` 过滤之外，**必须**再次内联 `visible_articles(current_user.id)`（即 `article_scope(user.id)`），确保退订或软删除信息源后文章即时不可见。

**增量聚类与近似去重阈值（确定性，零额外 LLM 成本）**：
- **时间窗口**：`CLUSTER_WINDOW_HOURS = 72`（以 `COALESCE(published_at, fetched_at)` 计，同一事件 72 小时内的多源报道归簇）。
- **相似度定义**：余弦相似度 `sim = 1 - (a <=> b)`（`a, b` 均为 L2 归一化向量）。
- **两级阈值**：
  - **跨源近似重复（`NEAR_DUP_THRESHOLD = 0.92`）**：不同信息源（`source_id` 不同）间语义高度一致的转载/通稿，在 `event_cluster_articles` 中标记 `is_near_duplicate = TRUE`；
  - **事件聚类阈值（`CLUSTER_THRESHOLD = 0.80`）**：同一事件的多家媒体报道，归入同一 `event_clusters`；
  - **关联文章检索阈值（`RELATED_THRESHOLD = 0.72`）**：单篇文章详情页按需检索最多 6 篇相似文章。
- **单用户在线增量算法（在用户级咨询锁下执行，避免并发重复建簇）**：
  1. 检索 `user_id` 在 `[article_time - 72h, article_time + 72h]` 内最相近的活跃 `event_clusters`（`1 - (centroid <=> vec) >= 0.80`）。
  2. 命中已有簇：写入 `event_cluster_articles`（`ON CONFLICT (user_id, article_id) DO NOTHING`），增量更新归一化 `centroid`、`article_count`、`source_count`、`max_importance`、`first_seen_at`/`last_seen_at`，并按规则重选主报道 `lead_article_id`（重要度降序 → 是否已有摘要 → 文本长度 → 发布时间升序），将主报道置 `is_primary = TRUE`、其余满足 `sim >= 0.92` 且与主报道不同源（或同源近似副本）的成员置 `is_near_duplicate = TRUE`。
  3. 未命中已有簇：检索该用户 `visible_articles(user_id)` 中近 72h 内未入簇且 `1 - (embedding <=> vec) >= 0.80` 的匹配文章（最多取 5 篇）；仅当找到 ≥ 1 篇匹配文章时才物化创建新 `event_clusters`（保持 `article_count >= 2`，避免单篇孤立文章污染事件簇列表）。
- **阅读器近重折叠（`GET /api/v1/articles?dedupe_clusters=true`）**：
  - 开启时过滤掉满足 `EXISTS (SELECT 1 FROM event_cluster_articles eca WHERE eca.user_id = :uid AND eca.article_id = articles.id AND eca.is_near_duplicate = TRUE AND eca.is_primary = FALSE)` 的非主近重文章；
  - 在返回列表项 `ArticleListItem` 上附带轻量摘要 `cluster: { id, article_count, source_count, collapsed_duplicates } | null`，前端呈现中性徽标（如 `关联 3 家来源` / `已折叠 2 篇重复`），点击详情直接展示全部多源报道。

---

## 5. 自定义情报大屏布局与增强全屏投屏模式设计

### 5.1 `WallLayoutConfig` 配置 Schema 与持久化

在 `user_wall_layouts` 中按 `user_id`（主键）持久化用户专属配置，严格使用 Pydantic `extra="forbid"` 校验：

```json
{
  "schema_version": 1,
  "presentation": {
    "refresh_interval_seconds": 30,
    "show_clock": true,
    "density": "comfortable"
  },
  "widgets": [
    { "id": "w-overview", "type": "overview", "title": null, "span": "full", "visible": true, "config": {} },
    { "id": "w-clusters", "type": "clusters", "title": null, "span": "wide", "visible": true, "config": { "window": "72h", "limit": 6, "multi_source_only": true } },
    { "id": "w-stream", "type": "stream", "title": null, "span": "narrow", "visible": true, "config": { "limit": 6 } },
    { "id": "w-columns", "type": "columns", "title": null, "span": "wide", "visible": true, "config": { "group_by": "tag", "limit_per_col": 6 } },
    { "id": "w-trends", "type": "trends", "title": null, "span": "narrow", "visible": true, "config": { "window": "24h", "view": "chart" } },
    { "id": "w-health", "type": "source_health", "title": null, "span": "narrow", "visible": true, "config": { "limit": 6, "unhealthy_only": false } }
  ]
}
```

支持的 8 类组件及其 `config` 约束：

| `type` | 中文名称 | 合法 `config` 字段 | 数据端点 |
|---|---|---|---|
| `overview` | 情报概览 | `{}` | `GET /api/v1/wall/overview` |
| `columns` | 分栏卡片墙 | `group_by: "tag" \| "source"`, `limit_per_col: 3..12` | `GET /api/v1/wall/columns` |
| `clusters` | 热点事件聚类 | `window: "24h" \| "72h" \| "7d"`, `limit: 3..12`, `multi_source_only: bool` | `GET /api/v1/wall/clusters` |
| `stream` | 实时新情报 | `limit: 4..20` | `GET /api/v1/wall/stream` |
| `trends` | 热门标签趋势 | `window: "24h" \| "7d"`, `view: "chart" \| "table"` | `GET /api/v1/wall/trending-tags` |
| `source_health` | 信息源健康 | `limit: 4..12`, `unhealthy_only: bool` | `GET /api/v1/wall/source-health` |
| `tag_feed` | 指定标签聚焦 | `tag_ids: list[UUID]` (1..10), `tag_mode: "and" \| "or"`, `min_importance: 1..5 \| null`, `limit: 3..12` | `GET /api/v1/wall/feed` |
| `source_feed` | 指定信息源聚焦 | `source_ids: list[UUID]` (1..10), `min_importance: 1..5 \| null`, `limit: 3..12` | `GET /api/v1/wall/feed` |

关键校验与弹性策略：
1. `widgets` 数量范围 `1..12`，`id` 唯一（正则 `^[a-zA-Z0-9_-]{1,48}$`），至少有 1 个 `visible = true` 的组件；`title` 最长 64 字符。
2. 保存 `PUT /api/v1/wall/layout` 时，服务端强校验 `tag_feed.tag_ids` 均归属当前用户、`source_feed.source_ids` 均为当前用户有效订阅源（否则返回 `422` 防止越权探测他人 UUID）。
3. 读取 `GET /api/v1/wall/layout` 时，若用户后续删除了某个标签或退订了某个源，服务端自动剔除失效引用并在组件上标注 `stale_refs_pruned: true`（不抛 500、不破坏页面）。

### 5.2 响应式网格与增强全屏投屏模式

1. **12 栏 CSS 网格映射**：桌面（`>= 1000px`）采用 `grid-template-columns: repeat(12, minmax(0, 1fr))`：`full` 占 `span 12`、`wide` 占 `span 8`、`narrow` 占 `span 4`；`< 1000px` 优雅折叠为单列（`span 12`），绝无整页横滚。
2. **键盘优先的布局自定义（`WallLayoutDrawer`）**：
   - 每个组件条目提供：显隐开关、宽度切换（整行/宽栏/侧栏）、自定义标题/过滤参数编辑、**「上移」「下移」按钮**（带 `aria-live="polite"` 顺序播报与焦点保持，零外部重型拖拽依赖同时兼顾指针拖拽手柄）与移除按钮；
   - 支持「添加组件」（从 8 类组件中选取，可添加多个不同主题的 `tag_feed` 或 `source_feed`）；
   - 底部提供「恢复默认布局」（二次确认 Dialog）与「保存布局」。
3. **增强全屏投屏模式（`data-presenting="true"`）**：
   - 隐藏侧栏与移动顶栏，主内容区释放最大视口宽度（保留 24px 外边距，字体与层级严格消费 `tokens.css` 语义令牌）；
   - 固定精简投屏顶栏：左侧纯文字「邸报 Coranto · 情报大屏」，右侧展示当前时钟（可配置关闭）、静默同步状态（「每 30 秒静默刷新 · 上次同步 HH:MM:SS」，无闪烁动画）、**快捷浅/深主题切换按钮**与「退出投屏」按钮（`Escape` 退出并恢复焦点）；
   - 所有面板 Query 在投屏态下继承 `presentation.refresh_interval_seconds` 作为 `refetchInterval`（`refetchIntervalInBackground: false` 后台页签自动暂停，刷新中保留旧数据不闪白）。

---

## 6. 定时自动化报告与多通道加密推送设计

### 6.1 定时简报计划（`report_schedules`）与幂等执行

1. **计划配置模型**：
   - `schedule_type`: `'daily'`（`schedule_config_json: {"hour": 8, "minute": 30}`）、`'weekly'`（`{"weekdays": [0], "hour": 9, "minute": 0}`，0=周一..6=周日）、`'cron'`（`{"expression": "0 8 * * 1-5"}`，经 `croniter` 强校验合法性且强制相邻两次触发间隔 **≥ 60 分钟**，防止误配 `* * * * *` 刷爆 Token 与邮件）；
   - `timezone`: 严格通过 Python 标准库 `zoneinfo.ZoneInfo(tz)` 校验 IANA 时区名（默认 `'Asia/Shanghai'`），正确处理夏令时切换；
   - `lookback_hours`: 回看窗口（`1..720` 小时，日报默认 `24`，周报默认 `168`）；
   - `filter_config_json`: 复用 `ArticleFilter`（`source_id`、`group_id`、`tag_ids`、`tag_mode`、`exclude_tag_ids`、`min_importance`、`q`、`date_field`）并附加 `dedupe_clusters: bool = True`；
   - `template_id`（系统模板或本人自定义模板）+ `extra_instructions`（可选）+ `max_articles`（`1..200`，运行时受 `settings.coranto_basket_limit` 上限约束）+ `skip_if_empty`（默认 `true`）；
   - 绑定 0 到多个属于本人的推送通道（`report_schedule_channels`）；允许绑定 0 个通道（仅定时生成并归档站内报告）。
2. **定时调度与幂等防重（`workers/schedule_jobs.py`）**：
   - `poll_due_report_schedules_cron`（每分钟 `:30` 秒运行，`unique=True`）：扫描 `is_enabled = TRUE AND next_run_at <= NOW()` 的计划（带 `FOR UPDATE SKIP LOCKED`，每次上限 50 条）；
   - 在事务内以 `(schedule_id, scheduled_for = schedule.next_run_at)` 插入 `report_schedule_runs`（`trigger_mode = 'scheduled'`, `status = 'queued'`，依赖部分唯一索引 `uq_report_schedule_runs_slot` 杜绝重复触发），同时推进 `schedule.next_run_at` 到下一有效未来时间点；提交后入队 `run_scheduled_report_job(run_id)`。
   - `run_scheduled_report_job(run_id)` 执行闭环：
     1. 核验 `User.is_active` 与计划仍存在；
     2. 按 `[scheduled_for - lookback_hours, scheduled_for]` 与 `filter_config_json`（经 `article_service._filtered` + `article_scope(user.id)`）选材，开启 `dedupe_clusters` 时折叠非主跨源近似重复，按 `importance_score DESC, published_at DESC` 截取至多 `max_articles` 篇；
     3. 若命中 0 篇且 `skip_if_empty = True`：标记 `report_schedule_runs.status = 'skipped_empty'` 结束（零 LLM 调用、零推送骚扰）；
     4. 复用 `report_service` + `ai/reporter.py` 共享综合流水线（自动选择 Direct / Map-Reduce、强制 `[n]` 原文溯源校验、冻结 `report_articles` 快照、按用户日配额扣减与审计），将生成的 `Report`（`schedule_id = schedule.id`, `trigger_mode = 'scheduled'`）归档；
     5. 报告完成后，为该计划绑定的所有已启用通道创建 `report_deliveries`（`status = 'pending'`）并入队 `deliver_report_job(delivery_id)`。

### 6.2 多通道加密推送架构与安全防线（`app/services/notify/`）

所有推送通道归属单个用户（`user_id NOT NULL`），全部敏感凭据经 `CredentialCipher`（AES-256-GCM，AAD `notification_channels:{id}:encrypted_credentials`）加密存储，**API 永不回显明文 Webhook URL（含 Token）、加签密钥、自定义敏感请求头或 SMTP 密码**，仅回显 `credential_configured: bool`、`credential_updated_at` 与脱敏后的 `target_hint`（如 `open.feishu.cn/…`、`smtp.example.com:587 → 2 位收件人`、`hooks.example.com/…`）。

| 通道类型 (`channel_type`) | 加密存储凭据 (`encrypted_credentials`) | 非敏配置 (`config_json`) | 发送与安全护栏 |
|---|---|---|---|
| **飞书机器人 Webhook** (`feishu_webhook`) | `webhook_url`（完整地址含 Hook Token）、可选 `signing_secret` | `msg_type: "interactive" \| "post"`（默认 `interactive` 富文本卡片，含标题、摘要正文截断、引用来源列表） | 强制使用零白名单 `SafeHttpClient()`，`max_redirects = 0`；校验 `webhook_url` 为公网 `https://`；若配置 `signing_secret`，按飞书 v2 规范计算 `Base64(HMAC-SHA256(key=f"{ts}\n{secret}", msg=b""))` 并注入 `timestamp`/`sign`；校验响应 JSON `code == 0` 或 `StatusCode == 0`。 |
| **邮件 SMTP** (`email_smtp`) | `username`（可选）、`password`（可选） | `host`、`port`（仅允许 `25`/`465`/`587`/`2525`）、`security: "starttls" \| "ssl" \| "none"`、`from_address`、`to_addresses`（1..10 个校验邮箱）、`subject_prefix` | 使用专用 `SafeSmtpSender`（基于 `aiosmtplib`）：<br>① 严格校验 `from_address`/`to_addresses`/`subject_prefix` 无 `\r`/`\n` 防邮件头注入；<br>② 复用 `ssrf.py` DNS 解析与 IP 封禁逻辑（默认零白名单纯公网；可选运维环境变量 `CORANTO_SMTP_HOST_ALLOWLIST` 默认空，云元数据与链路本地无条件封禁）；<br>③ 通过已校验钉扎 IP 建立连接并显式校验 TLS `server_hostname = host`（SNI 与证书主机名验证）；<br>④ 发送 `multipart/alternative`（纯文本 Markdown + `markdown-it-py` 安全转义 HTML，禁用原始 HTML 注入）。 |
| **通用 Webhook** (`generic_webhook`) | `webhook_url`、可选 `signing_secret`、可选 `headers`（过滤 `TRANSPORT_HEADERS`） | `custom_header_names: list[str]`（仅存脱敏键名供前端展示） | 强制使用零白名单 `SafeHttpClient()`，`max_redirects = 0`；JSON 负载固定结构 `{event, timestamp, report: {id, title, schedule_name, created_at, article_count, content_markdown, citations}}`；配置 `signing_secret` 时附加 `X-Coranto-Timestamp` 与 `X-Coranto-Signature: sha256=<hex(HMAC-SHA256(secret, f"{ts}.{raw_body}"))>`。 |

### 6.3 推送历史、失败重试与测试约束

- **重试策略（`deliver_report_job`）**：
  - 单次推送超时 `20s`，最大自动尝试 `3` 次（退避延迟 `30s` → `120s` → `300s`）；
  - 对 `SSRF_BLOCKED`、`CREDENTIAL_UNAVAILABLE`、`CHANNEL_DISABLED` 或明确配置错误（HTTP `400`/`401`/`403`/`404`、SMTP `5xx` 永久拒绝）不盲目重试，立即标为 `failed`；对网络超时/HTTP `429`/`5xx`/SMTP `4xx` 瞬时错误自动指数退避重试；
  - 所有落库的 `error_summary` 与日志均经 `SecretRedactor` 脱敏，绝不记录 Webhook URL、签名密钥、SMTP 密码或上游回显正文；
  - 支持用户手动操作：`POST /api/v1/notification-channels/{id}/test`（限频：每分钟最多 5 次）、`POST /api/v1/report-schedules/{id}/run-now`（限频：每分钟最多 2 次）、`POST /api/v1/report-deliveries/{id}/retry`（失败记录一键重推）、`POST /api/v1/reports/{id}/deliver`（任意历史报告按选定通道即时推送）。
- **纯本地 Mock / Fixture 测试约束**：全部单测、集成测试与浏览器 E2E 测试严格使用本地 Mock HTTP Webhook Server 与本地 Mock asyncio SMTP Server，严禁配置或提交任何真实飞书 Webhook、SMTP 账号密码或外网推送请求。

---

## 7. PostgreSQL 增量 Schema 与线性 Alembic 迁移链

### 7.1 线性迁移链规划（承接 `0006_phase2_wechat_adapter`）

严禁修改 `0001`–`0006` 历史迁移；涉及修改历史列 CHECK 约束（`job_runs.job_type`、`llm_usage_logs.task_type`、`llm_usage_logs.model_tier`）一律沿用 `0004`–`0006` 通过 `pg_constraint` 动态查删后重建稳定命名约束的模式。

| 迁移版本 | `down_revision` | 所属 Stage | 核心变更内容 |
|---|---|---|---|
| `0007_phase3_sandbox_scraper` | `0006_phase2_wechat_adapter` | Stage 2 | `scraper_studio_sessions` 新增 `scraper_tier`（`declarative_t1`/`sandbox_t2`）；`job_runs.job_type` 新增 `fetch_ai_sandbox`（`sources.source_type='ai_sandbox'` 与 `extractor_specs.tier='sandbox_t2'` 已在 `0001` 预留） |
| `0008_phase3_semantic_clusters` | `0007_phase3_sandbox_scraper` | Stage 3 | `articles` 新增 `embedding_status`/`embedding_model`/`embedded_at` 及 HNSW 余弦索引、时间窗口隔离索引；新建 `event_clusters` 与 `event_cluster_articles`；`job_runs.job_type` 新增 `embed_article`；`llm_usage_logs.task_type` 新增 `embed`、`model_tier` 新增 `embedding` |
| `0009_phase3_wall_layouts` | `0008_phase3_semantic_clusters` | Stage 4 | 新建 `user_wall_layouts`（按 `user_id` 主键持久化大屏布局与投屏配置） |
| `0010_phase3_scheduled_reports` | `0009_phase3_wall_layouts` | Stage 5 | 新建 `notification_channels`、`report_schedules`、`report_schedule_channels`、`report_schedule_runs`、`report_deliveries`；`reports` 新增 `schedule_id`、`trigger_mode`；`job_runs.job_type` 新增 `run_scheduled_report`、`deliver_report` |

### 7.2 新增与扩展表结构明细

#### 1. `scraper_studio_sessions` 扩展（`0007`）
- 新增 `scraper_tier VARCHAR(24) NOT NULL DEFAULT 'declarative_t1' CHECK (scraper_tier IN ('declarative_t1', 'sandbox_t2'))`。

#### 2. `articles` 扩展与事件聚类表（`0008`）
- `articles` 新增列：
  - `embedding_status VARCHAR(16) NOT NULL DEFAULT 'pending' CHECK (embedding_status IN ('pending','processing','completed','skipped','failed'))`
  - `embedding_model VARCHAR(128) NULL`
  - `embedded_at TIMESTAMPTZ NULL`
- `articles` 新增索引：
  - `CREATE INDEX idx_articles_embedding_hnsw ON articles USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64) WHERE embedding IS NOT NULL;`
  - `CREATE INDEX idx_articles_embed_window ON articles (visibility, owner_user_id, fetched_at DESC) WHERE embedding IS NOT NULL;`
  - `CREATE INDEX idx_articles_embed_pending ON articles (embedding_status, fetched_at) WHERE embedding_status IN ('pending', 'processing');`
- **`event_clusters`**（按 `user_id` 强隔离）：

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `id` | `UUID PRIMARY KEY` | 事件簇 ID（UUIDv7） |
| `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 归属用户（绝不跨用户） |
| `centroid` | `VECTOR(1536) NOT NULL` | L2 归一化质心向量 |
| `title` | `VARCHAR(1024) NOT NULL` | 主报道标题（优先译文） |
| `summary` | `TEXT NULL` | 主报道一句话摘要 |
| `lead_article_id` | `UUID NULL REFERENCES articles(id) ON DELETE SET NULL` | 主报道文章 ID |
| `article_count` | `INT NOT NULL DEFAULT 1 CHECK (article_count >= 1)` | 簇内文章数 |
| `source_count` | `INT NOT NULL DEFAULT 1 CHECK (source_count >= 1)` | 簇内独立信息源数 |
| `max_importance` | `SMALLINT NULL CHECK (max_importance BETWEEN 1 AND 5)` | 最高重要度 |
| `first_seen_at` / `last_seen_at` | `TIMESTAMPTZ NOT NULL` | 事件最早/最新报道时间 |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT now()` | 时间戳 |

  - 索引：`idx_event_clusters_user_recent (user_id, last_seen_at DESC, id DESC)`、`idx_event_clusters_user_multi (user_id, source_count DESC, last_seen_at DESC) WHERE article_count >= 2`。
- **`event_cluster_articles`**：

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `cluster_id` | `UUID NOT NULL REFERENCES event_clusters(id) ON DELETE CASCADE` | 所属事件簇 |
| `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 冗余归属用户（与 `UNIQUE (user_id, article_id)` 配合保证单用户一文一簇） |
| `article_id` | `UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE` | 成员文章 |
| `similarity` | `REAL NOT NULL CHECK (similarity >= 0.0 AND similarity <= 1.0)` | 与质心/主报道余弦相似度 |
| `is_near_duplicate` | `BOOLEAN NOT NULL DEFAULT FALSE` | 是否跨源近似重复（`>= 0.92`） |
| `is_primary` | `BOOLEAN NOT NULL DEFAULT FALSE` | 是否簇内主展示报道 |
| `added_at` | `TIMESTAMPTZ NOT NULL DEFAULT now()` | 入簇时间 |

  - 约束与索引：`PRIMARY KEY (cluster_id, article_id)`、`UNIQUE (user_id, article_id)`、`idx_event_cluster_articles_dedupe (user_id, article_id) WHERE is_near_duplicate AND NOT is_primary`。

#### 3. `user_wall_layouts`（`0009`）

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `user_id` | `UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE` | 所属用户 |
| `schema_version` | `INT NOT NULL DEFAULT 1 CHECK (schema_version >= 1)` | 配置版本 |
| `config_json` | `JSONB NOT NULL` | `WallLayoutConfig` 持久化配置 |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT now()` | 时间戳 |

#### 4. 定时报告与多通道推送表（`0010`）

- **`notification_channels`**：

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `id` | `UUID PRIMARY KEY` | 通道 ID |
| `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 归属用户（强隔离） |
| `name` | `VARCHAR(128) NOT NULL` | 通道名称（同用户内唯一：`UNIQUE (user_id, name)`） |
| `channel_type` | `VARCHAR(24) NOT NULL CHECK (channel_type IN ('feishu_webhook','email_smtp','generic_webhook'))` | 通道类型 |
| `target_hint` | `VARCHAR(255) NOT NULL DEFAULT ''` | 脱敏目标摘要（永不含密钥/Hook Token） |
| `config_json` | `JSONB NOT NULL DEFAULT '{}'` | 非敏配置（SMTP 主机/端口/收件人、飞书消息格式、脱敏头名等） |
| `encrypted_credentials` | `TEXT NULL` | AES-256-GCM 密文（Webhook URL、加签密钥、SMTP 账密、自定义头） |
| `credential_updated_at` | `TIMESTAMPTZ NULL` | 凭据更新时间 |
| `is_enabled` | `BOOLEAN NOT NULL DEFAULT TRUE` | 启用状态 |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT now()` | 时间戳 |

- **`report_schedules`**：

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `id` | `UUID PRIMARY KEY` | 计划 ID |
| `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 归属用户 |
| `name` | `VARCHAR(128) NOT NULL` | 计划名称 |
| `is_enabled` | `BOOLEAN NOT NULL DEFAULT TRUE` | 是否启用 |
| `schedule_type` | `VARCHAR(16) NOT NULL CHECK (schedule_type IN ('daily','weekly','cron'))` | 调度类型 |
| `schedule_config_json` | `JSONB NOT NULL` | 时间/星期/Cron 表达式 |
| `timezone` | `VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai'` | IANA 时区 |
| `lookback_hours` | `INT NOT NULL DEFAULT 24 CHECK (lookback_hours BETWEEN 1 AND 720)` | 回看窗口（小时） |
| `filter_config_json` | `JSONB NOT NULL DEFAULT '{}'` | 文章筛选条件与 `dedupe_clusters` |
| `max_articles` | `INT NOT NULL DEFAULT 30 CHECK (max_articles BETWEEN 1 AND 200)` | 单次成稿最大篇数 |
| `skip_if_empty` | `BOOLEAN NOT NULL DEFAULT TRUE` | 无匹配文章时跳过成稿与推送 |
| `template_id` | `UUID NULL REFERENCES report_templates(id) ON DELETE SET NULL` | 关联报告模板 |
| `extra_instructions` | `TEXT NULL` | 附加要求 |
| `last_run_at` / `next_run_at` | `TIMESTAMPTZ NULL` | 上次运行 / 下次到期 UTC 时间 |
| `last_run_status` | `VARCHAR(24) NULL` | 最近一次执行结果摘要 |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT now()` | 时间戳 |

  - 索引：`idx_report_schedules_due (next_run_at) WHERE is_enabled AND next_run_at IS NOT NULL`、`idx_report_schedules_user (user_id, created_at DESC)`。

- **`report_schedule_channels`**：`PRIMARY KEY (schedule_id, channel_id)`（外键 `ON DELETE CASCADE`）。
- **`report_schedule_runs`**：`id`, `schedule_id` (`ON DELETE CASCADE`), `user_id` (`ON DELETE CASCADE`), `trigger_mode` (`'scheduled' | 'manual'`), `scheduled_for TIMESTAMPTZ NOT NULL`, `status` (`'queued' | 'running' | 'succeeded' | 'skipped_empty' | 'failed'`), `report_id` (`REFERENCES reports(id) ON DELETE SET NULL`), `matched_articles INT NOT NULL DEFAULT 0`, `error_code`, `error_summary`, `started_at`, `finished_at`, `created_at`。
  - 幂等索引：`CREATE UNIQUE INDEX uq_report_schedule_runs_slot ON report_schedule_runs (schedule_id, scheduled_for) WHERE trigger_mode = 'scheduled';`
- **`report_deliveries`**：`id`, `user_id` (`ON DELETE CASCADE`), `schedule_run_id` (`REFERENCES report_schedule_runs(id) ON DELETE SET NULL`), `report_id` (`NOT NULL REFERENCES reports(id) ON DELETE CASCADE`), `channel_id` (`REFERENCES notification_channels(id) ON DELETE SET NULL`), `channel_name_snapshot VARCHAR(128) NOT NULL`, `channel_type VARCHAR(24) NOT NULL`, `status` (`'pending' | 'sending' | 'succeeded' | 'failed'`), `attempt INT NOT NULL DEFAULT 0`, `max_attempts INT NOT NULL DEFAULT 3`, `next_retry_at TIMESTAMPTZ NULL`, `http_status INT NULL`, `error_code`, `error_summary`, `sent_at`, `created_at`, `updated_at`。
  - 索引：`idx_report_deliveries_report (report_id, created_at DESC)`、`idx_report_deliveries_user (user_id, created_at DESC)`、`idx_report_deliveries_retry (next_retry_at) WHERE status = 'pending' AND next_retry_at IS NOT NULL`。
- **`reports` 扩展**：新增 `schedule_id UUID NULL REFERENCES report_schedules(id) ON DELETE SET NULL`、`trigger_mode VARCHAR(16) NOT NULL DEFAULT 'manual' CHECK (trigger_mode IN ('manual','scheduled','schedule_manual'))`。

---

## 8. REST API 契约与既有端点扩展

沿用既有 `/api/v1` 前缀、HttpOnly Session Cookie、变更请求 CSRF `Origin` 校验与统一错误信封；`backend/app/main.py` 同步将 `/api/v1/clusters`、`/api/v1/notification-channels`、`/api/v1/report-schedules`、`/api/v1/report-deliveries` 加入 `Cache-Control: no-store` 列表。

### 8.1 Tier 2 沙箱抓取器（Stage 2）

| 方法与路径 | 权限 | 说明 |
|---|---|---|
| `GET /api/v1/sources/studio/capabilities` | 已登录 | 返回 `{"sandbox_enabled": bool, "sandbox_healthy": bool}` |
| `POST /api/v1/sources/studio/sessions` | 已登录 | 扩展支持 `tier: "declarative_t1" \| "sandbox_t2"` |
| `POST /api/v1/sources/studio/sessions/{id}/probe-sandbox` | 会话归属用户 | 将草稿会话升级为 `sandbox_t2` 并经隔离沙箱渲染嗅探 |
| *(复用)* `generate` / `refine` / `preview` / `save` / `extractor-specs` / `rollback` / `drift/*` | 同既有规则 | 自动按 `scraper_tier` / `source_type = 'ai_sandbox'` 处理 `SandboxExtractorSpec` |

### 8.2 跨源语义去重与事件聚类（Stage 3）

| 方法与路径 | 权限 | 说明 |
|---|---|---|
| `GET /api/v1/articles` | 已登录（隔离） | 新增查询参数 `dedupe_clusters: bool = False`；返回项新增轻量 `cluster` 摘要 |
| `GET /api/v1/articles/{id}/related` | 文章可见用户 | 返回 `{"embedding_available": bool, "cluster": ClusterSummary \| null, "items": list[RelatedArticleView]}`（严格隔离在 `visible_articles(user.id)` 内） |
| `GET /api/v1/clusters` | 已登录（仅本人） | 列出当前用户的事件聚类（`window=24h\|72h\|7d`、`multi_source_only=true\|false`、`page`/`page_size`） |
| `GET /api/v1/clusters/{id}` | 簇归属用户 | 返回事件簇详情与按 `visible_articles(user.id)` 二次过滤的成员文章列表 |
| `GET /api/v1/wall/clusters` | 已登录（仅本人） | 大屏事件聚类组件专用轻量端点（支持 `window`、`limit`、`multi_source_only`） |
| `POST /api/v1/admin/llm-providers/{id}/test` | 仅 Admin | 扩展返回 `embedding_status` 与 `embedding_latency_ms`（未配置时为 `not_configured`） |
| `GET /api/v1/admin/llm-usage` | 仅 Admin | `task_type` 新增 `embed`，`model_tier` 新增 `embedding` |

### 8.3 自定义情报大屏布局（Stage 4）

| 方法与路径 | 权限 | 说明 |
|---|---|---|
| `GET /api/v1/wall/layout` | 已登录（仅本人） | 读取当前用户持久化的 `WallLayoutConfig`（无记录时返回默认布局、`is_default: true`；自动剔除失效标签/源引用） |
| `PUT /api/v1/wall/layout` | 已登录（仅本人） | 校验并持久化当前用户的 `WallLayoutConfig`（含引用标签/源所有权与可见性校验） |
| `DELETE /api/v1/wall/layout` | 已登录（仅本人） | 重置为默认布局并返回默认 `WallLayoutView` |
| `GET /api/v1/wall/feed` | 已登录（隔离） | 供 `tag_feed` / `source_feed` 自定义组件使用（参数 `tag_ids`、`tag_mode`、`source_ids`、`min_importance`、`limit`） |

### 8.4 定时自动化报告与多通道推送（Stage 5）

| 方法与路径 | 权限 | 说明 |
|---|---|---|
| `GET/POST /api/v1/notification-channels` | 已登录（仅本人） | 列出 / 创建推送通道（`feishu_webhook` / `email_smtp` / `generic_webhook`，凭据只写不回显） |
| `GET/PATCH/DELETE /api/v1/notification-channels/{id}` | 通道归属用户 | 查看 / 更新（支持留空保留凭据或替换）/ 删除通道 |
| `POST /api/v1/notification-channels/{id}/test` | 通道归属用户 | 发送测试消息（Redis 限频，经 `SafeHttpClient` / `SafeSmtpSender` 校验） |
| `GET/POST /api/v1/report-schedules` | 已登录（仅本人） | 列出 / 创建定时简报计划（校验时区、Cron 最小间隔 ≥ 60m、模板与通道归属） |
| `GET/PATCH/DELETE /api/v1/report-schedules/{id}` | 计划归属用户 | 查看 / 更新（自动重算 `next_run_at`）/ 删除计划 |
| `POST /api/v1/report-schedules/{id}/run-now` | 计划归属用户 | 立即触发一次异步试跑（Redis 限频，返回 `202 ScheduleRunView`） |
| `GET /api/v1/report-schedules/{id}/runs` | 计划归属用户 | 查询计划最近运行历史及关联报告/推送状态汇总 |
| `GET /api/v1/report-deliveries` | 已登录（仅本人） | 分页查询个人推送历史（支持按 `report_id`、`schedule_id`、`channel_id`、`status` 筛选） |
| `POST /api/v1/report-deliveries/{id}/retry` | 投递归属用户 | 对 `failed` 推送记录重新入队投递（`202 DeliveryView`） |
| `POST /api/v1/reports/{id}/deliver` | 报告归属用户 | 将指定已完成报告手动推送至本人选定的已启用通道列表（`202 list[DeliveryView]`） |

---

## 9. 前端架构与 `docs/frontend-standard/`（v1.0.0）映射

### 9.1 规范接入声明（按 `AI-INSTRUCTIONS.md` 第 3 节）

```text
本次范围：既有路由增量与组件扩展（/sources/studio, /sources, /reader, /wall, /reports, /reports/:id, /admin），不新增侧栏一级导航项
规则来源与优先级：AGENTS.md（防 SSRF / 防 RCE / 凭据零回显 / 多用户隔离 / AI 成本护栏） → docs/frontend-standard/FRONTEND-SPEC.md (v1.0) & project-brand.json
组件复用：优先复用既有 src/components/ui/（Button / Input / Textarea / Select / Checkbox / Badge / Card / Table / Dialog / Drawer / Toast / EmptyState / Skeleton / FormError）、Radix Tabs / Dialog 及 Wall/Reader/Sources 域组件；浅深双主题统一消费 tokens.css 语义变量
页面模板：三行固定底栏表单（/sources/studio Tier 2）、三栏阅读器与详情区块（/reader 跨源去重与关联报道）、可定制总览与投屏模式（/wall 布局抽屉与增强全屏投屏）、管理/报告分页签列表 + 抽屉（/admin Embedding 配置、/reports 定时简报与推送通道）
品牌：严格保留 docs/frontend-standard/project-brand.json（纯文字「邸报 Coranto」），零颜色令牌覆盖，不改侧栏 6 项结构
差异与冲突：无冲突。/wall 大屏布局排序默认以键盘可达的「上移/下移」按钮作为一等交互，指针拖拽为渐进增强；投屏模式隐藏侧栏与顶栏并保持 tokens.css 浅深主题、清晰层级与 prefers-reduced-motion 约束
验收计划：每个含 UI 的 Stage（Stage 2/3/4/5）均执行 python3 docs/frontend-standard/validate.py、git diff --exit-code -- docs/frontend-standard/、前端 typecheck/lint/test/build 及真实浏览器 CHECKLIST.md（浅/深主题 × 1440×900 / 1024×768 / 768×1024 / 390×844 / 320px × 200%/400% 缩放 × 键盘无障碍 × 同数据浅深对照截图）
```

### 9.2 关键界面与缓存隔离约束

1. **登出清理 Query Cache（`AppShell.tsx`）**：退出登录时同步清理 `["clusters"]`、`["wall-layout"]`、`["report-schedules"]`、`["notification-channels"]`、`["report-deliveries"]`，杜绝同浏览器切换账号残留私有大屏布局或推送通道状态。
2. **凭据只写不回显（`NotificationChannels.tsx` & `LLMProviders.tsx`）**：Webhook URL、加签密钥、自定义请求头、SMTP 密码一律使用 `type="password" autoComplete="new-password"`；编辑态留空保留旧凭据，显式勾选「清空凭据」方可清除；列表仅展示 `target_hint` 与 `凭据已配置` 徽标。
3. **无障碍与密度约束**：
   - `/reports` 页签栏（Radix `Tabs.Root`）新增「定时简报」「推送通道」，支持方向键/`Home`/`End` 切换，窄屏自动换行无整页横滚；
   - `/wall` 仅保留一个页级主要操作组（「自定义布局」「全屏投屏」均为 `secondary`，保存布局按钮留在 `WallLayoutDrawer` 固定底栏），避免页头出现多个实心主按钮；
   - 状态徽标（聚类多源数、投递成功/重试中/失败、沙箱模式）均带语义图标 + 明确中文文字，不靠颜色单通道传意；桌面正文 14/22px，窄屏/触控主要交互 ≥ 44×44px。

---

## 10. 安全、测试矩阵、垂直切片路线与风险清单

### 10.1 不可回退安全与 Mock 测试矩阵（CI 必过）

1. **Tier 2 沙箱防 RCE & 防 SSRF**：
   - 单元测试验证 `sandbox/app/egress.py` 阻断 `127.0.0.1`、`10.0.0.1`、`172.16.0.1`、`192.168.1.1`、`169.254.169.254`、`[::1]`、`[::ffff:127.0.0.1]`、`metadata.google.internal`、非 `80`/`443` 端口、公网 → 私网 `302` 跳转及页面内 JS `fetch()` 私网子请求；
   - 验证 `SandboxExtractorSpec` 拒绝任意未声明字段、非法选择器、超限动作次数/等待时间与 ReDoS 正则；
   - CI `docker-check` 静态核对 `docker-compose.yml` 中 `sandbox` 满足非 root、只读根文件系统、零宿主机卷、零 DB/Redis/LLM 敏感环境变量与独立 `sandbox_net` 网络。
2. **多用户隔离与语义聚类隐私**：
   - 集成测试构造 User A（订阅私有源 P + 共享源 S）与 User B（仅订阅共享源 S）：即使 P 与 S 文章语义向量完全相同（`sim = 1.0`），User B 的 `/clusters`、`/wall/clusters`、`/articles?dedupe_clusters=true` 与 `/articles/{s_id}/related` 均**绝对不包含** P 的 ID、标题、来源或文章计数增量；
   - 验证 `embedding_model` 为空、上游返回 `404`/`501`、维度非 `1536` 与配额耗尽（`429`）时全链路优雅降级，不影响既有阅读器、摘要与报告流程；
   - 验证 `embed` 记入 `llm_usage_logs` 并正确计入共享/个人配额。
3. **自定义大屏隔离与健壮性**：
   - User A 与 User B 大屏布局互不干扰；保存含他人标签/未订阅源的 `tag_feed`/`source_feed` 返回 `422`；删除标签或退订源后 `GET /wall/layout` 自动收敛不报错。
4. **定时报告与多通道推送防 SSRF & 零回显**：
   - 全部使用本地 Mock HTTP Webhook Server 与本地 Mock asyncio SMTP Server；
   - 飞书 Webhook 与通用 Webhook 拒绝环回/私网/链路本地/云元数据与重定向；飞书加签 `sign` 与通用 Webhook `X-Coranto-Signature` 经确定性验签测试；
   - SMTP 校验 `SafeSmtpSender` 阻断私网/环回/云元数据、防 `\r\n` 邮件头注入与 IP 钉扎连接；
   - 所有通道/计划/投递接口与错误摘要零明文凭据回显；同 `(schedule_id, scheduled_for)` 重复触发保证幂等不重复生成报告。

### 10.2 有序垂直切片实施计划（Stage 1–5）

每个 Stage 均为独立可合并、可端到端验证的垂直切片，按阶段验收 squash 合并至 `main` 后依次推进：

| Stage | 垂直切片 | 线性迁移 | 核心交付闭环与独立验收门槛 |
|---:|---|---|---|
| **Stage 1** | Phase 3 技术架构方案（本文档） | — | `docs/architecture-phase3.md`；`validate.py` 通过且未修改 `docs/frontend-standard/` |
| **Stage 2** | Tier 2 受限沙箱 Playwright 抓取器与三镜像部署闭环 | `0007` | 独立 `sandbox/` 服务与 `sandbox/Dockerfile`（内嵌防 SSRF 代理 + 零密钥/非 root/硬限）、`docker-compose*.yml` 双网络、`ci.yml` 三镜像校验与多架构发布、`docs/releasing.md`、`SandboxExtractorSpec` + Studio Tier 2 + ARQ 调度 + 漂移诊断修复；后端/沙箱/前端单测与集成测试 + 3 镜像构建 + 真实浏览器 `CHECKLIST.md` |
| **Stage 3** | 跨源语义去重与事件聚类聚合闭环 | `0008` | `LLMProvider` 可选 `embedding_model` 与 `/embeddings`（`dimensions=1536` 兼容与优雅降级）、`articles` HNSW 索引与 `embed_article_job`（配额 + `llm_usage_logs` 审计）、按 `user_id` 强隔离的 `event_clusters` 聚类与跨源近重去重、`/admin` + `/reader`（折叠近重 + 关联多源报道）+ `/wall`（事件聚类面板与对比抽屉）；Mock 向量/隐私隔离/降级测试 + 真实浏览器 `CHECKLIST.md` |
| **Stage 4** | 自定义情报大屏布局与增强全屏投屏模式闭环 | `0009` | `user_wall_layouts` 持久化、8 类组件配置与失效引用收敛、`/wall/layout` 与 `/wall/feed`、`/wall` 12 栏动态网格与键盘可达 `WallLayoutDrawer`（显隐/增删/配置/上下移动/拖拽/重置）、增强全屏投屏模式（浅深主题切换、时钟、可配静默刷新）；权限与边界单测/集成测试 + 真实浏览器多视口/浅深/投屏 `CHECKLIST.md` |
| **Stage 5** | 定时自动化报告、多通道加密推送与 Phase 3 文档收口闭环 | `0010` | `report_schedules`（日报/周报/Cron + 时区 + 幂等执行）+ `notification_channels`（飞书加签 / SMTP 防 SSRF / 通用 Webhook 签名，凭据 AES-256-GCM 只写不回显）+ `report_deliveries`（历史/重试/手工触发）、`/reports`「定时简报」「推送通道」页签与报告推送面板；同步 `README.md`、`README.en.md`、`CHANGELOG.md`、`.env.example`；Mock Webhook/SMTP + SSRF/隔离/幂等测试 + 真实浏览器 `CHECKLIST.md` + 全量 CI |

### 10.3 关键技术取舍与风险缓解清单

| 风险项 | 潜在影响 | 缓解措施 |
|---|---|---|
| **Chromium 内存峰值或僵尸进程拖垮小规格自部署主机** | 3–20 人 4GB/8GB 主机 OOM 或进程表耗尽 | `sandbox` 独立容器施加 `mem_limit: 1024m`、`cpus: 1.0`、`pids_limit: 256`、`init: true`；服务内置 `CORANTO_SANDBOX_MAX_CONCURRENCY=2` 信号量与按需空闲回收；默认 `detail_render=false` 仅在列表页使用浏览器渲染；`backend`/`worker` 不强依赖 `sandbox` 启动 |
| **页面内 JS 发起内网请求、WebRTC/QUIC 或 DNS Rebinding 绕过入口 URL 校验** | 沙箱被利用探测宿主机/内网/云元数据 | Chromium 强制 `--host-resolver-rules="MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"` + `--disable-quic` + 禁用非代理 UDP + 强制走本地防 SSRF 正向代理（单次 DNS 解析校验 + 直连钉扎 IP）+ Docker 双网络物理隔绝 `postgres`/`redis` |
| **多架构构建 `coranto-sandbox`（Chromium + Playwright）拖慢 CI 或 arm64 兼容异常** | PR CI 过慢或 `linux/arm64` 发版失败 | 选用 `python:3.12-slim` + 官方多架构 `playwright install --with-deps chromium`，CI 启用独立 GHA layer 缓存（`scope=coranto-sandbox`）；PR `docker-check` 做单架构构建冒烟，`publish` 阶段构建推送双架构 |
| **不同 OpenAI 兼容服务商不支持 `/embeddings` 或返回维度非 1536** | 阻塞文章加工或污染 `pgvector` 列 | `embedding_model` 默认留空可选；`embed_article_job` 与 `enrich_article_job` 异步解耦；自动尝试 `dimensions=1536` 并兼容无参回退；遇不支持/维度不匹配标记 `'skipped'` 优雅降级，不阻断主流程 |
| **跨源聚类泄露私有源文章（标题/计数/质心侧信道）** | 严重违反多用户数据隔离红线 | `event_clusters` 与 `event_cluster_articles` 严格按 `user_id` 独立物化；私有文章仅更新所有者簇；所有读取接口叠加 `visible_articles(user_id)` 二次过滤 |
| **定时简报 Cron 误配高频触发或重复调度导致 Token/推送风暴** | 消耗全部用户日配额并向群聊/邮箱刷屏 | `cron` 强制校验最小间隔 ≥ 60 分钟；`(schedule_id, scheduled_for)` 数据库唯一约束保证单槽幂等；`skip_if_empty` 默认开启；成稿全量受既有 `Quota` 用户日配额熔断管控 |
| **SMTP / Webhook 成为内网探测跳板或泄露 Hook Secret / 邮件头注入** | SSRF 或凭据泄露至日志与前端 | 飞书与通用 Webhook 走零白名单 `SafeHttpClient(max_redirects=0)`，完整 URL 与签名密钥均 AES-256-GCM 加密只写不回显；SMTP 经 `SafeSmtpSender` 强制 DNS 校验、IP 钉扎、TLS SNI 校验与 `\r\n` 注入阻断 |
