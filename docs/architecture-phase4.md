# Coranto（邸报）Phase 4 技术架构方案

> **文档状态**：Phase 4（生态开放：用户级 API Key / 外部 REST API / 原生 MCP Server / 官方 CLI / 飞书 OAuth 与 OIDC / 团队共享源包与模板库 / 发布前文档收口）权威技术设计基线  
> **上游输入**：[`docs/plan.md`](./plan.md)、[`docs/architecture-phase1.md`](./architecture-phase1.md)、[`docs/architecture-phase2.md`](./architecture-phase2.md)、[`docs/architecture-phase3.md`](./architecture-phase3.md)、[`AGENTS.md`](../AGENTS.md)、[`docs/frontend-standard/`](./frontend-standard/)（固定 `v1.0.0`，commit `d20328e1f79c3aa3243fc48f25a581136d86719d`）  
> **承接基线**：Phase 3 完成后的 `main` 主干（Alembic head `0010_phase3_scheduled_reports`，提交 `3d1a536`）  
> **适用规模**：个人与小团队自部署（3–20 人），Docker Compose / Portainer Stack 一键部署  
> **协议**：Apache License 2.0

---

## 1. 范围与 Phase 3 基线对齐

### 1.1 承接的既有工程基线（不可回退）

Phase 4 在 Phase 1（`v0.1.1`）、Phase 2（`0006`）与 Phase 3（`0010`）既成底座上增量演进，必须保持以下全部不变量：

1. **品牌与前端规范**：保留 `docs/frontend-standard/project-brand.json`（纯文字字标「邸报 Coranto」，无未批准图形 logo，零颜色令牌覆盖），`frontend/src/styles/base.css` 直接 `@import` `docs/frontend-standard/tokens.css`，不篡改 `docs/frontend-standard/` 下任何文件；保持主侧栏 6 项一级导航结构（阅读器、情报大屏、选材与报告、信息源、标签管理、系统管理），新增的 `/settings` 个人设置页由侧栏底部账号区进入，不新增第 7 个一级导航项。
2. **两层数据隔离不变量**：
   - 共享规范层（`visibility = 'shared'`、`owner_user_id IS NULL`、`encrypted_credentials IS NULL`）跨订阅用户复用定时抓取、正文抽取、基础结构化加工、向量嵌入与全文精翻缓存；
   - 用户工作区层（私有源、凭据、订阅、分组、标签、阅读态、笔记、事件聚类、大屏布局、定时计划、推送通道、报告、API Key 及外部账号绑定）严格按 `user_id` 隔离；所有文章可见性查询（包括新增的关键词/语义混合检索、MCP Tools/Resources、CLI 调用）统一复用 `source_service.article_scope(user_id)` 与 `article_service.visible_articles(user_id)`。
3. **防 SSRF、防 RCE 与凭据只写不回显**：
   - 所有对外 HTTP 请求（含新增的 OAuth / OIDC 发现、JWKS、Token 交换与 UserInfo 接口）全部经 `SafeHttpClient`（DNS 解析校验 + IP 封禁 + Socket IP 钉扎 + `max_redirects = 0`），绝不信任用户可控重定向或未校验内网地址；
   - 全部密钥与外部凭据经 `CredentialCipher`（HKDF + AES-256-GCM + 记录级 AAD）加密存储或经 SHA-256 不可逆哈希存储（用户 API Key），严禁在接口响应、前端页面、日志、报错信息或测试输出中回显明文；
   - 保持 `sandbox` 隔离容器边界不变，不引入任意代码执行面。
4. **AI 成本与质量护栏**：外部 REST API、MCP Server 与 CLI 发起的语义检索向量化与报告生成全部经 `LLMClient` + `Quota.reserve/finish` 计入该 `user_id` 的 `llm_usage_logs` 并受个人日配额熔断管控；报告继续沿用 Direct / Map-Reduce 分层综合与强制 `[n]` 原文溯源。
5. **线性数据库升级链**：严禁修改 `0001`–`0010` 历史迁移；Phase 4 通过 `0011_phase4_api_keys` → `0012_phase4_oauth_oidc` → `0013_phase4_team_sharing` 线性前向迁移交付，保障从 `v0.1.1`（`0003`）、Phase 3（`0010`）及空库全链平滑升级。

### 1.2 Phase 4 核心交付范围与非目标边界

| 能力域 | Phase 4 交付范围 | 明确不纳入 Phase 4（非目标） |
|---|---|---|
| **用户级 API Key 与外部 REST API** | 个人设置 `/settings` 创建、命名、配置 Scope 与有效期、查看脱敏前缀并即时吊销 API Key（明文仅创建时展示一次，数据库存 SHA-256 哈希）；Bearer API Key 与 Session Cookie 安全共存（不降级 CSRF 防护）；按 Key 限频与个人日配额管控；补齐 `/api/v1/articles/search`（关键词/语义/混合 RRF 检索与优雅降级）及 `POST /api/v1/reports` 筛选选材与异步成稿（`execution_mode="async"`）；新增完整接口参考文档 `docs/api.md` | 商业多租户计费体系、独立 API Gateway 产品、细粒度单源 ACL 白名单 |
| **原生 MCP Server** | 挂载在 `/api/v1/mcp` 的原生 MCP Server（标准 Streamable HTTP 传输、逐请求 Bearer API Key 鉴权、`Origin` 防 DNS Rebinding 校验、无状态即时吊销生效、严格 `user_id` 隔离与日配额），暴露 11 个核心 Tools 与 6 类静态/模板 Resources；同步更新 `docker/nginx.conf` 专用流式代理块（禁用缓冲/压缩、透传头、600s 超时）适配 Zoraxy 反代 | 面向外部公开应用的 OAuth 2.1 Authorization Server / Dynamic Client Registration（DCR）；stdio 本地代理容器化 |
| **官方 `coranto` CLI 工具** | 仓库内独立轻量化 `cli/` 包（Python 3.12 + `httpx` + 标准库 `argparse`）：支持多 Profile 与 `0600` 凭据配置、`--output json` 自动化输出与结构化退出码、信息源/标签/聚类/文章/检索/模板/报告生成（SSE 实时等待与异步模式）与 Markdown 导出、团队源包查询订阅；含完整单测、中英文使用说明与 CI `cli-ci` 门禁 | 二进制单文件打包分发（PyInstaller/Nuitka）；PyPI 自动发版流水线 |
| **飞书 OAuth / 通用 OIDC 登录** | 同时支持管理后台加密配置（`oauth_providers` 表 AES-256-GCM 存 `client_secret` 只写不回显）与可选环境变量托管（`CORANTO_FEISHU_*` / `CORANTO_OIDC_*`）；**未配置时默认关闭，不影响 `/setup` 与本地密码登录**；标准授权码 + 单次 `GETDEL` `state` + HttpOnly 绑定 Cookie + `nonce` + PKCE `S256` + OIDC JWKS 签名严格验签；支持已有账号在个人设置安全绑定/解绑（防锁死最后登录方式）及管理员可控新用户准入/默认角色/域名白名单；全量使用本地 Mock OIDC / Mock 飞书 IdP 端到端验收 | SAML 2.0 XML 企业断言；SCIM 组织架构定时同步；飞书群聊机器人双向指令交互 |
| **团队共享源包与共享模板库** | 「团队共享源包」（`source_packs` / `source_pack_items`）：发布、浏览、一键订阅/导入至个人分组，**写时与读时双重强制仅限 `visibility = 'shared' AND encrypted_credentials IS NULL`**；「共享提示词/报告模板库」（`report_templates.visibility`）：成员/管理员发布、浏览、直接用于成稿/定时简报、一键复制派生及作者/管理员编辑权限管理 | 跨实例公开源包市场；付费/私有分享码；团队共享大屏模板与跨账号公开免登录大屏外链 |
| **全站前端验收与发布前文档收口** | 所有新增及受影响路由严格遵循 `docs/frontend-standard/`（v1.0.0），通过 `validate.py` 与真实浏览器 `CHECKLIST.md`；同步更新 `README.md`、`README.en.md`、`CHANGELOG.md`（完整汇总 Phase 2–4 变更与升级迁移回退说明）、`docker-compose*.yml` 与 `.env.example`，确保发版与线上升级开箱就绪 | 正式 Git tag 推送与生产宿主机运维升级（留待独立发版与运维升级单） |

> **与 Phase 3 架构边界的收口声明**：[`docs/architecture-phase3.md`](./architecture-phase3.md) 第 1.2 节曾将「团队共享大屏模板与跨账号发布公开免登录大屏链接」暂列为 Phase 4 远期项。对照 [`docs/plan.md`](./plan.md) Phase 4 规划与本阶段验收范围，**本阶段明确不实施「团队共享大屏模板」及「公开免登录大屏外链」**，本文档正式取代 `docs/architecture-phase3.md` 该条对 Phase 4 的归属约定，相关大屏共享能力留待后续演进；各垂直切片不得按 Phase 3 旧表补做大屏共享功能。

---

## 2. 系统总体架构增量与目录划分

### 2.1 Phase 4 系统架构与生态接入拓扑

```mermaid
flowchart TB
  subgraph Clients["人机双入口客户端"]
    Browser["Web 浏览器\n• /settings (资料密码 · API Key · 外部绑定)\n• /login (本地密码 + 动态飞书/OIDC)\n• /admin?tab=oauth-providers\n• /sources?tab=packs · /reports?tab=templates"]
    CLI["官方 coranto CLI (cli/)\n• 0600 本地配置 / 环境变量\n• REST + SSE · --output json"]
    Agent["外部 AI Agent / MCP Client\n• Streamable HTTP (/api/v1/mcp)\n• Authorization: Bearer crk_..."]
  end

  subgraph Edge["入口与反代层"]
    Zoraxy["上游反代 (Zoraxy / Nginx HTTPS)\n• 透传 Host / X-Forwarded-* / Authorization / Mcp-Session-Id\n• 关闭 /api/v1/mcp 与 /stream 缓冲"]
    Web["web (Nginx SPA + 反代)\n• location = /api/v1/mcp (无缓冲/无压缩/600s)\n• location ~ /reports/.*/stream (SSE)\n• location /api/"]
  end

  subgraph Core["内部网络: internal"]
    API["backend (FastAPI)\n• Session Cookie / Bearer API Key 双模鉴权\n• /api/v1/api-keys · /articles/search\n• /api/v1/mcp (Streamable HTTP MCP Server)\n• /api/v1/auth/oauth/* · /admin/oauth-providers\n• /api/v1/source-packs · /report-templates (shared)"]
    Worker["worker (ARQ)\n• generate_report_job (异步 API/MCP 成稿)\n• 既有采集 / AI 加工 / 聚类 / 定时简报"]
    PG["postgres (pgvector/pg16)\n• user_api_keys\n• oauth_providers / user_external_identities\n• source_packs / source_pack_items\n• report_templates (visibility/forked_from_id)"]
    Redis["redis (7-alpine)\n• API Key 滑动/窗口限频\n• OAuth 一次性 state (GETDEL)\n• OIDC Discovery / JWKS 短缓存"]
  end

  subgraph SandboxNet["隔离网络: sandbox_net (不变)"]
    Sandbox["sandbox (Tier 2 Playwright)\n无宿主卷 · 零业务密钥 · 防 SSRF 代理"]
  end

  subgraph External["外部服务 (统一 SafeHttpClient 出口校验)"]
    IdP["飞书 OAuth / 通用 OIDC IdP\n(SafeHttpClient.for_oauth)"]
    LLM["OpenAI 兼容 Chat + Embeddings API"]
  end

  Browser --> Zoraxy
  CLI --> Zoraxy
  Agent --> Zoraxy
  Zoraxy --> Web --> API
  API --> PG
  API --> Redis
  Worker --> PG
  Worker --> Redis
  API -.-> Sandbox
  Worker -.-> Sandbox
  API -->|"SafeHttpClient.for_oauth"| IdP
  API -->|"SafeHttpClient.for_provider"| LLM
  Worker -->|"SafeHttpClient.for_provider"| LLM
```

### 2.2 新增与修改模块目录清单

```text
coranto/
├── cli/                                              # Stage 3 新增：官方轻量化 coranto CLI
│   ├── pyproject.toml                                # 极简依赖：httpx>=0.28,<0.29；脚本入口 coranto
│   ├── uv.lock
│   ├── README.md                                     # 中文 CLI 安装、认证与命令手册
│   ├── README.en.md                                  # 英文 CLI 安装、认证与命令手册
│   ├── coranto_cli/
│   │   ├── __init__.py
│   │   ├── config.py                                 # 0600 配置文件、多 Profile、环境变量优先级与防明文脱敏
│   │   ├── client.py                                 # httpx 客户端、SSE 流式消费、错误与退出码映射
│   │   ├── formatters.py                             # table / json 输出格式化（JSON 严格 stdout，提示 stderr）
│   │   ├── main.py                                   # argparse 主命令分发
│   │   └── commands/
│   │       ├── config_cmd.py                         # config set/show/clear & whoami
│   │       ├── sources_cmd.py                        # sources list/get/fetch & tags list
│   │       ├── articles_cmd.py                       # articles list/get/search/mark & clusters list/get
│   │       ├── reports_cmd.py                        # templates list & reports list/get/generate/export
│   │       └── packs_cmd.py                          # Stage 5 增量：packs list/get/subscribe
│   └── tests/
│       ├── test_config.py                            # 0600 权限、脱敏显示、非回环 HTTP 防护、优先级
│       └── test_commands.py                          # httpx.MockTransport 覆盖全部子命令与 --output json
├── docker/
│   └── nginx.conf                                    # Stage 3：新增 location = /api/v1/mcp 流式反代配置
├── docker-compose.yml                                # Stage 2/4/5：透传 API Key 限频与可选 OAuth/OIDC 环境变量
├── docker-compose.dev.yml                            # Stage 4/5：同步可选 OAuth/OIDC 开发环境变量
├── .env.example                                      # Stage 2/4/5：新增 API Key 限频与 OAuth/OIDC 示例变量（默认空）
├── .github/workflows/ci.yml                          # Stage 3：新增 cli-ci 门禁并纳入 publish.needs
├── docs/
│   ├── architecture-phase4.md                        # Stage 1（本文档）
│   └── api.md                                        # Stage 2 新增，Stage 3/5 同步：外部 REST API & MCP 接入参考文档
├── backend/
│   ├── pyproject.toml                                # Stage 3 新增 mcp>=1.9,<2（保留 httpcore==1.0.9）；Stage 4 新增 PyJWT[crypto]>=2.10,<3
│   ├── alembic/versions/
│   │   ├── 0011_phase4_api_keys.py                   # Stage 2：user_api_keys 表、reports.trigger_mode 扩展
│   │   ├── 0012_phase4_oauth_oidc.py                 # Stage 4：oauth_providers 与 user_external_identities 表
│   │   └── 0013_phase4_team_sharing.py               # Stage 5：source_packs / source_pack_items 与 report_templates 共享字段
│   └── app/
│       ├── core/
│       │   ├── config.py                             # API Key 限频、CORANTO_PUBLIC_BASE_URL、CORANTO_OAUTH_*
│       │   ├── logging.py                            # STANDALONE 新增 crk_[a-z0-9_-]{12,} 脱敏
│       │   ├── security.py                           # 双模 Identity、Bearer API Key 鉴权、Scope 守卫、SessionRequired、!oauth 哨兵密码处理
│       │   └── ssrf.py                               # SafeHttpClient.for_oauth(settings)
│       ├── main.py                                   # Bearer 免 CSRF Origin（无 Cookie 回退）、挂载 /api/v1/mcp、扩展 no-store 路径与路由注册
│       ├── models/
│       │   ├── accounts.py                           # UserApiKey、OAuthProvider、UserExternalIdentity
│       │   ├── reports.py                            # ReportTemplate.visibility / forked_from_id
│       │   └── sharing.py                            # Stage 5：SourcePack、SourcePackItem
│       ├── schemas/
│       │   ├── api_keys.py                           # Stage 2：ApiKeyScope、ApiKeyCreate/Created/View
│       │   ├── reader.py                             # Stage 2：ArticleSearchQuery、SearchHit、ArticleSearchResponse
│       │   ├── reports.py                            # Stage 2 & 5：ReportCreate(filters/execution_mode)、TemplateView(visibility/owner/can_edit)
│       │   ├── oauth.py                              # Stage 4：OAuthProviderCreate/Patch/View、PublicOAuthProvider、ExternalIdentityView
│       │   └── sharing.py                            # Stage 5：SourcePackCreate/Patch/View/Detail、PackSubscribeRequest/Result
│       ├── api/v1/
│       │   ├── api_keys.py                           # Stage 2：/api-keys CRUD 与吊销（强制 Session）
│       │   ├── articles.py                           # Stage 2：新增 /articles/search，接入 Scope 守卫
│       │   ├── reports.py                            # Stage 2 & 5：支持 filters/async 成稿、/report-templates/{id}/fork、Scope 守卫
│       │   ├── sources.py / tags.py / clusters.py / basket.py / wall.py / schedules.py  # Stage 2：统一接入 Scope 守卫
│       │   ├── auth.py                               # Stage 2 & 4：has_local_password、OAuth 无原密码首次设密、SessionRequired
│       │   ├── oauth.py                              # Stage 4：/auth/oauth/providers、/{slug}/start、/{slug}/callback、/identities*
│       │   ├── admin.py                              # Stage 4：/admin/oauth-providers CRUD 与连通/发现测试（强制 Session+Admin）
│       │   └── sharing.py                            # Stage 5：/source-packs CRUD、详情与一键订阅
│       ├── services/
│       │   ├── api_key_service.py                    # Stage 2：生成、哈希校验、节流记录 last_used、Redis 限频、吊销
│       │   ├── search_service.py                     # Stage 2：关键词 / 语义 / 混合 RRF 检索与优雅降级
│       │   ├── mcp_server.py                         # Stage 3：原生 Streamable HTTP MCP Server（11 Tools + 6 Resources）
│       │   ├── oauth_service.py                      # Stage 4：配置合并、Discovery/JWKS 验签、飞书 v2 交换、state/PKCE 状态机、绑定/准入
│       │   ├── source_pack_service.py                # Stage 5：共享源包双重安全校验、CRUD 与一键订阅复用
│       │   └── report_service.py                     # Stage 2 & 5：筛选选材/异步成稿支持、团队共享模板查询/派生/权限校验
│       └── workers/
│           ├── main.py & jobs.py                     # Stage 2：注册 generate_report_job 支撑异步 API/MCP 成稿
├── frontend/src/
│   ├── routes.tsx                                    # Stage 2：新增 /settings 路由并加入登录后跳转白名单
│   ├── components/layout/AppShell.tsx                # Stage 2/4/5：侧栏账号区链接至 /settings；登出清理新增 Query Cache
│   ├── api/
│   │   ├── apiKeys.ts                                # Stage 2：API Key 类型与接口
│   │   ├── oauth.ts                                  # Stage 4：OAuth Provider 与绑定账号类型与接口
│   │   └── sharing.ts                                # Stage 5：团队共享源包类型与接口
│   └── features/
│       ├── settings/
│       │   ├── SettingsPage.tsx                      # Stage 2：个人设置分页签（个人资料与密码 / API Key 与接入 / 外部账号绑定）
│       │   ├── ProfileSettings.tsx                   # Stage 2 & 4：昵称/偏好/修改密码（兼容 OAuth 首次设密）
│       │   ├── ApiKeysPanel.tsx                      # Stage 2：创建（一次性复制框）、脱敏列表、吊销确认与 MCP/CLI 接入指引
│       │   ├── ExternalConnections.tsx               # Stage 4：已绑定外部账号列表、跳转绑定与安全解绑
│       │   └── settings.css
│       ├── auth/AuthPage.tsx                         # Stage 4：动态展示已启用的飞书/OIDC 登录按钮与安全错误码提示
│       ├── admin/
│       │   ├── AdminPage.tsx                         # Stage 4：新增第 6 页签「单点登录配置」（?tab=oauth-providers）
│       │   └── OAuthProviders.tsx                    # Stage 4：飞书/OIDC 管理列表、只写不回显抽屉、环境变量只读标识与连通测试
│       ├── sources/
│       │   ├── SourcesPage.tsx                       # Stage 5：引入 Radix Tabs（「我的订阅」|「团队共享源包」?tab=packs）
│       │   └── SourcePacksPanel.tsx                  # Stage 5：源包浏览、发布（仅列出本人已订阅的公开无凭据源）、详情与一键订阅弹窗
│       └── reports/
│           └── ReportTemplates.tsx                   # Stage 5：扩展三分组（系统预置 / 团队共享 / 个人模板）、发布共享与一键复制派生
├── README.md & README.en.md                          # Stage 5：完整同步 Phase 4 生态能力、反代与环境变量文档
└── CHANGELOG.md                                      # Stage 5：系统整理汇总 Phase 2–4 全部变更与升级迁移回退说明
```

---

## 3. 用户级 API Key 安全模型与版本化外部 REST API 设计

### 3.1 API Key 生命周期与存储安全

1. **格式与高熵生成**：
   - 明文格式固定为 `crk_<8位小写十六进制标识>_<43位 URL 安全随机串>`（随机部分由 `secrets.token_urlsafe(32)` 生成，提供 256 bit 熵值）；
   - 数据库 `user_api_keys` 仅存储：
     - `key_prefix VARCHAR(24)`：前 12 位 `crk_<8hex>`，仅用于前端列表脱敏辨识（渲染为 `crk_a1b2c3d4…`），绝不含随机秘密后缀；
     - `key_hash CHAR(64) UNIQUE`：`sha256(raw_key.encode("ascii")).hexdigest()`。采用无盐高熵 SHA-256 既防离线爆破，又与 `user_sessions.token_hash` 保持一致且在 `CORANTO_SECRET_KEY` 轮换时不导致既有 API Key 失效。
2. **仅创建时一次性展示与全链路脱敏**：
   - `POST /api/v1/api-keys` 在 `201 Created` 响应体（带 `Cache-Control: no-store`）中一次性返回 `secret_key`；之后任何列表/详情接口仅返回 `key_prefix`；
   - `backend/app/core/logging.py` 的 `STANDALONE` 正则新增 `crk_[a-z0-9_-]{12,}`，同时 `SENSITIVE_KEY` 已覆盖 `secret_key`/`api_key`/`authorization`/`token`，确保日志、异常和审计零明文泄露。
3. **数量、有效期、吊销与使用追踪**：
   - 每位用户最多持有 `20` 个未吊销的活跃 API Key；
   - `expires_at` 可选（前端提供 30 天 / 90 天 / 180 天 / 365 天 / 永不过期选项，服务端校验必须晚于当前时间且不超过 3650 天）；
   - 吊销（`DELETE /api/v1/api-keys/{id}`）将 `revoked_at = now()`，下一次请求立即返回 `401 UNAUTHORIZED`；管理员停用用户（`is_active = false`）同样令其所有 API Key 即时失效；
   - `last_used_at` 与 `last_used_ip` 采用 5 分钟节流更新（仅当 `last_used_at IS NULL OR last_used_at < now() - interval '5 minutes'` 时执行轻量异步更新），避免高频读请求产生写放大。
4. **独立请求限频与日 Token 配额**：
   - 每个 API Key 施加独立 Redis 固定窗口限频（`coranto:apikey:rl:{api_key_id}`，默认 `CORANTO_API_KEY_RATE_LIMIT_PER_MINUTE = 120`，可配 `0` 关闭或按需调大；超限返回 `429 RATE_LIMITED` + `Retry-After`）；
   - 所有 AI 触发接口（语义检索嵌入、文章精翻、报告生成）照常绑定 `identity.user.id` 并经 `Quota.reserve/finish` 计入用户当日 Token 配额与 `llm_usage_logs`。

### 3.2 双模鉴权、CSRF 边界与 Scope 权限矩阵

1. **双模 `Identity`（`backend/app/core/security.py`）**：
   ```python
   API_KEY_SCOPES = frozenset({
       "read:articles",
       "write:articles",
       "read:sources",
       "write:sources",
       "read:reports",
       "write:reports",
       "mcp",
   })

   @dataclass(frozen=True)
   class Identity:
       user: User
       auth_type: Literal["session", "api_key"]
       session_id: UUID | None = None
       api_key_id: UUID | None = None
       scopes: frozenset[str] = frozenset()
   ```
2. **防 CSRF 降级的核心不变量（`main.py` + `security.py`）**：
   - 若请求携带 `Authorization` 请求头：
     - `get_identity` **仅**按 `Bearer <API Key>` 鉴权，**绝对禁止回退读取 `coranto_session` Cookie**；格式不符、已吊销、已过期或用户停用一律返回 `401`；
     - `main.py` 仅在存在 `Authorization: Bearer ...` 请求头时跳过浏览器 `check_origin`（跨站表单或简单 `fetch` 无法附带 `Authorization` 头，非白名单来源的预检会被 `CORSMiddleware` 拒绝）；
   - 若请求未携带 `Authorization: Bearer ...`：
     - 保持 Phase 1–3 既有 HttpOnly `coranto_session` Cookie 鉴权，所有写方法（`POST`/`PUT`/`PATCH`/`DELETE`）继续强制执行 `check_origin(request, settings)`；
   - `CORSMiddleware` 的 `allow_headers` 补充 `"Authorization"`、`"Mcp-Session-Id"`、`"MCP-Protocol-Version"`、`"Accept"`，且 `allow_origins` 保持严格仅限 `settings.allowed_origins`。
3. **特权、凭据与 OAuth 端点的鉴权与 Session 边界**：
   - 引入 `SessionSignedIn = Annotated[Identity, Depends(require_session)]`（`auth_type != "session"` 返回 `403 SESSION_REQUIRED`）；
   - 以下已认证特权/凭据端点**维持 `SessionSignedIn` 边界，严禁 API Key 访问**（杜绝单把 Key 泄露后横向自造新 Key、篡改密码、改绑外部账号或执行系统管理）：
     - `/api/v1/api-keys*`
     - `/api/v1/admin/*`（含 `/api/v1/admin/oauth-providers*`，`require_admin` 叠加 `require_session`）
     - `/api/v1/auth/logout`、`/api/v1/auth/me/preferences`
   - **OAuth / OIDC 端点按公开登录流与已登录绑定流明确拆分**（严禁将整棵 `/api/v1/auth/oauth/*` 一刀切套入 `SessionSignedIn`，否则未登录浏览器发起登录与回调会被 `401` 阻断）：

     | 端点 | 鉴权要求 |
     |---|---|
     | `GET /api/v1/auth/oauth/providers`、`GET /api/v1/auth/oauth/{slug}/start?intent=login`、`GET /api/v1/auth/oauth/{slug}/callback` | 公开免登录（`/callback` 验一次性 `state` + 绑定 Cookie；`tx.intent == "link"` 另核对当前 Session 归属 `tx.user_id`）；**若请求携带 `Authorization` 请求头则直接拒绝（`403 SESSION_REQUIRED`），绝不接受 API Key 也不回退读取 Cookie** |
     | `GET /api/v1/auth/oauth/{slug}/start?intent=link`、`GET /api/v1/auth/oauth/identities`、`DELETE /api/v1/auth/oauth/identities/{id}` | `SessionSignedIn`（仅限已登录浏览器 Session；携带 API Key 返回 `403 SESSION_REQUIRED`，未登录返回 `401`） |
     | `/api/v1/admin/oauth-providers*` | `Session` + `Admin`（`require_admin` 叠加 `require_session`） |

   - `GET /api/v1/auth/me` 允许任意有效 API Key 只读调用（用于 CLI `coranto whoami` 验证身份与当日配额，响应无任何密钥字段）。
4. **Scope 最小权限矩阵**：

| Scope | 覆盖端点范围 |
|---|---|
| `read:articles` | `GET /articles`、`/articles/search`、`/articles/{id}`、`/articles/{id}/related`、`/articles/{id}/translation`、`GET /tags*`、`GET /clusters*`、`GET /wall/*`、`GET /basket` |
| `write:articles` | `PATCH /articles/{id}/state`、`POST /articles/batch-state`、`PUT /articles/{id}/tags`、`POST /articles/{id}/translate`、`POST/PATCH/DELETE /tags*`、`POST/DELETE /basket*`、`PUT/DELETE /wall/layout` |
| `read:sources` | `GET /sources*`、`GET /subscription-groups*`、`GET /drift-alerts*`、`GET /source-packs*` |
| `write:sources` | `POST/PATCH /sources*`、`/sources/{id}/fetch`、`/sources/opml/*`、`/sources/studio/*`、`/wechat/import-article`、`POST/PATCH/DELETE /subscription-groups*`、`PATCH/DELETE /subscriptions/*`、`/drift-alerts/*/diagnose\|apply\|dismiss`、`POST/PATCH/DELETE /source-packs*` |
| `read:reports` | `GET /reports*`、`/reports/{id}/export`、`/reports/{id}/deliveries`、`GET /report-templates*`、`GET /report-schedules*`、`GET /notification-channels*`、`GET /report-deliveries*` |
| `write:reports` | `POST/DELETE /reports*`、`/reports/{id}/stream`、`/reports/{id}/cancel`、`/reports/{id}/deliver`、`POST/PATCH/DELETE /report-templates*`、`/report-templates/{id}/fork`、`POST/PATCH/DELETE /report-schedules*`、`POST/PATCH/DELETE /notification-channels*`、`POST /report-deliveries/{id}/retry` |
| `mcp` | 访问 `/api/v1/mcp` 必需的基础权限；MCP 内部各 Tool / Resource 同时校验对应的领域 Scope（见第 4.2 节） |

### 3.3 外部 REST API 关键增强（混合检索 + 异步成稿 + `docs/api.md`）

1. **关键词 / 语义 / 混合检索（`GET /api/v1/articles/search`，Scope `read:articles`）**：
   - 查询参数：`q`（1..500 字符，必填）、`mode: Literal["hybrid", "keyword", "semantic"] = "hybrid"`、`limit: int = 20`（`1..50`）、`min_similarity: float = 0.55`（`0.0..1.0`），并复用全部 `ArticleFilter` 过滤条件（`source_id`、`group_id`、`tag_ids`、`tag_mode`、`exclude_tag_ids`、`date_from`、`date_to`、`date_field`、`is_read`、`is_starred`、`min_importance`、`dedupe_clusters`）。
   - **严格隔离**：关键词与向量候选查询**均**基于 `article_service._filtered(user, filters)`（内联 `visible_articles(user.id)` 与 `article_scope(user.id)`），绝对不会召回或泄漏他人私有源文章。
   - **语义检索与优雅降级**：
     - 关键词召回：基于 `search_tsv`（`ts_rank_cd`）+ 标题/译文/摘要/正文 `icontains` 排序取前 `limit * 2`；
     - 语义召回：检查默认启用 `LLMProvider` 是否配置 `embedding_model`，经 `LLMClient.embed(q, user.id)` 计算查询向量（按 `user_id` 计入 `llm_usage_logs` `task_type='embed'` 与个人日配额），仅匹配 `Article.embedding IS NOT NULL AND Article.embedding_model == provider.embedding_model AND 1 - (embedding <=> q_vec) >= min_similarity`，取前 `limit * 2`；
     - 融合策略：`mode="hybrid"` 采用倒数排名融合 RRF（`score = sum(1 / (60 + rank))`），返回每条命中的 `match_type: "hybrid" | "keyword" | "semantic"`、`score` 与可选 `semantic_similarity`；
     - 降级策略：当 `mode="hybrid"` 且系统未配置 `embedding_model`、上游不支持向量或用户配额不足时，自动降级为关键词检索，并在响应体明确返回 `mode_used: "keyword"`、`semantic_available: false`、`fallback_reason`；仅当调用方显式指定 `mode="semantic"` 时返回对应 `503`/`502`/`429` 错误。
2. **报告生成外部 API 增强（`POST /api/v1/reports`，Scope `write:reports`）**：
   - `ReportCreate` 保持 100% 向后兼容，增量支持：
     - `filters: ArticleFilter | None = None` 与 `max_articles: int = Field(30, ge=1, le=200)`（受 `settings.coranto_basket_limit` 上限约束）：允许外部脚本/CLI/MCP 直接按筛选条件选材生成报告，而无需先操作选材篮（`article_ids` 与 `filters` 互斥；二者皆空时沿用既有选材篮行为）；
     - `execution_mode: Literal["stream", "async"] = "stream"`：
       - `"stream"`（默认）：维持既有前端行为，创建 `pending` 报告并由 `GET /api/v1/reports/{id}/stream` 驱动 SSE 实时流式生成；
       - `"async"`：创建 `pending` 报告（`trigger_mode = "api"`）并入队 ARQ `generate_report_job(report.id)`，立即返回 `201 ReportCreated`，外部脚本可轮询 `GET /api/v1/reports/{id}` 至终态后读取或导出 Markdown（使用 `0001` 已存在的 `job_type='generate_report'`，复用 `claim_report(..., worker=True)` 与 `generate_report` 共享管线，零重复逻辑）。
3. **接口说明文档（`docs/api.md`）**：
   - 随 Stage 2 交付并在 Stage 3/5 同步维护，涵盖认证头、Scope 权限表、统一错误信封与限频响应、全部外部消费端点的请求/响应示例（全部使用占位符令牌如 `crk_example_placeholder`）、SSE 流事件协议及 MCP 接入说明。

---

## 4. 原生 MCP Server（Streamable HTTP）与 Nginx/Zoraxy 代理设计

### 4.1 协议选型、挂载与鉴权安全边界

1. **挂载路径与协议**：
   - 统一挂载在 **`/api/v1/mcp`**（位于既有 `/api/` 路由空间内，天然与 Vite 开发代理和 Nginx 反代协同，且不与 SPA 路由冲突）；
   - 实现标准 **MCP Streamable HTTP** 传输（支持 `POST /api/v1/mcp` JSON-RPC 2.0 请求与 `application/json` / `text/event-stream` 双响应协商、`GET /api/v1/mcp`、`DELETE /api/v1/mcp`、`MCP-Protocol-Version` 与 `X-Accel-Buffering: no`）；
   - 优先引入官方 Python MCP SDK（`mcp>=1.9,<2`）的 `StreamableHTTPSessionManager(stateless=True)` 并在 FastAPI `lifespan` 中托管（`uv.lock` 保持 `httpcore==1.0.9` 锁定以兼容 `SafeHttpClient` 的 TLS SNI 扩展；如遇依赖版本冲突则使用同契约轻量化 Streamable HTTP 协议适配器，确保标准 MCP 客户端与官方 `mcp.client.streamable_http` 测试互通）。
2. **安全不变量**：
   - **强制逐请求 API Key 鉴权**：`/api/v1/mcp` 只接受 `Authorization: Bearer crk_...`（拒绝 `coranto_session` Cookie），每次 HTTP 请求在进入 MCP 协议处理器前通过 `ContextVar[Identity]` 注入当次已校验的 `Identity`；因采用无状态会话，吊销 API Key 或停用账号在下一次调用立即阻断，且多进程/重启无状态丢失；
   - **防 DNS Rebinding（`Origin` 校验）**：若请求携带 `Origin` 头（浏览器上下文），必须命中 `settings.allowed_origins`，否则直接返回 `403 ORIGIN_REJECTED`（符合 MCP Streamable HTTP 官方安全规范）；无 `Origin` 头的非浏览器 MCP 客户端正常放行；
   - **双层 Scope 校验**：进入 `/api/v1/mcp` 必须具备 `mcp` Scope（否则 `403 INSUFFICIENT_SCOPE`）；各 Tool 与 Resource 执行前二次校验对应领域 Scope；
   - **零隐私泄露错误语义**：他人私有源/文章/聚类/报告 ID 统一返回与不存在一致的 `NOT_FOUND` 工具错误（`isError: true`），不泄露堆栈、SQL、凭据或资源存在性。

### 4.2 暴露的 MCP Tools 与 Resources 契约

#### Tools（11 项，全部绑定 `identity.user` 数据隔离与日配额）

| Tool 名称 | 必需 Scope | 参数摘要 | 行为与安全约束 |
|---|---|---|---|
| `search_articles` | `mcp` + `read:articles` | `q`, `mode="hybrid"\|"keyword"\|"semantic"`, `source_id?`, `tag_ids?`, `date_from?`, `date_to?`, `min_importance?`, `dedupe_clusters=false`, `limit=10` (1..30) | 复用 `search_service`（严格 `visible_articles(user.id)`，语义模式计入个人日配额，hybrid 优雅降级） |
| `list_articles` | `mcp` + `read:articles` | `source_id?`, `group_id?`, `tag_ids?`, `is_read?`, `is_starred?`, `min_importance?`, `date_from?`, `date_to?`, `dedupe_clusters=false`, `sort="published_desc"`, `page=1`, `page_size=20` | 复用 `article_service.list_articles` + `cluster_summaries` |
| `get_article` | `mcp` + `read:articles` | `article_id`, `include_content=true`, `max_content_chars=16000` (1000..64000), `include_translation=false` | 复用 `article_row`，返回双语标题、摘要要点、标签、重要度、受控截断的正文 Markdown 及已完成译文（含 `content_truncated` 标记） |
| `list_sources` | `mcp` + `read:sources` | `q?`, `source_type?`, `health_status?`, `page=1`, `page_size=20` | 仅返回当前用户有效订阅，零凭据字段 |
| `list_tags` | `mcp` + `read:articles` | 无 | 返回当前用户个人标签树及各标签可见文章计数 |
| `list_clusters` | `mcp` + `read:articles` | `window="72h"\|"24h"\|"7d"`, `multi_source_only=true`, `page=1`, `page_size=20` | 复用 `clustering_service.list_clusters`（仅当前用户隔离簇） |
| `get_cluster` | `mcp` + `read:articles` | `cluster_id` | 复用 `clustering_service.cluster_detail`（叠加 `visible_articles` 二次守卫） |
| `list_reports` | `mcp` + `read:reports` | `page=1`, `page_size=20` | 仅返回当前用户历史报告摘要 |
| `get_report` | `mcp` + `read:reports` | `report_id`, `format="structured"\|"markdown"` | 返回报告全文、`citations` 溯源列表或完整导出 Markdown |
| `list_report_templates` | `mcp` + `read:reports` | 无 | 返回系统预置、团队共享及本人私有模板（绝不暴露他人私有模板） |
| `generate_report` | `mcp` + `write:reports` | `title?`, `template_id?`, `extra_instructions?`, `article_ids?`, `filters?`, `max_articles=20`, `wait=true` | 复用 `report_service`（`trigger_mode="mcp"`），严格校验日配额与文章可见性；`wait=true` 在超时预算内直接执行综合并返回带 `[n]` 引用溯源的成稿，`wait=false` 入队 ARQ `generate_report_job` 并立即返回 `report_id` |

#### Resources & Resource Templates（6 项）

| URI / URI 模板 | 必需 Scope | 返回内容（MIME） |
|---|---|---|
| `coranto://sources` | `mcp` + `read:sources` | 当前用户订阅信息源清单（`application/json`） |
| `coranto://tags` | `mcp` + `read:articles` | 当前用户标签树（`application/json`） |
| `coranto://clusters/recent` | `mcp` + `read:articles` | 当前用户近 72 小时热点事件簇（`application/json`） |
| `coranto://reports/recent` | `mcp` + `read:reports` | 当前用户最近 20 份历史报告摘要（`application/json`） |
| `coranto://articles/{article_id}` | `mcp` + `read:articles` | 单篇可见文章的元数据 + 摘要 + 正文（`text/markdown`） |
| `coranto://reports/{report_id}` | `mcp` + `read:reports` | 单份本人报告的完整 Markdown 导出含参考文献（`text/markdown`） |

### 4.3 `docker/nginx.conf` 与 Zoraxy 反向代理流式兼容

现有 `docker/nginx.conf` 已在 `server` 级配置了 `proxy_http_version 1.1` 及 4 条反代请求头（`Host $http_host`、`X-Forwarded-For $proxy_add_x_forwarded_for`、`X-Forwarded-Proto $coranto_forwarded_proto`、`Connection ""`），现有 SSE `location ~ ^/api/v1/reports/[^/]+/stream$` 不声明 `proxy_set_header` 以完整继承这 4 条指令。在 `docker/nginx.conf` 中与其并列新增专用配置块：

```nginx
    location = /api/v1/mcp {
        proxy_pass $backend;
        proxy_buffering off;
        proxy_request_buffering off;
        proxy_cache off;
        proxy_pass_header X-Accel-Buffering;
        proxy_pass_header Mcp-Session-Id;
        proxy_pass_header MCP-Protocol-Version;
        gzip off;
        chunked_transfer_encoding on;
        proxy_read_timeout 600s;
        proxy_send_timeout 600s;
    }
```

- **禁止在该 `location` 内单独添加 `proxy_set_header`**：按 Nginx 继承规则，当前 `location` 一旦出现任意 `proxy_set_header`，就会整体覆盖且不再继承 `server` 级 4 条 `proxy_set_header`（导致 `Host` 回退为 `$proxy_host` 即 `backend:8000`，并丢失 `X-Forwarded-*` 与 `Connection ""`）。在默认 `proxy_pass_request_headers on` 下，客户端请求头 `Authorization`、`Mcp-Session-Id`、`MCP-Protocol-Version`、`Last-Event-ID` 本身已自动原样转发给后端；响应侧通过 `proxy_pass_header` 保留 `X-Accel-Buffering`、`Mcp-Session-Id`、`MCP-Protocol-Version` 即可（若未来确需在该 `location` 内显式设置任何 `proxy_set_header`，必须把 `server` 级全部 4 条一并重复写入）。
- 流式与超时要点：关闭响应与请求缓冲（`proxy_buffering off`、`proxy_request_buffering off`）、关闭 `proxy_cache` 与 `gzip`、保持 HTTP/1.1 分块传输与 `600s` 长读写超时；
- 保留既有 `Content-Security-Policy`（含 `form-action 'self'` 与主题内联脚本 SHA-256 哈希），确保 `frontend-standard-check` 门禁继续通过；
- 上游 Zoraxy / Nginx 文档同步明确：为 `/api/v1/mcp` 与 `/api/v1/reports/*/stream` 关闭代理缓冲与压缩，并保留 `Authorization`、`Mcp-Session-Id`、`MCP-Protocol-Version` 请求/响应头。

---

## 5. 官方轻量化 `coranto` CLI 工具设计

### 5.1 包结构与凭据配置安全

1. **独立轻量包（`cli/`）**：
   - `cli/pyproject.toml` 声明 `name = "coranto-cli"`、`requires-python = ">=3.12"`、运行时依赖仅保留 `httpx>=0.28,<0.29`（命令行解析使用标准库 `argparse`，启动快、零重型框架开销），脚本入口 `coranto = "coranto_cli.main:main"`；
   - 支持本地安装 `uv tool install ./cli` / `pip install ./cli` 或 `uv run --directory cli coranto ...`。
2. **配置优先级与 `0600` 安全落盘**：
   - 解析顺序（高 → 低）：命令行参数（`--server`、`--profile`、`--config`） > 环境变量（`CORANTO_SERVER`、`CORANTO_API_KEY`、`CORANTO_PROFILE`、`CORANTO_CONFIG`） > 配置文件（默认 `${XDG_CONFIG_HOME:-~/.config}/coranto/config.json`）；
   - `coranto config set` 创建配置目录权限 `0700`，采用临时文件 + `os.chmod(0o600)` + 原子 `os.replace` 写入凭据；优先通过 `--api-key-stdin`（管道输入）或交互式 `getpass.getpass()` 录入 API Key，避免在命令行参数 `argv` 中暴露密钥被进程列表读取；
   - `coranto config show` 永远只显示脱敏前缀（如 `crk_a1b2c3d4…`），绝不回显明文；
   - **非回环明文 HTTP 保护**：若目标地址为 `http://` 且主机非回环（`localhost`/`127.0.0.1`/`::1`），默认拒绝发送 API Key 并给出安全提示，仅在显式传 `--allow-insecure-http` 或设置 `CORANTO_ALLOW_INSECURE_HTTP=1` 时放行并在 `stderr` 告警。

### 5.2 命令树、`--output json` 与退出码契约

- **全局选项**：`--output table|json`（`-o`）、`--server`、`--profile`、`--config`、`--timeout`（默认 `30s`，报告等待支持至 `600s`）、`--allow-insecure-http`；
- **流分离不变量**：`--output json` 模式下，**仅**合法 JSON 写入 `stdout`；警告、流式进度与错误提示一律写入 `stderr`，确保 `jq` 与 AI Agent 可靠解析；
- **结构化退出码**：`0` 成功、`1` 通用/服务异常、`2` 参数或配置错误、`3` 认证/权限拒绝（`401`/`403`）、`4` 资源不存在（`404`）、`5` 限频或配额耗尽（`429`）。

| 命令组 | 子命令与关键参数 | 对应后端端点 |
|---|---|---|
| `config` | `config set --server <url> [--api-key-stdin]` / `config show` / `config clear` | 本地 `0600` 配置管理 |
| `whoami` | `whoami` | `GET /api/v1/auth/me` |
| `sources` | `sources list [--q] [--type] [--health] [--page] [--page-size]` / `sources get <id>` / `sources fetch <id>` | `GET /api/v1/sources*`, `POST /api/v1/sources/{id}/fetch` |
| `tags` | `tags list` | `GET /api/v1/tags` |
| `clusters` | `clusters list [--window 24h\|72h\|7d] [--multi-source-only] [--page]` / `clusters get <id>` | `GET /api/v1/clusters*` |
| `articles` | `articles list [--source-id] [--tag-id] [--q] [--unread\|--read] [--starred] [--min-importance] [--dedupe] [--date-from] [--date-to] [--sort] [--page] [--page-size]`<br>`articles get <id> [--content]`<br>`articles search <query> [--mode hybrid\|keyword\|semantic] [--limit] [--source-id] [--tag-id] [--min-importance]`<br>`articles mark <id> [--read\|--unread] [--star\|--unstar] [--note]` | `GET /api/v1/articles*`, `GET /api/v1/articles/search`, `PATCH /api/v1/articles/{id}/state` |
| `templates` | `templates list` | `GET /api/v1/report-templates` |
| `reports` | `reports list [--page] [--page-size]` / `reports get <id>`<br>`reports generate [--title] [--template-id] [--extra] [--article-id ...] [--q] [--tag-id ...] [--source-id ...] [--date-from] [--date-to] [--max-articles] [--async] [--export <file.md>]`<br>`reports export <id> [--out <file.md>]` | `GET/POST /api/v1/reports*`, `GET /api/v1/reports/{id}/stream`, `GET /api/v1/reports/{id}/export` |
| `packs` *(Stage 5)* | `packs list [--q] [--category]` / `packs get <id>` / `packs subscribe <id> [--group-id \| --create-group]` | `GET/POST /api/v1/source-packs*` |

- **CI 门禁**：在 `.github/workflows/ci.yml` 新增 `cli-ci` 作业（`working-directory: cli`：`uv sync --locked --python 3.12`、`ruff check .`、`ruff format --check .`、`pytest -v`），并将其加入 `publish.needs`。

---

## 6. 飞书 OAuth / 通用 OIDC 单点登录集成设计

### 6.1 双轨配置（管理后台加密存库 + 可选环境变量）与默认关闭原则

1. **默认关闭不变量**：
   - 未在管理后台启用且未通过环境变量配置任何 Provider 时，`GET /api/v1/auth/oauth/providers` 返回空数组 `[]`；
   - `/setup` 首次初始化与 `/login` 本地账号密码登录行为与 Phase 1–3 **完全一致**；
   - 在首位管理员完成 `/setup` 前（`initialized(db) == False`），所有 `/api/v1/auth/oauth/{slug}/start` 与 `/callback` 端点统一拒绝（`403 SETUP_REQUIRED`），杜绝绕过首次初始化流程。
2. **管理后台配置（`oauth_providers` 表）**：
   - 管理员在 `/admin?tab=oauth-providers` 可创建、编辑、启停、测试并删除飞书（`feishu`）或通用 OIDC（`oidc`）Provider；
   - `client_secret` 经 `CredentialCipher`（AES-256-GCM，AAD `oauth_providers:{id}:encrypted_client_secret`）加密存储，**只写不回显**；编辑时留空保留旧密钥，界面仅展示 `credential_configured` 状态；
   - 管理员测试连接（`POST /api/v1/admin/oauth-providers/{id}/test`）通过 `SafeHttpClient.for_oauth(settings)` 验证 OIDC Discovery（`/.well-known/openid-configuration`）及 JWKS 拉取，或校验飞书端点 URL 与配置完整性（不消耗用户登录态、不回显密钥）。
3. **可选环境变量托管（只读覆盖/开箱部署）**：
   - 新增环境变量（默认全部为空/关闭，见 `.env.example` 与 `docker-compose.yml`）：
     - `CORANTO_PUBLIC_BASE_URL`：可选外部规范来源（如 `https://coranto.example.com:5443`）；未配置时从校验后的 `Host` + `X-Forwarded-Proto` 构造且必须命中 `CORANTO_ALLOWED_ORIGINS`，彻底防 Host 头投毒；
     - `CORANTO_OAUTH_HOST_ALLOWLIST`：可选精确主机名白名单（默认空），仅用于内网自建 OIDC IdP 或 CI 本地 Mock IdP 测试；通过 `SafeHttpClient.for_oauth(settings)`（`max_redirects = 0`）施加，链路本地与云元数据永不放行；
     - 飞书环境变量（同时配置 `CLIENT_ID` 与 `CLIENT_SECRET` 方才启用，注册为只读 slug `feishu`）：`CORANTO_FEISHU_CLIENT_ID`、`CORANTO_FEISHU_CLIENT_SECRET`、`CORANTO_FEISHU_DISPLAY_NAME`（默认 `"飞书"`）、`CORANTO_FEISHU_AUTO_REGISTER`（默认 `false`）、`CORANTO_FEISHU_DEFAULT_ROLE`（默认 `member`）、`CORANTO_FEISHU_ALLOWED_DOMAINS`（逗号分隔，默认空）、可选端点覆盖 `CORANTO_FEISHU_AUTHORIZE_URL` / `CORANTO_FEISHU_TOKEN_URL` / `CORANTO_FEISHU_USERINFO_URL`（兼容国际版 Lark 与本地 Mock）；
     - 通用 OIDC 环境变量（同时配置 `CLIENT_ID`、`CLIENT_SECRET` 与 `ISSUER_URL` 方才启用，注册为只读 slug `oidc`）：`CORANTO_OIDC_CLIENT_ID`、`CORANTO_OIDC_CLIENT_SECRET`、`CORANTO_OIDC_ISSUER_URL`、`CORANTO_OIDC_DISPLAY_NAME`（默认 `"OIDC 单点登录"`）、`CORANTO_OIDC_SCOPES`（默认 `"openid email profile"`）、`CORANTO_OIDC_AUTO_REGISTER`（默认 `false`）、`CORANTO_OIDC_DEFAULT_ROLE`（默认 `member`）、`CORANTO_OIDC_ALLOWED_DOMAINS`（默认空）。
   - 环境变量托管的 Provider 在 `/admin?tab=oauth-providers` 中带「环境变量托管（只读）」标识展示，不写入数据库且永不回显 Secret；后台创建的自定义 Provider 不允许与激活中的环境变量 slug 冲突（返回 `409`）。

### 6.2 授权码 + `state` / `nonce` / PKCE 状态机与防攻击设计

```mermaid
sequenceDiagram
  autonumber
  participant B as 浏览器
  participant A as Coranto Backend
  participant R as Redis
  participant IdP as 飞书 / OIDC IdP

  B->>A: GET /api/v1/auth/oauth/{slug}/start?intent=login|link&next=/reader
  Note over A: 校验已初始化、Provider 已启用、next 合法相对路径；<br/>携带 Authorization 头拒绝；intent=link 强制校验 SessionSignedIn
  A->>R: SET coranto:oauth:tx:{sha256(state)} (TTL 600s)<br/>{slug, intent, user_id, nonce, code_verifier, binding_hash, redirect_uri, next}
  A-->>B: 302 Redirect -> IdP authorize_url<br/>(state, code_challenge=S256, nonce) + Set-Cookie: coranto_oauth_state (HttpOnly, Lax, 600s)
  B->>IdP: 用户认证并授权
  IdP-->>B: 302 Redirect -> /api/v1/auth/oauth/{slug}/callback?code=...&state=...
  B->>A: GET /callback (携带 coranto_oauth_state Cookie)
  A->>R: GETDEL coranto:oauth:tx:{sha256(state)} (原子单次消费防重放)
  Note over A: 常量时间校验 sha256(cookie) == binding_hash (防 Login/Link CSRF)；<br/>若 intent=link 再次核对 Session 属于 tx.user_id；清 Cookie
  A->>IdP: POST token_url (SafeHttpClient.for_oauth, max_redirects=0)<br/>{code, code_verifier, client_id, client_secret, redirect_uri}
  IdP-->>A: access_token (+ id_token)
  alt OIDC
    A->>IdP: GET jwks_uri (缓存 + 未知 kid 刷新一次)
    Note over A: PyJWT 严格验签 (仅白名单 RS*/ES*/PS*，禁 alg=none)；<br/>校验 iss / aud / exp / iat / nbf / nonce == tx.nonce / sub
  else 飞书 OAuth v2
    A->>IdP: GET /open-apis/authen/v1/user_info (Bearer access_token)
    Note over A: 校验 code == 0，提取 union:{union_id} 或 open:{open_id}
  end
  Note over A: 绑定 / 登录 / 受控 JIT 注册（全流程在 lock_account_writes 事务锁下执行）
  A-->>B: 302 Redirect -> tx.next (登录态种下 coranto_session HttpOnly Cookie)
```

关键安全防线：
1. **防 CSRF 与防重放**：`state` 通过 Redis `GETDEL` 原子单次消费，同时与 HttpOnly `coranto_oauth_state` 浏览器绑定 Cookie（`Path=/api/v1/auth/oauth`、`SameSite=Lax`）常量时间比对，彻底堵死 Login CSRF、Link CSRF 与回调重放；
2. **防授权码截获与注入**：强制 PKCE `S256`（`code_verifier` 仅存服务端 Redis，`code_challenge` 发往 IdP）；OIDC 强制携带并验证 `id_token` 中的 `nonce`；
3. **防 JWT 算法混淆**：引入 `PyJWT[crypto]>=2.10,<3`（复用已有 `cryptography`），仅允许非对称算法白名单 `["RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "PS256"]`，严禁 `none` 与 `HS*`；
4. **防 Open Redirect**：`next` 仅接受与前端 `routes.tsx` 对齐的站内相对路径正则（不含 `//`、scheme 或反斜杠），不合法一律回退 `/reader`；
5. **防 CSP 冲突**：前端通过普通页面跳转（`<a href="/api/v1/auth/oauth/{slug}/start">` 或 `window.location.assign`）发起授权，不通过跨站 `<form>` 提交，保持 `docker/nginx.conf` 的 `form-action 'self'` 不松动；
6. **严格隔离 API Key 与 OAuth 公开流**：`GET /auth/oauth/providers`、`GET /auth/oauth/{slug}/start?intent=login` 与 `GET /auth/oauth/{slug}/callback` 对未登录浏览器公开，但只要请求携带 `Authorization` 请求头即直接拒绝（`403 SESSION_REQUIRED`，绝不回退读取 Cookie）；`intent=link` 与 `GET/DELETE /auth/oauth/identities*` 强制要求 `SessionSignedIn`（与第 3.2、9.1 节完全一致）。

### 6.3 已有账号绑定、防账户接管与管理员准入策略

1. **账号绑定模型（`user_external_identities`）**：
   - 以 `(provider_slug, external_subject)` 与 `(user_id, provider_slug)` 双唯一约束记录映射，支持单用户绑定多个外部身份（如同时绑定飞书与企业 OIDC）且互不冲突；
   - 已有本地用户在「个人设置 → 外部账号绑定」（`/settings?tab=connections`）点击「绑定」完成 `intent=link` 授权；若该外部身份已归属他人，直接拒绝并提示冲突，严禁劫持。
2. **防账户接管默认值**：
   - `auto_link_by_verified_email` **默认为 `false`**：未绑定外部身份的用户登录时，即使 IdP 返回了与站内某账号相同的邮箱，系统**绝不**静默合并登录，而是返回 `oauth_error=email_exists_bind_required` 引导用户先用本地密码登录并在个人设置中显式绑定；
   - 仅当管理员显式开启 `auto_link_by_verified_email = true` **且** IdP 断言 `email_verified = true` 时，才允许按小写邮箱自动关联至已启用的站内账号。
3. **新用户准入与默认角色**：
   - `auto_register` **默认为 `false`**（关闭自助注册，未绑定用户提示联系管理员）；
   - 开启 `auto_register = true` 后，若配置了 `allowed_email_domains`，强制要求 IdP 返回已验证邮箱且域名命中白名单；新用户按 `default_role`（默认 `'member'`；选 `'admin'` 时管理界面给出高危提示）与 `settings.coranto_default_user_daily_token_quota` 创建。
4. **OAuth 专属账号的密码与防锁死约束**：
   - JIT 创建的外部账号 `password_hash` 写入不可登录哨兵值 `"!oauth:" + secrets.token_hex(16)`；
   - `security.verify_password` 对 `password_hash.startswith("!")` 直接返回 `False`（绝不依赖 Argon2 异常细节），防止本地密码表单被绕过；
   - `UserView` 补充 `has_local_password: bool`（`not user.password_hash.startswith("!")`）；在 `/settings?tab=profile` 中，当 `has_local_password == false` 时允许用户直接设置初始本地密码（无需填写旧密码）；
   - 解绑外部账号（`DELETE /api/v1/auth/oauth/identities/{id}`）时，若用户既无本地密码又只剩这最后一个外部绑定，服务端拒绝并返回 `409 CANNOT_UNLINK_LAST_AUTH`（「请先设置本地密码，再解绑唯一的外部登录方式」）。

---

## 7. 团队共享源包与共享提示词模板库设计

### 7.1 团队共享源包（`source_packs` / `source_pack_items`）

1. **不可逾越的安全红线（写时 + 读时双重守卫）**：
   - 仅允许打包满足 `Source.visibility == 'shared' AND Source.owner_user_id IS NULL AND Source.encrypted_credentials IS NULL AND Source.deleted_at IS NULL` 且非 `single_import` 模式的公开信息源；
   - **写时校验（`POST /api/v1/source-packs`、`PATCH /api/v1/source-packs/{id}`）**：
     - 提交的 `source_ids`（`1..50` 项）必须均在发布者本人当前活跃订阅内（防止通过 UUID 探测他人或全站源）；
     - 任一 `source_id` 若为 `visibility = 'private'`、存在 `encrypted_credentials` 或属于 `single_import`，整次提交直接拒绝并返回 `422 PRIVATE_SOURCE_FORBIDDEN`（「共享源包仅允许包含不含私有凭据的公开信息源。」）；
     - 仅保存公开源引用 `source_id` 与推荐说明 `note`，绝不拷贝任何用户私有订阅设置或凭据。
   - **读时校验（`GET /api/v1/source-packs*`、`POST /api/v1/source-packs/{id}/subscribe`）**：
     - 查询成员源时强制叠加 `Source.visibility == 'shared' AND Source.owner_user_id IS NULL AND Source.encrypted_credentials IS NULL AND Source.deleted_at IS NULL`；若源后续被软删除，自动过滤且不影响源包浏览与其余源订阅；
     - 响应仅暴露公开源的非敏字段（`id`、`title`、`source_type`、`site_url`、`feed_url`、`health_status`、`note`、`already_subscribed`）。
2. **权限与归属**：
   - 所有已登录成员与管理员均可浏览源包、发布源包与一键订阅；
   - 仅源包作者（`created_by_user_id == identity.user.id`）或管理员（`role == "admin"`）可编辑或删除源包；
   - 仅管理员可切换 `is_official`（团队官方推荐徽标与置顶排序）。
3. **一键订阅 / 导入闭环（`POST /api/v1/source-packs/{id}/subscribe`）**：
   - 请求体支持：`group_id: UUID | None`（导入至已有个人分组）、`create_group_name: str | None`（自动创建或复用同名个人分组，与 `group_id` 互斥）、`source_ids: list[UUID] | None`（留空则全选包内全部可用公开源）；
   - 复用 `source_service.subscribe_existing_source(db, user_id, source, source.title, group_id)`，**直接复用共享规范层 `Source` 与历史已加工文章，不产生重复抓取或重复 Token 消耗**；
   - 返回 `PackSubscribeResult(subscribed, existing, skipped, group_id)`。

### 7.2 团队共享提示词 / 报告模板库（`report_templates` 扩展）

1. **三层可见性模型**：
   - 扩展 `report_templates` 新增 `visibility VARCHAR(16) NOT NULL DEFAULT 'private'`（枚举 `'system'` / `'shared'` / `'private'`）与 `forked_from_id UUID NULL REFERENCES report_templates(id) ON DELETE SET NULL`；
   - 迁移 `0013` 将既有 `is_system = TRUE` 模板回填为 `visibility = 'system'`，其余个人模板保持 `'private'`，并保持 `is_system` 字段完全向后兼容；
   - `report_service.templates_query(user_id)` 返回三类模板：`visibility = 'system'` + `visibility = 'shared'` + `visibility = 'private' AND user_id = :user_id`，**绝不返回他人私有模板**。
2. **发布、浏览、使用、复制派生与归属权限**：
   - 任何登录用户创建个人模板时可直接选择 `visibility = "private"` 或 `"shared"`（默认 `"private"` 兼容既有调用），也可在编辑时将自己的个人模板发布为团队共享或撤回为私有；
   - 团队共享模板可被全团队成员直接用于「选材与报告」、定时简报计划、REST API、CLI 与 MCP 成稿（生成时仍冻结 `template_snapshot`，后续源模板变更或删除不影响已归档报告）；
   - 新增 `POST /api/v1/report-templates/{id}/fork`（Scope `write:reports`），将任意可见的系统模板或团队共享模板一键复制派生为当前用户的个人模板（`visibility = 'private'`、`forked_from_id = source.id`），支持在前端编辑器继续定制；
   - **归属与编辑权限**：
     - 系统模板（`system`）：全员只读（`403`）；
     - 私有模板（`private`）：仅 `user_id == current_user.id` 可读/改/删（他人访问返回 `404` 不泄露存在性）；
     - 团队共享模板（`shared`）：仅作者（`user_id == current_user.id`）或管理员（`role == "admin"`）可执行 `PATCH` / `DELETE`（其他成员尝试修改返回 `403 FORBIDDEN` 并提示可复制派生）；管理员将他人共享模板撤回为 `private` 时，保留原 `user_id` 归属不变。

---

## 8. PostgreSQL 增量 Schema 与线性 Alembic 迁移链

### 8.1 线性迁移链规划（承接 `0010_phase3_scheduled_reports`）

严禁修改 `0001`–`0010` 历史迁移；修改历史表 CHECK 约束一律沿用 `0008`/`0010` 通过 `pg_constraint` 动态查删后重建稳定命名约束的模式。

| 迁移版本 | `down_revision` | 所属 Stage | 核心变更内容 |
|---|---|---|---|
| `0011_phase4_api_keys` | `0010_phase3_scheduled_reports` | Stage 2 | 新建 `user_api_keys` 表及索引；动态扩展 `reports.trigger_mode` 约束纳入 `'api'`、`'mcp'` |
| `0012_phase4_oauth_oidc` | `0011_phase4_api_keys` | Stage 4 | 新建 `oauth_providers` 与 `user_external_identities` 表及唯一索引 |
| `0013_phase4_team_sharing` | `0012_phase4_oauth_oidc` | Stage 5 | 新建 `source_packs` 与 `source_pack_items` 表；`report_templates` 新增 `visibility`、`forked_from_id`，回填系统模板并重建范围 CHECK 约束与共享索引 |

### 8.2 新增与扩展表结构明细

#### 1. `user_api_keys` 与 `reports` 扩展（`0011_phase4_api_keys`）

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `id` | `UUID PRIMARY KEY` | 密钥记录 ID（UUIDv7） |
| `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 归属用户（强隔离） |
| `name` | `VARCHAR(128) NOT NULL` | 用户自定义名称（如「本地 CLI」「Claude Desktop」） |
| `key_prefix` | `VARCHAR(24) NOT NULL` | 脱敏前缀（`crk_<8hex>`），不含秘密后缀 |
| `key_hash` | `CHAR(64) NOT NULL UNIQUE` | 完整密钥的不可逆 SHA-256 十六进制哈希 |
| `scopes` | `JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(scopes) = 'array')` | 授权 Scope 列表 |
| `expires_at` | `TIMESTAMPTZ NULL` | 过期时间（`NULL` 表示永不过期） |
| `last_used_at` | `TIMESTAMPTZ NULL` | 最近使用时间（节流更新） |
| `last_used_ip` | `VARCHAR(64) NULL` | 最近使用来源 IP |
| `revoked_at` | `TIMESTAMPTZ NULL` | 吊销时间（非空立即失效） |
| `created_at` | `TIMESTAMPTZ NOT NULL DEFAULT now()` | 创建时间 |

- 索引：`idx_user_api_keys_user (user_id, created_at DESC)`、`idx_user_api_keys_active (user_id) WHERE revoked_at IS NULL`。
- `reports.trigger_mode` CHECK 约束动态更新为 `('manual', 'scheduled', 'schedule_manual', 'api', 'mcp')`。

#### 2. `oauth_providers` 与 `user_external_identities`（`0012_phase4_oauth_oidc`）

- **`oauth_providers`**：

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `id` | `UUID PRIMARY KEY` | Provider ID（UUIDv7） |
| `slug` | `VARCHAR(64) NOT NULL UNIQUE` | URL 安全标识（`^[a-z0-9][a-z0-9_-]{0,63}$`） |
| `provider_type` | `VARCHAR(24) NOT NULL CHECK (provider_type IN ('feishu', 'oidc'))` | 协议类型 |
| `display_name` | `VARCHAR(128) NOT NULL` | 登录页与管理页展示名 |
| `is_enabled` | `BOOLEAN NOT NULL DEFAULT FALSE` | 启用开关（默认关闭） |
| `client_id` | `VARCHAR(255) NOT NULL` | 客户端 ID / 飞书 App ID |
| `encrypted_client_secret` | `TEXT NOT NULL` | AES-256-GCM 密文（AAD `oauth_providers:{id}:encrypted_client_secret`） |
| `credential_updated_at` | `TIMESTAMPTZ NULL` | 密钥更新时间 |
| `issuer_url` | `VARCHAR(512) NULL` | OIDC Issuer URL（支持 Discovery） |
| `authorize_url` / `token_url` / `userinfo_url` / `jwks_uri` | `VARCHAR(512) NULL` | 显式端点（飞书默认官方 v2/v1 端点；OIDC 可由 Discovery 补全） |
| `scopes` | `VARCHAR(512) NOT NULL DEFAULT ''` | 请求 Scope 字符串 |
| `auto_register` | `BOOLEAN NOT NULL DEFAULT FALSE` | 是否允许未绑定新用户自助准入 |
| `default_role` | `VARCHAR(16) NOT NULL DEFAULT 'member' CHECK (default_role IN ('member', 'admin'))` | 新用户默认角色 |
| `allowed_email_domains` | `JSONB NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(allowed_email_domains) = 'array')` | 准入邮箱域名白名单 |
| `auto_link_by_verified_email` | `BOOLEAN NOT NULL DEFAULT FALSE` | 是否允许按已验证邮箱自动关联既有账号（默认关） |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT now()` | 时间戳 |

- **`user_external_identities`**：

| 字段 | 类型与约束 | 说明 |
|---|---|---|
| `id` | `UUID PRIMARY KEY` | 绑定记录 ID |
| `user_id` | `UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE` | 关联站内用户 |
| `provider_slug` | `VARCHAR(64) NOT NULL` | 对应 Provider slug（兼容 DB 与 env 托管） |
| `provider_type` | `VARCHAR(24) NOT NULL CHECK (provider_type IN ('feishu', 'oidc'))` | 协议类型 |
| `external_subject` | `VARCHAR(255) NOT NULL` | 稳定外部主体 ID（OIDC `sub` / 飞书 `union:...` 或 `open:...`） |
| `external_email` | `VARCHAR(255) NULL` | 最近同步的外部邮箱展示 |
| `external_name` | `VARCHAR(255) NULL` | 最近同步的外部昵称展示 |
| `created_at` / `last_login_at` | `TIMESTAMPTZ` | 绑定与最近登录时间 |

  - 唯一约束与索引：`uq_external_identity_subject UNIQUE (provider_slug, external_subject)`、`uq_external_identity_user_provider UNIQUE (user_id, provider_slug)`、`idx_user_external_identities_user (user_id)`。

#### 3. `source_packs`、`source_pack_items` 与 `report_templates` 扩展（`0013_phase4_team_sharing`）

- **`source_packs`**：`id UUID PK`、`name VARCHAR(128) NOT NULL`、`slug VARCHAR(96) NOT NULL UNIQUE`、`description VARCHAR(512) NOT NULL DEFAULT ''`、`category VARCHAR(64) NOT NULL DEFAULT ''`、`created_by_user_id UUID NULL REFERENCES users(id) ON DELETE SET NULL`、`is_official BOOLEAN NOT NULL DEFAULT FALSE`、`created_at`、`updated_at`。索引：`idx_source_packs_updated (is_official DESC, updated_at DESC)`。
- **`source_pack_items`**：`pack_id UUID NOT NULL REFERENCES source_packs(id) ON DELETE CASCADE`、`source_id UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE`、`sort_order INT NOT NULL DEFAULT 0`、`note VARCHAR(255) NOT NULL DEFAULT ''`、`added_at TIMESTAMPTZ NOT NULL DEFAULT now()`、`PRIMARY KEY (pack_id, source_id)`。索引：`idx_source_pack_items_source (source_id)`。
- **`report_templates` 扩展**：
  - `ADD COLUMN visibility VARCHAR(16) NOT NULL DEFAULT 'private'`
  - `ADD COLUMN forked_from_id UUID NULL REFERENCES report_templates(id) ON DELETE SET NULL`
  - 回填：`UPDATE report_templates SET visibility = 'system' WHERE is_system = TRUE`
  - 动态重建约束：`ck_report_templates_visibility CHECK (visibility IN ('private', 'shared', 'system'))`、`ck_report_templates_scope CHECK ((visibility = 'system' AND is_system = TRUE AND user_id IS NULL) OR (visibility IN ('private', 'shared') AND is_system = FALSE AND user_id IS NOT NULL))`
  - 索引：`idx_report_templates_shared ON report_templates (updated_at DESC) WHERE visibility = 'shared'`。

---

## 9. REST API 契约与 `docs/frontend-standard/`（v1.0.0）映射

### 9.1 新增与扩展端点总览

`backend/app/main.py` 同步将 `/api/v1/api-keys`、`/api/v1/mcp`、`/api/v1/source-packs` 加入 `Cache-Control: no-store` 列表（`/api/v1/auth/` 与 `/api/v1/admin/` 已包含）。

| Stage | 方法与路径 | 鉴权与 Scope 要求 | 说明 |
|---:|---|---|---|
| **2** | `GET /api/v1/api-keys` | `SessionSignedIn` | 列出当前用户全部 API Key（仅脱敏 `key_prefix`，含状态与最近使用时间） |
| **2** | `POST /api/v1/api-keys` | `SessionSignedIn` | 创建 API Key（`201`，一次性返回 `secret_key`） |
| **2** | `DELETE /api/v1/api-keys/{id}` | `SessionSignedIn`（仅本人） | 立即吊销 API Key（`204`） |
| **2** | `GET /api/v1/articles/search` | `SignedIn` + `read:articles` | 关键词 / 语义 / 混合 RRF 检索，严格隔离与优雅降级 |
| **2** | `POST /api/v1/reports` *(扩展)* | `SignedIn` + `write:reports` | 向后兼容新增 `filters`、`max_articles` 与 `execution_mode="stream"\|"async"` |
| **3** | `POST/GET/DELETE /api/v1/mcp` | `Bearer API Key` + `mcp` (+ 工具领域 Scope) | 原生 Streamable HTTP MCP Server（拒绝 Cookie，带 `Origin` 防护） |
| **4** | `GET /api/v1/auth/oauth/providers` | 公开免登录（带 `Authorization` 头拒绝，`403 SESSION_REQUIRED`） | 返回已启用的外部登录提供商非敏列表（未配置时返回 `[]`） |
| **4** | `GET /api/v1/auth/oauth/{slug}/start` | `intent=login` 公开（带 `Authorization` 头拒绝）；`intent=link` 须 `SessionSignedIn` | 签发一次性 `state` / `nonce` / PKCE 并重定向至 IdP |
| **4** | `GET /api/v1/auth/oauth/{slug}/callback` | 公开，验一次性 `state` + 绑定 Cookie（带 `Authorization` 头拒绝；`tx.intent=link` 另验 Session 归属 `tx.user_id`） | 完成回调验签、登录/绑定/受控 JIT 并 302 跳转站内路径 |
| **4** | `GET /api/v1/auth/oauth/identities` | `SessionSignedIn` | 列出当前用户已绑定的外部身份 |
| **4** | `DELETE /api/v1/auth/oauth/identities/{id}` | `SessionSignedIn`（仅本人） | 解绑外部身份（无本地密码且唯一外部绑定时返回 `409`） |
| **4** | `GET/POST/PATCH/DELETE /api/v1/admin/oauth-providers*` | `Session` + `Admin` | 管理飞书/OIDC Provider（含只读 env 项列表与 `POST .../{id}/test` 测试） |
| **5** | `GET /api/v1/source-packs` / `GET /api/v1/source-packs/{id}` | `SignedIn` + `read:sources` | 浏览团队共享源包列表与详情（标注 `already_subscribed`） |
| **5** | `POST /api/v1/source-packs` | `SignedIn` + `write:sources` | 发布源包（强校验仅限本人已订阅的无凭据公开源） |
| **5** | `PATCH/DELETE /api/v1/source-packs/{id}` | `SignedIn` + `write:sources`（作者或 Admin） | 更新或删除源包（`is_official` 仅 Admin 可设） |
| **5** | `POST /api/v1/source-packs/{id}/subscribe` | `SignedIn` + `write:sources` | 一键订阅/导入源包中公开源至个人分组 |
| **5** | `GET/POST/PATCH/DELETE /api/v1/report-templates*` *(扩展)* | `SignedIn` + `read/write:reports` | 支持 `visibility: private\|shared`、返回 `owner_display_name`/`can_edit`、作者/Admin 编辑权限 |
| **5** | `POST /api/v1/report-templates/{id}/fork` | `SignedIn` + `write:reports` | 将系统或团队共享模板一键复制派生为个人模板 |

### 9.2 前端规范接入声明（按 `docs/frontend-standard/AI-INSTRUCTIONS.md` 第 3 节）

```text
本次范围：新增 /settings 个人设置路由（由侧栏底部账号区进入，不新增主导航第 7 项），增量扩展 /login、/admin?tab=oauth-providers、/sources?tab=packs、/reports?tab=templates 及 AppShell 登出缓存清理
规则来源与优先级：AGENTS.md（凭据零回显 / 隔离红线 / 防 CSRF / 防 SSRF） → docs/frontend-standard/FRONTEND-SPEC.md (v1.0) & project-brand.json
组件复用：复用既有 src/components/ui/（Button / Input / Textarea / Select / Checkbox / Badge / Card / Table / Dialog / Drawer / Toast / EmptyState / Skeleton / FormError）、Radix Tabs / Dialog 及既有 Admin / Sources / Reports 样式体系；浅深双主题统一消费 tokens.css 语义变量
页面模板：个人设置分页签表单与列表（/settings）、登录页增量外部入口（/login）、系统管理分页签配置列表+抽屉（/admin?tab=oauth-providers）、团队源包分页签列表+详情抽屉+一键订阅弹窗（/sources?tab=packs）、三分组模板库（/reports?tab=templates）
品牌：严格保留 docs/frontend-standard/project-brand.json（纯文字「邸报 Coranto」），零颜色令牌覆盖，保持主导航 6 项结构不变
差异与冲突：无冲突。API Key 一次性明文展示框使用等宽字体（--font-mono）、中性表面与明确复制按钮及关闭前确认提示，不依赖颜色单通道表达风险；OAuth Secret 延续 type="password" autoComplete="new-password" 只写不回显模式
验收计划：每个含 UI 的 Stage（Stage 2/4/5）均执行 python3 docs/frontend-standard/validate.py、git diff --exit-code -- docs/frontend-standard/、npm run typecheck/lint/test/build 及真实浏览器 CHECKLIST.md（浅/深主题 × 1440×900 / 1024×768 / 768×1024 / 390×844 / 320px × 200%/400% 缩放 × 全键盘路径 × 同数据浅深对照截图）；Stage 5 额外完成全站关键路由回归验证
```

### 9.3 关键界面交互与缓存隔离约束

1. **侧栏个人设置入口与登出缓存清理（`AppShell.tsx` & `routes.tsx`）**：
   - 将侧栏与移动端抽屉中的 `sidebar-account` 升级为可键盘聚焦的 `<NavLink to="/settings">`（含 `aria-current="page"` 样式、清晰 `focus-visible` 轮廓、窄屏高度 ≥ 44px），不改动上方 6 项主导航；
   - `routes.tsx` 的登录后安全重定向白名单正则加入 `settings`；
   - 登出时同步清理 `["api-keys"]`、`["oauth-identities"]`、`["oauth-providers"]`、`["source-packs"]`，防止同浏览器切换账号残留上一用户的 API Key 列表或共享源包订阅标记。
2. **一次性 API Key 展示与防误关（`ApiKeysPanel.tsx`）**：
   - 创建成功后在专用 Dialog 内以 `--font-mono` 展示完整明文、一键复制按钮与明确警示「此密钥仅展示一次，关闭后无法再次查看」；关闭对话框时清空前端组件内存中的明文状态；
   - 吊销 API Key 使用二次确认 Dialog，说明密钥名称与吊销后使用该密钥的 CLI / MCP 客户端将立即失效。
3. **动态登录页与只写凭据（`AuthPage.tsx` & `OAuthProviders.tsx`）**：
   - `/login` 仅在 `GET /api/v1/auth/oauth/providers` 返回非空列表时渲染分割线及外部登录次按钮，零配置时视觉与交互保持原样；
   - `/login` 仅将预定义白名单内的 `?oauth_error=` 错误码映射为固定简体中文说明，**绝不将任意 URL 参数原文渲染至页面**；
   - `/admin?tab=oauth-providers` 的 Client Secret 输入框使用 `type="password" autoComplete="new-password"`，编辑态留空保留旧值，环境变量托管项禁用编辑并标明来源。
4. **团队源包发布安全引导（`SourcePacksPanel.tsx`）**：
   - 「发布源包」抽屉默认仅列出当前用户已订阅且满足 `visibility === "shared" && !credential_configured` 的公开源，并明确提示「私有源及含访问凭据的源不可加入团队共享源包」（同时后端执行硬性校验，前端过滤仅作体验辅助）。

---

## 10. 安全/Mock 测试矩阵、发布文档收口、垂直切片路线与风险清单

### 10.1 不可回退安全与 Mock 测试矩阵（CI 必过）

1. **API Key 安全、隔离与 CSRF 边界（Stage 2）**：
   - 明文密钥仅在 `POST /api/v1/api-keys` 返回一次，数据库仅存 `key_hash`（断言明文不出现在 DB、列表接口、`RedactionFilter` 日志及错误响应）；
   - 吊销或过期或用户停用后立即返回 `401`；超限频返回 `429 RATE_LIMITED` + `Retry-After`；
   - Scope 隔离测试：仅持 `read:articles` 的 Key 拒绝写文章/创建报告/连接 MCP（`403 INSUFFICIENT_SCOPE`）；任意 API Key 拒绝访问 `/api/v1/api-keys*`、`/api/v1/admin/*`、`/api/v1/auth/me/preferences`（`403 SESSION_REQUIRED`）；
   - CSRF 边界测试：携带 `Authorization: Bearer invalid` + 有效 `coranto_session` Cookie 必须返回 `401`（严禁回退至 Cookie）；纯 Cookie 写请求缺少合法 `Origin` 仍返回 `403 CSRF_REJECTED`；
   - 混合/语义检索隔离测试：构造 User A（私有源 P + 共享源 S）与 User B（仅共享源 S），即使查询向量与 P 相似度 `1.0`，User B 的 `/api/v1/articles/search` 绝对不返回 P；验证无 `embedding_model` 或配额耗尽时 `hybrid` 优雅降级为 `keyword`，且语义检索计入个人日配额。
2. **原生 MCP Server、Nginx 代理与 `coranto` CLI（Stage 3）**：
   - MCP 端到端协议测试（覆盖 `initialize`、`tools/list`、`tools/call`、`resources/list`、`resources/templates/list`、`resources/read` 及 Streamable HTTP 流式响应）：验证无鉴权 `401`、缺 `mcp` 或领域 Scope `403`、Cookie 认证被拒、非法 `Origin` 被拒、吊销 Key 后立即失效、User B 无法读取 User A 私有文章/聚类/报告（统一 `NOT_FOUND`）、`generate_report` 严格校验日配额并生成带 `[n]` 引用的报告；
   - `docker/nginx.conf` 配置校验与 `nginx -t` 通过，静态断言 `/api/v1/mcp` 开启无缓冲/无压缩/600s 超时、保留 `proxy_pass_header`，且未单独声明 `proxy_set_header` 破坏 `server` 级反代头继承（若显式声明则须包含全部 4 条 `server` 级反代头）；
   - `cli/` 单元测试全覆盖（`httpx.MockTransport`）：`0600` 权限、脱敏 `config show`、非回环明文 HTTP 拦截、`--output json` 纯净 stdout、全部子命令及退出码（0/1/2/3/4/5）。
3. **飞书 OAuth / OIDC 全流程 Mock IdP 测试（Stage 4）**：
   - 未配置时 `/auth/oauth/providers == []`、`/setup` 前 OAuth 端点 `403 SETUP_REQUIRED`、既有本地注册/登录零回归；
   - 启动纯本地 Mock OIDC Provider（测试运行期生成临时 RSA 密钥对，提供 Discovery + JWKS + `/authorize` + `/token` + `/userinfo`）与本地 Mock 飞书 OAuth IdP：
     - 完整验证授权码 + PKCE `S256` 校验 + `nonce` 校验 + JWKS 验签；
     - 安全负测：`state` 重放被 `GETDEL` 拒绝、缺失或伪造 `coranto_oauth_state` Cookie 被拒绝（防 Login/Link CSRF）、伪造 `alg=none` / 错误签名 / 错误 `aud` / 错误 `nonce` 的 ID Token 被拒绝、跨站 `next=https://evil.test` 被拒绝、未允许内网 IdP 主机触发 `SSRF_BLOCKED`；携带 `Authorization` 请求头访问 `/auth/oauth/providers`、`/start?intent=login` 或 `/callback` 直接返回 `403 SESSION_REQUIRED`（不回退 Cookie），使用 API Key 访问 `/start?intent=link`、`/identities*` 或 `/admin/oauth-providers*` 返回 `403 SESSION_REQUIRED`；
     - 账号策略测试：`auto_register=false` 拒绝未知新用户、`allowed_email_domains` 拒绝非白名单域名、`auto_link_by_verified_email=false` 阻止同名邮箱静默接管、已有用户显式绑定与解绑、OAuth 专属账号首次设密及防解绑最后登录方式（`409 CANNOT_UNLINK_LAST_AUTH`）；
     - 零真实密钥与零明文 `client_secret` 回显。
4. **团队共享源包与共享模板隔离测试（Stage 5）**：
   - 尝试将私有源、含 `encrypted_credentials` 的源、他人未订阅源或微信单篇导入源打包发布，全部返回 `422`；
   - User A 发布纯共享源包 → User B 浏览并一键订阅至新分组 → 复用既有共享 `Source` 与文章且零重复 `Source` 行；非作者普通成员尝试编辑/删除他人源包返回 `403`，Admin 可管理并切换 `is_official`；
   - 共享模板：User A 发布 `shared` 模板 → User B 可列表可见、用于报告与定时简报、一键 `fork` 派生为个人私有模板；User B 不可读取 User A 的 `private` 模板（`404`），不可编辑/删除 User A 的 `shared` 模板（`403`）；Admin 撤回 User A 的共享模板后仍归属 User A。

### 10.2 发布前文档收口约定（Stage 5）

Stage 5 合并前必须完成以下文档与配置收口，使后续正式发版与线上平滑升级开箱就绪：
1. **`README.md` 与 `README.en.md`**：
   - 更新顶栏状态为已实现 Phase 1–4 完整能力；
   - 补充 Phase 4 章节：API Key 与外部 REST API（链接 `docs/api.md`）、原生 MCP Server 接入与 Zoraxy/Nginx 流式代理配置、官方 `coranto` CLI 快速上手（链接 `cli/README.md` / `cli/README.en.md`）、飞书 OAuth / OIDC 环境变量与后台配置说明（含默认关闭与回调地址说明）、团队共享源包与模板库使用说明；
   - 对照 `docker-compose.yml` 与 `.env.example` 完整同步 Portainer Stack 环境变量表格。
2. **`CHANGELOG.md`**：
   - 在 `## 未发布` 下按 Keep a Changelog 规范系统整理汇总 Phase 2、Phase 3 与 Phase 4 全部用户可见变更（新增 / 变更 / 安全 / 部署与升级迁移），清晰记录从 `v0.1.1`（`0003_reports`）至 `0013_phase4_team_sharing` 的完整线性 Alembic 迁移链、新增三镜像（含 `coranto-sandbox`）与新增环境变量说明、升级前备份与回退指引。
3. **配置一致性校验**：
   - `.env.example`、`docker-compose.yml`、`docker-compose.build.yml`、`docker-compose.dev.yml` 保持全部新环境变量默认值安全（OAuth 默认全空关闭、`CORANTO_SANDBOX_URL` 与隔离约束不回退）且通过 CI `docker-check` 校验。

### 10.3 有序垂直切片实施计划（Stage 1–5）

每个 Stage 均为独立可合并、可端到端验证的垂直切片，严格按顺序独立验收并 squash 合并至 `main` 后推进下一 Stage：

| Stage | 垂直切片 | 线性迁移 | 核心交付闭环与独立验收门槛 |
|---:|---|---|---|
| **Stage 1** | Phase 4 技术架构方案（本文档） | — | `docs/architecture-phase4.md`；`validate.py` 通过且未修改 `docs/frontend-standard/` |
| **Stage 2** | 用户级 API Key、个人设置页与版本化外部 REST API 闭环 | `0011_phase4_api_keys` | `user_api_keys` 哈希存储与一次性明文展示、`logging.py` `crk_*` 脱敏、Bearer/Session 双模鉴权与防 CSRF 降级、Scope 守卫与 Redis 限频、`GET /api/v1/articles/search`（关键词/语义/混合 RRF 检索与优雅降级）、`POST /api/v1/reports` 筛选选材与 `execution_mode="async"` ARQ 成稿、`/settings` 个人设置页（资料密码 + API Key 管理与接入指引）、`docs/api.md`；后端/前端测试 + 真实浏览器 `CHECKLIST.md` |
| **Stage 3** | 原生 MCP Server（Streamable HTTP）、Nginx 反代与官方 `coranto` CLI 闭环 | — | `/api/v1/mcp` 原生 Streamable HTTP MCP Server（11 Tools + 6 Resources，逐请求 API Key 鉴权、`Origin` 校验、双层 Scope、严格 `user_id` 隔离与日配额）、`docker/nginx.conf` `/api/v1/mcp` 无缓冲流式反代块、独立 `cli/` 轻量化 `coranto` CLI（`0600` 配置、`--output json`、全命令集与 SSE/异步报告导出、`cli/README.md` / `cli/README.en.md`）、CI 新增 `cli-ci`；后端/MCP/CLI 全量单测集成测试 + `nginx -t` + 全量 CI |
| **Stage 4** | 飞书 OAuth 与通用 OIDC 单点登录集成闭环 | `0012_phase4_oauth_oidc` | `oauth_providers`（AES-256-GCM 存 `client_secret` 只写不回显）+ 环境变量托管 + 默认关闭原则、`user_external_identities`、授权码 + `GETDEL` `state` + HttpOnly 绑定 Cookie + `nonce` + PKCE `S256` + JWKS 严格验签 + `SafeHttpClient.for_oauth`、账号绑定/解绑（防锁死与首次设密）、可控新用户准入与域名白名单、`/admin?tab=oauth-providers` + `/login` 动态入口 + `/settings?tab=connections`；纯本地 Mock OIDC & Mock 飞书 IdP 端到端测试 + 真实浏览器 `CHECKLIST.md` |
| **Stage 5** | 团队共享源包、共享提示词模板库与 Phase 4 全站验收/文档收口闭环 | `0013_phase4_team_sharing` | `source_packs` / `source_pack_items`（写读双重强制仅限无凭据公开源、发布/浏览/一键订阅至分组）、`report_templates` 团队共享与一键复制派生（作者/Admin RBAC、兼容报告与定时简报）、`/sources?tab=packs` + `/reports?tab=templates` + CLI `packs` 子命令；全站前端 `CHECKLIST.md` 回归与 `README.md` / `README.en.md` / `CHANGELOG.md` / Compose / `.env.example` / `docs/api.md` 发布前收口 |

### 10.4 关键技术取舍与风险缓解清单

| 风险项 | 潜在影响 | 缓解措施 |
|---|---|---|
| **Bearer API Key 引入导致浏览器 CSRF 防护被绕过** | 跨站页面借浏览器自动附带的 `coranto_session` Cookie 执行写操作 | `main.py` 仅在请求带 `Authorization: Bearer ...` 时跳过 `check_origin`，且 `security.py` 在检测到 `Authorization` 头时**严禁回退**读取 Cookie；同时 API Key 禁止访问管理后台、密钥管理与账号设置端点 |
| **MCP Server 成为跨用户私有数据泄露或 DNS Rebinding 通道** | 越权读取他人私有源/报告，或本地恶意网页调用内网 MCP | `/api/v1/mcp` 仅接受逐请求 Bearer API Key（无状态即时吊销、拒绝 Cookie），强制校验 `Origin` 白名单，所有 Tool/Resource 叠加 `mcp` + 领域 Scope 并统一经 `visible_articles(user_id)` / `user_id` 查询与 `Quota` 计费 |
| **上游 Zoraxy / Nginx 缓冲导致 MCP Streamable HTTP 卡顿或断流** | AI Agent 工具调用长时间无响应或流式心跳丢失 | 内置 `docker/nginx.conf` 为 `location = /api/v1/mcp` 关闭 `proxy_buffering`/`proxy_request_buffering`/`proxy_cache`/`gzip`、设 `600s` 超时，不覆写 `proxy_set_header` 以继承 `server` 级反代头与请求透传头，并以 `proxy_pass_header` 保留 `X-Accel-Buffering`/`Mcp-Session-Id`/`MCP-Protocol-Version`；同步写入中英文 README 与 `docs/api.md` 反代清单 |
| **OAuth / OIDC 遭遇 Login/Link CSRF、重放、JWT 伪造或邮箱接管** | 攻击者劫持管理员或成员账号 | `state` 经 Redis `GETDEL` 原子单次消费 + HttpOnly 浏览器绑定 Cookie；强制 PKCE `S256` 与 OIDC `nonce`；JWKS 验签仅允许非对称算法白名单；`auto_link_by_verified_email` 与 `auto_register` 均默认关闭；外部账号默认哨兵密码不可用于本地密码登录 |
| **团队共享源包意外暴露私有源凭据或私有源配置** | 跨用户泄露私有 Cookie、签名 Feed URL 或内网桥接细节 | 写时校验 `source_rows(user_id)` + `visibility='shared'` + `encrypted_credentials IS NULL` + 禁止 `single_import`；读时再次以数据库条件兜底过滤；仅保存公开源引用 ID，订阅直接复用规范共享源 |
| **新增 MCP / PyJWT 依赖破坏 `httpcore==1.0.9` 锁定导致 SSRF TLS SNI 回归** | `SafeHttpClient` IP 钉扎 HTTPS 握手失败 | `backend/pyproject.toml` 显式保留 `httpcore==1.0.9` 约束并通过既有 `test_ssrf.py` 回归校验；`cli/` 独立目录与锁文件零耦合后端依赖 |
| **Phase 4 界面叠加破坏 `docs/frontend-standard/` 导航与密度约束** | 侧栏拥挤、深色模式漏白或表单/弹层键盘失焦 | 保持 6 项一级导航，个人设置由侧栏账号区进入；共享源包与 OAuth 配置均复用既有 Radix Tabs/Table/Drawer 原语与 `tokens.css` 语义变量；每个 UI Stage 强制跑通 `validate.py` 与多视口浅深真实浏览器 `CHECKLIST.md` |
