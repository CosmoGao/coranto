# AGENTS.md — Coranto（邸报）研发协作基线

本文件供参与 Coranto 规划、架构、研发与测试审查的智能体及贡献者遵循。开工前请先阅读 [`docs/plan.md`](./docs/plan.md)。

## 项目基线

- **名称与协议**：Coranto（邸报），Apache-2.0 公开仓库。
- **定位**：面向个人与小团队（3–20 人）自部署的 AI Native 多用户信息聚合、加工展示与报告生成平台。
- **技术栈**：Python（FastAPI + 异步 Worker）+ React / TypeScript + PostgreSQL（`pgvector`）+ Redis + Docker Compose。

## 不可回退的安全与工程红线

1. **防 SSRF**：所有抓取、Feed 发现、链接导入与外部回调请求必须校验 DNS 解析后的真实 IP，阻断环回、私网、链路本地与云元数据地址，且重定向每跳均须复验。
2. **防 RCE**：AI 生成抓取器优先使用声明式 JSON/CSS 规则，禁止在主应用进程直接执行 AI 生成的任意代码；进阶脚本抓取器必须运行在无宿主机权限和无敏感环境变量的隔离沙箱中。
3. **凭据只写不回显**：私有源 Cookie/Token、Search Provider Key 与 LLM API Key 必须加密存储；禁止在接口响应、前端页面、日志、报错信息或测试输出中回显任何明文密钥。
4. **多用户数据隔离**：公开源仅在 `visibility = shared` 下共享抓取与基础加工；私有源、订阅、标签、阅读态、提示词模板与报告必须在数据库查询与权限层严格按 `user_id` 隔离，禁止越权读写。
5. **AI 成本与质量护栏**：
   - 默认异步执行「标题译文 + 结构化摘要 + 建议标签」，**全文双语精翻默认按需触发或按源白名单开启**。
   - 所有 LLM 调用须记录 token 用量并支持超时、重试与配额限制。
   - 报告生成必须保留可核验的原文行内引用编号，超过上下文窗口时走分层综合，禁止静默截断丢文章。

## 文档与交付约定

- 公开对外变更与发版时，同步维护中文 `README.md` 与英文 `README.en.md`。
- 严禁提交真实密钥、个人私有配置、真实订阅 Cookie 或生产数据样本到仓库；测试一律使用 Mock / Fixture 数据。

## 前端与 VI 基线

涉及 UI/前端页面、主题、组件或品牌呈现的任务时（规范目录固定为 `CosmoGao/frontend-standard` `v1.0.0`，commit `d20328e1f79c3aa3243fc48f25a581136d86719d`）：

1. 完整读取 `docs/frontend-standard/FRONTEND-SPEC.md`（v1.0）。
2. 读取 `docs/frontend-standard/AI-INSTRUCTIONS.md`、`docs/frontend-standard/CHECKLIST.md` 与 `docs/frontend-standard/project-brand.json`。
3. 以 `docs/frontend-standard/tokens.json` 为机器值来源，`docs/frontend-standard/tokens.css` 为可直接导入的变量；主规范是解释与验收来源。不一致时报告并修复，不随意择一。
4. 先复用本项目组件与业务结构，使用语义 token、统一状态；保留 Coranto（邸报）名称与现有品牌配置，禁止未经批准更改产品名、logo、主色或自行新增品牌风格。
5. 保持固定应用壳与独立主内容滚动、位置表达去重、桌面正文 14/22、默认控件 36、compact 32、触控主要操作至少 44。
6. 浅深主题都实现 hover/active/focus/disabled/loading/selected/invalid，必要控件轮廓用 `control-border`，不拿装饰 `border` 代替。
7. 本规范不覆盖更高优先级的项目安全、业务及开发规则；有冲突须明确报告，不擅自覆盖。
8. 完成后逐条执行 `docs/frontend-standard/CHECKLIST.md`；报告真实路由、视口、浅深主题测试结果与截图，未执行的项写“未验证”，不得把 token 校验当整站认证。
