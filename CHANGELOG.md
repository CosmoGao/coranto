# 更新记录

本文记录 Coranto（邸报）的用户可见变更，采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 格式，版本按从新到旧排列。

## 未发布 [Unreleased]

- 管理员可配置 Codex、agy、CodeBuddy 或 Grok Build 原生订阅服务，在网页中完成授权、测试连接和注销。Runner 凭据按服务持久化，向量模型可独立绑定 HTTP 服务。
- 入库自动 AI 加工支持全局开关和信息源覆盖。文章详情支持按需生成摘要，未加工的文章也可使用原文生成向量。
- 从 v0.2.4 升级会依次应用 `0018_ai_enrichment_controls` 和 `0019_cli_native_providers`。原 HTTP 部署可保持 CLI profile 关闭。启用原生服务时，使用同版本的 Web、Backend/Worker、Runner，配置内部 Token 并备份 `cli_homes`。回退前切回可用 HTTP 服务，按升级前的同一恢复点还原数据、配置和密钥。

## [v0.2.4](https://github.com/CosmoGao/coranto/releases/tag/v0.2.4) - 2026-12-09

附注标签 `v0.2.4` 指向提交 `4a18bd1d9e4786231e8d4306b516474a3851fda9`。[标签 CI](https://github.com/CosmoGao/coranto/actions/runs/48219323758) 七项检查全部通过。

以下固定引用均支持 `linux/amd64` 和 `linux/arm64`。本次核验时，各镜像的 `v0.2.4`、`0.2` 和 `latest` 指向同一 index digest。

- Backend 和 Worker 使用 `ghcr.io/cosmogao/coranto-backend:v0.2.4@sha256:f74f6edaff3db49549efe7580a564663f5ddb2576255b74816d06d0854124363`。
- Web 使用 `ghcr.io/cosmogao/coranto-web:v0.2.4@sha256:202b45e85879eed20da17287b837398ddb5398b7477751fec1dcbd9a4c19e123`。
- Sandbox 使用 `ghcr.io/cosmogao/coranto-sandbox:v0.2.4@sha256:278a822ddb11d1fa61d18cff2f0f12542d80c689362bbe81d0b39caa408da98e`。

本节发布记录和镜像核验结果由单独的文档 PR 归档，正式标签保持在上述提交。

### 新增

- 文章详情保留上次摘要失败原因，可点「重试摘要」查看本次进度和结果。私有文章由所有者重试。共享文章由能查看该文的管理员重试，普通订阅者可查看状态。[单篇重试 #34](https://github.com/CosmoGao/coranto/pull/34)
- 阅读器支持「仅看摘要失败」。勾选本页文章后点「补跑所选摘要」，确认框列出计入个人配额和共享预算的篇数。提交后可查看成功、失败和跳过的逐篇结果。同一失败版本重复提交只会认领一次。[批量补跑 #35](https://github.com/CosmoGao/coranto/pull/35)
- 重试按执行时的 UTC 日配额计费。个人日上限 `0` 表示不限，共享日上限 `0` 会拦截共享加工。

### 从 v0.2.3 升级

1. 暂停入口写入，等待在途任务结束。在同一停写窗口校验 PostgreSQL 逻辑导出与 PostgreSQL、Redis 卷备份。加密保管原 Stack 配置、环境及仍在使用的密钥，记录 v0.2.3 的固定镜像引用。
2. Backend 启动时从 `0015_report_generation_attempt` 迁到 `0016_article_enrichment_retry`，为 `article_enrichments` 增加可空的 `retry_id`。随后 `0017_enrichment_retry_batches` 创建 `enrichment_retry_batches` 和 `enrichment_retry_batch_items`。迁移保留历史摘要与配额，历史失败项不会自动入队。用 `docker compose exec backend alembic current` 核对 head，再验证就绪探针、Worker 和既有数据。
3. 如需回退，停止新版 Stack 并保留新版卷，将同一恢复点的 PostgreSQL、Redis 恢复到空卷，再以原配置、密钥和 v0.2.3 固定镜像启动。恢复后的数据截至备份时点。[备份与回退步骤](./README.md#升级前备份与回退)

## [v0.2.3](https://github.com/CosmoGao/coranto/releases/tag/v0.2.3) - 2026-12-08

附注标签 `v0.2.3` 指向提交 `bf0a68eaaae8cbf2d8a6d4126e6938b5bc29a1f1`。标签 CI 的 7 项检查均通过。[标签 CI](https://github.com/CosmoGao/coranto/actions/runs/48027888704)

三个公开镜像均提供 `linux/amd64` 和 `linux/arm64`，以下引用固定到各镜像的 OCI index digest。

- Backend 和 Worker 使用 `ghcr.io/cosmogao/coranto-backend:v0.2.3@sha256:54b9256e6887d7f1e1c28ee306faf385e474eb8e6520f7d9eba6855744807715`。
- Web 使用 `ghcr.io/cosmogao/coranto-web:v0.2.3@sha256:219e1eefc6e0f17b4410ccf6ecf2a12666a7a036a53d4d0ed26ea21756daaa5b`。
- Sandbox 使用 `ghcr.io/cosmogao/coranto-sandbox:v0.2.3@sha256:e8fabb2b33411f4e38495ad0e6b44db79eb5c4843301993c049fd2b0d52ecab9`。

本节发布证据在正式发布后补入主干。

### 新增

- 失败或已取消的报告可在生成预览、详情和历史列表选择「重试生成」。重试沿用原报告 ID、选材、模板快照和附加要求，并重新校验权限与配额。连续点击同一轮的重试只会启动一次。[报告 API](./docs/api.md)

### 修复

- 手动报告由 Worker 在后台成稿。切页、刷新或短暂断网后，可打开原报告续看进度和最终正文。重连不会重复调用模型，显式取消仍会停止本轮生成。
- 桌面阅读器右侧面板铺满可用宽度，消除宽屏外侧黑边。单栏正文保留阅读行宽，双语视图继续并排显示。

### 从 v0.2.2 升级

- 暂停入口写入并等待在途任务结束。备份并校验 PostgreSQL 逻辑导出及 PostgreSQL、Redis 数据卷，加密保管原 Stack 配置、环境、`CORANTO_SECRET_KEY` 和三张 v0.2.2 镜像的固定摘要。
- Backend 启动时从 `0014_llm_provider_thinking_config` 迁移至 `0015_report_generation_attempt`。已有报告的 `reports.generation_attempt` 初始为 1，历史用量记录的 `llm_usage_logs.report_attempt` 保持为空。用 `docker compose exec backend alembic current` 核对版本，并验证既有报告、用量记录、Worker 和就绪探针。
- 如需回退，停止新版 Stack，保留升级后的卷，将同一恢复点的 PostgreSQL 和 Redis 恢复到空卷，再以原配置、密钥和 v0.2.2 固定镜像启动。恢复后的数据截至备份时点。[备份与回退步骤](./README.md#升级前备份与回退)

## [v0.2.2](https://github.com/CosmoGao/coranto/releases/tag/v0.2.2) - 2026-12-08

附注标签 `v0.2.2` 指向提交 `89bfe4fa2e0644e7ceac91d48c8ebe1223f5ce09`。以下 GHCR 镜像引用固定到多架构 OCI index digest，支持 `linux/amd64` 与 `linux/arm64`。

- Backend 与 Worker 共用 `ghcr.io/cosmogao/coranto-backend:v0.2.2@sha256:3cd85158b868ee8e3c1a3dbe45aecea1a368378e2d8ed144b8226a86a127b47c`。
- Web 使用 `ghcr.io/cosmogao/coranto-web:v0.2.2@sha256:5f934e44f2e898a78982f30c6e3cb91d327968ee375f195cab7b687799ef1e7c`。
- Sandbox 使用 `ghcr.io/cosmogao/coranto-sandbox:v0.2.2@sha256:345918048b0e79ff89b2f27775be4d6d8f8939b36fcc1fcd04a9fce6cf005ae5`。

本段发版证据在正式发布后补入 `main`。不可变的 `v0.2.2` 标签保留发布时的更新记录。

### 修复

- 修复阅读器、情报大屏和报告正文渲染 Markdown 三级标题或插件生成的行内元素时可能出现的白屏。
- 路由发生意外错误时显示中文恢复页，可重新加载当前页面或返回阅读器。
- 无法识别的主题跟随系统，未知的报告状态和信息源健康状态显示「状态未知」。

### 从 v0.2.1 升级

- Schema 迁移数量为零，Alembic head 为 `0014_llm_provider_thinking_config`。升级前暂停写入并校验 PostgreSQL、Redis 和应用配置的备份，保管原加密密钥与固定镜像引用。升级后核对数据库版本、健康与就绪探针。回退时用上一版固定镜像、原配置和经过校验的恢复点启动服务。 [备份、升级与回退步骤](./README.md#升级前备份与回退)

## [v0.2.1](https://github.com/CosmoGao/coranto/releases/tag/v0.2.1) - 2026-12-08

Git tag `v0.2.1` 指向提交 `c7ca365314103f06992f30ca4e032577367ebff7`。以下 GHCR 镜像引用固定到多架构 OCI index digest，支持 `linux/amd64` 与 `linux/arm64`。

- Backend 与 Worker 共用 `ghcr.io/cosmogao/coranto-backend:v0.2.1@sha256:8e353f84053a6a604be1a3e69a90e11babf1a89206072ccf4e1b8953f22185c9`。
- Web 使用 `ghcr.io/cosmogao/coranto-web:v0.2.1@sha256:973e7daf4418c6acee240580bfcaf8540157adfa693b98f5d1c67ace19cf9436`。
- Sandbox 使用 `ghcr.io/cosmogao/coranto-sandbox:v0.2.1@sha256:fbae5b5b8021a2838ca8b6e2c7100b5d480525125c9520cb2371869daa429706`。

本段发版证据在正式发布后补入 `main`。不可变的 `v0.2.1` tag 保留发布时的更新记录。

### 新增

- 系统管理新增国内外 OpenAI 兼容提供商预设，含小米 MiMo 按量计费和国内 Token Plan。管理员可编辑预设地址，获取并筛选轻量、推理和向量模型列表，也可手工填写模型 ID。
- 轻量和推理模型可独立设置思考模式和深度。迁移 `0014_llm_provider_thinking_config` 保留现有模型服务配置，思考模式默认遵循服务商设置。

### 修复

- 兼容模型探测仅返回思考内容和多段正文的情况。结构化请求可降级至 JSON 对象或纯提示词并解析思考标签和代码围栏后的 JSON。报告流可接受多段正文、缺失用量和以 `[DONE]` 结束的兼容响应。
- 飞书 OAuth 支持用邮箱或企业邮箱自动绑定唯一的现有账号，两个邮箱命中不同账号时提示手动绑定。域名准入按实际用于绑定或注册的邮箱校验，自动注册优先使用企业邮箱。通用 OIDC 继续要求 `email_verified` 为布尔值 `true`。

### 安全

- 模型发现要求管理员浏览器会话，请求校验 DNS 并禁止跳转。更换 API 地址时须更换或清空凭据，模型列表和兼容性诊断会过滤凭据。

### 从 v0.2.0 升级

- 升级前暂停写入并校验 PostgreSQL、Redis 与应用配置的备份，保管原加密密钥和固定镜像引用。Backend 启动时从 `0013_phase4_team_sharing` 自动迁移至 `0014_llm_provider_thinking_config`。使用 `docker compose exec backend alembic current` 核对迁移版本。回退时先恢复迁移前的 PostgreSQL 和 Redis 数据，再用原配置和固定镜像启动。

## [v0.2.0](https://github.com/CosmoGao/coranto/releases/tag/v0.2.0) - 2026-12-07

Git tag `v0.2.0` 指向提交 `27ff9b62f0307cc8cbb05ff5920b736ff2afa5f8`。以下 GHCR 镜像引用固定到多架构 OCI index digest，支持 `linux/amd64` 与 `linux/arm64`。

- Backend 与 Worker 共用 `ghcr.io/cosmogao/coranto-backend:v0.2.0@sha256:8bed57d8420e320b7d6b95f0c9efc6663bb6b15c22852d912f214a97356ab0f1`。
- Web 使用 `ghcr.io/cosmogao/coranto-web:v0.2.0@sha256:ae3dc40ca5b0837a90b5bd6ed9d1f454c24b19cf6d9aa12c5ce82a48ab8269e5`。
- Sandbox 使用 `ghcr.io/cosmogao/coranto-sandbox:v0.2.0@sha256:8f509b23a655d76ad578af5ec6899d14274efae859fd649f12148c1731e7add8`。

本段发版证据在正式发布后补入 `main`。固定的 `v0.2.0` tag 保留发布时的更新记录。

### 新增

- 「个人设置」支持管理用户级 API Key、查看权限和最近使用时间、设定有效期和立即吊销。版本化 REST API 支持关键词、语义、混合检索及按筛选异步成稿。
- 原生 Streamable HTTP MCP Server 提供文章、信息源、标签、事件簇和报告工具与资源。官方 `coranto` CLI 支持多配置、结构化输出、文章检索、报告生成与 Markdown 导出。 [接口文档](./docs/api.md) · [CLI 手册](./cli/README.md)
- 管理后台和环境变量支持配置飞书 OAuth 与通用 OIDC。个人设置支持绑定和解绑外部账号，并为仅使用单点登录的账号设置本地密码。
- 团队可发布、浏览和按分组订阅共享源包。报告工作台新增团队共享模板，支持按原始归属管理，并将团队或系统模板复制到个人模板库。
- 情报大屏支持按用户保存布局。8 类组件可增删、显隐、调整宽度和排序，可键盘操作。全屏投屏支持浅深切换、时钟和可配置的后台刷新。
- 报告工作台支持日报、周报和 Cron 计划，配置 IANA 时区、回看窗口、组合筛选、模板和空结果跳过。定时成稿复用配额、分层综合和原文引用快照。
- 支持飞书机器人、SMTP 邮件及通用 Webhook 推送。计划可立即试跑，已完成报告可手动推送，运行和推送历史支持查看结果与重推。
- 默认模型服务可选配 1536 维向量模型。阅读器支持跨源近重合并和关联报道，大屏支持热点事件、多源对照及整簇加入选材篮。
- AI 抓取器工作室支持 Tier 2 沙箱渲染。可从 Tier 1 嗅探切换或直接创建 Tier 2 源，试跑 DOM 与 JSON 提取规则，再保存为可调度、可回滚、可诊断修复的采集源。
- AI 声明式抓取器工作室支持探测 RSS / Atom、JSON API 与静态 HTML，根据自然语言需求生成规则，试跑预览后可多轮微调并保存为定时采集源。规则版本可追溯与回滚。 [PR #13](https://github.com/CosmoGao/coranto/pull/13)
- 采集健康监控记录匹配条数、有效解析条数和解析率，在信息源和情报大屏展示连续失败、连续空结果和解析率下降告警。声明式源可一键生成 AI 修复提议，查看新旧规则差异和试跑样本后确认应用。 [PR #14](https://github.com/CosmoGao/coranto/pull/14)
- 管理员可托管和测试 WeWe-RSS、RSSHub 桥接服务。成员可选用托管服务，或填写公网 HTTPS 桥接 Feed 地址订阅公众号。支持 RSS、Atom 及 WeWe-RSS 的 JSON Feed。
- 「信息源」与「阅读器」支持异步导入单篇微信分享链接，按规范化 URL 与正文双重去重。文章保存在本人私有订阅中，入库后按个人配额执行 AI 加工。

### 变更

- 报告可直接按过滤条件选材，默认仍通过 SSE 成稿。选择异步模式时由 Worker 生成，归档可区分手动、计划、API 与 MCP 来源。
- 源包订阅复用公开信息源与历史加工成果。既有订阅保留原分组与偏好。系统和个人模板在升级后保留原有可见范围，报告仍使用生成时保存的模板快照。
- 计划按运行槽位幂等归档。临时推送失败在初次发送后最多重试三次，延迟依次为 30、120、300 秒。
- 迁移 `0008_phase3_semantic_clusters` 增加 pgvector HNSW 索引、用户事件簇与向量任务类型，向量调用纳入用量审计和日配额。
- 工作室原有 Tier 1 会话保留，Tier 2 渲染由独立沙箱镜像提供。
- 定时采集纳入声明式源和公众号桥接源。HTTP 304 不计为空结果，旧文去重后仍计为有效解析，以减少漂移误报。Token 审计支持抓取器生成、微调和漂移修复。

### 安全

- API Key 仅在创建时展示一次明文。服务端保存不可逆哈希并逐请求验证归属、角色、Scope 与限频。MCP 同时校验 Origin 和工具权限。
- 单点登录默认关闭。启用后使用一次性授权状态、浏览器绑定和 PKCE，OIDC 还校验 nonce 与身份令牌签名。Client Secret 加密、只写入，默认关闭自动注册和自动邮箱关联。
- 源包发布、读取和订阅时均校验公开范围与凭据状态，失效源从详情剔除。共享模板的编辑权限限制为作者和管理员，私有模板仅原作者可访问。
- 定时计划、通道和历史记录按用户隔离。Webhook URL、签名密钥、自定义请求头及 SMTP 账密经 AES-256-GCM 加密，只写不回显。
- Webhook 仅访问公网，校验 DNS 并钉扎目标 IP，禁止重定向。SMTP 同样钉扎 IP 并验证 TLS 主机名，拒绝邮件头换行。运维可通过 `CORANTO_SMTP_HOST_ALLOWLIST` 指定内网中继，链路本地和云元数据地址始终封禁。
- Tier 2 在独立非 root、只读容器中执行受限渲染计划。无宿主机卷或业务密钥，出口代理校验页面、重定向和子资源地址。
- 声明式规则由受限解释器执行。工作室会话和私有信息源按用户隔离，私有凭据使用 AES-256-GCM 加密存储。
- 公众号桥接凭据只写入，读取接口仅返回配置状态。独立的 `CORANTO_BRIDGE_HOST_ALLOWLIST` 仅用于管理员托管的同源桥接请求。直填 Feed、正文回抓和单篇导入使用公网访问策略，重定向逐跳校验。

### 部署与升级迁移

- Compose、Portainer 与 GHCR 发布统一使用 `coranto-backend`（Backend 和 Worker 共用）、`coranto-web`、`coranto-sandbox` 三个同版本镜像。新版 Web 内置 MCP 流式代理，外层 Zoraxy 和 Nginx 应同步配置超时与透传头。 [反代配置](./docs/api.md#zoraxy-与-nginx-流式反代)
- 部署新增公众号桥接和 SMTP 允许列表、Tier 2 沙箱 URL/令牌/并发/超时、API Key 限频，以及飞书和 OIDC 的可选配置。 [完整默认值与环境变量](./README.md#portainer-stack-部署) · [环境变量示例](./.env.example)
- Backend 启动时从 `v0.1.1` 基线按下表执行 `alembic upgrade head`。现有数据库从其当前版本继续，首次部署从空库初始化。

| Alembic 版本 | 变更 |
| --- | --- |
| `0003_reports` | `v0.1.1` 基线 |
| `0004_phase2_declarative_scraper` | 声明式规范版本、工作室会话 |
| `0005_phase2_drift_healing` | 采集遥测、漂移告警 |
| `0006_phase2_wechat_adapter` | 公众号桥接与导入支持 |
| `0007_phase3_sandbox_scraper` | Tier 2 与跨渲染工作室状态 |
| `0008_phase3_semantic_clusters` | 向量索引与事件簇 |
| `0009_phase3_wall_layouts` | 用户大屏布局 |
| `0010_phase3_scheduled_reports` | 定时简报、推送通道与记录 |
| `0011_phase4_api_keys` | API Key 与 API/MCP 成稿标记 |
| `0012_phase4_oauth_oidc` | 单点登录提供商与外部身份 |
| `0013_phase4_team_sharing` | 源包、模板可见范围和副本来源 |

升级前暂停写入并备份 PostgreSQL、Redis 和应用配置，保留原加密密钥与固定镜像。升级后核对 `alembic current`、健康与就绪探针，以及既有账户、订阅和报告。回退生产部署时，恢复迁移前的数据库和 Redis 快照到独立卷并启动原版本，保留升级后的卷供核对。测试环境可降到 `0012_phase4_oauth_oidc`，这一降级会删除源包与副本来源，保留报告和模板内容，将原共享模板恢复为旧版本中的个人模板。 [备份、升级与回退步骤](./README.md#升级前备份与回退)

## [v0.1.1](https://github.com/CosmoGao/coranto/releases/tag/v0.1.1) - 2026-12-06

Git tag `v0.1.1` 指向提交 `207df7d347b3cdf3d25f58cb8c87e69ef26f2a9e`。

### 变更

- 新密码的最短长度由 12 个字符调整为 10 个，适用于创建账号、修改密码和重置密码。 [PR #11](https://github.com/CosmoGao/coranto/pull/11)

## [v0.1.0](https://github.com/CosmoGao/coranto/releases/tag/v0.1.0) - 2026-12-05

首个正式版。Git tag `v0.1.0` 指向提交 `30a8faf547a82e93af396c9820b253509cfa2ac9`。以下 GHCR 镜像引用固定到多架构 index digest，支持 `linux/amd64` 与 `linux/arm64`。

- 后端与 Worker 共用 `ghcr.io/cosmogao/coranto-backend:v0.1.0@sha256:2e258ad167998ee3a763f7027d6f5655f3d6a44663b7f79d906ea64a5c2166e1`。
- Web 使用 `ghcr.io/cosmogao/coranto-web:v0.1.0@sha256:963312b2c3a42d8a39ac2c628c98ae7251fc7d3a530fca7f63368a2d72433a40`。

本段发版证据在发布后补入 `main`，固定的 `v0.1.0` tag 保留发布时的更新记录。

### 新增

- 固化 Phase 1 MVP 的架构基线，覆盖两层数据隔离、API 与前端规范。 [PR #1](https://github.com/CosmoGao/coranto/pull/1)
- 建立 FastAPI、异步 Worker、PostgreSQL（`pgvector`）、Redis、Compose 和 CI 工程底座。提供首次初始化、本地登录、管理员与成员授权、账号及会话管理和日 Token 配额。 [PR #2](https://github.com/CosmoGao/coranto/pull/2)
- 支持 RSS / Atom 发现、OPML 导入导出、订阅分组、网页搜索源、正文抽取和采集健康状态。 [PR #3](https://github.com/CosmoGao/coranto/pull/3)
- 异步生成标题译文、摘要、要点、建议标签和重要度评分。支持按需或按订阅启用全文双语翻译、个人标签树、双语阅读器和批量阅读操作。 [PR #4](https://github.com/CosmoGao/coranto/pull/4)
- 提供基础情报大屏，包含分栏卡片、增量情报、热门标签趋势、信息源健康与详情抽屉。 [PR #5](https://github.com/CosmoGao/coranto/pull/5)
- 支持多维筛选、跨筛选的持久化选材篮、系统模板与个人模板。报告通过 SSE 流式生成，提供行内引用、历史快照和 Markdown 导出。 [PR #6](https://github.com/CosmoGao/coranto/pull/6)
- 写入镜像构建版本与提交号，通过免登录的 `GET /api/v1/version` 公开。初始化、登录、桌面侧栏和窄屏导航抽屉使用同一版本信息。 [PR #8](https://github.com/CosmoGao/coranto/pull/8)

### 变更

- GitHub Actions 在 PR 构建并冒烟检查两个镜像，`main` 和正式 tag 推送在门禁通过后发布 `linux/amd64` 和 `linux/arm64` 镜像。两个镜像成功发布后，正式 tag 流水线创建 GitHub Release。 [PR #8](https://github.com/CosmoGao/coranto/pull/8)
- 生产 Compose 直接拉取 GHCR 镜像，可通过 Portainer Stack 注入环境变量，默认 Web 入口绑定回环地址。源码构建与 Vite 热更新分别使用各自的 Compose 覆盖文件。 [PR #8](https://github.com/CosmoGao/coranto/pull/8)

### 修复

- 修复情报大屏在深色主题下分栏和时段切换按钮的选中态对比度。 [PR #7](https://github.com/CosmoGao/coranto/pull/7)
- 内置 Nginx 为 Zoraxy 等 HTTPS 反代保留外部 Host（含非默认端口）、转发协议和客户端地址链，并对报告 SSE 禁用缓冲、缓存和压缩。 [PR #8](https://github.com/CosmoGao/coranto/pull/8)

### 安全

- 加密保存私有源和 Provider 凭据。统一校验采集的出站请求及重定向，防止 SSRF。 [PR #2](https://github.com/CosmoGao/coranto/pull/2) · [PR #3](https://github.com/CosmoGao/coranto/pull/3) · [PR #4](https://github.com/CosmoGao/coranto/pull/4)

### 部署、升级与回退

- 首次部署使用新数据卷和独立随机的 `CORANTO_SECRET_KEY`、`POSTGRES_PASSWORD`，使 `DATABASE_URL` 的密码与 PostgreSQL 一致。在受控入口创建首位管理员。 [部署说明](./README.md)
- 升级已有实例前保留固定镜像引用与原环境配置，备份 PostgreSQL 逻辑数据和数据卷，以及 Redis 持久化卷。保留 `CORANTO_SECRET_KEY`，否则已有加密私有源或 Provider 凭据无法解密。轮换时通过 `CORANTO_SECRET_KEY_PREVIOUS` 解密旧凭据，重新录入并验证后再移除旧密钥。
- Phase 1 的 [Alembic 迁移](./backend/alembic/versions/)随 Backend 启动执行。回退时先停服，再恢复升级前的 PostgreSQL、Redis 和原配置与密钥，最后启动上一版固定镜像。回退用迁移前的快照可避免用旧镜像读取前向迁移后的数据库。 [PR #2](https://github.com/CosmoGao/coranto/pull/2) · [PR #4](https://github.com/CosmoGao/coranto/pull/4) · [PR #6](https://github.com/CosmoGao/coranto/pull/6)
- 正式发布提供经核验的镜像。现网部署或升级由运维流程单独执行。 [发版规范](./docs/releasing.md)
