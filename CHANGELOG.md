# 更新记录

本文记录 Coranto（邸报）的用户可见变更，采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 格式，版本按从新到旧排列。

## 未发布

### 新增

- 默认模型服务可选配 1536 维向量模型。阅读器支持跨源近重合并和关联报道，大屏支持热点事件、多源对照及整簇加入选材篮。
- AI 抓取器工作室支持 Tier 2 沙箱渲染。可从 Tier 1 嗅探切换或直接创建 Tier 2 源，试跑 DOM 与 JSON 提取规则，再保存为可调度、可回滚、可诊断修复的采集源。
- AI 声明式抓取器工作室支持探测 RSS / Atom、JSON API 与静态 HTML，根据自然语言需求生成规则，试跑预览后可多轮微调并保存为定时采集源。规则版本可追溯与回滚。 [PR #13](https://github.com/CosmoGao/coranto/pull/13)
- 采集健康监控记录匹配条数、有效解析条数和解析率，在信息源和情报大屏展示连续失败、连续空结果和解析率下降告警。声明式源可一键生成 AI 修复提议，查看新旧规则差异和试跑样本后确认应用。 [PR #14](https://github.com/CosmoGao/coranto/pull/14)
- 管理员可托管和测试 WeWe-RSS、RSSHub 桥接服务。成员可选用托管服务，或填写公网 HTTPS 桥接 Feed 地址订阅公众号。支持 RSS、Atom 及 WeWe-RSS 的 JSON Feed。
- 「信息源」与「阅读器」支持异步导入单篇微信分享链接，按规范化 URL 与正文双重去重。文章保存在本人私有订阅中，入库后按个人配额执行 AI 加工。

### 变更

- 迁移 `0008_phase3_semantic_clusters` 增加 pgvector HNSW 索引、用户事件簇与向量任务类型，向量调用纳入用量审计和日配额。
- Compose、Portainer 和 GHCR 发布纳入独立的沙箱镜像。新增迁移 `0007_phase3_sandbox_scraper`，保留原有工作室会话的 Tier 1 行为。
- 定时采集纳入声明式源和公众号桥接源。HTTP 304 不计为空结果，旧文去重后仍计为有效解析，以减少漂移误报。Token 审计支持抓取器生成、微调和漂移修复。
- Alembic 从 `0003_reports` 顺序升级至 `0006_phase2_wechat_adapter`，覆盖抓取器版本和工作室会话、漂移遥测和告警、公众号桥接服务及采集任务类型。

### 安全

- 声明式规则由受限解释器执行。工作室会话和私有信息源按用户隔离，私有凭据使用 AES-256-GCM 加密存储。
- 公众号桥接凭据只写入，读取接口仅返回配置状态。独立的 `CORANTO_BRIDGE_HOST_ALLOWLIST` 仅用于管理员托管的同源桥接请求。直填 Feed、正文回抓和单篇导入使用公网访问策略，重定向逐跳校验。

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
