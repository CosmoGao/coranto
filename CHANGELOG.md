# 更新记录

本文记录 Coranto（邸报）的用户可见变更，采用 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 格式，版本按从新到旧排列。

## 未发布 [Unreleased]

## [v0.9.2](https://github.com/CosmoGao/coranto/releases/tag/v0.9.2) - 2026-12-21

### 修复

- 阅读器右栏只显示原文或译文时，正文会随可用空间伸缩，最宽 800px。工具栏、标题、摘要、正文和加载占位共用居中的阅读区域，解决了宽屏上正文过窄、工具栏与文章错位的问题。双语对照保留原有双栏宽度。[阅读器修复 #88](https://github.com/CosmoGao/coranto/pull/88)

### 测试与文档

- 新增 Playwright 回归测试，在 2188、1440 和 1200px 视口下检查浅深主题的原文和译文宽度、左边缘对齐及横向溢出。同步更新中英文 README 与阅读器设计说明。
- 归档 [v0.9.1 的 CLI 状态修复、固定镜像与升级回退说明 #87](https://github.com/CosmoGao/coranto/pull/87)。[查看全部变更](https://github.com/CosmoGao/coranto/compare/v0.9.1...v0.9.2)

### 安装与从 v0.9.1 升级

**无需数据库迁移（维持 `0021_processing_queue_cancel_states`），无后端 API 与环境变量变更。**

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.9.2/README.md#快速启动ghcr-预构建镜像)分别生成应用密钥和数据库密码，设置 `CORANTO_VERSION=v0.9.2`。使用原生 CLI 时，配置 Runner 地址和共享密钥并启用 `cli` profile。

1. 记录原有应用、PostgreSQL 和 Redis 的镜像与配置。暂停入口流量，排空任务，停止应用写入和已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.9.2/README.md#升级前备份与回退)在同一停写窗口保存配置、密钥、PostgreSQL 逻辑备份及 PostgreSQL 和 Redis 冷卷。启用 CLI 时一并备份 `cli_homes`，保留属主和权限。加密保管备份并验证可恢复性。
2. 保留原项目、网络、持久卷、`CORANTO_SECRET_KEY` 及仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS` 和 `CORANTO_CLI_RUNNER_TOKEN`。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到下方固定镜像。按标签部署时设置 `CORANTO_VERSION=v0.9.2`。
3. 运行 `docker compose up -d --wait`，启用 CLI 时运行 `docker compose --profile cli up -d --wait`。使用 Portainer 时更新并重新部署原 Stack。
4. 确认服务健康，`/api/v1/healthz` 和 `/api/v1/readyz` 均返回 HTTP 200，`/api/v1/version` 返回 `v0.9.2 / d4ffb9c`。用 `docker compose exec backend alembic current` 核对数据库版本。在阅读器切换原文、译文与双语对照，检查工具栏与正文对齐、单栏自适应和双栏宽度。

### 回退至 v0.9.1

暂停入口流量，排空任务并停止新版应用和已启用的 Runner。核对新增写入，保留密钥和所有卷，直接切回 [v0.9.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.9.1)与原配置并重建应用容器，**无需降级数据库**。确认服务健康、版本为 `v0.9.1 / d95840d`、数据库仍为 `0021_processing_queue_cancel_states` 后恢复流量。

### 发布核验与固定镜像

注释标签 [`v0.9.2`](https://github.com/CosmoGao/coranto/tree/v0.9.2) 指向 [`d4ffb9cd51975eaab462438851a84c2b58ae2ddd`](https://github.com/CosmoGao/coranto/commit/d4ffb9cd51975eaab462438851a84c2b58ae2ddd)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/50779570909) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/50783790991) 均通过七项检查及 `publish`。

在 linux/amd64 的两版正式 Web 镜像上，用相同模拟文章对比 3 档视口、浅深主题和 3 种阅读模式。在 2188 × 1070 的 Chromium 视口中，单栏正文从约 588px 增至 800px，工具栏与标题左侧偏差从约 472px 降至 0。1200px 视口下正文宽 588px，双语列宽在各档视口均与上一版一致。

每张镜像的 `v0.9.2`、`0.9` 和 `latest` 在发布时指向同一多架构索引。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.9.2@sha256:f6c318f7132016508389fd2bb07fa671e9ae093d5374c0ed6568f23f33444d89`
- `ghcr.io/cosmogao/coranto-web:v0.9.2@sha256:5176d6e1db17870df84fe42f4a7b8e463ec4691b949cda75ada885d4c1083603`
- `ghcr.io/cosmogao/coranto-sandbox:v0.9.2@sha256:68c5c45f304e715c56674e47e4f632620b9dae578f1ecc41cd4337874f7554bc`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.9.2@sha256:dc2b38daeecc4c83b2afc86246838018df8c210757ae77f30b12f5e9bff9ea3d`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:2e10792faaa590b8614ab3e3dc1fe15ea35b875afa20bf73dd26cbebe3fdd237` | `sha256:1b056ab04d05e2b7c95f42057fdb1a05de5745d22293efcd2031890229410102` |
| web | `sha256:b7d25ced144c9a85b19f607faee20462bb733cf9633898148afc4ec03c974f19` | `sha256:20a12492bc2fc37b14cdef781a28a565ccb907d18d8242dcd5e908166d5f924e` |
| sandbox | `sha256:3d464d20c48a6c8770b0d4d4a928832a81eeffac8c280c4f41a645cc34f27216` | `sha256:08a69ee6fb1c4eab89adea6a134cedfec97ae597003e9b6e8e6e51fa23f04014` |
| cli-runner | `sha256:d5c5be58dc9c26d62c2d754a06b1e50e5b09cec2f0f959ab7936b3ceea11969f` | `sha256:70a6a9c9138f2f9716906c5d28f11b4041dbc1ba98c3c655caa4acfda9777225` |

八份平台配置的 OCI 来源、版本、完整提交号和许可证均与本仓库、`v0.9.2`、上述提交和 `Apache-2.0` 一致。四张镜像均已在空 Docker 配置下按索引摘要匿名拉取（linux/amd64）。两种架构的 Web 镜像均有 53 个应用文件与标签源码构建结果逐字节一致，Nginx 配置也与标签源码一致。

</details>

## [v0.9.1](https://github.com/CosmoGao/coranto/releases/tag/v0.9.1) - 2026-12-16

### 修复

- 批量生成摘要时，即使所有推理槽位都在使用，管理员也能查看原生 CLI 的登录状态、打开已有服务的编辑表单。只读 `/status`（含 `staged=true`）不占用推理槽位。同一目标的并发请求合并为一次探测，探测另设并发上限。凭据注销、交接和模型目录刷新仍与探测互斥。独占操作进行中或探测等待超时时，接口仍可能返回 `503 CLI_RUNNER_BUSY`。Codex 配置和凭据拒收标记采用原子替换，避免并发读取不完整的文件。[Runner 修复 #82](https://github.com/CosmoGao/coranto/pull/82) · [并发与凭据保护](https://github.com/CosmoGao/coranto/blob/v0.9.1/docs/architecture-cli-providers.md)
- 「LLM Provider 配置」分别显示「Runner 未连接」「Runner 正忙」「检测超时」和「检测失败」。检测出错后，页面隐藏旧版本号，禁用「网页连接登录」和「注销凭据」。「重新检测」期间显示进度并防止重复提交。服务编辑器和运行环境卡片也会区分超时与断连。[管理页修复 #84](https://github.com/CosmoGao/coranto/pull/84)

### 测试与文档

- Playwright 检查配额时区弹层时启用减少动画模式，避免淡入过程影响对比度检测。向量服务测试会等到下拉框关闭、焦点返回后再触发模型查询。仅在 CI 中允许失败用例重试一次，本地默认不重试。[时区测试 #85](https://github.com/CosmoGao/coranto/pull/85) · [焦点修复与重试 #86](https://github.com/CosmoGao/coranto/pull/86)
- 归档 [v0.9.0 的时区说明与固定镜像 #83](https://github.com/CosmoGao/coranto/pull/83)。[查看全部变更](https://github.com/CosmoGao/coranto/compare/v0.9.0...v0.9.1)

### 安装与从 v0.9.0 升级

**无需数据库迁移（维持 `0021_processing_queue_cancel_states`），无后端 API 与环境变量变更。**

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.9.1/README.md#快速启动ghcr-预构建镜像)分别生成应用密钥和数据库密码，设置 `CORANTO_VERSION=v0.9.1`。使用原生 CLI 时配置 Runner 地址和共享密钥，启用 `cli` profile。

1. 记录当前应用、PostgreSQL 和 Redis 的镜像及配置。暂停入口，排空任务，停止写入和已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.9.1/README.md#升级前备份与回退)在同一停写窗口加密保存配置与密钥、PostgreSQL 逻辑备份以及 PostgreSQL 和 Redis 冷卷。启用 CLI 时完整备份 `cli_homes`，保留属主和权限。验证备份可恢复后再切换。
2. 保留原项目、网络、持久卷、`CORANTO_SECRET_KEY` 及仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS` 和 `CORANTO_CLI_RUNNER_TOKEN`。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到下方固定镜像。按标签部署时设置 `CORANTO_VERSION=v0.9.1`。
3. 运行 `docker compose up -d --wait`，启用 CLI 时运行 `docker compose --profile cli up -d --wait`。使用 Portainer 时更新并重新部署原 Stack。
4. 确认服务健康，`/api/v1/healthz` 和 `/api/v1/readyz` 均返回 HTTP 200，`/api/v1/version` 返回 `v0.9.1 / d95840d`。用 `docker compose exec backend alembic current` 核对数据库版本。启用 CLI 时，在批量摘要期间检查登录状态、打开编辑表单并核实重试反馈。模型目录繁忙时可稍后重试或手填模型 ID。

### 回退至 v0.9.0

暂停入口，排空任务，停止新版应用及已启用的 Runner。核对新增写入，保留密钥和所有卷，将上述服务一并切回 [v0.9.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.9.0)和原配置后重建，**无需降级数据库**。确认服务健康、版本为 `v0.9.0 / 0ae4930`、数据库仍为 `0021_processing_queue_cancel_states` 后恢复流量。

### 发布核验与固定镜像

注释标签 [`v0.9.1`](https://github.com/CosmoGao/coranto/tree/v0.9.1) 指向 [`d95840da6ceaafd6ff5bad431509ad477467bacf`](https://github.com/CosmoGao/coranto/commit/d95840da6ceaafd6ff5bad431509ad477467bacf)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49850103210) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49853635886) 均通过七项检查及 `publish`。

发布前复测了 Runner 的 84 项测试和管理页的 12 项 CLI 服务测试。发布后在 linux/amd64 Web 镜像上使用模拟 API 运行 Playwright，三档视口与浅深双主题共 6 项状态与重试测试全部通过。

每张镜像的 `v0.9.1`、`0.9` 和 `latest` 在发布时指向同一多架构索引。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.9.1@sha256:403e89093beebbaa690f5ef3d30d0e2fa1e5c71d2adb2fe36d381910d016d7ea`
- `ghcr.io/cosmogao/coranto-web:v0.9.1@sha256:d06921681f0efb3858bd8619eaf6232671c8f99ad8badbb63ec7773137367b5f`
- `ghcr.io/cosmogao/coranto-sandbox:v0.9.1@sha256:c3508b2fcf942493355c9f329197216cb1562ca4233b15a0ca28f112553fa7f3`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.9.1@sha256:998d9fd90a7a9dcc66eb4fd88502c06015b2eba8680627efd4e7d973d6081c94`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:1a3075aa3a668e20f1b038484bd784a658332401d82b4459c411f6a91522cb08` | `sha256:b31cd06ebd95b493a51c5e930e67a5fe6a641061b4dd137d1a434039e530fee1` |
| web | `sha256:f47a622d7c7ce6918f906ae759442dea17d17ffd1acb3640117628ba5ea9e117` | `sha256:e55018b1c14fcdb866fefc7c65990b60436320d75df7711f485c4f8c76166f7f` |
| sandbox | `sha256:cea7ae1dc5d81fe6beb4a0a0be22606cf4c589e34a62d05a259578a2c4206c03` | `sha256:14cc9e1294099e70822468b8997de2a7e632524915994f97c1d51cdc6f865b30` |
| cli-runner | `sha256:bee66ae74b6df9bee3a80052214a8108b92e33358673eb80682a618b4a065f93` | `sha256:8c3c409081c2206c5f75364c5ed199b81e82bd16093e476378aa647aeb352c9f` |

八份平台配置的 OCI 来源、版本、完整提交号和许可证均与本仓库、`v0.9.1`、上述提交和 `Apache-2.0` 一致。四张镜像均已在空 Docker 配置下按索引摘要匿名拉取（linux/amd64）。两种架构的 Web 应用文件均与标签源码构建结果一致。

</details>

## [v0.9.0](https://github.com/CosmoGao/coranto/releases/tag/v0.9.0) - 2026-12-16

### 配额与审计使用同一时区

设置为 `Asia/Shanghai` 时，凌晨 02:30 的用量会计入北京时间当天的配额，也能在审计页选择「今天」查到。个人日配额、共享加工日配额、原生 CLI 每日调用上限和 Token 用量审计共用一个自然日。[时区配置与审计改进 #81](https://github.com/CosmoGao/coranto/pull/81)

- 在「系统管理 → 用户与日配额 → 配额与审计时区」选择或输入 IANA 时区并保存，Backend 和 Worker 立即使用新时区，无需重启。「恢复默认时区」经确认后清除页面设置。优先级依次为页面设置、`CORANTO_QUOTA_TIMEZONE`、`TZ`、`Asia/Shanghai`。
- 审计页的日期筛选与日历「今天」、共享配额条、按日汇总和明细时间都使用实例时区。浏览器时区不同时会显示提示，可通过「调整统计时区」跳到设置。报告选材仍按浏览器本地日期筛选，定时简报保留各自的时区。
- 按当地日历将当天零点到次日零点换算为 UTC 半开区间，支持夏令时切换时只有 23 小时或长达 25 小时的自然日，也处理午夜跳时和极值日期。后端显式依赖 `tzdata>=2025.1`，镜像构建和 CI 均检查 IANA 时区加载。[时区设计](https://github.com/CosmoGao/coranto/blob/v0.9.0/docs/architecture-quota-timezone.md)

### API 兼容性

- 新增 [`GET/PUT/DELETE /api/v1/admin/quota-timezone`](https://github.com/CosmoGao/coranto/blob/v0.9.0/docs/api.md#配额与审计时区)，仅限管理员浏览器会话。写请求校验 `Origin`，响应使用 `Cache-Control: no-store`。保存时由 Python `zoneinfo` 和 PostgreSQL `pg_timezone_names` 双重校验。原 `GET/PATCH /api/v1/admin/system-settings` 仍仅处理 `auto_enrich_enabled`。
- `GET /api/v1/admin/llm-usage` 和 `GET/PUT/DELETE /api/v1/admin/shared-quota` 均新增 `timezone` 和 `usage_date`。调用方请用这两个字段确定结算日。共享配额暂时保留已弃用的 `usage_date_utc`，它始终表示真实 UTC 日期。

本版同时包含 [v0.8.2 发布文档归档 #80](https://github.com/CosmoGao/coranto/pull/80)。[全部变更](https://github.com/CosmoGao/coranto/compare/v0.8.2...v0.9.0)

### 安装与从 v0.8.2 升级

**无需数据库迁移（维持 `0021_processing_queue_cancel_states`），无新增必填环境变量。** 升级后日配额和审计默认从 UTC 切换到 `TZ` 指定的时区（缺省为 `Asia/Shanghai`）。历史 `llm_usage_logs` 保持原样，当日已用额度和按日汇总可能随日期边界变化。

如需保留 UTC 切日，可在管理页保存 `UTC`。也可在没有页面覆盖时给 Backend 和 Worker 同时传入 `CORANTO_QUOTA_TIMEZONE=UTC` 并重建这两个服务。沿用旧 Compose 文件时，请先补上该可选变量的透传。升级前检查实际使用的环境时区，`CST`、`+08:00` 等无效值会导致启动失败。

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.9.0/README.md#快速启动ghcr-预构建镜像)生成独立的应用密钥和数据库密码，设置 `CORANTO_VERSION=v0.9.0`。使用原生 CLI 时配置 Runner 地址和共享密钥，启用 `cli` profile。

1. 记录 [v0.8.2 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.2)、PostgreSQL 与 Redis 镜像和原配置。暂停流量，等待任务排空，停止应用写入和已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.9.0/README.md#升级前备份与回退)加密保存并验证同一恢复点的 PostgreSQL 逻辑备份、PostgreSQL 与 Redis 冷卷、配置及密钥。启用 CLI 时完整备份 `cli_homes`，保留属主和权限。
2. 保留原 Compose 项目、网络、持久卷、`CORANTO_SECRET_KEY` 及仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS` 和 `CORANTO_CLI_RUNNER_TOKEN`。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一并切换到下方固定镜像。按标签部署时设置 `CORANTO_VERSION=v0.9.0`。
3. 运行 `docker compose up -d --wait`，启用 CLI 时用 `docker compose --profile cli up -d --wait`。使用 Portainer 时更新并重新部署原 Stack。
4. 确认服务健康，`/api/v1/healthz` 与 `/api/v1/readyz` 返回 HTTP 200，`/api/v1/version` 返回 `v0.9.0 / 0ae4930`。用 `docker compose exec backend alembic current` 核对版本。在管理页确认生效时区和结算日，核对审计页「今天」、分组日期与明细时间。

### 回退至 v0.8.2

暂停入口，排空任务，停止新版应用和已启用的 Runner。核对新增写入，保留原密钥和所有持久卷，直接切回 [v0.8.2 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.2)及原配置并重建应用容器，**无需降级数据库**。确认版本为 `v0.8.2 / 0e7a84c`、数据库仍为 `0021_processing_queue_cancel_states`、配额与审计恢复 UTC 切日且各服务健康后再恢复流量。

### 发布核验与固定镜像

注释标签 [`v0.9.0`](https://github.com/CosmoGao/coranto/tree/v0.9.0) 指向 [`0ae49300c9d7a1c4be4e5e2b6290b8cf154352e6`](https://github.com/CosmoGao/coranto/commit/0ae49300c9d7a1c4be4e5e2b6290b8cf154352e6)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49766923024) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49771327253) 均通过七项检查及 `publish`。

发布时，每张镜像的 `v0.9.0`、`0.9` 和 `latest` 均指向同一个多架构索引。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.9.0@sha256:73294def8bb72283e8e332003807c6549e3c222abf0cc44baa1dd61f591181b4`
- `ghcr.io/cosmogao/coranto-web:v0.9.0@sha256:02bcd4351cd7eabfc8a4c5733c09e1c14199b5a72fbef0dc3ee3961d2b90fa03`
- `ghcr.io/cosmogao/coranto-sandbox:v0.9.0@sha256:29453105d81c937ca9802063efeba94dd227cc58f5dcf55756ebb5da36e792f8`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.9.0@sha256:1bc33b77a94f59802045c846369c409b2c1c7e440a9279fb1782b5039900578c`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:7c8deed25b5d941188d5cb6c538e6854b9567a11d5b95be19865778432be2940` | `sha256:4ac0e94cd221f9b4e764efc9eab197a0dbf23abb5f74bec9404e50c84266e1b3` |
| web | `sha256:3cca0b27ad3fa837d8d95591d411f7cb93f0d875db605b205695c39d2f7c1e4c` | `sha256:91f5e2ab660b73234ff9fc056f5fc7c6f0acaf94bb08d63fb949b94578330b97` |
| sandbox | `sha256:bc08ac7cb10e7653a16afd011c5b6297c1300bb396b9886a5d68983427be777b` | `sha256:5cc63f68538fe1b390f9a56d50740f4240382d0e8e746ecc089444449b386ea6` |
| cli-runner | `sha256:6d9fc05cb4712e88fa429532d12bade9312fe3ea2fea049edb15bf0d761bb6ce` | `sha256:0f78793f797674a2a6e70bca060190495bdbceca9c33e6000e9a4e144a201940` |

八份平台配置的 OCI 来源、版本、提交和许可证均与本仓库、`v0.9.0`、`0ae4930` 对应的完整提交和 `Apache-2.0` 一致。四张镜像均已在空 Docker 配置下按索引摘要匿名拉取（linux/amd64）。两种架构的 Web 静态产物均与标签源码构建结果一致。

</details>

## [v0.8.2](https://github.com/CosmoGao/coranto/releases/tag/v0.8.2) - 2026-12-16

### 修复

- **四个日期框统一使用 `YYYY-MM-DD`。** 「系统管理 → Token 用量审计」和「报告 → 选材 → 高级筛选 → 自定义日期」均改用共享的 `DateInput`，解决中文 Chromium 显示 `yyyy/mm/日` 的问题。支持输入、粘贴、日历点选、切换年月、键盘导航和一键清除。审计页的「今天」按 UTC 计算，报告选材按本地时区计算。[日期控件 #78](https://github.com/CosmoGao/coranto/pull/78)
- **两页采用相同的校验规则。** 日期范围为 `0001-01-01` 至 `9999-12-31`。输入框失焦或提交时检查日期是否合法，提交失败时保留输入并聚焦首个错误字段。
  - 无效日期提示「请输入有效日期，格式为 YYYY-MM-DD。」
  - 起止逆序提示「开始日期须早于或等于结束日期。」

### 测试与构建

- Playwright 默认使用 `zh-CN`。`frontend-ci` 新增日期专项回归，覆盖中英文浏览器、桌面和移动端、200% 缩放、浅深主题、无障碍和定时简报运行时间的默认显示。
- `sandbox-ci` 与 `frontend-ci` 在安装 Playwright 依赖前移除运行器预装的 Microsoft apt 源，避免该源返回 HTTP 403 阻断构建。[CI 修复 #79](https://github.com/CosmoGao/coranto/pull/79)

### 安装与从 v0.8.1 升级

**无需数据库迁移（维持 `0021_processing_queue_cancel_states`），无后端 API 与环境变量变更。**

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.8.2/README.md#快速启动ghcr-预构建镜像)生成独立的应用密钥和数据库密码，设置 `CORANTO_VERSION=v0.8.2`。使用原生 CLI 时配置 Runner 地址、共享密钥并启用 `cli` profile。

1. 记录 [v0.8.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.1)、PostgreSQL 和 Redis 镜像版本及原配置。暂停流量，等待在途任务结束，停止应用写入和已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.8.2/README.md#升级前备份与回退)加密保存并验证同一恢复点的 PostgreSQL 逻辑备份、PostgreSQL 和 Redis 冷卷、配置和密钥。启用 CLI 时完整备份 `cli_homes`，保留属主和权限。
2. 保留原 Compose 项目、网络、持久卷、`CORANTO_SECRET_KEY`、仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS` 和 `CORANTO_CLI_RUNNER_TOKEN`。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到下方固定镜像。按标签部署时设置 `CORANTO_VERSION=v0.8.2`。
3. 运行 `docker compose up -d --wait`，启用 CLI 时运行 `docker compose --profile cli up -d --wait`。使用 Portainer 时更新并重新部署原 Stack。
4. 检查各服务健康状态，确认 `/api/v1/healthz` 与 `/api/v1/readyz` 返回 HTTP 200，`/api/v1/version` 返回 `v0.8.2 / 0e7a84c`。用 `docker compose exec backend alembic current` 核对数据库版本。在中文浏览器中检查四个空日期框是否显示 `YYYY-MM-DD`，验证日历选取、非法日期和逆序提示。

### 回退至 v0.8.1

暂停流量，等待任务排空，停止新版应用及已启用的 Runner。核对升级后的写入，保留原密钥和 PostgreSQL、Redis、`cli_homes` 卷，直接切回 [v0.8.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.1)及对应配置，重建应用容器，**无需数据库降级**。确认版本为 `v0.8.1 / 06d6682`、数据库仍为 `0021_processing_queue_cancel_states` 且各服务健康后恢复流量。

### 发布核验与固定镜像

注释标签 [`v0.8.2`](https://github.com/CosmoGao/coranto/tree/v0.8.2) 指向 [`0e7a84ca5dbb78b57cd165c251b7f0fa939108fa`](https://github.com/CosmoGao/coranto/commit/0e7a84ca5dbb78b57cd165c251b7f0fa939108fa)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49712704686) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49714880909) 均通过七项检查及 `publish`。

发布时，每张镜像的 `v0.8.2`、`0.8` 和 `latest` 均指向该镜像的同一多架构索引。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.8.2@sha256:bc0cd842ec9280a3e682ea07b4bd828d4e131a0f80a1a83f96c7a8ca2122bb73`
- `ghcr.io/cosmogao/coranto-web:v0.8.2@sha256:c31ae499f97327570659ee9b05a8c5ba2ed2415db2c4411fdae07530a4e439c5`
- `ghcr.io/cosmogao/coranto-sandbox:v0.8.2@sha256:39e910beb0cbed0227ce6298e5defd0c76300aec8eba3a55292f3a1bc5f09317`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.8.2@sha256:9a639b6ce197887bfffbde75e75ebe4e367be7cdb1f92de9b1e1d7b77567be88`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:c524973279fd05a036d4050c948a729012c9b998fe3b5d124f23b723eeb3e8b3` | `sha256:76ef869acfd4912d635726d8057b3c9a6d80b1da9ae861810b6bb2c81cc7d4f8` |
| web | `sha256:5c7ca9a7781092502b906c52bca4e1f5bf8532785b2908e0b0027d6b1ed56202` | `sha256:1a60c27ae9a71386a53c11ac4f2412036533fcf9112a3b316955f73a8f25142f` |
| sandbox | `sha256:7505063dd53a6e294772e141f13665786ff67d677beb3a5e8c0d71cd88afe0e9` | `sha256:653b2443443737cc954233647af6ba2b873e2db43e7658989bc00a1684b6d4ac` |
| cli-runner | `sha256:5aad7d48087f96802714b78a3a2476fbb00033481fa7d60996f9248247de4faf` | `sha256:cc3f03df27257dfb406fd29fcb699a1ae68601b046e5af5f886006fea758324c` |

八份平台配置的 OCI 标签均与来源 `https://github.com/CosmoGao/coranto`、版本 `v0.8.2`、上述完整提交和许可证 `Apache-2.0` 一致。使用空 Docker 配置，按索引摘要匿名拉取四张 `linux/amd64` 镜像和 `linux/arm64` Web 镜像。

两个架构的 Web 静态产物与发布提交的本地构建一致，Nginx 配置、9 个 SVG/PNG 文件和站点清单与源码一致。`linux/amd64` Web 容器的 `/site.webmanifest` 返回 HTTP 200 和 `application/manifest+json`，保留 CSP、`X-Content-Type-Options`、`X-Frame-Options` 和 `Referrer-Policy`。CSP 与内联主题脚本哈希匹配。使用模拟数据在该容器上运行的 7 项日期专项浏览器测试全部通过。

</details>

本版还包含 [v0.8.1 发布文档 #77](https://github.com/CosmoGao/coranto/pull/77)。[完整变更](https://github.com/CosmoGao/coranto/compare/v0.8.1...v0.8.2)

## [v0.8.1](https://github.com/CosmoGao/coranto/releases/tag/v0.8.1) - 2026-12-15

### 修复

- **队列与选材篮的大数显示。** 桌面侧栏和移动端顶栏的两个入口在计数为 0–99 时显示原数，超过 99 时显示 `99+`。调整双栏宽度、图标和计数间距，避免大数和失败红点挤压按钮文字。[紧凑入口修复 #76](https://github.com/CosmoGao/coranto/pull/76)
- **精确计数与无障碍。** 例如有 2825 项活跃任务、12 项失败时，队列按钮显示 `99+` 和红点，读屏名称（`aria-label`）同时包含 `99+` 和精确数字。桌面悬停提示（`title`）、两个抽屉及报告页仍显示精确统计。
- `frontend-ci` 新增 `processing-queue.browser.spec.ts` 回归检查，覆盖桌面和移动布局、浅深主题、强制颜色模式及 WCAG 2.5.3 可见标签与无障碍名称匹配。

### 安装与从 v0.8.0 升级

**无需数据库迁移（维持 `0021_processing_queue_cancel_states`），无后端 API 与环境变量变更。**

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.8.1/README.md#快速启动ghcr-预构建镜像)生成独立的应用密钥和数据库密码，设置 `CORANTO_VERSION=v0.8.1`。使用原生 CLI 时还需配置 Runner 地址、共享密钥并启用 `cli` profile。

1. 保存 [v0.8.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.0)和原配置。暂停流量，等在途任务完成后停写并停止已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.8.1/README.md#升级前备份与回退)加密保存并校验同一恢复点的 PostgreSQL 逻辑备份、PostgreSQL 和 Redis 冷卷、配置和密钥。启用 CLI 时完整备份 `cli_homes`，保留属主和权限。
2. 沿用原 Compose 项目、网络、持久卷、`CORANTO_SECRET_KEY`、仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS` 和 `CORANTO_CLI_RUNNER_TOKEN`。将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换到下方固定镜像。按标签部署时设置 `CORANTO_VERSION=v0.8.1`。
3. 运行 `docker compose up -d --wait`，启用 CLI 时运行 `docker compose --profile cli up -d --wait`。使用 Portainer 时更新并重新部署原 Stack。
4. 检查各服务健康状态，确认 `/api/v1/healthz`、`/api/v1/readyz` 返回 HTTP 200，`/api/v1/version` 返回 `v0.8.1 / 06d6682`。用 `docker compose exec backend alembic current` 核对数据库版本。计数超过 99 时，确认按钮显示 `99+`、失败红点不遮挡文字，打开抽屉核对精确数字。

### 回退至 v0.8.0

暂停流量，等待在途任务结束，停止新版应用和已启用的 Runner。核对升级后的写入，保留原密钥及 PostgreSQL、Redis 和 `cli_homes` 卷，直接切回 [v0.8.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.8.0)和对应配置，重新创建应用容器，**无需数据库降级**。核对版本为 `v0.8.0 / 98cb379`、数据库仍为 `0021_processing_queue_cancel_states` 且服务健康后恢复流量。

### 发布核验与固定镜像

注释标签 [`v0.8.1`](https://github.com/CosmoGao/coranto/tree/v0.8.1) 指向 [`06d66822e5f320d3c2decf8761396fb26a2aee09`](https://github.com/CosmoGao/coranto/commit/06d66822e5f320d3c2decf8761396fb26a2aee09)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49602997601) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49606364132) 均通过七项检查及 `publish`。

发布时，每张镜像的 `v0.8.1`、`0.8` 和 `latest` 都指向该镜像的同一个多架构索引。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.8.1@sha256:7202cb38daec1aa2433a727da6ca7a48aa3485f21773ae82c75cbc2892d32d64`
- `ghcr.io/cosmogao/coranto-web:v0.8.1@sha256:3bb3d272b06ed4cece412182a63f0f3c711833112e44ea0de5bd1ea8f69c2bb5`
- `ghcr.io/cosmogao/coranto-sandbox:v0.8.1@sha256:efc4934c7f54937a9266a4dedb6bf8d15a29aa87efc5e01f39424c8f25dcf790`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.8.1@sha256:054c091b37d60b526ba2cdb81354c2b4293666c02f63a35f440ead454da028d9`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:69074205c363299f57bd8db2eeb4e78a500b168a906d6c3ac2185c1289508eb4` | `sha256:60465af762661f218e9f34f631f883eb079486eb9b81c3a337dd340f3c4f9994` |
| web | `sha256:2ae27cfd62fefa9176532a1ead2b93a9a8714f40f89f0d71ffc57a6e832a79e6` | `sha256:33ca9d67af62af5f29132569ea07cbe0c4372c2d51fcbc359942278df2c290ba` |
| sandbox | `sha256:a766b2a60c9031bd918e470e83d8ac5728570846a1e7102ba503fff894f94057` | `sha256:edbc67404947972132527740a05a7c9619d556d6a0b54faf92f7871361eb95dc` |
| cli-runner | `sha256:d79eacd23c96727dff43bde68b67444bfe4717257dac3e69331bec84ebbb42e8` | `sha256:201398aa5f5a5f1a9506ddea9445ad87dcd7f8f94528f0e0bacf79e295d697cb` |

八份平台配置的 OCI 标签均与来源 `https://github.com/CosmoGao/coranto`、版本 `v0.8.1`、上述完整提交和许可证 `Apache-2.0` 一致。在空 Docker 配置下，按索引摘要匿名拉取了四张 `linux/amd64` 镜像和 `linux/arm64` Web 镜像。

两个架构的 Web 镜像中，前端产物均与发布提交的本地构建一致。Nginx 配置、9 个 SVG/PNG 文件和站点清单与源码一致，内联主题脚本哈希匹配 CSP。在 `linux/amd64` 容器实测 `/site.webmanifest` 返回 HTTP 200 和 `Content-Type: application/manifest+json`，保留 `Content-Security-Policy`、`X-Content-Type-Options`、`X-Frame-Options` 和 `Referrer-Policy`。

</details>

本版还包含 [v0.8.0 发布文档 #75](https://github.com/CosmoGao/coranto/pull/75)。[完整变更](https://github.com/CosmoGao/coranto/compare/v0.8.0...v0.8.1)

## [v0.8.0](https://github.com/CosmoGao/coranto/releases/tag/v0.8.0) - 2026-12-15

### 共享加工日配额

- 管理员现在可以在「系统管理 → 用户与日配额」查看当日已用 Token、上限、配置来源、环境变量默认值和最近修改人。用量在 UTC 00:00（北京时间 08:00）重置。在「Token 用量审计」筛选「共享加工」即可查看当前配额并跳转调整。[共享加工日配额 #74](https://github.com/CosmoGao/coranto/pull/74)
- 选择「按日限额」时填写正整数。选择「不限」时仍记录用量，原生 CLI 的每日调用次数限制继续生效。「暂停共享加工（0）」会阻止新的共享调用，在途任务可正常结算。切换选项后须点击保存，暂停和恢复环境变量默认值均需二次确认。
- 暂停和预算耗尽都会返回 `429 QUOTA_EXCEEDED`，错误提示会说明具体原因。
- 新增 [`GET/PUT/DELETE /api/v1/admin/shared-quota`](https://github.com/CosmoGao/coranto/blob/v0.8.0/docs/api.md#共享加工日配额)，仅限管理员浏览器会话，写入时校验 Origin，响应带有 `Cache-Control: no-store`。原有 `GET/PATCH /api/v1/admin/system-settings` 保持兼容。保存或恢复默认后，Backend 和 Worker 在下一次配额检查时就会使用新设置，无需重启。

### 安装与从 v0.7.1 升级

**无需数据库迁移。** 数据库版本维持 `0021_processing_queue_cancel_states`。新版兼容既有 `CORANTO_SHARED_DAILY_TOKEN_QUOTA` 环境变量。页面配置保存在已有的 `system_settings` 表中（键名 `shared_daily_token_quota`），优先于环境变量。未设置或恢复默认时沿用环境变量的值。默认值为 `2000000`，正数表示日限额，`0` 表示暂停。

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.8.0/README.md#快速启动ghcr-预构建镜像)生成独立的应用密钥和数据库密码，设置 `CORANTO_VERSION=v0.8.0`。如需原生 CLI，请配置 Runner 地址和共享密钥，启用 `cli` profile。

1. **升级前核对环境变量。** Backend 和 Worker 的 `CORANTO_SHARED_DAILY_TOKEN_QUOTA` 应一致。新版对该变量增加了上限校验，须为 `0` 至 `9007199254740991` 的整数。超出范围会导致启动失败。
2. 记录 [v0.7.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.7.1)和原配置。暂停入口，等待在途任务结束并停写，停止已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.8.0/README.md#升级前备份与回退)加密保存并校验同一恢复点的 PostgreSQL 逻辑备份、PostgreSQL 和 Redis 冷卷、配置与密钥。启用 CLI 时还须完整备份 `cli_homes`，保留属主和权限。
3. 保留原 Compose 项目、网络、卷、`CORANTO_SECRET_KEY`、仍在用的 `CORANTO_SECRET_KEY_PREVIOUS` 和 `CORANTO_CLI_RUNNER_TOKEN`。将 Backend、Worker、Web、Sandbox 及已启用的 Runner 一起切至下方固定镜像。按标签部署时设置 `CORANTO_VERSION=v0.8.0`。运行 `docker compose up -d --wait`，启用 CLI 时运行 `docker compose --profile cli up -d --wait`。Portainer 用户更新并重新部署原 Stack。
4. Backend 启动时照常执行 `alembic upgrade head`。用 `docker compose exec backend alembic current` 核对版本仍为 `0021_processing_queue_cancel_states`。确认 `/api/v1/version` 返回 `v0.8.0 / 98cb379`，检查 `/api/v1/healthz`、`/api/v1/readyz` 和各服务健康状态。以管理员身份查看配额卡片，核对生效来源、上限和审计页用量。

### 回退至 v0.7.1

暂停入口，等在途任务结束，停止新版应用服务和已启用的 Runner。**v0.7.1 只从环境变量读取共享日限额。** 若要在回退后延续页面设置的暂停状态，须在启动旧版前将 Backend 和 Worker 的 `CORANTO_SHARED_DAILY_TOKEN_QUOTA` 都设为 `0`。保留的页面配置会在再次升级时重新生效。

直接切回 v0.7.1 固定镜像和对应配置，沿用原密钥、PostgreSQL、Redis 和 `cli_homes` 卷，重新创建应用容器，**无需数据库降级**。核对版本为 `v0.7.1 / 05f036e`、数据库仍为 `0021_processing_queue_cancel_states` 且服务健康后恢复流量。

### 发布核验与固定镜像

注释标签 [`v0.8.0`](https://github.com/CosmoGao/coranto/tree/v0.8.0) 指向 [`98cb379262650e2fc9fa6737059fd78a9c4db4b5`](https://github.com/CosmoGao/coranto/commit/98cb379262650e2fc9fa6737059fd78a9c4db4b5)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49585978981) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49590222436) 均通过七项检查及 `publish`。

发布时，每张镜像的 `v0.8.0`、`0.8` 和 `latest` 都指向该镜像的同一个多架构索引。Backend 和 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.8.0@sha256:525626af58e2249878cc6a2e7feda196d246f0b115303baa1a4ac1d1416fea68`
- `ghcr.io/cosmogao/coranto-web:v0.8.0@sha256:efe0ec0b7ccbea9ef4e2e1194104abe01efa053f11c9785c376fc7474bc50c70`
- `ghcr.io/cosmogao/coranto-sandbox:v0.8.0@sha256:9d2bde282ca084dc76cf0ab118bdcbf3f7248e768b3d16c7c4b0d16083335f73`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.8.0@sha256:f2e5d19ff8ad084c5381a8e3952e11a2326649d8764a2e455be848057b75d1c7`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:5a9f95d87f6c6394833e151690c99e4b7d4655ee4ddb12b0383f8ae3dd21a8c3` | `sha256:aa9291a4e0e7ec13cf709b2aab1ac5142a75e70856bbde9705bc7ed1bca89a44` |
| web | `sha256:a129bcd568fbe3cfd3a61877180fbbc5f7556958bb3a7ba1e91599ccadb7c558` | `sha256:3ec34f41f95627d860a01f46668f3f094c1a206274aa2a026180b119a15c24d8` |
| sandbox | `sha256:9d76f26d9e1ca5e9e58e73bf853a75e1f85f987aa49bb0ad8dae9c30930160ff` | `sha256:c1975e3b2bd65c5c43b0a62483430d48f99e0f2b66bbc47faeca9126d0983c71` |
| cli-runner | `sha256:b46424b88be593f85866532f26d3bb120f70a37ab59a34de042a6543b4be8f99` | `sha256:39b88363a68ce045cabaaea45328ad76a7124dd4ec48a37f421ad55e7082c9b0` |

八份平台配置的 OCI 标签均与来源 `https://github.com/CosmoGao/coranto`、版本 `v0.8.0`、上述完整提交和许可证 `Apache-2.0` 一致。已在空 Docker 配置下按索引摘要匿名拉取四张 `linux/amd64` 镜像及 `linux/arm64` Web 镜像。

两种架构的 Web 镜像中，Nginx 配置、9 个 SVG/PNG 文件和站点清单均与发布提交逐字节一致，内联主题脚本哈希与 CSP 匹配。在 `linux/amd64` 实测 `/site.webmanifest` 返回 HTTP 200 和 `Content-Type: application/manifest+json`，保留 `Content-Security-Policy`、`X-Content-Type-Options`、`X-Frame-Options` 和 `Referrer-Policy`。

</details>

本版还包含 [v0.7.1 发布文档 #73](https://github.com/CosmoGao/coranto/pull/73)。[完整变更](https://github.com/CosmoGao/coranto/compare/v0.7.1...v0.8.0)

## [v0.7.1](https://github.com/CosmoGao/coranto/releases/tag/v0.7.1) - 2026-12-15

### Editorial Gazette · 现代邸报（二期）

- **信息源与 AI 抓取器工作室。** 「新增信息源」是页顶唯一的主按钮。订阅分组、公众号文章导入和 OPML 导入导出移到「更多操作」。每行最多保留两个常用操作，发现采集漂移时优先显示「诊断与修复」。「最近采集」时间保持单行。源编辑、共享源包、版本历史与抓取器工作室沿用同一套表单和选项卡样式。[信息源与工作室 #70](https://github.com/CosmoGao/coranto/pull/70)
- **系统管理、标签和个人设置。** 「系统管理」标题位于六个选项卡上方，各面板使用二级标题。管理台和设置页共用选项卡组件，标签树缩进更清晰，数字按位对齐。删除、注销凭据、吊销和解绑操作使用统一的危险操作样式。[管理台、标签与设置 #71](https://github.com/CosmoGao/coranto/pull/71)
- **加工队列与选材篮。** 每条任务只保留一枚状态徽标，类型、语言和计费归属合并到一行，选中项左侧显示指示条。清空选材篮前，确认框默认聚焦「保留选材」。登录和初始化页新增朱砂印徽与三态主题菜单，窄屏、低高度窗口也能滚动查看多个外部登录入口。[抽屉与公开页 #69](https://github.com/CosmoGao/coranto/pull/69)

### 动效、加载与修复

- 弹窗、抽屉、浮层、选择器、菜单和提示统一使用 120–180 ms 过渡。加载时分别显示列表、文章、卡片或表格骨架屏。系统开启「减少动态效果」后，弹层和骨架屏停用动画。新增支持键盘操作的 `ActionMenu`，移除 `tailwindcss` 和 `@tailwindcss/vite`，改用精简的 CSS Reset。[公共组件与依赖清理 #68](https://github.com/CosmoGao/coranto/pull/68)
- 修复 390px 宽的阅读器中长来源名挤压「未读」导致换行的问题。Web 镜像内的 Nginx 为 `/site.webmanifest` 返回 `application/manifest+json`，保留安全响应头和内容安全策略（CSP）。
- 清理旧版选项卡样式。将二期 Playwright 套件接入 `frontend-ci`，覆盖 10 条主路由和两个核心抽屉、五档视口、200% 与 400% 缩放、浅深主题、键盘、`axe-core`、减少动态效果与强制颜色模式。[浏览器回归与文档 #72](https://github.com/CosmoGao/coranto/pull/72) · [设计与验收范围](https://github.com/CosmoGao/coranto/blob/v0.7.1/docs/design-editorial-gazette.md)

### 安装与从 v0.7.0 升级

**无需数据库迁移，无后端 API 与环境变量变更。** 数据库版本维持 `0021_processing_queue_cancel_states`，`docker-compose.yml` 和 `.env.example` 未变更。

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.7.1/README.md#快速启动ghcr-预构建镜像)生成独立的应用密钥与数据库密码，设置 `CORANTO_VERSION=v0.7.1`。使用原生 CLI 时配置 Runner 地址和共享密钥，启用 `cli` profile。

1. 记录 [v0.7.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.7.0)和原配置。暂停入口，等在途任务结束后停写，停止已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.7.1/README.md#升级前备份与回退)加密保存并核验同一恢复点的 PostgreSQL 逻辑备份、PostgreSQL 和 Redis 冷卷、配置与密钥。启用 CLI 时完整备份 `cli_homes`，保留属主和权限。
2. **沿用原 `CORANTO_SECRET_KEY`、仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS`、Runner 共享密钥 `CORANTO_CLI_RUNNER_TOKEN` 和 `cli_homes` 凭据卷。** 保留 Compose 项目、网络和卷，将 Backend、Worker、Web、Sandbox 及已启用的 Runner 一起切至下方固定镜像。按标签部署时设置 `CORANTO_VERSION=v0.7.1`。运行 `docker compose up -d --wait`，启用 CLI 时运行 `docker compose --profile cli up -d --wait`。Portainer 用户更新并重新部署原 Stack。
3. Backend 启动时照常运行 `alembic upgrade head`。执行 `docker compose exec backend alembic current` 确认仍为 `0021_processing_queue_cancel_states`。核对 `/api/v1/version` 返回 `v0.7.1 / 05f036e`，确认 `/api/v1/healthz`、`/api/v1/readyz`、Worker、Sandbox 及已启用的 Runner 健康。检查站点清单的类型与 CSP，再抽查信息源菜单、加工队列和系统管理选项卡。

### 回退至 v0.7.0

暂停入口，等待在途任务结束，停止新版应用服务及已启用的 Runner。**直接切回原 v0.7.0 固定镜像和配置，无需数据库降级。** 保留原密钥、PostgreSQL、Redis 和 `cli_homes` 卷，按原方式重新创建应用容器。确认版本为 `v0.7.0 / 8928e5f`、数据库仍为 `0021_processing_queue_cancel_states` 且服务健康后恢复流量。

### 发布核验与固定镜像

注释标签 [`v0.7.1`](https://github.com/CosmoGao/coranto/tree/v0.7.1) 指向 [`05f036ec85bc8f0f9615cdb9ed9506116ee4744a`](https://github.com/CosmoGao/coranto/commit/05f036ec85bc8f0f9615cdb9ed9506116ee4744a)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49547878663) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49553110590) 均通过七项检查及 `publish`。

发布时，每张镜像的 `v0.7.1`、`0.7` 和 `latest` 均指向该镜像的同一个多架构索引。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.7.1@sha256:d903183074d0fa630f2236e0acd0e7f416ae49b134b11a31e4b67c855dcbb3f8`
- `ghcr.io/cosmogao/coranto-web:v0.7.1@sha256:1276fe8e8c7051063a1ad03b081dfa4cde1faa5ad4e0bb3c6b0924f30cb23d3f`
- `ghcr.io/cosmogao/coranto-sandbox:v0.7.1@sha256:8baa6681aae6e9b383e401177cf51ec381bb024ddc30b68a457251e6da612e5d`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.7.1@sha256:21b628dd554b144f5726d75910e7dd4271d43f837c50f2fa4c5248bedbf8013a`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:e0df3f42705ecb2ba46eea7d30311ac04b28b0e51cd26dd7d483fffd589c4cc3` | `sha256:ba84f563a32ef05af28955443ff04d30e27b8dc4efba239d2d881e551f94c03b` |
| web | `sha256:9d94fa99b6739bcc50b279f310b51fa06178fb3fcc9bebb6b7b7277887836ae0` | `sha256:f674b59fb95150f80a2ebcd558a4f912b3bc603d1711167cd4a9a51ec8b275d6` |
| sandbox | `sha256:d211abfce2c32d30f06f2c91eff4951407d17d402c5f7e8d89f48d4181e7b26d` | `sha256:8edf3b61ffdc805eca4c9d5e0babc63b7cbb4e69ea5e8b82c74bca2ac0baa603` |
| cli-runner | `sha256:f4fd83b95c65cfda806276be2062ca56d9dc35c2be0e6eb3e22d476cddcea691` | `sha256:85c0956d9a89efc57b27a1c06d36a533f0ddeee6cf1b72cc2a2f9eb8d4b38b41` |

八份平台配置的 OCI 标签均与来源 `https://github.com/CosmoGao/coranto`、版本 `v0.7.1`、上述完整提交和许可证 `Apache-2.0` 一致。按索引摘要匿名拉取四张 `linux/amd64` 镜像和 `linux/arm64` Web 镜像均成功。

两种架构的 Web 镜像中，Nginx 的 `default.conf`、9 个 SVG/PNG 文件和站点清单均与发布提交逐字节一致，内联主题脚本的哈希与 CSP 匹配。在 `linux/amd64` 实测 `/site.webmanifest` 返回 HTTP 200 和 `Content-Type: application/manifest+json`，完整保留 `Content-Security-Policy`、`X-Content-Type-Options`、`X-Frame-Options` 和 `Referrer-Policy`。

</details>

本版还包含 [v0.7.0 发布文档 #67](https://github.com/CosmoGao/coranto/pull/67)。[完整变更](https://github.com/CosmoGao/coranto/compare/v0.7.0...v0.7.1)

## [v0.7.0](https://github.com/CosmoGao/coranto/releases/tag/v0.7.0) - 2026-12-15

### Editorial Gazette · 现代邸报（一期）

- **阅读器。** 桌面改为三栏，来源和标签可按需打开。1440px 宽度下，阅读区至少占画面的 55%。文章开头紧接 AI 提要，个人标签和关联报道移至文末。双语对照时，点击「沉浸阅读」可收起列表。手机首屏留出更多空间给文章列表，未读数保持单行。[阅读器 #65](https://github.com/CosmoGao/coranto/pull/65)
- **选材与报告。** 常用筛选可直接点选，高级筛选默认收起并显示生效条件数。选材摘要集中显示在生成区。报告详情把正文置顶，居中排版，最大宽度为 `70ch`。模型与用量等信息收进「生成详情」。上标引用可打开原文出处，关闭弹窗后焦点回到引用处。[选材与报告 #64](https://github.com/CosmoGao/coranto/pull/64)
- **情报大屏。** 桌面主栏和侧栏按 2∶1 分配宽度，各自独立排列，热点事件和卡片墙之间不再留出大片空白。点击热点卡片的任意位置即可查看事件。概览突出异常信息源，卡片墙和实时流用不同的徽标区分 4/5 和 5/5 两档重要度。自定义布局与全屏投屏继续可用。[情报大屏 #63](https://github.com/CosmoGao/coranto/pull/63)

### 品牌、组件与无障碍

- 新增原创 Apache-2.0 朱砂印徽、浅深色标志、浏览器与应用图标。更新了 64 项语义颜色变量。浅色主题使用纸墨色，深色主题使用暖炭色，长文采用本地衬线字体。图标与站点清单由 Web 镜像内的 Nginx 直接提供，无需外部 CDN。[品牌与组件 #62](https://github.com/CosmoGao/coranto/pull/62)
- 精简桌面侧栏底部，保留六项主导航和三态主题切换。修复实心按钮灰边和轻量按钮悬停时的边框，新增 `danger-ghost`、`danger-text` 两种按钮样式。修正队列有失败任务时入口的无障碍名称。报告页使用公共选项卡组件，文章恢复二至四级标题层次。
- 品牌校验通过 372 项对比度和 179 项结构与资产检查。新增 Playwright 测试覆盖五档视口（320px 至 1440px）、浅深主题、键盘、系统强制颜色和 `axe-core` 检查，并抽查次级页面。[浏览器测试与文档 #66](https://github.com/CosmoGao/coranto/pull/66) · [覆盖范围](https://github.com/CosmoGao/coranto/blob/v0.7.0/docs/design-editorial-gazette.md)

### 安装与从 v0.6.0 升级

**无需数据库迁移，无后端 API 与环境变量变更。** 从 v0.6.0 升级时，数据库版本保持 `0021_processing_queue_cancel_states`。Compose 文件及 `.env.example` 未改动。

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.7.0/README.md#快速启动ghcr-预构建镜像)生成独立的应用密钥和数据库密码，设置 `CORANTO_VERSION=v0.7.0`。使用原生 CLI 时配置 Runner 地址和共享密钥，启用 `cli` profile。

1. 记录 [v0.6.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.6.0)和原配置。暂停入口，等待在途任务结束，停止写入和已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.7.0/README.md#升级前备份与回退)加密保存并验证同一恢复点的 PostgreSQL 逻辑备份、PostgreSQL 和 Redis 冷卷、配置与密钥。启用 CLI 时完整备份 `cli_homes`，保留属主和权限。
2. 沿用原项目、网络和卷。**保留原 `CORANTO_SECRET_KEY`、仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS`、Runner 共享密钥 `CORANTO_CLI_RUNNER_TOKEN` 和 `cli_homes` 凭据卷。** 将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换至下方固定镜像。按标签部署时设置 `CORANTO_VERSION=v0.7.0`。纯 HTTP 部署运行 `docker compose up -d --wait`，启用 CLI 时运行 `docker compose --profile cli up -d --wait`。Portainer 用户更新并重新部署原 Stack。
3. Backend 启动时仍执行 `alembic upgrade head`。用 `docker compose exec backend alembic current` 确认版本仍为 `0021_processing_queue_cancel_states`。检查 `/api/v1/version` 返回 `v0.7.0 / 8928e5f`，核对 `/api/v1/healthz`、`/api/v1/readyz`、Worker、Sandbox 及已启用的 Runner。确认 `/favicon.svg` 可访问，登录后检查阅读器、选材与报告、情报大屏。

### 回退至 v0.6.0

暂停入口并等待在途任务完成，停止新版应用服务和已启用的 Runner。**直接切回原 v0.6.0 固定镜像和配置，无需数据库降级。** 保留原密钥、数据库卷、Redis 卷及 `cli_homes`，按原方式重新创建应用容器。确认版本为 `v0.6.0 / 31ef215`、数据库仍为 `0021_processing_queue_cancel_states` 且服务健康后恢复流量。

### 发布核验与固定镜像

注释标签 [`v0.7.0`](https://github.com/CosmoGao/coranto/tree/v0.7.0) 指向 [`8928e5fb611a8e8f41f5fa20f6b09f318364976a`](https://github.com/CosmoGao/coranto/commit/8928e5fb611a8e8f41f5fa20f6b09f318364976a)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49510217713) 与 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49513530297) 均通过七项检查及 `publish`。

发布时，每张镜像的 `v0.7.0`、`0.7` 和 `latest` 均指向该镜像的同一个多架构索引。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.7.0@sha256:e8dfd188fb21866413cba0b5897a0b88d58381ad64f5c4b9bfbadb67a03d611e`
- `ghcr.io/cosmogao/coranto-web:v0.7.0@sha256:6e5688955b6f4ab3e9fb77a48623c9d0a9d2b3aefcc45bbca1daed1604db7504`
- `ghcr.io/cosmogao/coranto-sandbox:v0.7.0@sha256:1ef6effa99ebb5160d1d7a0a115cfbd54bde620addb3152bacdc685bb886eaaa`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.7.0@sha256:4b7309204910218f5c8abf6c84dd08ba90955962cbd713dd8fc6bdf0f375da3e`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:a3df4147c3bf5517c25f4e3ea2628fa87a29da0095b6725c14138001f3cd6ced` | `sha256:0130da19eeab054800993bf4fcae2d907d9c724fb170abe9c27a756a94e689a2` |
| web | `sha256:cd12f45d918ab5b584f3ae323dd064752dec17e0b290cf4a0c41fd9d53fc123e` | `sha256:9d6ba2f1010846bf2148062a4a88120e1696f7255c1951c3a11785f12ae60446` |
| sandbox | `sha256:7e2862e26f651537497de7019dfb39df1fae2667f8e2a0ed22a9cd8220142581` | `sha256:b8ce0be45a882fa79d8f38c984aee6ed7aa63e661df2650059d02317a920455b` |
| cli-runner | `sha256:426f15f384d92234d2d637df508545550121fc52747756c49da6f73234f23bb1` | `sha256:ecdec7058d5d49647403c7f6ea7eaee1f508b9ddc08f25fc4df6ad07cef55cb0` |

八份平台配置的 OCI 标签均与来源 `https://github.com/CosmoGao/coranto`、版本 `v0.7.0`、上述完整提交和许可证 `Apache-2.0` 一致。按索引摘要匿名拉取四张 `linux/amd64` 镜像均成功。两种架构的 Web 镜像中，10 个静态文件（品牌标志、图标和站点清单）及 Nginx 的 `default.conf` 均与发布提交逐字节一致，内联主题脚本与 CSP 哈希匹配。

</details>

本版还包含 [v0.6.0 发布文档 #61](https://github.com/CosmoGao/coranto/pull/61)。[完整变更](https://github.com/CosmoGao/coranto/compare/v0.6.0...v0.7.0)

## [v0.6.0](https://github.com/CosmoGao/coranto/releases/tag/v0.6.0) - 2026-12-14

### 全局 AI 加工队列

- **随时查看任务进度。** 从桌面侧栏或移动端顶栏打开「加工队列」，按摘要、全文翻译、向量化查看排队、执行和失败状态。可查看最近的摘要补跑批次，刷新或切换页面后仍可追踪。原生 CLI 模式还显示槽位占用和等待状态。主导航仍为六项。
- **从阅读器直接进入队列。** 批量补跑摘要、生成或重试摘要、请求或重试全文翻译后，可从「已加入加工队列」提示打开抽屉。原有快捷键和批次接口继续可用。
- **重试失败任务。** 可逐条、勾选或按任务类型重试。「一键重试全部失败」跨越阅读器分页，确认前列出个人配额与共享预算各自承担的项数。每次最多 500 项，每位用户每分钟最多 5 次。勾选重试或取消每次最多 100 项。
- **取消尚未执行的任务。** 取消 `pending` 任务不扣配额，关联补跑批次同步更新，定时恢复不会将已取消的向量任务重新入队。已进入 `processing` 的任务继续执行。
- **权限按文章和费用归属检查。** 管理员可以管理共享任务和自己的私有任务，其他成员的私有文章仍不可见。成员只能查看其可见范围内的任务，操作还需符合计费权限。API Key 查询与预览需要 `read:articles`，重试与取消需要 `write:articles`。[加工队列与阅读器 #60](https://github.com/CosmoGao/coranto/pull/60) · [队列 API](https://github.com/CosmoGao/coranto/blob/v0.6.0/docs/api.md#全局加工队列-api)

### CLI Runner 并发调度

- **手动和定时报告与文章加工共享 CLI 槽位。** 报告认领前遇到满载会延后重排，释放 Worker 容量。此阶段最多推迟 120 次或等待 15 分钟，先到的限制生效。生成期间每次调用都按需占用槽位，手动报告通过 SSE 显示排队进度，等待期间可以取消。流式输出开始后不会自动重发。
- **测试连接、采集漂移诊断、AI 抓取器工作室**也使用相同的 Redis 槽位，减少与批量摘要、翻译争用 Runner 引发的误失败。等待有上限，持续繁忙时仍会报告 `CLI_RUNNER_BUSY`。HTTP 向量化不占用 CLI 槽位。[统一槽位调度 #59](https://github.com/CosmoGao/coranto/pull/59)

### 安装与从 v0.5.2 升级

**本版包含数据库迁移。** `0021_processing_queue_cancel_states` 接续 `0020_independent_embedding_providers`，允许 `articles.embedding_status` 取值 `cancelled`，并为摘要、翻译、向量化和向量任务记录新增四个失败状态局部索引。升级不改写原有业务数据。请为约束检查和索引创建预留维护时间。Compose、Docker 部署配置和环境变量模板未变。

首次部署按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.6.0/README.md#快速启动ghcr-预构建镜像)生成独立的数据库密码和应用密钥，设置 `CORANTO_VERSION=v0.6.0`。使用原生 CLI 时配置 Runner 地址和共享密钥，启用 `cli` profile。

1. 记录 [v0.5.2 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.5.2)和原配置。暂停入口，等待在途任务结束，停止写入及已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.6.0/README.md#升级前备份与回退)加密保存并验证同一恢复点的 PostgreSQL 逻辑备份、PostgreSQL 和 Redis 冷卷、配置及密钥。启用 CLI 时完整备份 `cli_homes`，保留属主和权限。
2. 沿用原项目、网络、卷和 profile。**保留原 `CORANTO_SECRET_KEY`、仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS`、`CORANTO_CLI_RUNNER_TOKEN` 和 `cli_homes` 凭据卷。** 将 Backend、Worker、Web、Sandbox 和已启用的 Runner 一起切换至下方固定镜像，或设置 `CORANTO_VERSION=v0.6.0`。纯 HTTP 部署运行 `docker compose up -d --wait`，使用 CLI 时运行 `docker compose --profile cli up -d --wait`。Portainer 用户更新并重新部署原 Stack。
3. Backend 启动时自动执行 `alembic upgrade head`。用 `docker compose exec backend alembic current` 确认已到 `0021_processing_queue_cancel_states`。检查 `/api/v1/version` 返回 `v0.6.0 / 31ef215`，确认 `/api/v1/healthz`、`/api/v1/readyz`、Worker、Sandbox 和已启用的 Runner 均正常。登录后查看加工队列和最近批次。

### 回退至 v0.5.2

暂停入口并等待在途任务结束，停止新版应用服务及已启用的 Runner。**切回旧镜像前须先选择以下一种数据库处理方式。**

- **保留升级后的业务写入。** 保持 PostgreSQL 运行，使用 v0.6.0 后端和配置执行 `docker compose run --rm --no-deps backend alembic downgrade 0020_independent_embedding_providers`。降级会删除四个新增索引，恢复旧约束，将已取消的向量任务及摘要补跑批次项从 `cancelled` 改为 `skipped`，并清空对应文章的 `embedding_model`。用 `docker compose run --rm --no-deps backend alembic current` 确认回到 `0020_independent_embedding_providers`。
- **恢复升级前状态。** 停止数据库与 Redis，保留现有卷，将同一恢复点的 PostgreSQL、Redis 和已启用的 `cli_homes` 冷备恢复至空卷。另行核对备份后的新增写入。

恢复 v0.5.2 固定镜像、原配置和密钥。重启后核对 `v0.5.2 / 6bb52e0`、数据库版本、服务健康状态及已有数据，再恢复流量。

### 发布核验与固定镜像

注释标签 [`v0.6.0`](https://github.com/CosmoGao/coranto/tree/v0.6.0) 指向 [`31ef215cc2fdbda38c26d7abdecf6aa36947872a`](https://github.com/CosmoGao/coranto/commit/31ef215cc2fdbda38c26d7abdecf6aa36947872a)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49276909824) 与 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49280463471) 均通过七项检查及 `publish`。

发布时，每张镜像的 `v0.6.0`、`0.6` 和 `latest` 指向各自同一个多架构索引。Backend 和 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.6.0@sha256:ef73df870390a93df129b56ffa7a287578693763d90fe543c54bc3d5c02af606`
- `ghcr.io/cosmogao/coranto-web:v0.6.0@sha256:9c5ef76453cd31e088cad9614919f5cb06edc331662cac45a8a38db6f9ac90c9`
- `ghcr.io/cosmogao/coranto-sandbox:v0.6.0@sha256:3b2d15765f6e14d3662e65506ab50337666fca2743754119ec475bdc68677411`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.6.0@sha256:b69ff80d657fb7831aec9f487ec880fe3bff7a86105a3b436329e9c7713e28b3`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:3dc9a54e6a16c437cc2bcacad0f5cdd13f8da01fc6e5613a72774135688ce88c` | `sha256:68332de7d6d24e24daa17ca2d91900143dc2b613b8f269ecbb717cb129410a6c` |
| web | `sha256:76ff3eab157c620e4ac34987793670e35c76bd0954b0707a393d7ff14508dc31` | `sha256:cfb658d2a537542b10dcaf131df75c24f11d48770a90f035429f74b80fcae439` |
| sandbox | `sha256:266a71621dececdd8b41466eaadace2bef7fe6d4c053f4795b9134af59bea747` | `sha256:a97e6551eafe0551718729738b6d95ef3ef65971eb6b6949806e2b2ad84a7ae6` |
| cli-runner | `sha256:88d063b4675e51f48e7dc7a51dd3f9004c2037ca9fd01fe995f9d10d3cded706` | `sha256:306127a31eeeee337a7f45f7e40f7d9dca8255508f3e707bbb17fe413ca08fd7` |

八份平台配置的 OCI 标签均与来源 `https://github.com/CosmoGao/coranto`、版本 `v0.6.0`、上述完整提交和许可证 `Apache-2.0` 一致。使用空凭据配置按索引摘要匿名拉取四张 `linux/amd64` 镜像，均成功。

</details>

本版还包含 [v0.5.2 发布文档 #58](https://github.com/CosmoGao/coranto/pull/58)。[完整变更](https://github.com/CosmoGao/coranto/compare/v0.5.2...v0.6.0)

## [v0.5.2](https://github.com/CosmoGao/coranto/releases/tag/v0.5.2) - 2026-12-14

### 原生 CLI 批量排队与并发上限

- **批量摘要和翻译在并发已满时排队。** Worker 通过 Redis 租约同时检查单服务和 Runner 全局上限。并发已满时，任务延后重排并立即释放 Worker 槽位，让抓取、HTTP 向量化和定时任务继续执行。租约定期续期，取消时释放，过期后可回收。[队列与用量修复 #57](https://github.com/CosmoGao/coranto/pull/57)
- **等待不消耗普通失败重试次数。** Worker 等待 CLI 槽位时最多重排 400 次或等待 2 小时，Runner 明确返回 `CLI_RUNNER_BUSY` 时最多重排 12 次或等待 10 分钟。分别按先达到的限制结束，持续繁忙的任务最终记一次失败并更新批次进度。等待期间避免重复写入失败记录或误报 `INTERRUPTED`。执行失败、鉴权失败和超时继续按原策略处理。
- **未执行的请求释放预留配额。** 测试连接、文章加工或报告在收到任何输出前遇到 `CLI_RUNNER_BUSY` 时，清除本次未执行的用量记录，避免误扣每日调用次数。报告已开始输出后不会自动重发。
- 原生 CLI 翻译在一篇文章内按顺序分批执行，支持多篇并行和断点续翻。报告分层提炼遵守全局上限，提炼和首段输出前的综合请求可在短时间内退避重试。
- **管理页显示 Runner 实际上限。** `GET /v1/capabilities` 和 `GET /api/v1/admin/cli-runner/capabilities` 提供 `max_concurrency`。在「LLM Provider 配置」的「原生 CLI 运行环境」和编辑抽屉中均可查看。单服务设置超过全局上限时会提示，仍可保存 `1–8`。全局配置为空、非整数或非正数时回退到 `2`。[管理页与接口 #56](https://github.com/CosmoGao/coranto/pull/56)

### 从 v0.5.1 升级与回退

**无需数据库迁移。** Alembic 仍为 `0020_independent_embedding_providers`，Compose 服务、网络和 Nginx 配置未变。

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.5.2/README.md#快速启动ghcr-预构建镜像)生成独立的数据库密码和应用密钥，设置 `CORANTO_VERSION=v0.5.2`。使用原生 CLI 时另配 Runner 地址与共享密钥，启用 `cli` profile。

1. 记录 [v0.5.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.5.1)和当前配置。暂停入口，等待在途任务完成，停止写入和已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.5.2/README.md#升级前备份与回退)加密保存并校验同一恢复点的 PostgreSQL 逻辑备份、PostgreSQL 和 Redis 冷卷、原配置与密钥。启用 CLI 时完整备份 `cli_homes` 凭据卷，保留属主和权限。
2. 沿用原项目、卷、网络与 profile，**保留原 `CORANTO_SECRET_KEY`、仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS` 和 `CORANTO_CLI_RUNNER_TOKEN`**。将 Backend、Worker、Web、Sandbox 与已启用的 Runner 一起切换至下列固定镜像，或设置 `CORANTO_VERSION=v0.5.2`。启用 CLI 时运行 `docker compose --profile cli up -d --wait`，纯 HTTP 部署运行 `docker compose up -d --wait`。Portainer 用户在原 Stack 更新并重新部署。
3. 升级后，曾临时调低 Worker 并发的部署可恢复默认值 `CORANTO_WORKER_MAX_JOBS=16`。Runner 上限独立生效。调高 `CORANTO_CLI_RUNNER_MAX_CONCURRENCY` 前，检查多进程运行时的峰值内存、进程数和 CPU 余量。Compose 为 Runner 默认设置 `mem_limit: 2048m`、`pids_limit: 512` 和 `cpus: 2.0`。
4. 核对 `/api/v1/version` 返回 `v0.5.2 / 6bb52e0`，`/api/v1/healthz` 和 `/api/v1/readyz` 均正常。检查 Worker、Sandbox 与启用的 Runner，运行 `docker compose exec backend alembic current` 核对数据库版本。使用 CLI 时在管理页确认全局上限与超限提示，使用获授权的账号和少量测试文章验证补跑进度、失败原因和用量。

**回退至 v0.5.1 无需数据库降级。** 暂停入口，等在途任务结束后停止新版服务和已启用的 Runner。保留卷并核对新增写入，切回 v0.5.1 固定镜像、原密钥、原卷和升级前的并发配置。重启后核对 `v0.5.1 / 8852c75` 和服务健康状态。若数据受损，保留现有卷，将同一恢复点的 PostgreSQL、Redis 和已启用的 `cli_homes` 恢复至空卷，再启动并核对备份之后的写入。

### 发布核验与固定镜像

注释标签 [`v0.5.2`](https://github.com/CosmoGao/coranto/tree/v0.5.2) 指向 [`6bb52e02103b8177e905d8e05163aa6ba601782d`](https://github.com/CosmoGao/coranto/commit/6bb52e02103b8177e905d8e05163aa6ba601782d)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49232529768) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49235012074) 的七项检查与 `publish` 均通过。

发布时，每张镜像的 `v0.5.2`、`0.5` 和 `latest` 均指向该镜像的同一多架构索引。Backend 和 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.5.2@sha256:1fa93f44ebe7f4fa9c94ba7c0df82a4f7fa4ed9030b7926b209c57c9319c4701`
- `ghcr.io/cosmogao/coranto-web:v0.5.2@sha256:3a03b60dc7bb19e757d96ab360d4556cd57d5b519ce7cae393768944a4561cca`
- `ghcr.io/cosmogao/coranto-sandbox:v0.5.2@sha256:9a88acb98a1acac2a5c93a6a05ee6e051e38dfe3b9d6d64d718f7aaf09d95a30`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.5.2@sha256:aa9023190cc90d818f7f6ce06a170558c79149607c5123534fb50cb5f8f998c7`

<details>
<summary>各平台 manifest 摘要与核验结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:be12a46dbf70322f393cac3b28d7fc338d316d3e67fd3a8fcd23826303803a9c` | `sha256:0d993a04cfe0c4ca1f42eddb211bdba2f66318b1bd0d141f25099d632ee367b6` |
| web | `sha256:de64965da2eb7dbe1a718c5ab9a777cf0b724f8254ea08d2773882e7f4ac66c8` | `sha256:d9558a5347daed7796291e341dea3ca7d49b5232ce9d37506b0ba14da52d1347` |
| sandbox | `sha256:b74faacfad4570ef8552a2f1e99d03dd362d598c923b333e6a13f036e329e019` | `sha256:9140e84267fc92b8c5ec109da91c74321fb6e73bd1215470eb437089564366cc` |
| cli-runner | `sha256:c124759d50ca4803fc4c02cd20eaefd01bf3249fcca1379d618e71826d248de1` | `sha256:f90ff2f0ac7d45e6fafc2f2963fa2ff08c75ee85e2cee0b4232c6c1d69ead2f9` |

八份平台配置的 OCI 标签均与来源 `https://github.com/CosmoGao/coranto`、版本 `v0.5.2`、上述完整提交和许可证 `Apache-2.0` 一致。使用空凭据配置按索引摘要匿名拉取四张 `linux/amd64` 镜像，均成功。

</details>

本版还包含 [v0.5.1 发布文档 #55](https://github.com/CosmoGao/coranto/pull/55)。[完整变更](https://github.com/CosmoGao/coranto/compare/v0.5.1...v0.5.2)

## [v0.5.1](https://github.com/CosmoGao/coranto/releases/tag/v0.5.1) - 2026-12-13

### CodeBuddy 连接测试与文章加工修复

- 修复内置 CodeBuddy 2.191.0 在「测试连接」和后台文章加工（`enrich`）中因解析 JSON 数组失败而返回 HTTP 502 的问题。Runner 统一读取 `stream-json`，兼容数组形式的事件，并要求收到终态 `result`，避免将截断的响应当成成功。[修复 PR #54](https://github.com/CosmoGao/coranto/pull/54)
- 结构化调用在首轮通过 `--system-prompt-file` 传入 JSON Schema，消除 `--json-schema` 与禁用工具冲突引起的四轮无效重试。工具仍全部禁用，后端继续校验结果，必要时尝试一次修复。
- 缺少本地登录凭据时直接提示登录。Runner 优先检查 `errors_info`，遇到 401 或明确的鉴权错误时返回 `CLI_AUTH_REQUIRED` 并标记该凭据被拒。普通 400、403 和 5xx 错误返回 `CLI_EXECUTION_FAILED`，保留有效凭据。
- 推理增加 `--no-session-persistence`，不再向 `cli_homes` 写入新的 CodeBuddy 会话历史。用量优先按 `modelUsage` 汇总，修复缓存 token 重复计数。

### 从 v0.5.0 升级与回退

**本补丁无数据库迁移。** Alembic 仍为 `0020_independent_embedding_providers`，前端界面、环境变量、Compose 和 Nginx 配置均未变更。

首次部署请按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.5.1/README.md#快速启动ghcr-预构建镜像)生成独立的数据库密码和应用密钥，设置 `CORANTO_VERSION=v0.5.1`。使用原生 CLI 时还需配置 Runner 地址、共享密钥并启用 `cli` profile。

1. 记录 [v0.5.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.5.0)。暂停入口并等待任务完成，停止写入和已启用的 Runner。按[备份说明](https://github.com/CosmoGao/coranto/blob/v0.5.1/README.md#升级前备份与回退)加密保存并校验同一恢复点的 PostgreSQL 逻辑备份、PostgreSQL 与 Redis 冷卷、原配置和密钥。启用 CLI 时，完整备份 `cli_homes` 凭据卷并保留属主和权限。
2. 沿用原项目、卷、网络和 profile，**保留原 `CORANTO_SECRET_KEY`、仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS` 和 Runner 共享密钥 `CORANTO_CLI_RUNNER_TOKEN`**。统一使用下列固定镜像，或将版本变量设为 `CORANTO_VERSION=v0.5.1`。启用 CLI 时运行 `docker compose --profile cli up -d --wait`，纯 HTTP 部署运行 `docker compose up -d --wait`。Portainer 用户在原 Stack 更新镜像并重新部署。
3. 确认 `/api/v1/version` 返回 `v0.5.1 / 8852c75`，`/api/v1/healthz` 和 `/api/v1/readyz` 返回正常。检查 Worker、Sandbox 和已启用的 Runner，用 `docker compose exec backend alembic current` 核对数据库版本。
4. **升级后请用获授权的真实 CodeBuddy 账号复测。** 在「系统管理 → LLM Provider 配置」点击「测试连接」，再加工一篇测试文章，检查摘要、任务状态和用量。断网测试使用模拟上游，无法验证真实账号的授权、模型可用性和计费。

回退时停止新版服务（含启用的 Runner），保留数据卷并核对新增写入。切回 v0.5.0 固定镜像、原配置、原密钥和原卷后重新启动，核对版本 `v0.5.0 / 16a51a5` 及健康状态，无需数据库降级。若数据受损，保留现有卷，将同一恢复点的 PostgreSQL、Redis 和启用的 `cli_homes` 恢复到空卷再启动。恢复后需核对备份时间点之后的写入。

### 发布核验与固定镜像

注释标签 [`v0.5.1`](https://github.com/CosmoGao/coranto/tree/v0.5.1) 指向 [`8852c751f10d96486a382882c778fa49327babfa`](https://github.com/CosmoGao/coranto/commit/8852c751f10d96486a382882c778fa49327babfa)。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/49134806433) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49136196516) 的七项检查及 `publish` 均通过。

发布时，每张镜像的 `v0.5.1`、`0.5` 和 `latest` 均指向该镜像的同一多架构索引。Backend 和 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.5.1@sha256:8208de88344e6bb2ab2dde181c838e68fd257aa05f01eaee6a61c4dd5f0aa846`
- `ghcr.io/cosmogao/coranto-web:v0.5.1@sha256:eb0d9dee21fedf165ecffe4f2bfddc8c76bc6c2b058e1fb3d9b49d91fd00cbbb`
- `ghcr.io/cosmogao/coranto-sandbox:v0.5.1@sha256:2defe8a5d76e8c4aa6eb55464cba3ff4cc271369883804d126fdb012e2394f12`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.5.1@sha256:9536557fd87f43a27b7eba73f31ff96a1f5dcfcd35c11acb4de95355995594fd`

<details>
<summary>各平台 manifest 摘要和验证结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:25edb746a67948ab018dafb28594e40ac00c26f0ec195f0e8bd4881a960e0319` | `sha256:606e9a2a810fa0a319728d42f04959c25e2e79783ad48f02c11dcc4273c31c68` |
| web | `sha256:93df4779d51698e5dc65d65a14a13a7e1e648cb049d6df0563cf693c6145d40a` | `sha256:30e038286f4133634642e98ce27bdb92f4daca06d1baba7dbbf133918751bdd0` |
| sandbox | `sha256:f27b55307ab0806395a248304da3781e2202cf86c86f50b2f9a2571eba7caaa8` | `sha256:926bda184025735f313b96f233c9472b5d0e0324582204497f8de34e7b8b684d` |
| cli-runner | `sha256:4b58a1576ab079d8e5fdb5b38d6fe0b70db12bb26595faf581d7aefbd9108425` | `sha256:573eb38a839da755f583e5c413087be0809e5a8d6746cba9018b8f417ede87a1` |

八份平台配置的 OCI 标签均匹配来源 `https://github.com/CosmoGao/coranto`、版本 `v0.5.1`、上述完整提交和许可证 `Apache-2.0`。使用空凭据配置按索引摘要匿名拉取四张 `linux/amd64` 镜像，均成功。

断网运行正式 Runner 镜像，使用内置 CodeBuddy 2.191.0 和本地模拟上游验证了非流式连接测试、单轮无工具的结构化输出、流式脱敏、401 与 400/403/500 的错误处理，以及推理后未写入会话历史。

</details>

本版还包含 [v0.5.0 发布文档 #53](https://github.com/CosmoGao/coranto/pull/53)。[完整变更](https://github.com/CosmoGao/coranto/compare/v0.5.0...v0.5.1)

## [v0.5.0](https://github.com/CosmoGao/coranto/releases/tag/v0.5.0) - 2026-12-13

### 独立向量模型服务

- 在「系统管理 → LLM Provider 配置」同一页，分别为「对话与推理模型服务」和「向量模型服务（可选）」设置全局默认项、测试连接。向量区优先读取 OpenRouter 的 `/embeddings/models`，回退到 `/models` 时优先展示向量候选，也可手填模型 ID。连接测试会检查 `/embeddings` 返回的向量是否为 1536 维。[独立向量服务 #52](https://github.com/CosmoGao/coranto/pull/52)
- HTTP 和原生 CLI 对话服务均可搭配独立向量服务。缺少默认对话服务时，可先按原文生成向量，恢复对话服务后再补摘要。缺少默认向量服务时，混合检索回退到关键词检索，显式语义检索返回 HTTP 503。启用默认向量服务后，Worker 分批补算符合条件的 `skipped` 文章。
- 管理 API 客户端需从对话服务请求中移除旧向量字段，改用 `/api/v1/admin/embedding-providers` 管理向量配置和探针。新产生的向量用量按 `embedding_provider_id` 记账，历史用量仍可查询，个人与共享日配额继续生效。

### 从 v0.4.0 升级与回退

首次部署按[快速启动](https://github.com/CosmoGao/coranto/blob/v0.5.0/README.md#快速启动ghcr-预构建镜像)生成独立的数据库密码和应用密钥，在 `.env` 中设置 `CORANTO_VERSION=v0.5.0`。使用原生 CLI 时还要配置内部 Runner 地址和共享密钥，启用 `cli` profile。

1. 记录 [v0.4.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.4.0)。暂停入口，等任务处理完毕后停止旧版 API、Worker 和启用的 Runner。按同一恢复点备份并验证 PostgreSQL 逻辑备份、PostgreSQL 和 Redis 冷卷、原部署配置及密钥。启用 CLI 时一并备份整个 `cli_homes` 卷，保留属主和权限。加密保存以上备份。
2. **保留原 `CORANTO_SECRET_KEY`、仍在使用的 `CORANTO_SECRET_KEY_PREVIOUS` 和 Runner 共享密钥。** 沿用原项目、卷、端口、网络和 profile，统一更新下列镜像。使用版本变量时设为 `CORANTO_VERSION=v0.5.0`。纯 HTTP 部署执行 `docker compose up -d --wait`，启用 CLI 时执行 `docker compose --profile cli up -d --wait`。Portainer 用户在原 Stack 更新镜像后重新部署。
3. Backend 启动时在线运行 `alembic upgrade head`，从 `0019_cli_native_providers` 升至 `0020_independent_embedding_providers`。迁移会复制地址和向量模型均非空的 HTTP 配置，只沿用原先生效的向量默认项。系统用当前密钥或保留的旧密钥解密原凭据，再用当前密钥重新加密，绑定新表和新 UUID。既有文章向量和历史用量保留。离线 SQL 无法复制配置。若解密失败，事务回滚，核对原密钥后再重试。[迁移细节](docs/architecture-embedding-providers.md)
4. 用 `docker compose exec backend alembic current` 确认到达 `0020_independent_embedding_providers (head)`。检查 `/api/v1/healthz`、`/api/v1/readyz`、Worker、Sandbox 和启用的 Runner，确认 `/api/v1/version` 返回 `v0.5.0 / 16a51a5`。核对两个默认项。原来共用凭据的服务以后需分别更新地址和凭据。
5. **存在独立向量配置或用量关联时，迁移会拒绝直接降级。** 回退前停止新版服务，保留新版卷并核对备份后新增的写入。将同一恢复点的 PostgreSQL、Redis 和启用的 `cli_homes` 恢复到空卷，配回原配置、密钥及 v0.4.0 固定镜像，核验后再开放入口。

第三方按量计费的向量接口与真实 CLI 订阅混用，仍需用获授权的生产账号验证连通性、推理和计费。

### 发布核验与固定镜像

注释标签 `v0.5.0` 指向 `16a51a58f31261e16d784114c6717ec1043cb122`。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/48993901876) 和 [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/49066122703) 的七项门禁及 `publish` 均通过。

核验时每张镜像的 `v0.5.0`、`0.5` 和 `latest` 指向同一多架构索引。Backend 和 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.5.0@sha256:2af99fa787e3728af25ee00277e25891f615de9df4c4dd4e87a0c4afe0485072`
- `ghcr.io/cosmogao/coranto-web:v0.5.0@sha256:d969b83f131596c1cffc41fa13c1f4c62c75a4fd27b59e25b0cabcb57ef8f6f4`
- `ghcr.io/cosmogao/coranto-sandbox:v0.5.0@sha256:56312f7c8a528c6e7ee78f37698709c2379605f9c2e846e9b8324d2b87ce097a`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.5.0@sha256:de25a2fa3d2971c10588737428cfadf9d96c1adedff40268f7d0f22747cc07e5`

<details>
<summary>各平台 manifest 摘要与拉取结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:149375bd8bbc5a95f51d2c14a770196b60592438f048d85c349267ec06003c1b` | `sha256:18224af6146e2e63daa2d698ae411d27f5ce0bf9e23fe748863196c7107664d6` |
| web | `sha256:d8b6e4d8acbc47e98441cd7fbf1f4f8d0e66cf58f233837de1d8ec438a2f61d8` | `sha256:6f03006817660bc3fb7db1e278ff56b3e2a58e13b9605c76c0bbd09501fc84ff` |
| sandbox | `sha256:52927dec8fb457797d23182a500b7f5e2bef962f67deebecd00aa3053abe308d` | `sha256:e06b338c2c0446c5df60a5abc79a6a481dfe08ef604629401a1c69b8f837f0e7` |
| cli-runner | `sha256:7ad2dd875e6afd2f535051bc98a1fa03e93afcfdbb3f21030d4f737225109d2a` | `sha256:27869f5adb33c66f22773e102fc0c612e4794dd5238358ef56f16769fd45d802` |

八份平台配置的 OCI 标签均匹配来源 `https://github.com/CosmoGao/coranto`、版本 `v0.5.0`、上述完整提交和许可证 `Apache-2.0`。使用空 Docker 凭据配置按索引摘要匿名拉取四张 `linux/amd64` 镜像，均成功。

</details>

自 v0.4.0 以来的变更还包含 [v0.4.0 发布文档 #51](https://github.com/CosmoGao/coranto/pull/51)。[完整变更](https://github.com/CosmoGao/coranto/compare/v0.4.0...v0.5.0)

## [v0.4.0](https://github.com/CosmoGao/coranto/releases/tag/v0.4.0) - 2026-12-12

### 原生 CLI 的配置与更新

- 新建 Codex、agy、CodeBuddy 或 Grok Build 服务时，先完成所选引擎的登录，再读取该账号的模型目录。刷新目录会保留已填字段，也可手填模型 ID。新建时切换引擎会清理旧草稿。编辑已有服务时，可以临时登录目标引擎并选模，取消后原服务继续可用。保存时交接凭据，提交成功后清理旧凭据，清理中断由 Worker 重试。[登录与选模 #47](https://github.com/CosmoGao/coranto/pull/47)
- 管理员可在「LLM Provider 配置 → 原生 CLI 运行环境」查看版本、检查更新、升级与重试。Runner 镜像内置 Codex 0.177.3、agy 1.5.29、CodeBuddy 2.191.0 和 Grok Build 1.0.106。在线升级使用既有 `cli_homes` 卷的 `.cli-runtime/` 目录，Runner 继续以非 root 用户运行，根文件系统只读。[CLI 运行环境 #48](https://github.com/CosmoGao/coranto/pull/48)
- 待配置服务首次保存前会再次查询账号目录。授权已失效时，服务保持停用，管理员可在原表单重登。目录暂时不可用时，保留填写内容供重试。[保存前授权检查 #49](https://github.com/CosmoGao/coranto/pull/49)

### 从 v0.3.1 升级与回退

首次部署可按快速启动生成数据库密码、应用密钥，并固定 `CORANTO_VERSION=v0.4.0`。原生 CLI 另需启用 `cli` profile、配置内部 Runner 地址及共享密钥。[部署说明](https://github.com/CosmoGao/coranto/blob/v0.4.0/README.md#快速启动ghcr-预构建镜像)

1. 记录现用 v0.3.1 镜像摘要。暂停写入，等待在途任务完成。按同一恢复点校验 PostgreSQL 逻辑备份及 PostgreSQL、Redis 数据卷备份，加密保存原配置和密钥。已启用 CLI 时同时停止 Runner，备份整个 `cli_homes` 卷，保留所有权和权限。
2. 沿用原 Compose 项目、端口、卷、profile 和密钥，将 Backend、Worker、Web、Sandbox 及启用的 Runner 固定到本版镜像。使用版本变量时设为 `CORANTO_VERSION=v0.4.0`。纯 HTTP 执行 `docker compose up -d --wait`，启用 CLI 时执行 `docker compose --profile cli up -d --wait`。Portainer 用户在原 Stack 中更新引用并重新部署。
3. 确认 `/api/v1/version` 返回 `v0.4.0 / 3b23616`，检查 `/api/v1/healthz`、`/api/v1/readyz`、Worker 和既有数据。数据库沿用 `0019_cli_native_providers`，可用 `docker compose exec backend alembic current` 核对。启用 CLI 时检查登录、选模及运行环境卡片。真实订阅授权、付费推理和重建 Runner 后的登录态复用，待生产授权账号逐款实测。
4. 如需回退，停止新版 Stack（含启用的 Runner）并保留新版卷。从升级前的同一恢复点恢复 PostgreSQL、Redis 和启用的 `cli_homes` 到空卷，以原配置、密钥、profile 和 v0.3.1 固定镜像启动。恢复后的数据截至备份时点。[v0.3.1 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.3.1)

### 发布核验与固定镜像

注释标签 `v0.4.0` 指向 `3b23616d984a6eb81879ce05c7bce5c3dc4131a8`。主干和标签 CI 的七项门禁与 `publish` 均通过。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/48956663471) · [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/48957709186)

发布核验时，每张镜像的 `v0.4.0`、`0.4` 和 `latest` 指向同一多架构索引。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.4.0@sha256:49946419ac09a650012759c08040dd13a4c7e76b8bc1e74d6c3e1d1f1d70213d`
- `ghcr.io/cosmogao/coranto-web:v0.4.0@sha256:f6495e646251aa4c9fc951d6caa103206ecb7818e775d7433fac9f03cdfd9a0b`
- `ghcr.io/cosmogao/coranto-sandbox:v0.4.0@sha256:d557b8442e6a7ad952625401d9741e04e6de79405d81d83ba1691bce43be1901`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.4.0@sha256:a2d69135b1e30f5362cda5fb2cffa4a274dea24f80545c138b549f6c912a246d`

<details>
<summary>各平台 manifest 摘要与拉取结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:eb0a95604011aa8c01d72bb1974b05be0f55f324e38732ab1716c5bac1c1f991` | `sha256:4f55cf2a2932213dc7d1fbc0f1c49758c122bc26274c03b7c1fc99496f992f45` |
| web | `sha256:139d3659e439b52e854b90bb6aaee1d3ce66a463f51a101eaa8e09ba7a1c2c64` | `sha256:18b31857d26cad9cfa499a37b8d7f64697cf871190102e3a7297c879185f1038` |
| sandbox | `sha256:118f3e03dd072cbda9eff03dd249b18e90893874e035e5389d131ec32d0c4017` | `sha256:83e5026499b1987776e35bc97cb5862e4ce5dc0da73672d13609b6b281fd91a9` |
| cli-runner | `sha256:be7a45aba144d8b821e8415649b0d92f2b3e1ab89b92a57921135b7ec0e97270` | `sha256:90fe0c5f028f999724fd1a1d50f2fd0b72e1d616691a5572695a16a8cb1084bd` |

八份平台配置的 OCI 标签均标注来源 `https://github.com/CosmoGao/coranto`、版本 `v0.4.0`、上述完整提交及许可证 `Apache-2.0`。使用空 Docker 凭据配置按索引摘要匿名拉取四张 `linux/amd64` 镜像，均成功。

</details>

自 v0.3.1 起的提交还包含上一版的发布文档。[发布文档 #46](https://github.com/CosmoGao/coranto/pull/46) · [完整变更](https://github.com/CosmoGao/coranto/compare/v0.3.1...v0.4.0)

## [v0.3.1](https://github.com/CosmoGao/coranto/releases/tag/v0.3.1) - 2026-12-12

新建原生 Codex 服务时，选择 Codex 即可开始设备授权。登录成功后，表单从该账号读取可见模型，供管理员选择轻量和推理模型。保存后可用「测试连接」验证所选轻量模型。[Codex 接入修复 #45](https://github.com/CosmoGao/coranto/pull/45)

### 修复

- 取消登录或关闭表单后，可从列表继续配置。两档模型配齐前，服务保持停用，无法执行探针或承担业务请求。
- 刷新目录保留已填模型。暂时无法获取目录时，可重试或手填模型 ID。厂商拒绝凭据时，可在原表单重新授权，服务卡片同步显示登录状态。

### 部署与回退

首次部署按快速启动生成独立的数据库密码和应用密钥，固定 `CORANTO_VERSION=v0.3.1`。使用 Codex 时启用 `cli` profile，配置 Runner 地址和共享密钥。[部署说明](https://github.com/CosmoGao/coranto/blob/v0.3.1/README.md#快速启动ghcr-预构建镜像)

1. 从 v0.3.0 升级前，记录原镜像摘要，暂停写入并等待在途任务结束。在同一恢复点校验 PostgreSQL 逻辑与数据卷备份和 Redis 卷备份，加密保存原配置与密钥。启用 CLI 的部署同时停止 Runner，备份 `cli_homes`，保留所有权与权限。
2. 保留原 Compose 项目、卷映射和 profile，将应用镜像固定到下列 v0.3.1 引用。使用版本变量的部署设置 `CORANTO_VERSION=v0.3.1`。纯 HTTP 执行 `docker compose up -d --wait`，启用 CLI 时执行 `docker compose --profile cli up -d --wait`。Portainer 在原 Stack 更新镜像引用或版本变量后重新部署。
3. 本补丁沿用 v0.3.0 的 Compose 定义和数据库 revision `0019_cli_native_providers`。核对 `/api/v1/healthz`、`/api/v1/readyz`、Worker 和既有数据。`/api/v1/version` 应返回 `v0.3.1 / 9f79570`。在「系统管理 → LLM Provider 配置」复核 Codex 登录、选模和连接测试。修复的浏览器验收使用模拟厂商端点，真实订阅授权与付费推理待有授权账号时实测。
4. 如需回退，停止新版 Stack 及已启用的 Runner，保留新版卷。从升级前的同一恢复点还原 PostgreSQL、Redis 及启用的 `cli_homes` 到空卷，以原配置、密钥、profile 和固定镜像启动。恢复的数据截至备份时点。[v0.3.0 固定镜像](https://github.com/CosmoGao/coranto/releases/tag/v0.3.0)

### 发布核验

正式注释标签 `v0.3.1` 指向 `9f7957039779828a9af537269c17534dcd3cb570`。主干和标签工作流的七项门禁与 `publish` 均通过。[主干 CI](https://github.com/CosmoGao/coranto/actions/runs/48798991791) · [标签 CI](https://github.com/CosmoGao/coranto/actions/runs/48929799402)

发布时，每张镜像的 `v0.3.1`、`0.3` 和 `latest` 指向同一多架构索引。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.3.1@sha256:e85947e2fedfa335a2e8278eae30e753463b4b990f6afc04f5129e9956dd9b6a`
- `ghcr.io/cosmogao/coranto-web:v0.3.1@sha256:47db58360409b680688d2c7e5434dac62ba5d699bc32666b5bcddc0197218d11`
- `ghcr.io/cosmogao/coranto-sandbox:v0.3.1@sha256:e8ab759a1936b9ca71c31e7bf89eab8b66e89fdcc0c644799ef02a1b0e222c63`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.3.1@sha256:98a0e9c59c7f6e2c7f2c1e15cad4b382f2caa3f636f08db4c7c293dfc86a77f8`

<details>
<summary>平台清单与匿名拉取结果</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:6dfa45f36a02313d8f8d53cad1944fcdada0648d380e6ab32dc64a602afe9c2b` | `sha256:1b2e3cad5572fc44fcea77c0d941d88873d41ccdc657322ee97a76087b7abe63` |
| web | `sha256:d8fc06138d0874c785f665f195c0026af6d05fc536721055f0a9aaf25ce4a6c5` | `sha256:de4ad3846f0c556168bf5aadc1f5e972eb9685615a4646d77453dc34783051ed` |
| sandbox | `sha256:fbd142730c2013bad634ad2da650ef8464f45fbf53121901672fab50de949931` | `sha256:dccfa3a3ea02c72bc40db83d7f6e4086221cd807a25ca6270bd749aec60c0e7f` |
| cli-runner | `sha256:c467953cec6955d2cd71def598114b25191407e459df960bce550ea72acce595` | `sha256:17f72a44f7b94bd29f2ddd75e10dc886ea3da38759f5443f44ec696d02187a04` |

八份平台配置均标注版本 `v0.3.1`、上述完整 revision、来源 `https://github.com/CosmoGao/coranto` 和许可证 `Apache-2.0`。使用空 Docker 凭据配置按索引摘要匿名拉取四张 `linux/amd64` 镜像，均成功。

</details>

本版还包含上一版发布记录的文档更新。[发布文档 #44](https://github.com/CosmoGao/coranto/pull/44) · [完整变更](https://github.com/CosmoGao/coranto/compare/v0.3.0...v0.3.1)

## [v0.3.0](https://github.com/CosmoGao/coranto/releases/tag/v0.3.0) - 2026-12-11

注释标签 `v0.3.0` 指向 `b9a246ae32ee00244f56cf53c9f962bf937e7aa3`。七项门禁及四镜像发布任务均通过。[标签 CI](https://github.com/CosmoGao/coranto/actions/runs/48704053003)

### 新增及修复

- 入库自动摘要默认开启。管理员可调整全局开关，信息源可选择继承、强制开启或强制关闭。读者可在详情页按需生成，计入请求者配额。绑定向量服务后，无摘要文章也可用原文生成向量。[摘要策略 #37](https://github.com/CosmoGao/coranto/pull/37)
- 管理员可在网页连接 Codex、agy（Gemini 订阅）、CodeBuddy 和 Grok Build，测试推理并注销。可选 Runner 按服务隔离凭据，向量检索可单独绑定 HTTP 服务。用量优先采用厂商计数，缺失时本地估算，历史记录仅保存最终计数。[模型路由 #38](https://github.com/CosmoGao/coranto/pull/38) · [网页登录 #39](https://github.com/CosmoGao/coranto/pull/39) · [用量说明 #40](https://github.com/CosmoGao/coranto/pull/40)
- Runner 业务请求须通过共享令牌校验。删除 CLI 服务或将其切换为 HTTP 时，Runner 先结束会话并清理凭据，清理失败可从原卡片重试。[令牌校验 #41](https://github.com/CosmoGao/coranto/pull/41) · [凭据清理 #42](https://github.com/CosmoGao/coranto/pull/42)

### 部署与升级

首次部署时，为数据库密码和应用加密密钥分别生成随机值，在部署环境中设置 `CORANTO_VERSION=v0.3.0`。默认使用 HTTP 模型服务，原生 CLI 可按需启用。[快速启动](https://github.com/CosmoGao/coranto/blob/v0.3.0/README.md#快速启动ghcr-预构建镜像)

#### 从 v0.2.4 升级与回退

1. 记录原镜像的固定引用，暂停写入并等在途任务结束。在同一恢复点校验 PostgreSQL 逻辑导出和 PostgreSQL、Redis 卷备份，加密保存原 Compose、环境及应用密钥。对已启用 Runner 的部署，同时停止 Runner，备份 `cli_homes`（保留所有权与权限）及内部共享密钥。
2. 用正式标签的 `docker-compose.yml` 更新现有部署。保留原项目名、数据卷映射、端口、网络、环境变量和密钥，合并本地覆盖设置，再设置 `CORANTO_VERSION=v0.3.0`。旧定义缺少 Runner 和 Backend、Worker 所需的 Runner 配置。[v0.3.0 Compose 文件](https://github.com/CosmoGao/coranto/blob/v0.3.0/docker-compose.yml)
3. 如需 CLI，配置 `CORANTO_CLI_RUNNER_URL=http://cli-runner:8095` 和 Backend、Worker、Runner 共用的 `CORANTO_CLI_RUNNER_TOKEN`。按部署方式启动新版。

   - 使用 Docker Compose 时，纯 HTTP 执行 `docker compose up -d --wait`。启用 CLI 时，先用 `docker compose --profile cli config --services` 确认包含 `cli-runner`，再执行 `docker compose --profile cli up -d --wait`。
   - 使用 Portainer 时，在原 Stack 的 Editor 或其 Git 配置仓库中合并新版定义，核对原变量并重新部署。若需要 CLI 且界面无法指定 profile，可在该 Stack 定义中移除 Runner 的 `profiles: ["cli"]`。

4. 新版 Backend 在启动时依次执行 `0018_ai_enrichment_controls` 和 `0019_cli_native_providers`，保留已有 HTTP 服务、默认模型和历史摘要。服务就绪后执行 `docker compose exec backend alembic current`（Portainer 可在 Backend 容器中运行 `alembic current`），确认当前 revision 为 `0019_cli_native_providers`，再核对探针、Worker 及既有数据。四款 CLI 的真实订阅授权、付费推理及重建后的登录态复用，留待上线前逐款实测。
5. 如需回退，先将 CLI 默认服务切回可用的 HTTP 服务。停止新版 Stack（含启用的 Runner）并保留新版卷，把升级前的 PostgreSQL、Redis 备份恢复到空卷，以原密钥、配置及 v0.2.4 固定镜像启动。恢复后的数据截至备份时点。

### 固定镜像

每张镜像的 `v0.3.0`、`0.3` 和 `latest` 在发布核验时指向同一 OCI index。以下引用支持 `linux/amd64` 和 `linux/arm64`。Backend 与 Worker 共用第一张镜像。

- `ghcr.io/cosmogao/coranto-backend:v0.3.0@sha256:9e061d440bd710e4376ed8df9e44c6934578fce7dbec324b6c1366722cc6439a`
- `ghcr.io/cosmogao/coranto-web:v0.3.0@sha256:b32c794710d85c3d8f20112741f2ec16d8b6f3d9997ade0f1a4c29b35788e8ab`
- `ghcr.io/cosmogao/coranto-sandbox:v0.3.0@sha256:83b77f2bcef2fe7bdfed20d2c82f6798c6fa13bfd6dd185bfd2b9116bd0cecdf`
- `ghcr.io/cosmogao/coranto-cli-runner:v0.3.0@sha256:2bf3e95ee1acd3f99a869e9d9e30802bef4a4e4a308e14697dd07b6c6ba4dbcb`

<details>
<summary>平台 manifest 和匿名拉取记录</summary>

| 镜像 | linux/amd64 | linux/arm64 |
| --- | --- | --- |
| backend | `sha256:f481ba61ea891192a4d8c909aae5a66ec4b525289a356913375b0f05649b2119` | `sha256:d437c1c38e57153f56a5ada2261f84e4dac3754d3c2c061a1a33a7ddbb9adbba` |
| web | `sha256:205aa4ea11118ac0fdf928e2e7e20fe460815452c0e9784d28ec3a41a8a26ab3` | `sha256:93a8de27a26b109870aa34330cf0c77560f0b7eb4a2a772bb0ee84b1ccb908ff` |
| sandbox | `sha256:52ae20ac337233986ec2921e5b073dbb75bf850da1ca17d6c72bf2fafe30cf06` | `sha256:fc0063428eb746ac1e364df00ef4b61b83825b532eed2efc44352071afe2afd6` |
| cli-runner | `sha256:65db3fe20f24be0ad14ec53e260f082a13cb04a73292238990b4135d5ffa6c60` | `sha256:fe87cf043fb35b173857a90f7cce8893ad4f480b9786ce5208751828788bfe0a` |

八份平台配置的 OCI 标签均为来源 `https://github.com/CosmoGao/coranto`、版本 `v0.3.0`、上述完整提交 SHA 和许可证 `Apache-2.0`。使用空 Docker 凭据配置按 index digest 匿名拉取四张 `linux/amd64` 镜像，全部成功。

</details>

[自 v0.2.4 起的完整变更](https://github.com/CosmoGao/coranto/compare/v0.2.4...v0.3.0)另含[上版发布记录 #36](https://github.com/CosmoGao/coranto/pull/36)。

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
