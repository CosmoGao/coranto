# Coranto（邸报）

[English](./README.en.md)

**Coranto（邸报）** 是一个面向个人与小团队（3–20 人）自部署的 **AI Native 多用户信息聚合、加工展示与报告生成平台**。

名字源于 17 世纪初欧洲最早的印刷新闻简报 *Coranto*（*currents of news*，现代 *Gazette* 的前身），中文取自中国历史上汇总多方讯息、供决策者阅览的「邸报」。

> 当前状态：**Phase 1 开发中，已可自部署并管理本地账号**。完整规划见 [`docs/plan.md`](./docs/plan.md)。

## 核心特性（规划）

- **真正的 AI Native**：AI 同时承担「建源与抓取器自愈（AI-as-Builder）」「异步结构化加工管线（AI-in-the-Pipeline）」与「多文档溯源综合分析（AI-as-Analyst）」，并规划面向外部 Agent 开放 MCP / REST API / CLI。
- **多用户与两层数据模型**：公开源底层共享抓取与基础加工以降本；私有源凭据、订阅分组、个人标签体系、阅读态与报告按用户严格隔离。
- **多元信息源与 AI 生成抓取器**：
  - RSS / Atom（含 OPML 导入与全文补抓）
  - 网页搜索源（可插拔 Search Provider）
  - 微信公众号适配器（MVP 采用 WeWe-RSS / RSSHub 桥接协议 + 单篇链接导入）
  - AI 生成抓取器（优先声明式 JSON/CSS 规则安全解释执行，复杂 JS 站点兜底受限沙箱脚本）
- **异步 AI 加工与成本控制**：单次结构化输出自动完成「标题译文 + 一句话摘要 + 核心要点 + 建议标签 + 重要度评分」；全文双语精翻默认按需触发或按源白名单开启，支持大小模型路由与用户配额。
- **阅读器列表 + 情报大屏双视图**：同时满足日常深度阅读（三栏流、双语对照、快捷键）与高频态势扫视（分栏卡片墙、实时流、热门标签趋势）。
- **跨筛选选材与模板总结报告**：按标签、日期、信息源组合筛选并跨条件加入「选材篮」，结合固定提示词/模板或临时要求流式生成带原文引用溯源（`[1]`）的总结报告，支持归档与多格式导出。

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

打开 `http://localhost:8080` 创建首位管理员。在「系统管理」中可创建成员、调整日 Token 配额和停用账号。日配额按 UTC 日计算，`0` 表示不限。

团队部署时，在开放入口前先完成初始化，并更换 `POSTGRES_PASSWORD` 与 `DATABASE_URL` 中对应的密码。通过 HTTPS 反向代理时，将实际访问来源加入 `CORANTO_ALLOWED_ORIGINS` 并设置 `CORANTO_COOKIE_SECURE=true`。

开发时运行 `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait` 启动 Vite 热更新。浏览器验收使用另一个空白本地实例。在 `frontend/` 中运行 `npm ci`、`npx playwright install chromium` 与 `npm run test:e2e`；可通过 `CORANTO_E2E_BASE_URL` 指定该实例的本地地址。

## 实施路线图

1. **Phase 1 — MVP 核心闭环**：多用户隔离、RSS 与网页搜索、异步 AI 加工（标题译文/摘要/打标/按需全文翻译）、阅读器列表 + 基础大屏、筛选选材篮与带引用溯源的模板报告。
2. **Phase 2 — AI 生成抓取器与公众号接入**：AI 声明式抓取器工作室（嗅探、规则生成、沙箱试跑、失效漂移告警修复）、公众号可插拔适配器。
3. **Phase 3 — 深度智能与定时简报**：受限沙箱 Playwright 抓取器、跨源事件聚类去重、自定义大屏、定时自动化日报/周报推送。
4. **Phase 4 — 生态开放**：原生 MCP Server / REST API / CLI、飞书 OAuth / OIDC 集成、团队共享源包与模板库。

## 开源协议

本项目基于 [Apache License 2.0](./LICENSE) 开源。
