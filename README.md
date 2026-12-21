# Coranto（邸报）

[English](./README.en.md)

**Coranto（邸报）** 是一个面向个人与小团队（3–20 人）自部署的 **AI Native 多用户信息聚合、加工展示与报告生成平台**。

名字源于 17 世纪初欧洲最早的印刷新闻简报 *Coranto*（*currents of news*，现代 *Gazette* 的前身），中文取自中国历史上汇总多方讯息、供决策者阅览的「邸报」。

> 主分支已实现 **Phase 1–4**。正式镜像版本见 [GitHub Releases](https://github.com/CosmoGao/coranto/releases)，完整规划见 [`docs/plan.md`](./docs/plan.md)。

## 核心特性

- 公开源共享抓取与基础加工。私有源、订阅分组、个人标签、阅读状态、私有模板和报告按用户隔离。
- 支持 RSS / Atom 自动发现、OPML 导入导出和正文抽取，以及通过可插拔 Provider 配置网页搜索源。
- 在 AI 抓取器工作室用自然语言创建声明式采集规则。试跑预览和对话微调后保存为定时采集源，规则可查看历史版本并回滚。
- 「信息源」和「情报大屏」展示连续失败、连续空结果和解析率下降等告警。可一键诊断声明式规则，比较新旧规则和样本后确认修复。
- 微信公众号可通过 WeWe-RSS 或 RSSHub 定时订阅，也可从「信息源」或「阅读器」导入单篇分享链接。单篇文章自动去重并进入私有订阅的 AI 加工流程。
- 异步生成标题译文、摘要、要点、建议标签和重要度评分。全文双语精翻可按需触发，也可按订阅启用自动精翻。
- 在阅读器选择「仅看摘要失败」，勾选本页所需文章后补跑。确认框按个人配额与共享预算列出篇数，提交后可查看逐篇结果。共享文章由能查看该文的管理员补跑。
- 任意页面侧栏与移动端顶栏提供全局「加工队列」入口与右侧抽屉，统一管理 AI 摘要、全文翻译与向量化任务，展示实时活跃计数、原生 CLI 并发槽位占用与最近摘要补跑批次；支持单条/勾选重试、一键重试全部失败（突破单页 100 篇限制并展示配额归属拆分）以及安全取消排队中任务。
- 桌面侧栏和移动端顶栏的「队列」「选材篮」按钮在计数超过 99 时显示 `99+`。打开抽屉可查看精确数字，桌面悬停提示和读屏名称也保留完整计数。
- 采用 **Editorial Gazette（现代邸报）** 全站统一视觉系统与原创朱砂几何品牌印徽，提供浅色纸墨与深色温炭双主题；覆盖阅读器、情报大屏、选材与报告、信息源与 AI 抓取器工作室、标签管理、个人设置、系统管理台、加工队列/选材篮抽屉以及登录与初始化引导页。全站采用无冗余框架依赖的最小可审计样式底座、统一公共 Tab 与键盘操作菜单、克制的 120–180ms 微过渡动效（遵循 `prefers-reduced-motion: reduce` 零动画）及四类形态化骨架屏，全部字体与图标本地静态直出（零外部 CDN，`/site.webmanifest` 显式返回 `application/manifest+json`），通过 WCAG 2.1 AA 对比度与全站 `axe-core` 无障碍校验。
- 阅读器采用桌面三栏可折叠架构（阅读画布占比 ≥55%、打开带摘要文章首屏直达正文）。单独阅读原文或译文时，工具栏、标题、摘要和正文居中对齐，随右栏宽度伸缩，正文最宽 800px。支持双语对照一键沉浸阅读、快捷键和批量阅读状态管理。情报大屏采用独立双列流式布局，提供热点事件卡片、分栏卡片墙、增量情报流、热门标签趋势与信息源异常高亮。
- 报告工作台支持快捷与分层高级筛选、持久化选材篮以及系统、团队共享和个人模板。报告正文通过 SSE 流式生成，详情页采用居中出版物版心（`68ch–72ch`）、默认折叠「生成详情」与紧凑上标行内引用核验，并支持历史快照归档和 Markdown 导出。

## Phase 3 能力

- **Tier 2 沙箱抓取**：在抓取器工作室渲染动态 JS 页面，试跑 DOM 与 JSON 提取规则，再保存为可调度、可回滚的采集源。 [沙箱配置与边界](#在抓取器工作室渲染动态站点)
- **跨源语义去重与事件聚类**：启用 1536 维向量模型后，阅读器可合并跨源近似重复并查看关联报道，大屏可按事件比较多源报道。事件簇和候选文章按当前用户的订阅隔离。缺少兼容向量模型时，采集与阅读仍可使用。
- **自定义大屏与投屏**：在「情报大屏 → 自定义布局」增删、显隐和排序 8 类组件，设置宽度、标签或来源筛选。布局按用户保存。全屏投屏支持浅深主题切换、可选时钟、可配置刷新间隔与最近同步时间。
- **定时简报与推送**：按日报、周报或 Cron 自动筛选、生成并归档带原文引用的简报。可绑定飞书机器人、SMTP 邮件或通用 Webhook，并查看每次推送的结果。 [定时简报配置](#配置定时简报和推送)

## Phase 4 生态接入

### API Key、REST API 与 MCP

在侧栏账号区打开「个人设置 → API Key 与接入」。按用途授予最小权限，创建时将一次性展示的完整密钥保存到客户端凭据存储。REST 路径统一以 `/api/v1` 开头，支持按订阅范围检索、读取信息源和报告，以及筛选选材后的异步成稿。

MCP 客户端使用 **Streamable HTTP** 连接 `https://coranto.example.com/api/v1/mcp`，请求头设置 `Authorization: Bearer <API Key>`。密钥需要 `mcp` 及工具对应的权限。例如，搜索文章需要 `read:articles`，生成报告需要 `write:reports`。经过 Zoraxy 或 Nginx 时请同时配置流式反代。 [REST API 和 MCP 参考](./docs/api.md) · [反向代理配置](#zoraxy--nginx-https-反向代理)

从仓库根目录安装官方 CLI。配置时按提示输入密钥。

```bash
uv tool install ./cli
coranto config set --server https://coranto.example.com
coranto whoami -o json
coranto articles search "基础设施" --mode hybrid -o json
coranto packs list -o json
```

自动化可从凭据存储注入 `CORANTO_SERVER` 和 `CORANTO_API_KEY`。 [CLI 安装与命令](./cli/README.md)

### 飞书 OAuth 与通用 OIDC

先通过本地账号完成初始化。在「系统管理 → 单点登录」添加飞书或 OIDC 提供商，填写 Client ID 和 Client Secret，通用 OIDC 还须填写 Issuer URL。将页面提供的回调地址登记到 IdP，例如 `https://coranto.example.com/api/v1/auth/oauth/<slug>/callback`。使用子域名或非默认端口时，回调地址应与公开入口完全一致。HTTPS 反代可设置 `CORANTO_PUBLIC_BASE_URL`。

也可用下方环境变量托管，回调中的 slug 分别固定为 `feishu` 和 `oidc`。托管项在后台只读，Client Secret 只写入。未配置提供商时单点登录默认关闭，本地密码登录可用。自动注册和按已验证邮箱自动关联默认关闭。已有账号可在「个人设置 → 外部账号绑定」手动关联。

飞书用户信息可以返回用户邮箱（`email`）与企业邮箱（`enterprise_email`），接口没有 `email_verified` 标记。启用自动绑定前请确认你信任当前飞书应用管理的邮箱，并按需配置「允许的邮箱域名」。自动绑定会查找两个邮箱并校验命中账号的邮箱域名，两个邮箱对应不同账号时需手动绑定。自动注册和手动绑定优先使用合法的企业邮箱。通用 OIDC 仍要求 `email_verified` 为布尔值 `true`。 [飞书用户信息接口](https://open.feishu.cn/document/server-docs/authentication-management/login-state-management/get)

### 团队共享源包与模板

- 在「信息源 → 团队共享源包」中，从本人已订阅且无凭据的公开源发布源包。团队成员可查看推荐说明，一次订阅多个源到已有或新建分组。新订阅直接复用现有信息源和历史文章，原有订阅保留原设置。作者和管理员可编辑或删除源包，管理员可设为官方推荐。
- 在「选材与报告 → 提示词模板」中选择个人私有或团队共享。成员可将共享模板直接用于报告及定时简报，也可将系统或共享模板复制为个人模板。作者和管理员可撤回共享，原作者保留模板，需要继续运行的其他成员的简报计划应改选模板。历史报告保留生成时的提示词快照。

## 技术栈

- **后端与异步任务**：Python（FastAPI + Worker）
- **前端**：React + TypeScript（遵循 [`docs/frontend-standard/`](./docs/frontend-standard/) `v1.0.0` 基线与 [`docs/design-editorial-gazette.md`](./docs/design-editorial-gazette.md) Editorial Gazette 品牌视觉规范，离线本地字体、无外部 CDN）
- **存储与检索**：PostgreSQL（含 `pgvector`）+ Redis
- **部署**：Docker Compose 自部署

## 快速启动（GHCR 预构建镜像）

在新部署的仓库根目录复制环境变量示例。将下面的生成命令运行两次，分别为 `CORANTO_SECRET_KEY` 和 `POSTGRES_PASSWORD` 生成独立的随机值。将值填入 `.env`，并将 `DATABASE_URL` 中的密码替换为同一个 PostgreSQL 密码。如果使用含 URL 保留字符的密码，须在连接串中对密码做百分号编码。请妥善保管 `.env` 和密钥。

```bash
cp .env.example .env
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

生产部署将 `CORANTO_VERSION` 固定为已发布且核验通过的正式版本。未发布的功能可从源码构建试用。`backend` 和 `worker` 共用 `ghcr.io/cosmogao/coranto-backend`。`web` 和 Tier 2 沙箱分别使用 `ghcr.io/cosmogao/coranto-web` 和 `ghcr.io/cosmogao/coranto-sandbox`。可选的 `cli` profile 使用同版本 `ghcr.io/cosmogao/coranto-cli-runner`。默认 `CORANTO_BIND_ADDR=127.0.0.1`，入口为 `http://127.0.0.1:8080`。

```bash
docker compose up -d --wait
curl -fsS http://127.0.0.1:8080/api/v1/healthz
curl -fsS http://127.0.0.1:8080/api/v1/readyz
curl -fsS http://127.0.0.1:8080/api/v1/version
```

`healthz` 和 `readyz` 均应返回 `{"status":"ok"}`。`readyz` 同时检查 PostgreSQL 和 Redis。免登录的 `GET /api/v1/version` 返回镜像内的构建 `version` 和 `commit`。CI 镜像的 `commit` 为 7 位短 SHA，默认源码构建为 `{"version":"dev","commit":""}`。

打开 `http://127.0.0.1:8080` 创建首位管理员，新密码至少需要 10 个字符。团队部署应在受控入口完成初始化后再开放访问。在「系统管理 → LLM Provider 配置」选择提供商预设（含小米 MiMo 按量计费和国内 Token Plan）或手工填写 OpenAI 兼容接口前缀。填写 API Key 后点击「获取模型列表」，即可为轻量和推理模型选择 ID。服务未开放模型列表时，可直接填写模型或 Endpoint ID。更换地址时填写新凭据，或清空已保存的凭据。内网自托管服务由运维在 `CORANTO_PROVIDER_HOST_ALLOWLIST` 中配置精确主机名。

分别为轻量和推理模型选择默认、关闭或开启思考。开启后可选低、中、高三档。实际效果取决于模型和端点支持的参数，小米 MiMo 接口使用思考开关。上游拒绝思考参数时，Coranto 会去掉这些参数重试。由 `v0.2.0` 升级时，后端自动执行 `0014_llm_provider_thinking_config`，已有模型服务继续使用服务商的默认思考设置。 [小米 MiMo 思考模式](https://platform.xiaomimimo.com/docs/en-US/usage-guide/passing-back-reasoning_content)

按需创建成员和调整日 Token 配额。个人日上限设为 `0` 时不限，共享日上限设为 `0` 时会拦截共享加工。个人配额、共享加工配额、原生 CLI 每日调用上限和 Token 用量审计都按实例时区切日。管理员可在「系统管理 → 用户与日配额 → 配额与审计时区」保存设置，Backend 和 Worker 即时生效。未自定义时依次使用 `CORANTO_QUOTA_TIMEZONE`、`TZ`、`Asia/Shanghai`。使用网页搜索源前，在系统管理配置一个搜索 Provider。

从 v0.5.0 起，向量服务拥有独立的全局默认项。在同一页下方的「向量模型服务（可选）」新建服务，选择 OpenRouter 等预设，填写凭据并获取模型列表，或手填模型 ID。保存后用「测试连接」确认 `/embeddings` 返回 1536 维向量，再设为全局默认。向量服务与对话服务分别管理，向量调用计入 Token 用量和日配额。未配置时采集、摘要、翻译、报告和关键词搜索仍可使用。配置后后台分批补算已跳过的文章，无需默认对话服务。

从 v0.4.0 升级前，请按[备份与回退说明](#升级前备份与回退)校验备份，保留原 `CORANTO_SECRET_KEY` 和仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS`。在线迁移 `0019 → 0020` 会复制原向量配置并重加密凭据，仅延续原先生效的默认项。已有独立向量配置或用量关联时，回退须从同一份升级前备份恢复数据、配置和密钥。[迁移细节](docs/architecture-embedding-providers.md) · [v0.5.0 固定镜像与升级步骤](https://github.com/CosmoGao/coranto/releases/tag/v0.5.0)

## 用 CLI 订阅加工文章

[v0.3.0](https://github.com/CosmoGao/coranto/releases/tag/v0.3.0) 新增四款原生 CLI 的网页登录和按源控制的自动摘要。从 v0.2.4 升级时，先完成备份，更新到正式标签的 Compose 文件并启动新版，再验证数据库迁移。已有 HTTP 服务和默认模型继续生效，自动摘要默认开启，信息源默认继承全局策略。[从 v0.2.4 升级到 v0.3.0](#从-v024-升级到-v030)

1. 在与 Backend、Worker 和 Web 匹配的版本中启用可选 Runner。在部署环境中设置 `CORANTO_CLI_RUNNER_URL=http://cli-runner:8095` 和随机生成的内部共享密钥 `CORANTO_CLI_RUNNER_TOKEN`，运行 `docker compose --profile cli up -d --wait`。共享令牌留空时，Runner 的健康探针仍可用，所有业务接口均返回 503。Runner 需要访问厂商认证和模型端点。将持久卷 `cli_homes` 纳入加密备份，每个 Provider UUID 有独立的登录凭据。
2. 在「管理 → LLM Provider 配置」新建原生 CLI 服务。选定引擎，点击「网页连接登录 → 开始登录」。Codex 使用设备码，agy 回填授权码，CodeBuddy 回填所选站点的完整 localhost 回调地址，Grok Build 支持设备码和浏览器回调。关闭表单后，可从列表继续配置。新建途中更换引擎会清理旧草稿及其登录凭据。
3. 登录后，表单读取该服务账号的模型目录。选择或手工填写轻量和推理模型 ID，填写名称并保存。首次保存会再次查询目录。若授权已失效，请在原表单重新登录。若目录暂时不可用，待恢复后可直接重试保存。保存后点击「测试连接」验证轻量模型。CodeBuddy 在站点服务离线时可能只列出站点内置模型。四款 CLI 均可使用同一页单独配置的全局默认向量服务。
4. 若希望按需使用 AI，可在同页关闭自动摘要，在需要持续加工的信息源上选择强制开启。其余新文章可直接阅读，详情页「生成 AI 摘要」按请求者配额执行。

编辑已有服务并改用另一款 CLI 时，先在临时目录登录和选模。取消修改可继续使用原配置和账号。保存时，Runner 暂停该服务的凭据访问并保留旧目录。数据库确认提交后才注销旧账号并清理备份。切回 HTTP 也遵循这个顺序。若清理中断，后台会自动重试，页面会提示配置已保存。

在同页「原生 CLI 运行环境」点击「检查更新」可查看四款程序的当前版本和官方稳定版。「升级 CLI」会在后台下载、校验并切换程序，随后刷新服务卡片。原账号凭据继续保存在服务专属目录，升级失败可直接重试。

批量摘要占满推理槽位时，仍可查看登录状态和编辑已有服务。模型目录正忙时，可稍后重试或手填模型 ID。服务卡片会区分「Runner 未连接」「Runner 正忙」「检测超时」和「检测失败」。检测出错后，登录和注销按钮暂时禁用。点击「重新检测」，等待最新结果后再操作。[从 v0.9.0 升级与回退](#从-v090-升级到-v091)

v0.9.2 Runner 镜像内置 Codex 0.177.3、agy 1.5.29、CodeBuddy 2.191.0 和 Grok Build 1.0.106。在线安装的版本保存在 `cli_homes` 卷的 `.cli-runtime/` 中，与账号目录一并备份。

从 [v0.6.0](https://github.com/CosmoGao/coranto/releases/tag/v0.6.0) 起，手动和定时报告、测试连接、采集漂移诊断及 AI 抓取器工作室与摘要、翻译共用 Redis 管理的 CLI 槽位。打开「加工队列」即可查看文章任务的排队状态和 CLI 并发占用。[从 v0.5.2 升级与回退](#从-v052-升级到-v060)

从 v0.5.1 升级到 [v0.5.2](https://github.com/CosmoGao/coranto/releases/tag/v0.5.2) 无需数据库迁移。保留原密钥和 `cli_homes` 凭据卷，同步升级各服务后，可将临时调低的 `CORANTO_WORKER_MAX_JOBS` 恢复到默认值 `16`。

在「原生 CLI 运行环境」或编辑服务时查看 Runner 全局并发上限。例如，单服务设为 `8`、Runner 上限为 `4` 时，该服务最多同时执行 4 个请求，其他服务也共享这 4 个名额。页面会提示上限，仍可保存 `8`。调高全局上限前，请核对容器内存和进程数余量。

[v0.5.1](https://github.com/CosmoGao/coranto/releases/tag/v0.5.1) 修复了 CodeBuddy「测试连接」和文章加工因响应解析失败而返回 HTTP 502 的问题，消除了结构化调用中因工具禁用引起的重复请求。从 v0.5.0 升级无需数据库迁移。请保留原密钥和 `cli_homes` 凭据卷，升级后用获授权的真实账号复测「测试连接」，再加工一篇测试文章并核对摘要和用量。

删除原生 CLI 服务时，Runner 先结束登录会话并清理本地凭据。清理失败可从同一卡片重试，历史用量仍可在管理页查看。

上线前，请使用实际订阅账号逐款验证网页登录、一次付费推理，以及重建 Runner 后的登录态复用。

## Portainer Stack 部署

1. 在 Docker Standalone 环境进入 **Stacks → Add stack → Web editor**，将 [`docker-compose.yml`](./docker-compose.yml) 原样粘贴到编辑器。生产 Compose 直接引用镜像，通过 `environment:` 注入容器配置，可独立于本地 `.env` 文件和源码 `build:` 部署。
2. 在 **Environment variables** 面板填入以下变量。首次部署按快速启动步骤生成独立的随机密码和密钥。已有数据库卷的角色密码应在 PostgreSQL 中修改，并同步更新 `POSTGRES_PASSWORD` 和 `DATABASE_URL`。
3. 点击 **Deploy the stack**。从能够访问 Web 发布端口的节点执行快速启动中的三个探针，并检查版本与所选镜像一致。将示例地址改为实际入口。 [Portainer Stack 文档](https://docs.portainer.io/user/docker/stacks/add)

| 变量 | 要求与说明 |
| --- | --- |
| `CORANTO_VERSION` | 四张 Coranto 镜像共用的标签。默认 `latest`，生产填写已核验的正式标签。按 digest 固定时，在 Compose 中为 `backend`、`worker`、`web`、`sandbox` 及启用的 `cli-runner` 分别填写对应的完整 `image` 引用。 |
| `CORANTO_BIND_ADDR`、`CORANTO_PORT` | Web 的宿主机绑定地址和端口，默认 `127.0.0.1` 和 `8080`。变更后同步调整入口和允许的来源。 |
| `POSTGRES_USER`、`POSTGRES_PASSWORD`、`POSTGRES_DB` | 内置 PostgreSQL 的初始角色、密码和库名。密码必填，角色和库名默认 `coranto`。 |
| `DATABASE_URL` | 必填。使用 `postgresql+asyncpg://`，按 [`.env.example`](./.env.example) 填写内置服务 `postgres:5432` 的角色、密码和库名。 |
| `REDIS_URL` | 默认 `redis://redis:6379/0`，使用内置持久化 Redis。 |
| `CORANTO_SECRET_KEY` | 必填。应用加密密钥，至少 32 字节，重启、升级和恢复时应保留。 |
| `CORANTO_SECRET_KEY_PREVIOUS` | 可选，平时留空。轮换时填入上一把密钥，仅用于解密旧凭据。 |
| `CORANTO_ALLOWED_ORIGINS` | 以逗号分隔浏览器实际访问的来源，包含协议、主机和非默认端口。默认 `http://localhost:8080,http://127.0.0.1:8080`。 |
| `CORANTO_COOKIE_SECURE` | 默认 `false`，适用于本机 HTTP 试用。HTTPS 入口设为 `true`。 |
| `CORANTO_API_KEY_RATE_LIMIT_PER_MINUTE` | 默认每个 API Key 每分钟 `120` 次，`0` 表示不限频。 |
| `CORANTO_SHARED_DAILY_TOKEN_QUOTA`、`CORANTO_DEFAULT_USER_DAILY_TOKEN_QUOTA` | 共享预算默认回退值和新用户默认日预算，分别为 `2000000`、`200000`（上限 `2^53 - 1`）。环境变量中共享预算为 `0` 时暂停共享加工，个人预算为 `0` 时不限。管理员也可在「系统管理 → 用户与日配额」可视化切换共享加工为「按日限额 / 不限 / 暂停（0）」或一键恢复环境变量默认，数据库配置优先并在后端与 Worker 间免重启即时生效。 |
| `CORANTO_PROVIDER_HOST_ALLOWLIST` | 默认留空。填写逗号分隔的精确主机名，允许访问匹配的自托管模型和搜索服务的内网地址及自定义端口。链路本地和云元数据地址始终封禁。 |
| `CORANTO_BRIDGE_HOST_ALLOWLIST` | 默认留空。仅供管理员托管的公众号桥接使用，填写逗号分隔的精确主机名，例如 `wewe-rss,rsshub`。匹配后可访问该主机的内网地址和自定义端口。 |
| `CORANTO_SMTP_HOST_ALLOWLIST` | 默认留空，SMTP 仅可访问公网。需使用内网邮件中继时，由运维填写以逗号分隔的精确主机名。允许端口为 `25`、`465`、`587`、`2525`，云元数据和链路本地地址始终封禁。 |
| `CORANTO_PUBLIC_BASE_URL`、`CORANTO_OAUTH_HOST_ALLOWLIST` | 默认留空。前者可固定 OAuth 回调的公开来源，填写协议、主机与非默认端口。后者是逗号分隔的内网 IdP 精确主机名。 |
| `CORANTO_FEISHU_CLIENT_ID`、`CORANTO_FEISHU_CLIENT_SECRET`、`CORANTO_FEISHU_DISPLAY_NAME` | 默认留空。ID 和密钥同时设置时启用托管飞书 OAuth，显示名默认「飞书」。 |
| `CORANTO_FEISHU_AUTHORIZE_URL`、`CORANTO_FEISHU_TOKEN_URL`、`CORANTO_FEISHU_USERINFO_URL` | 默认留空并使用飞书官方端点。 |
| `CORANTO_FEISHU_AUTO_REGISTER`、`CORANTO_FEISHU_DEFAULT_ROLE`、`CORANTO_FEISHU_ALLOWED_DOMAINS` | 留空时分别使用 `false`、`member`、空白名单。配置逗号分隔的域名后，自动注册使用的飞书邮箱必须符合域名限制。 |
| `CORANTO_OIDC_CLIENT_ID`、`CORANTO_OIDC_CLIENT_SECRET`、`CORANTO_OIDC_ISSUER_URL` | 默认留空，三项同时配置时启用托管 OIDC。 |
| `CORANTO_OIDC_DISPLAY_NAME`、`CORANTO_OIDC_SCOPES` | 留空时分别为「OIDC 单点登录」和 `openid email profile`，Scope 以空格分隔。 |
| `CORANTO_OIDC_AUTO_REGISTER`、`CORANTO_OIDC_DEFAULT_ROLE`、`CORANTO_OIDC_ALLOWED_DOMAINS` | 留空时分别使用 `false`、`member`、空白名单。允许域名以逗号分隔，要求提供商返回已验证邮箱。 |
| `CORANTO_SANDBOX_URL` | Compose 默认使用 `http://sandbox:8090`。设为空值可关闭 Tier 2 调用。 |
| `CORANTO_SANDBOX_TOKEN` | 可选内部令牌，由后端、Worker 和沙箱共用同一值。 |
| `CORANTO_SANDBOX_MAX_CONCURRENCY` | 同时渲染的请求数，默认 `2`。 |
| `CORANTO_SANDBOX_TIMEOUT_SECONDS` | 后端调用沙箱的超时，默认 `30` 秒。 |
| `CORANTO_CLI_RUNNER_URL`、`CORANTO_CLI_RUNNER_TOKEN` | 可选原生 CLI Runner 地址（启用 `cli` profile 时设为 `http://cli-runner:8095`）及后端、Worker、Runner 共用的高强度内部令牌。 |
| `CORANTO_CLI_RUNNER_MAX_CONCURRENCY` | 原生 CLI Runner 全局并发上限，默认 `2`，须为正整数（留空或非法值回退为 `2`）。管理页「原生 CLI 运行环境」会展示当前生效值；调高并发时须结合 `docker-compose.yml` 中 `cli-runner` 默认的 `mem_limit: 2048m`、`pids_limit: 512` 与 `cpus: 2.0` 评估容器内存与进程上限，避免并发拉起多个 CLI 子进程触及容器限额。 |
| `CORANTO_CLI_RUNNER_TIMEOUT_SECONDS`、`CORANTO_CLI_RUNNER_DEFAULT_TIMEOUT_SECONDS` | 后端与 Runner 侧原生 CLI 单次调用默认超时，均为 `180` 秒（可配置范围 `30–600` 秒）。 |
| `CORANTO_WORKER_MAX_JOBS`、`CORANTO_BASKET_LIMIT` | Worker 最大并发任务数和每用户选材篮上限，默认 `16`、`200`。启用原生 CLI 时无需调低 `CORANTO_WORKER_MAX_JOBS`：Worker 会按 Runner 全局上限通过 Redis 槽位非阻塞排队消化 CLI 任务，保留剩余并发处理抓取、向量化与推送等非 CLI 任务。 |
| `CORANTO_ENV`、`TZ`、`CORANTO_QUOTA_TIMEZONE` | `CORANTO_ENV` 默认 `production`，`TZ` 默认 `Asia/Shanghai`，`CORANTO_QUOTA_TIMEZONE` 默认留空。配额切日与 Token 用量审计统一按实例「配额与审计时区」计算，优先级为「管理页数据库配置 > `CORANTO_QUOTA_TIMEZONE` > `TZ` > `Asia/Shanghai`」，仅接受标准 IANA 时区名（如 `Asia/Shanghai`、`UTC`、`America/New_York`）；环境变量填非法值会在启动阶段报错拒绝。 |

## Zoraxy / Nginx HTTPS 反向代理

1. 将代理上游指向 Web 服务的发布端口。同一宿主机上的代理可用 `http://127.0.0.1:8080`。独立容器或远端代理需使用可达的私有地址，并限制该入口仅供受信代理访问。后端、PostgreSQL 和 Redis 应留在内部网络。
2. 保留外部 `Host`（含非默认端口），由受信入口根据实际连接设置 `X-Forwarded-Proto` 和 `X-Forwarded-For`，覆盖客户端直接传入的转发头。Zoraxy 的 HTTP 代理规则应保留原始主机名并核对 HTTPS 转发协议与客户端地址。在直接终止 TLS 的 Nginx 上，分别可用 `proxy_set_header Host $http_host;`、`proxy_set_header X-Forwarded-Proto $scheme;` 和 `proxy_set_header X-Forwarded-For $remote_addr;`。 [Zoraxy 转发头文档](https://github.com/tobychui/zoraxy/wiki/Custom-Headers) · [Nginx 代理文档](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header)
3. 将 `CORANTO_ALLOWED_ORIGINS` 设置为浏览器的完整 HTTPS 来源，仅填写协议、主机与非默认端口。标准 `443` 端口用 `https://coranto.example.com`，端口 `5443` 用 `https://coranto.example.com:5443`。设置 `CORANTO_COOKIE_SECURE=true`，并通过 HTTPS 入口测试登录和后续操作。
4. 报告的 `GET /api/v1/reports/{id}/stream` 使用 SSE。上游各层应关闭该路径的响应缓冲和缓存，留足读取超时以使事件持续送达。Nginx 可对该路径使用 `proxy_buffering off;`、`proxy_cache off;`、`gzip off;` 和 `proxy_read_timeout 600s;`，其中 `600s` 是两次读取之间允许的空闲时间，与内置 Web 代理配置一致。通过实际 HTTPS 入口生成报告，确认事件陆续到达直至完成。 [内置 Web 代理配置](./docker/nginx.conf) · [Nginx 读取超时文档](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_read_timeout)
5. MCP 的精确路径为 `/api/v1/mcp`。Zoraxy 或外层 Nginx 应保留 HTTP 流式传输，按路径关闭请求和响应缓冲、缓存、压缩，读写超时至少 `600s`。透传 `Authorization`、`Origin`、`Mcp-Session-Id`、`MCP-Protocol-Version` 和 `Last-Event-ID`，保留响应的 `X-Accel-Buffering` 与 MCP 头。通过实际入口使用 MCP 客户端连接并调用只读工具。 [流式反代配置与验收命令](./docs/api.md#zoraxy-与-nginx-流式反代)

## 订阅和导入微信公众号文章

1. 管理员在「系统管理 → 公众号桥接配置」新增并测试桥接服务。为内网或自定义端口的端点配置 `CORANTO_BRIDGE_HOST_ALLOWLIST`，确保 Backend 和 Worker 均能解析并访问相应服务。桥接凭据保存后可替换或清空。 [WeWe-RSS](https://github.com/cooderl/wewe-rss) · [RSSHub](https://github.com/DIYgod/RSSHub)
2. 在「信息源 → 新增信息源」选择「微信公众号」。选用托管服务时填写 WeWe-RSS 的 Feed ID（例如 `MP_WXS_123456` 或 `all`）或 RSSHub 的相对路由。也可以直填公网 HTTPS Feed 地址。含签名或访问凭据的直填源会自动设为私有。
3. 在「信息源」或「阅读器」选择「导入公众号文章」，粘贴 `mp.weixin.qq.com` 分享链接。系统异步提取正文，按链接与正文去重，并用导入者的日配额执行 AI 加工。

托管 Feed 请求及其重定向限制在配置的同源范围内。直填 Feed、条目正文和单篇导入使用公网访问策略。两种策略始终阻断链路本地和云元数据地址。模型和搜索服务使用独立的 `CORANTO_PROVIDER_HOST_ALLOWLIST`。

## 在抓取器工作室渲染动态站点

打开「信息源 → AI 抓取器工作室」，可直接选择 Tier 2，也可在 Tier 1 提示需要脚本渲染时切换。生成规范后试跑，按需微调并保存为定时采集源。「信息源」提供版本历史、回滚和漂移诊断。

Chromium 在独立的只读容器内以 UID/GID `10001` 运行。回环代理只连接已校验的公网地址和 `80`、`443` 端口。渲染执行受限声明式动作，私有源凭据仅附于和入口严格同源的请求。Tier 2 暂不可用时可用 `docker compose ps sandbox` 查看健康状态，也可用 `docker compose up -d --wait web worker` 单独启动主服务。

## 从文章生成报告

1. 添加信息源或导入文章。文章入库后，在桌面阅读器详情按 `B`，也可在文章详情或情报大屏中点击「加入选材篮」。
2. 打开「选材与报告」。可组合标签交集、并集及排除条件、日期、来源、关键词和阅读状态。每次筛选后可批量追加当前结果中的文章，已选内容随账号保存。选材篮默认上限为 200 篇，可用 `CORANTO_BASKET_LIMIT` 调整。
3. 选择提示词模板并按需追加临时要求，或仅使用临时要求生成报告。文章超过 15 篇或超出素材预算时，系统自动分批提炼并综合全部批次。界面展示分批进度，也可取消生成。
4. 点击正文中的 `[1]` 查看文章标题、来源和摘要，再跳转站内原文。「历史报告归档」保留当时使用的模板与文章快照，原文移除后仍可查看引用信息和导出 Markdown。
5. 切页、刷新或短暂断网时，Worker 会继续成稿。回到工作台或打开同一份报告的详情可续看进度。失败或取消后，可在预览、详情或历史报告归档选择「重试生成」，沿用原选材、模板和临时追加要求。

## 配置定时简报和推送

1. 可先在「选材与报告 → 推送通道」配置飞书、SMTP 或通用 Webhook，保存后点击「测试推送」。编辑时留空可保留旧凭据，勾选「清空凭据」并保存可移除。
2. 在「定时简报」创建计划，选择日报、周报或五字段 Cron（如 `0 8 * * 1-5`，最小间隔 60 分钟），填写 IANA 时区（如 `Asia/Shanghai`）。配置回看窗口、筛选和模板，按需选取推送通道。也可以只生成站内归档。夏令时跳过不存在的本地时刻，时钟回拨时同一时刻运行一次。
3. 用「立即试跑」核对选材和生成结果。计划按用户日配额计费，沿用报告的分层综合和原文引用验证。若开启空结果跳过，则不成稿、不推送。关闭时可归档并推送一份注明无结果的简报，无需调用模型。
4. 「运行历史」和报告详情的「推送历史」展示各通道状态，可手动重试失败记录。网络错误、HTTP 429/5xx 和 SMTP 4xx 在首次尝试后按 30、120、300 秒最多重试三次。目标拦截和永久拒绝直接标记失败。报告完成后也可选择「推送此报告」。

推送通道凭据使用绑定记录的 AES-256-GCM 加密，界面和 API 仅显示凭据状态与脱敏目标。飞书使用公网 HTTPS，支持飞书 v2 可选签名。通用 Webhook 支持公网 HTTP(S)，传输私有报告或自定义认证头时请使用 HTTPS。两种 Webhook 均校验 DNS 后的目标地址、钉扎 IP，并阻止重定向。通用 Webhook 的签名覆盖 `时间戳.原始请求体`，通过 `X-Coranto-Timestamp` 和 `X-Coranto-Signature` 传递。接收方可使用 `X-Coranto-Delivery-Id` 去重。连接中断后若无法确认对方是否收到，自动重试可能重复投递。

SMTP 支持 STARTTLS、TLS 和无认证的明文中继。账密仅随加密连接发送。发送前校验 DNS 地址，通过钉扎 IP 直连，TLS 仍按配置主机名验证证书。邮件提供纯文本和安全转义的 HTML 正文。 [飞书机器人加签规范](https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot?lang=zh-CN)

## 本地源码构建与热更新开发

先按快速启动步骤准备本地 `.env`，再根据用途选择启动方式。

- 从源码构建生产栈（FastAPI、Worker、Nginx Web、Tier 2 沙箱）使用 `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build --wait`。
- 开发时启用 Vite 热更新使用 `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait`。

浏览器验收使用空白且独立的源码构建生产栈，配置专用测试密码和密钥。选用未被占用的 Compose 项目名和端口，例如下面的 `coranto-browser` 和 `18081`，并使允许的来源、发布端口和测试入口一致。

```bash
CORANTO_PORT=18081 CORANTO_ALLOWED_ORIGINS=http://127.0.0.1:18081 \
  docker compose -p coranto-browser -f docker-compose.yml -f docker-compose.build.yml up -d --build --wait
cd frontend
npm ci
npx playwright install chromium
CORANTO_E2E_BASE_URL=http://127.0.0.1:18081 npm run test:e2e -- \
  tests/browser.spec.ts tests/settings.browser.spec.ts tests/team-sharing.browser.spec.ts
```

如果 Linux 主机缺少 Chromium 系统依赖，可用 `npx playwright install --with-deps chromium` 安装。上述命令在空白栈验收初始化、个人设置、团队共享和核心路由。需要专用测试数据或模拟服务的用例可使用对应的夹具；此外 `frontend/tests/editorial-phase1.browser.spec.ts` 与 `frontend/tests/editorial-phase2.browser.spec.ts` 基于自包含接口模拟，可直接配合 `vite preview` 本地独立验证全站 10 条主路由与核心抽屉的五档视口、`200%`/`400%` 缩放、浅深双主题、动效/`prefers-reduced-motion`/`forced-colors` 与 `axe-core` 无障碍回归。 [浏览器测试夹具](./backend/tests/fixtures/)

## 升级前备份与回退

### 备份与升级

升级前先记录当前的固定 Coranto 镜像引用、PostgreSQL 和 Redis 镜像版本，以及 Compose 配置。加密归档原 `.env` 或 Portainer 变量，保留 `CORANTO_SECRET_KEY` 和仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS`。丢失对应密钥后，已加密的私有源、Provider 和推送通道凭据无法解密。轮换时将旧主密钥移至 `CORANTO_SECRET_KEY_PREVIOUS`，用新密钥重新录入旧凭据并验证可用后再移除旧密钥。

安排维护窗口，暂停入口流量并等待在途任务完成。以下命令面向默认的内置 PostgreSQL 和 Redis。Portainer 部署须在 Docker 节点上核对实际 Stack 的 Compose 项目名、环境变量和卷名后操作。若使用外置数据库或 Redis，按对应服务的流程在同一维护窗口完成一致性备份。

```bash
(
  set -e
  umask 077
  backup_dir=$(mktemp -d "$HOME/coranto-backup.XXXXXXXX")
  docker compose stop web worker backend
  docker compose exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > "$backup_dir/postgres.dump"
  docker compose exec -T postgres pg_restore -l < "$backup_dir/postgres.dump" > /dev/null
  docker compose stop --timeout 60 postgres redis
  docker compose run --rm --no-deps -T --user root --entrypoint tar postgres \
    -czf - -C /var/lib/postgresql/data . > "$backup_dir/postgres-volume.tar.gz"
  docker compose run --rm --no-deps -T --user root --entrypoint tar redis \
    -czf - -C /data . > "$backup_dir/redis-volume.tar.gz"
  gzip -t "$backup_dir/postgres-volume.tar.gz" "$backup_dir/redis-volume.tar.gz"
  printf '%s\n' "$backup_dir"
)
```

启用了 CLI 的部署还须在同一停写窗口停止 Runner，归档 `cli_homes` 并保留其所有权和权限。将凭据卷、逻辑备份和数据卷归档加密存放，并保留它们与原配置的对应关系。

#### 从 v0.9.1 升级到 v0.9.2

本版修复宽屏阅读器单栏正文过窄、工具栏与文章错位的问题。**无需数据库迁移，后端 API 与环境变量保持不变。**

1. 确认同一停写窗口内的备份可恢复。保留原配置、密钥和持久卷，包括启用 CLI 时的 `cli_homes`。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到 [v0.9.2 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.9.2)。按标签部署时设置 `CORANTO_VERSION=v0.9.2`。沿用原 Compose 项目和 profile 重建应用容器。
2. 确认服务健康，`/api/v1/version` 返回 `v0.9.2 / d4ffb9c`，`docker compose exec backend alembic current` 仍为 `0021_processing_queue_cancel_states`。打开阅读器，分别切换到原文和译文，检查工具栏、标题、摘要和正文是否对齐。单栏正文随右栏伸缩，最宽 800px，双语对照保留原有双栏宽度。
3. **回退至 v0.9.1** 时暂停流量，排空任务并停止新版应用和已启用的 Runner。核对新增写入，保留密钥和所有卷，直接切回 [v0.9.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.9.1)和原配置后重建应用容器，无需降级数据库。确认版本为 `v0.9.1 / d95840d` 且服务健康后恢复流量。

#### 从 v0.9.0 升级到 v0.9.1

**无需数据库迁移，后端 API 与环境变量保持不变。**

1. 验证同一停写窗口的备份可恢复。保留原配置、密钥与持久卷，包括启用 CLI 时的 `cli_homes`。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到 [v0.9.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.9.1)。按标签部署时设置 `CORANTO_VERSION=v0.9.1`。沿用原 Compose 项目和 profile 重建应用容器。
2. 确认服务健康，`/api/v1/version` 返回 `v0.9.1 / d95840d`，`docker compose exec backend alembic current` 仍为 `0021_processing_queue_cancel_states`。启用 CLI 时，在批量摘要期间打开「LLM Provider 配置」，核对登录状态并打开已有服务的编辑表单。
3. **回退至 v0.9.0** 时暂停流量，排空任务，停止新版应用和已启用的 Runner。核对新增写入，保留密钥和所有卷，直接切回 [v0.9.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.9.0)和原配置后重建应用容器，无需降级数据库。确认版本为 `v0.9.0 / 0ae4930` 且服务健康后恢复流量。

#### 从 v0.8.2 升级到 v0.9.0

**无需数据库迁移，无新增必填环境变量。** 配额和审计从 UTC 切日改为按实例时区切日，默认沿用 `TZ`（缺省为 `Asia/Shanghai`）。历史用量记录保持原样，当日已用额度和按日归属可能变化。请先检查实际使用的环境时区，`CST` 或 `+08:00` 等无效值会导致启动失败。

1. 验证同一停写时点的备份可恢复，保留配置、密钥和所有卷（含已启用的 `cli_homes`）。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到 [v0.9.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.9.0)。按标签部署时设置 `CORANTO_VERSION=v0.9.0`。沿用原 Compose 项目和 profile 重建应用容器。
2. 如需继续按 UTC 结算，在管理页保存 `UTC` 即可。也可在没有页面覆盖时，给 Backend 和 Worker 同时传入 `CORANTO_QUOTA_TIMEZONE=UTC` 并重建这两个服务。沿用旧 Compose 文件时，先补上该变量的透传。
3. 确认服务健康，`/api/v1/version` 返回 `v0.9.0 / 0ae4930`，`docker compose exec backend alembic current` 仍为 `0021_processing_queue_cancel_states`。核对管理页的生效时区和结算日，确认审计页「今天」、共享配额、按日汇总和明细时间一致。浏览器时区不同时应显示提示。
4. **回退至 v0.8.2** 时暂停流量，排空任务，停止新版应用及已启用的 Runner。核对新增写入，保留密钥和所有卷，直接切回 [v0.8.2 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.2)和原配置，重建应用容器，无需降级数据库。确认版本为 `v0.8.2 / 0e7a84c`、配额和审计恢复 UTC 切日且服务健康后恢复流量。

#### 从 v0.8.1 升级到 v0.8.2

「Token 用量审计」和「报告选材 → 高级筛选 → 自定义日期」的起止日期都使用 `YYYY-MM-DD`。可直接输入、粘贴或从日历选择日期。审计页的「今天」按 UTC 计算，报告选材按浏览器本地时区计算。**无需数据库迁移，无后端 API 或环境变量变更。**

1. 确认同一停写时点的备份可恢复，沿用原配置、密钥和所有持久卷（含已启用的 `cli_homes`）。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到 [v0.8.2 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.2)。按标签部署时设置 `CORANTO_VERSION=v0.8.2`。沿用原 Compose 项目和 profile 重建应用容器。
2. 检查服务健康状态，确认 `/api/v1/version` 返回 `v0.8.2 / 0e7a84c`，`docker compose exec backend alembic current` 仍为 `0021_processing_queue_cancel_states`。在中文浏览器中检查四个空日期框的提示，确认无效日期和起止逆序均会阻止提交。
3. **回退至 v0.8.1** 时暂停流量，等待任务排空，停止新版应用及已启用的 Runner。核对新增写入，保留密钥和卷，直接切回 [v0.8.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.1)和原配置，重建应用容器，无需降级数据库。确认版本为 `v0.8.1 / 06d6682` 且服务健康后恢复流量。

#### 从 v0.8.0 升级到 v0.8.1

本版修复「队列」和「选材篮」按钮在大数值、失败红点并存时的文字重叠。**无需数据库迁移，无后端 API 或环境变量变更。**

1. 核验同一恢复点的备份，保留原配置、密钥和所有卷（含已启用的 `cli_homes`）。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到 [v0.8.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.1)。按标签部署时设置 `CORANTO_VERSION=v0.8.1`。沿用原 Compose 项目和 profile 重新创建应用容器。
2. 确认 `/api/v1/version` 返回 `v0.8.1 / 06d6682`，`docker compose exec backend alembic current` 仍为 `0021_processing_queue_cancel_states`。检查服务健康状态。计数超过 99 时，核对按钮显示 `99+`、失败红点不遮挡文字，打开抽屉核对精确数字。
3. **回退至 v0.8.0** 时暂停流量，等待在途任务结束，停止新版应用及已启用的 Runner。保留密钥和卷，直接切回 [v0.8.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.0)和原配置并重建应用容器，无需降级数据库。确认版本为 `v0.8.0 / 98cb379` 且服务健康后恢复流量。

#### 从 v0.7.1 升级到 v0.8.0

**无需数据库迁移。** 管理员在「系统管理 → 用户与日配额」保存的共享加工日配额优先于环境变量，Backend 与 Worker 无需重启即可生效。未配置或恢复默认时，沿用环境变量的值，`0` 仍表示暂停共享加工。

1. 确认 Backend 与 Worker 的 `CORANTO_SHARED_DAILY_TOKEN_QUOTA` 一致。新版会在启动时校验上限，请使用 `0` 至 `9007199254740991` 的整数。
2. 核验同一恢复点的备份后，保留原密钥、Runner 共享密钥和所有卷（含已启用的 `cli_homes`）。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到 [v0.8.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.0)。按标签部署时设置 `CORANTO_VERSION=v0.8.0`，沿用原 Compose 项目和 profile 重新创建应用容器。
3. 确认 `/api/v1/version` 返回 `v0.8.0 / 98cb379`，`docker compose exec backend alembic current` 仍为 `0021_processing_queue_cancel_states`。检查服务健康状态，以管理员身份核对配额卡片中的生效来源、日上限和审计页用量。
4. **回退至 v0.7.1** 时暂停入口，等在途任务结束后停止新版应用。旧版只从环境变量读取共享日限额。若需保持页面设置的暂停状态，启动旧版前须将 Backend 和 Worker 的 `CORANTO_SHARED_DAILY_TOKEN_QUOTA` 都设为 `0`。直接切回[原固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.7.1)和对应配置，保留密钥和所有卷，重新创建容器，无需数据库降级。确认版本为 `v0.7.1 / 05f036e` 且服务健康后恢复流量。保留的页面配置会在再次升级时重新生效。

#### 从 v0.7.0 升级到 v0.7.1

Editorial Gazette 二期更新了信息源、管理台、设置、登录页和全局抽屉，统一了动效与骨架屏。**无需数据库迁移，无后端 API 与环境变量变更。**

1. 核验同一恢复点的备份，保留原应用密钥、Runner 共享密钥和已有的 `cli_homes` 凭据卷。将 Backend、Worker、Web、Sandbox 及已启用的 Runner 一起切换至 [v0.7.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.7.1)。按标签部署时设置 `CORANTO_VERSION=v0.7.1`。沿用原 Compose 项目和 profile，重新创建应用容器。
2. 确认 `/api/v1/version` 返回 `v0.7.1 / 05f036e`，`docker compose exec backend alembic current` 仍为 `0021_processing_queue_cancel_states`。检查服务健康状态，确认 `/site.webmanifest` 返回 HTTP 200 和 `Content-Type: application/manifest+json`，并保留 `Content-Security-Policy`。登录后抽查信息源菜单、加工队列和系统管理选项卡。
3. **回退至 v0.7.0** 时暂停入口，等待在途任务完成。直接切回[原固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.7.0)和配置，保留原密钥和所有数据卷，重新创建应用容器。无需数据库降级。确认版本为 `v0.7.0 / 8928e5f` 且服务健康后恢复流量。

#### 从 v0.6.0 升级到 v0.7.0

Editorial Gazette 一期更新了品牌图标、阅读器、选材与报告、情报大屏。**无需数据库迁移，后端 API 和环境变量均未变更。**

1. 核验同一恢复点的备份，保留原应用密钥、Runner 共享密钥和已有的 `cli_homes` 凭据卷。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换至 [v0.7.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.7.0)。使用标签时设置 `CORANTO_VERSION=v0.7.0`。沿用原 Compose 项目和 profile，重新创建应用容器。
2. 确认 `/api/v1/version` 返回 `v0.7.0 / 8928e5f`，`docker compose exec backend alembic current` 仍为 `0021_processing_queue_cancel_states`。检查服务健康状态、`/favicon.svg` 及三个核心页面。
3. **回退至 v0.6.0** 时暂停入口，等待在途任务结束。切回[原固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.6.0)和配置，沿用原数据卷和密钥，重新创建应用容器。无需数据库降级。确认版本为 `v0.6.0 / 31ef215` 且服务健康后恢复流量。

#### 从 v0.5.2 升级到 v0.6.0

1. 按上文校验同一恢复点的备份，保留原应用密钥、Runner 共享密钥和已启用的 `cli_homes` 卷。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换至 [v0.6.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.6.0)。
2. Backend 启动时自动运行 `alembic upgrade head`。执行 `docker compose exec backend alembic current` 确认已到 `0021_processing_queue_cancel_states`。核对 `/api/v1/version` 返回 `v0.6.0 / 31ef215`，再查看「加工队列」。
3. **回退前先处理数据库。** 暂停入口，等待在途任务结束，停止应用服务，保持 PostgreSQL 运行。仍使用 v0.6.0 配置执行 `docker compose run --rm --no-deps backend alembic downgrade 0020_independent_embedding_providers`，确认版本后再切回 v0.5.2 镜像与配置。降级会将已取消的向量任务和补跑批次项标为 `skipped`，并清空这些向量任务的 `embedding_model`。要精确恢复升级前状态，请改用同一恢复点的冷备、配置和密钥，另行核对备份后的写入。

#### 从 v0.2.4 升级到 v0.3.0

1. 备份验证通过后，用正式标签的 `docker-compose.yml` 更新现有部署。保留原项目名、数据卷映射、端口、网络、环境变量和密钥，逐项合并本地覆盖设置，并将 `CORANTO_VERSION` 固定为 `v0.3.0`。旧文件缺少 Runner 服务以及 Backend、Worker 的 Runner 配置。[v0.3.0 Compose 文件](https://github.com/CosmoGao/coranto/blob/v0.3.0/docker-compose.yml)
2. 如需 CLI，配置 `CORANTO_CLI_RUNNER_URL=http://cli-runner:8095` 和 Backend、Worker、Runner 共用的 `CORANTO_CLI_RUNNER_TOKEN`。按部署方式启动新版。

   - **Docker Compose**：纯 HTTP 执行 `docker compose up -d --wait`。启用 CLI 时，先确认 `docker compose --profile cli config --services` 列出 `cli-runner`，再执行 `docker compose --profile cli up -d --wait`。
   - **Portainer**：在现有 Stack 的 Editor 中合并新版定义；Git 管理的 Stack 在其配置仓库中合并。核对 Stack 变量并重新部署。若需要 CLI 且部署界面无法指定 profile，在该 Stack 定义中移除 `cli-runner` 服务的 `profiles: ["cli"]`，使其随 Stack 启动。[Portainer Stack 编辑说明](https://docs.portainer.io/user/docker/stacks/edit)

3. 新版 Backend 启动时依次执行 `0018_ai_enrichment_controls` 和 `0019_cli_native_providers`。服务就绪后，运行 `docker compose exec backend alembic current`（Portainer 在 Backend 容器控制台运行 `alembic current`），确认当前 revision 为 `0019_cli_native_providers`。再检查健康、就绪和版本探针、Worker 及既有订阅和报告。

后端启动时自动执行 `alembic upgrade head`，从 `v0.1.1` 的 `0003_reports` 顺序执行迁移。由 `v0.2.2` 升级时，先经过 `0015_report_generation_attempt`。由 `v0.2.3` 升至 `v0.2.4` 时，再依次执行 `0016_article_enrichment_retry` 和 `0017_enrichment_retry_batches`。原有失败摘要保留，升级不会自动补跑。可用 `docker compose exec backend alembic current` 核对迁移版本。 [逐步迁移记录](./CHANGELOG.md#部署与升级迁移) · [PostgreSQL 文件级备份](https://www.postgresql.org/docs/16/backup-file.html) · [Redis 持久化](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)

### 回退

1. 暂停入口流量。回退至 v0.2.4 前，若使用 CLI 默认服务，先切回可用的 HTTP 服务。执行 `docker compose stop`（启用 CLI 时使用 `docker compose --profile cli stop`）停止升级后的整个栈。保留升级后的卷。回退使用迁移前的 PostgreSQL、Redis 快照以及原配置、加密密钥和固定镜像。快照切换会回到备份时点，升级后写入的数据仍在升级卷中。
2. 恢复升级前的 Compose、原环境配置和密钥。若恢复目标也启用了 CLI，使用同一恢复点的 `cli_homes` 和 Runner 共享密钥。使用原 PostgreSQL 和 Redis 镜像，将同一份备份中的两份卷归档恢复到一组空卷。下方在恢复的 Compose 文件目录中运行，将 `backup_dir` 改为备份目录，并为 `-p` 选择一个未用过的项目名。

   ```bash
   (
     set -e
     backup_dir=/path/to/pre-upgrade-backup
     docker compose -p coranto-rollback run --rm --no-deps -T --user root --entrypoint tar postgres \
       -xzf - --numeric-owner -C /var/lib/postgresql/data < "$backup_dir/postgres-volume.tar.gz"
     docker compose -p coranto-rollback run --rm --no-deps -T --user root --entrypoint tar redis \
       -xzf - --numeric-owner -C /data < "$backup_dir/redis-volume.tar.gz"
   )
   ```

   也可用 `pg_restore` 将 `postgres.dump` 恢复到已初始化的空 PostgreSQL 数据库，作为恢复 PostgreSQL 卷的替代方法。仍需恢复同一维护窗口的 Redis 卷。
3. 确认恢复项目使用原固定镜像，按**恢复目标**的配置启动。

   | 恢复目标 | 启动命令 |
   | --- | --- |
   | 纯 HTTP（包括 v0.2.4） | `docker compose -p coranto-rollback up -d --wait` |
   | 启用了 CLI 的版本 | `docker compose -p coranto-rollback --profile cli up -d --wait` |

   核对健康、就绪、版本、登录和既有数据。启用了 CLI 时，还要确认 Runner 健康且可复用恢复的登录态。核验通过后再恢复代理流量。如果代理直连 Docker 网络，先将上游切换到恢复项目的 Web 服务。

## 更新记录与发版

版本变更、升级与回退注意事项见 [`CHANGELOG.md`](./CHANGELOG.md)，发布检查和产物核验见 [`docs/releasing.md`](./docs/releasing.md)。正式发布产出供部署的镜像，现网部署或升级由运维流程单独执行。

## 实施路线图

1. **Phase 1 — MVP 核心闭环**：多用户隔离、RSS 与网页搜索、异步 AI 加工（标题译文/摘要/打标/按需全文翻译）、阅读器列表 + 基础大屏、筛选选材篮与带引用溯源的模板报告。
2. **Phase 2 — AI 生成抓取器与公众号接入**：AI 声明式抓取器工作室（嗅探、规则生成、沙箱试跑、失效漂移告警修复）、公众号可插拔适配器。
3. **Phase 3 — 深度智能与定时简报**：受限沙箱 Playwright 抓取器、跨源事件聚类去重、自定义大屏、定时自动化日报/周报推送。
4. **Phase 4 — 生态开放**：原生 MCP Server / REST API / CLI、用户级 API Key、飞书 OAuth / OIDC 集成、团队共享源包与模板库。

## 开源协议

本项目基于 [Apache License 2.0](./LICENSE) 开源。
