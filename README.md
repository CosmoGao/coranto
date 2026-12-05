# Coranto（邸报）

[English](./README.en.md)

**Coranto（邸报）** 是一个面向个人与小团队（3–20 人）自部署的 **AI Native 多用户信息聚合、加工展示与报告生成平台**。

名字源于 17 世纪初欧洲最早的印刷新闻简报 *Coranto*（*currents of news*，现代 *Gazette* 的前身），中文取自中国历史上汇总多方讯息、供决策者阅览的「邸报」。

> 当前状态为 **Phase 1 MVP**。完整规划见 [`docs/plan.md`](./docs/plan.md)。

## 核心特性

- 公开源共享抓取与基础加工。私有源、订阅分组、个人标签、阅读状态、提示词模板和报告按用户隔离。
- 支持 RSS / Atom 自动发现、OPML 导入导出和正文抽取，以及通过可插拔 Provider 配置网页搜索源。
- 异步生成标题译文、摘要、要点、建议标签和重要度评分。全文双语精翻可按需触发，也可按订阅启用自动精翻。
- 阅读器支持双语对照、快捷键和批量阅读状态管理。情报大屏提供分栏卡片墙、增量情报流、热门标签趋势和信息源健康状态。
- 报告工作台支持组合筛选、持久化选材篮、四套系统模板与个人模板。报告正文通过 SSE 流式生成，支持行内引用核验、历史快照归档和 Markdown 导出。

## 技术栈

- **后端与异步任务**：Python（FastAPI + Worker）
- **前端**：React + TypeScript（遵循 [`docs/frontend-standard/`](./docs/frontend-standard/) `v1.0.0` 前端与 VI 规范）
- **存储与检索**：PostgreSQL（含 `pgvector`）+ Redis
- **部署**：Docker Compose 自部署

## 启动邸报

```bash
cp .env.example .env
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
# 将生成值写入 .env 的 CORANTO_SECRET_KEY
docker compose up -d --build --wait
curl -fsS http://localhost:8080/api/v1/healthz
curl -fsS http://localhost:8080/api/v1/readyz
```

打开 `http://localhost:8080` 创建首位管理员。在「系统管理」中配置默认 OpenAI 兼容模型服务的基础 URL、轻量模型和推理模型，再按需创建成员和调整日 Token 配额。日配额按 UTC 日计算，`0` 表示不限。使用网页搜索源前，在同一页面配置一个 Search Provider。

团队部署时，在开放入口前先完成初始化，并更换 `POSTGRES_PASSWORD` 与 `DATABASE_URL` 中对应的密码。通过 HTTPS 反向代理时，将实际访问来源加入 `CORANTO_ALLOWED_ORIGINS` 并设置 `CORANTO_COOKIE_SECURE=true`。

## 从文章生成报告

1. 在「信息源」中订阅 RSS / Atom 或添加网页搜索源。首批文章入库后，在阅读器详情按 `B` 或点击「加入选材篮」。情报大屏卡片和详情也提供同一操作。
2. 打开「选材与报告」。可组合标签交集、并集及排除条件、日期、来源、关键词和阅读状态。每次筛选后可批量追加当前结果中的文章，已选内容随账号保存。选材篮默认上限为 200 篇，可用 `CORANTO_BASKET_LIMIT` 调整。
3. 选择提示词模板并按需追加临时要求，或仅使用临时要求生成报告。文章超过 15 篇或超出素材预算时，系统自动分批提炼并综合全部批次。界面展示分批进度，也可取消生成。
4. 点击正文中的 `[1]` 查看文章标题、来源和摘要，再跳转站内原文。「历史报告归档」保留当时使用的模板与文章快照，原文移除后仍可查看引用信息和导出 Markdown。

## 本地开发

开发时运行 `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait` 启动 Vite 热更新。浏览器验收使用另一个空白本地实例。在 `frontend/` 中运行 `npm ci`、`npx playwright install chromium` 与 `npm run test:e2e`；可通过 `CORANTO_E2E_BASE_URL` 指定该实例的本地地址。

## 实施路线图

1. **Phase 1 — MVP 核心闭环**：多用户隔离、RSS 与网页搜索、异步 AI 加工（标题译文/摘要/打标/按需全文翻译）、阅读器列表 + 基础大屏、筛选选材篮与带引用溯源的模板报告。
2. **Phase 2 — AI 生成抓取器与公众号接入**：AI 声明式抓取器工作室（嗅探、规则生成、沙箱试跑、失效漂移告警修复）、公众号可插拔适配器。
3. **Phase 3 — 深度智能与定时简报**：受限沙箱 Playwright 抓取器、跨源事件聚类去重、自定义大屏、定时自动化日报/周报推送。
4. **Phase 4 — 生态开放**：原生 MCP Server / REST API / CLI、飞书 OAuth / OIDC 集成、团队共享源包与模板库。

## 开源协议

本项目基于 [Apache License 2.0](./LICENSE) 开源。
