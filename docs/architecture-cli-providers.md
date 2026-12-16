# 原生 CLI 模型服务与 AI 摘要策略

管理员可以逐步启用三个阶段。第一阶段在现有 HTTP 部署中生效。第二阶段增加原生 CLI 推理和独立的 HTTP 向量服务。第三阶段允许管理员在网页完成 CLI 登录、验证与注销。四款 CLI 共用全局模型服务配置，文章可见性、个人配额和共享预算仍由 Coranto 核心服务管理。

## 第一阶段 · 入库、按需生成与向量化

从 v0.2.4 的 Alembic head `0017_enrichment_retry_batches` 线性升级到 `0018_ai_enrichment_controls`。新表 `system_settings` 按 key 存储 JSONB、修改人及时间。`ai_enrichment.auto_enrich_enabled` 缺省为 true。已有源继承全局策略，已有加工行的 `trigger_mode` 默认为 auto，`requested_by_user_id` 可空。数据库约束限制源模式和触发模式。回退到 0017 时删除这些新增字段和设置。

| 信息源模式 | 全局开启 | 全局关闭 | 谁可以修改 |
| --- | --- | --- | --- |
| inherit | 自动生成 | 按需生成 | 私有源归属者或共享源管理员 |
| enabled | 自动生成 | 自动生成 | 同上 |
| disabled | 按需生成 | 按需生成 | 同上 |

管理入口为 `GET/PATCH /api/v1/admin/system-settings`。订阅界面的覆盖设置作用于源，所有订阅该源的用户看到相同的生效结果。关闭策略时，在设置事务中清理对应的待处理自动摘要。入库与设置切换通过事务锁协调，Worker 认领及队列恢复时复查策略。已完成的结果、运行中的有效认领及显式重试按原生命周期处理。重新开启后，新入库文章恢复自动加工。

采集与微信导入使用同一入库函数，分别取得新增文章 ID 和需要加工的语言任务。策略控制标题译文、语言检测、一句话摘要、要点、建议标签及重要度。已配置向量模型时，未排摘要的新文章可直接投递向量任务。向量输入优先使用完成的摘要；有在途摘要时等待；无摘要或摘要全部失败时使用原标题与原文开头，最多 1500 字符。向量落库后沿用同一套可见性与订阅者事件归簇流程。向量服务用量单独记账。

`POST /api/v1/articles/{id}/enrichment` 按文章可见订阅与写权限鉴权，以用户首选语言、文章 ID 为唯一键。已有结果返回 200，在途任务返回 202。首次生成或失败再生成时，检查默认服务和个人配额，按用户限制每分钟 20 次新任务。唯一约束和行锁保证一次认领，事务提交后投递带 retry_id 的任务，Redis 投递失败由扫描补偿。手动生成按请求人计费，详情轮询直至终态。原有显式补跑仍按归属或管理员权限校验，使用原预算。

## 第二阶段 · 模型路由与进程隔离

`LLMClient.structured/stream_text/probe` 按全局默认 Provider 分派到现有 HTTP 实现或 `CLIRunnerClient`。后者请求固定服务地址上的 execute 或 stream，runner 使用原生子进程直接执行目标程序。结构化结果按原 Pydantic schema 校验并保留一次修复机会。流式输出归一化为 NDJSON 的 delta、done、error；向阅读器和报告层保留原有接口。

- Compose 服务 `coranto-cli-runner` 使用可选 profile `cli`，端口 8095 仅容器网可达。backend 和 worker 接入 internal、sandbox_net、cli_runner_net，runner 仅接入 cli_runner_net。该网络应支持访问厂商认证和推理所需的公网端点。runner 使用非 root UID/GID 10001，挂载 `cli_homes:/data/cli-homes`。数据库、Redis 与核心应用密钥只由核心服务持有。
- 除健康探针外，核心服务通过 `X-CLI-Runner-Token` 传递 `CORANTO_CLI_RUNNER_TOKEN`，runner 以 `hmac.compare_digest` 校验。客户端禁用环境代理和重定向，限制响应体大小。runner 仅接受注册的引擎、校验后的 UUID、类型化参数。
- 每个 Provider 使用独立的 `/data/cli-homes/<UUID>`（0700）。每次调用在新建的空目录 `/tmp/coranto-run-<uuid7>`（0700）运行。stdio、模型文件和 schema 由适配器管理。子进程使用 argv、`shell=False`、`start_new_session=True`。超时、取消或异常时使用 `os.killpg(..., SIGKILL)`，等待回收，finally 清理工作目录。
- 从空环境构造 PATH、隔离的 HOME/XDG 目录、TMPDIR、LANG/LC_ALL、TZ、TERM、NO_COLOR、CI 及适配器专属变量。共享 Token、DBUS、DISPLAY 和宿主环境不向子进程透传。源正文仅作为数据输入，执行时禁用可用的工具、插件与多轮代理能力。HOME 的按配置分目录用于凭据管理，工具执行能力必须另行约束。
- 注册表 `ADAPTER_REGISTRY[cli_engine]` 负责准备 HOME、探测二进制版本/登录态、列模型、组装推理及登录 argv、解析结构化结果/增量/usage、注销。后端通过内部 API 查询能力和登录态、获取目录、执行推理、注销和交接凭据。安装缺失、未登录、繁忙、超时和结构化解析失败分别返回可处理的错误。

### 架构师实机核验矩阵

下表列出当前 Runner 镜像固定的 CLI 版本和对应的账号能力。管理页显示部署实例的实际运行版本。命令中的方括号表示可选参数，尖括号表示由适配器填入的值。运行时目录和 schema 路径由执行器生成。

| 引擎及实测版本 | Linux amd64 / arm64 安装 | 无 Keyring 的凭据及状态 | 登录与注销 |
| --- | --- | --- | --- |
| codex · 0.177.3 | 从 npm 安装固定版本的 `@openai/codex` 及对应平台包 | 先创建专属 CODEX_HOME 并以只读快速路径 + 同目录临时文件（0600）`os.replace` 原子幂等写入 config.toml（`cli_auth_credentials_store = "file"`），落盘 auth.json。目录缺失会导致状态命令加载失败。 | `codex login status` 的 0/1 表示已登录/未登录。`codex login --device-auth` 显示 auth.openai.com/codex/device 和设备码并轮询。`codex logout` 注销。 |
| agy · 1.5.29（Gemini 订阅） | 从 Google 官方存储下载 `1.5.29-4984632496750592` 对应架构的归档，校验固定 SHA-512 | 缺 org.freedesktop.secrets 时自动回退至专属 HOME 下的 .gemini 文件存储。`agy models` 或 `agy usage --json` 配合 CI=true、stdin=DEVNULL，未登录约 1 秒内退出 1。 | 500×32 PTY 注入 `SSH_CONNECTION=127.0.0.1 12345 127.0.0.1 22` 及 `SSH_TTY=/dev/pts/0` 触发 Remote SSH OAuth。支持 Google OAuth 或 Cloud 项目，解析 OSC 8 链接，浏览器完成授权后回填授权码。注销清理该 HOME 的凭据。 |
| codebuddy · 2.191.0（WorkBuddy） | Node.js 22，从 npm 安装固定版本的 `@tencent-ai/codebuddy-code` | Linux 专属 HOME 下的 .local/share/CodeBuddyExtension/Data/Public/auth/ 保存订阅凭据。文件状态用于初步检测，实际可调用性由探针验证。 | 受限 PTY 启动 `codebuddy --permission-mode dontAsk --tools "" --strict-mcp-config`，首次仅确认当次临时目录，选择中国站、国际站或企业域，回填浏览器 localhost 回调地址。注销清理该配置的凭据。 |
| grok_build · 1.0.106 | 从官方 npm 平台包提取 `grok.br`，用内置 Node 解压到 `bin/grok` | 专属 HOME 下的 .grok/auth.json。`grok models` 未登录也可能退出 0，须识别首行 `You are not authenticated.`。 | `grok login --device-auth` 输出 accounts.x.ai/oauth2/device 链接与 8 位设备码并轮询，也支持 `--oauth` 回调。`grok logout` 注销。 |

### 管理员在线升级 CLI

「管理 → LLM Provider 配置 → 原生 CLI 运行环境」显示当前运行版本和目标稳定版。Runner 从 npm 的 `latest` 标签或 Google 的架构专属 manifest 查询目标，检查结果缓存 5 分钟。「检查更新」立即刷新。管理会话发起升级时返回 HTTP 202，页面每 1.5 秒轮询 Runner 的本地任务状态。同一引擎在途请求共用一个任务。

升级在 `cli_homes/.cli-runtime/<engine>/.staging-<id>/` 下载和自检，使用独立的临时 HOME。Codex、CodeBuddy 由内置 npm 校验包完整性并以 `--ignore-scripts` 安装；Grok 校验平台包 SHA-512 并解压其中的 Brotli 程序，agy 按官方 manifest 校验 SHA-512 并提取普通文件。任何下载、校验或版本自检错误都会显示在管理页，可直接重试。

自检通过后，Runner 将安装目录移入同卷的 `releases/`，原子切换 `current`，保留当前与上一份安装。后续调用、登录、目录查询、注销和版本探测选择内置与已激活程序中的较高版本；相同版本使用镜像程序。重启后继续使用卷内的有效安装，并清理中断的暂存目录。账号目录、登录草稿与凭据交接记录各自独立。

### 账号模型目录与编辑会话

| 固定版本 | 目录来源 | 鉴权与临时错误 |
| --- | --- | --- |
| Codex 0.177.3 | 在独占槽位中轮转缓存后运行 `codex debug models`，读取本次写入的可见条目。 | 未生成新缓存时用 app-server 的 `model/list` 区分远端 401 和网络失败。 |
| agy 1.5.29-4984632496750592 | `agy models` 提供文本列表，仅支持帮助选项。 | 未登录时退出 1 并写 stderr，网络超时单独报错。 |
| CodeBuddy 2.191.0 | 此版会将位置参数 `models` 作为对话内容。使用 `--acp` 的 `initialize` 和 `session/new` 读取 `result.models.availableModels[].modelId`。 | 本地轮询检查有效的 `*.info`。ACP 会拒绝损坏的登录，离线时也可能返回站点内置清单；实际可调用性由所选轻量模型的连接探针验证。 |
| Grok Build 1.0.106 | `grok models` 会复用新鲜缓存；轮转旧文件后只读取本次写出的 `.grok/models_cache.json`。 | 401 和网络中断均可能退出 0 并输出内置清单。Runner 只在临时目录检查诊断，复原旧缓存，向调用者返回错误码。 |

新建调用 `POST /admin/llm-providers/cli-setup`，旧入口 `codex-setup` 仍可使用。修改已有服务时，临时登录由管理员会话发起，Redis 将临时 ID 绑定到服务和目标引擎一小时。登录事件、状态、目录均在隔离的 `.staging/<UUID>` 下处理。放弃修改会清理临时目录及会话，业务推理始终使用正式服务目录。创建与清理临时会话时顺带回收超过两小时且未使用的临时目录。

待配置服务首次保存时，后端在提交配置前按服务 UUID 和引擎重新查询上表的账号目录。Runner 返回 401 时表单引导重新登录，返回 502 或 504 时可用原表单重试。查询成功后可保存手工填写的模型 ID。

保存 `HTTP → CLI` 或更换 CLI 引擎时，后端先持有单服务事务锁，复核名称和临时 ID 的归属。Runner 独占新旧两个目录并复核目标登录态。保存前按上表重新查询临时账号的目录。Codex 和 Grok 均强制刷新缓存，CodeBuddy 使用新的 ACP 会话，agy 重新运行模型列表命令。验证通过后才关闭相关登录会话。暂时无法验证时保留双方目录供重试。在凭据卷的 `.handoffs/<provider_id>.json` 持久化交接编号后，将旧目录改名为 `.handoffs/<交接编号>.old`，再将新目录移到原服务路径。切回 HTTP 只移动旧目录。交接期间 Runner 暂停对这两个目录的访问。现有服务沿用原 UUID 路径。

后端在对话服务配置锁内复核默认项，把配置与带交接编号的回执写入同一 PostgreSQL 事务。提交失败时，将目标目录还回 staging，并恢复旧目录。提交应答丢失时，按单服务锁读取回执决定恢复方向。确认提交后只在该编号的备份中执行旧引擎的注销与清理，随后清除 Redis 临时绑定。Worker 每分钟对照卷上记录和未完成回执重试，数据库不可用时保留备份。回执复用现有 `system_settings` 表，回执还记录提交内容的摘要。同一临时 ID 重试相同内容可确认保存结果，重试内容变更时返回 409 并提示重新编辑。编辑期间临时绑定过期后，重新连接会创建新绑定。

```text
codex exec --model <m> --sandbox read-only --skip-git-repo-check --ephemeral --color never --json [--output-schema <schema.json>] [-o <last_msg.txt>] -C <run_dir> -c cli_auth_credentials_store="file" -c approval_policy="never" [-c model_reasoning_effort=<e>] -
agy --input-format stream-json --output-format stream-json [--json-schema <schema.json>] --model <m> [--effort <none|low|medium|high>] --disable-slash-commands --sandbox --print-timeout <Ns> --settings <deny_tools.json>
codebuddy -p --output-format stream-json --model <m> --max-turns 1 --permission-mode dontAsk --tools "" --strict-mcp-config --no-session-persistence [--include-partial-messages] [--system-prompt-file <sys.txt>] [--effort <e>]
grok --prompt-file <prompt.txt> [--system-prompt-file <sys.txt>] --output-format json|stream-json [--include-partial-messages] [--json-schema <schema_json>] --model <m> [--reasoning-effort <e>] --max-turns 1 --tools "" --tools todo_write --disallowed-tools todo_write,search_tool,use_tool --disable-web-search --no-memory --no-subagents --no-plan --permission-mode dontAsk --sandbox disabled --cwd <run_dir> --leader-socket <run_dir>/leader.sock
```

Codex 在同一 Provider 的凭据目录下执行 `codex login status` 检查本地登录记录。如果 `codex debug models` 未写出本次目录，Runner 通过该 CLI 的 `app-server` 重试 `model/list`。只有带认证头的目录请求明确返回 401 时，才对相应版本的本地凭据记录拒绝状态。服务可以重新开启设备登录，授权后新凭据可获取新账号的目录。临时网络错误保留原凭据和手动配置入口。未登录时，执行接口立即返回 401，流式接口发出 `CLI_AUTH_REQUIRED` 错误帧。通过登录检查后从 stdin 读取 prompt，解析 JSONL 的结果和 usage，优先读取最终消息文件。agy 从 stdin 读取一条含 `event=user` 和 `message.content` 的 JSON 消息，关闭 stdin 后按行解析 structured_output/response 或 step_update.text_delta 与 result.usage。其 permissions.deny 应覆盖 command、read_file、write_file、read_url、execute_url、download_url、mcp、unsandboxed 的全部参数。未认证的 print 模式即使关闭 stdin 也会等待约 60 秒，遇 stderr 的 `Authentication required.` 应立即终止进程组并返回 CLI_AUTH_REQUIRED。CodeBuddy 启用 `CODEBUDDY_IS_SANDBOX=1`，正文走 stdin，系统提示词与结构化约束通过临时文件传入。Grok 解析 JSON 结果或逐行增量，其输入文件和 leader socket 随调用目录清理。

CodeBuddy 2.191.0 在 `--output-format json` 下成功时返回 JSON 数组且缺 `modelUsage`，错误时则可能以 `rc=0` 退出且 stdout 为空。适配器将非流式与流式统一为 `--output-format stream-json`（仅流式追加 `--include-partial-messages`），按 JSONL 逐行解析并防御性展开 JSON 数组，同时要求收到终态 `result` 帧以防截断流被误判成功；推理前复用本地 `auth_revision` 预检，未登录或凭据已拒收时直接返回 `CLI_AUTH_REQUIRED`。为守住 `--tools ""` 与 `--strict-mcp-config` 的零工具安全边界并避免 `--json-schema` 触发 `StructuredOutput` 4 轮无效重试，适配器不传递 `--json-schema`，而是将 `system` 与紧凑序列化后的 JSON Schema 约束合并写入调用临时目录的 `--system-prompt-file`，由后端既有 JSON 提取与 Pydantic 校验及一次修复链路完成验证；同时追加 `--no-session-persistence`，避免在 `.codebuddy/projects/` 下落盘会话历史文件。错误帧优先检查 `errors_info`：`status == 401` 或 `category == "auth"` 映射为 `CLI_AUTH_REQUIRED` 并写入 `.coranto-rejected-auth`；存在显式非 401 状态码（如 400、403、429、5xx）且无 `category == "auth"` 时固定映射为 `CLI_EXECUTION_FAILED`，避免错误文本偶含关键字误伤正常凭据；缺失 `errors_info` 时再按 `errors` 的 `401` 前缀与通用鉴权正则兜底。用量统计优先聚合 `result.modelUsage` 各模型项的 `inputTokens + cacheReadInputTokens + cacheCreationInputTokens` 与 `outputTokens`，回退读取 `result.usage` 时不再将缓存 token 重复叠加到已包含缓存的 `input_tokens` 上。CI 在断网容器内使用真实 CodeBuddy 2.191.0 对接本地模拟上游，验证未登录快速失败、非流式探针、单轮零工具结构化输出、流式跨分片脱敏、400/403/500 与 401 凭据拒收边界以及 `.codebuddy/projects/` 无落盘会话历史文件。

Grok 1.0.106 通过 `--prompt-file` 启动单轮推理。适配器设置 `GROK_SANDBOX=disabled` 和 `--sandbox disabled`，由 runner 的外层容器提供系统隔离。容器以 UID/GID 10001 运行，根文件系统只读，移除全部 capabilities，禁止提权，仅接入 `cli_runner_net`。每次调用使用独立临时目录和 leader socket，镜像无需安装 bubblewrap。

该版本会把单独的 `--tools ""` 当作默认工具集。适配器用第二个 `--tools` 将候选限制到 `todo_write`，再显式排除它和 `search_tool`、`use_tool` 两个工具入口。CI 在断网容器内启动真实 Grok，检查空凭据时执行接口返回 `401 CLI_AUTH_REQUIRED`，并在本地模拟模型端核对普通与流式请求中的工具数均为零。Grok 流式输出中，带 `timestamp_ms` 的 assistant 帧按顺序交付文本分片，流式结束帧将未缓存输入、缓存读取和缓存写入分别记为 `inputTokens`、`cacheReadTokens`、`cacheWriteTokens`。三者之和作为输入量，与 `outputTokens` 一同传入用量审计。普通结果同时提供下划线和驼峰命名的字段时，每个计数只取一次。

### 数据绑定、容量与审计

`0019` 为 `llm_providers` 增加了原生 CLI 接入。`cli_native` 通过 `cli_engine` 和 `cli_config_json` 保存引擎、并发、超时与 UTC 日调用上限，`base_url` 可为空字符串。`0020` 将所有向量配置迁至[独立向量模型服务](architecture-embedding-providers.md)。CLI 配置、凭据交接和对话测试独立于向量服务。即使没有默认对话服务，免摘要文章向量化、定时补算和语义检索也能使用全局默认向量服务。

runner 使用全局并发信号量（环境变量 `CORANTO_CLI_RUNNER_MAX_CONCURRENCY`，默认 `2`，空值、非整数或 `<= 0` 自动回退为 `2`）和每配置上限（1–8，默认 `1`），并通过 `GET /v1/capabilities` 返回当前生效的 `max_concurrency` 字段；排队等待 2 秒超时返回 `CLI_RUNNER_BUSY`（HTTP 503）。后端 `CLIRunnerClient.capabilities()` 使用单飞锁（`asyncio.Lock`）合并并发查询并提供 `runner_max_concurrency()`，管理接口 `GET /api/v1/admin/cli-runner/capabilities` 透传该上限并在未启用、离线或旧版响应下优雅返回 `null`。每次调用超时默认 180 秒，可配置 30–600 秒。Worker 总超时须覆盖所允许的调用、回收与记账时间。两档模型的 thinking/effort 映射由对应适配器完成。

Worker 侧通过 `cli_slots.py` 实现 Redis 分布式 CLI 并发门控与双轨有界退避，使 `CORANTO_WORKER_MAX_JOBS` 可安全保持默认 `16` 且不饿死 RSS 抓取、HTTP 向量化与定时报告等非 CLI 任务：

- **分布式槽位租约与只读快照**：按 Runner URL 摘要隔离命名空间（`coranto:cli:slots:global:{scope}` 与 `coranto:cli:slots:provider:{scope}:{provider_id}`），由原子 Lua 脚本维护租约 ZSET（120 秒 TTL、30 秒后台心跳续约）。获取前先按时间戳（`<= now`）回收过期租约防进程异常泄漏；续约仅在 `ZSCORE` 存在时刷新以防已释放或已过期租约复活；退出、异常或取消时在屏蔽取消作用域内立即释放。`inspect_cli_slots()` 通过纯只读 `ZCOUNT key (now +inf` 返回全局与单服务的当前有效租约数（Redis 不可用或异常时返回 `None`，不产生写副作用），供队列总览复用。Redis 短暂异常时槽位申请安全放行，由 Runner 信号量兜底限流。
- **非阻塞排队与双轨退避**：CLI 加工任务（`enrich` / `translate`）先经无锁短事务预检，再尝试获取 `min(provider_max, runner_max)` 对应的 Redis 槽位。槽位满时不阻塞协程，立即通过 `arq.Retry(defer=...)` 释放 Worker 槽位，文章保持 `pending`、不写 `JobRun` 且不触发配额预留。Redis HASH `coranto:ai:job_state:{job_id}` 独立记录两类繁忙计数与真实错误计数：
  - Worker 槽位排队（健康消化大批量任务）：抖动退避 `3/5/8/12/15/20` 秒（`0.85–1.15` 抖动），上限 `400` 次 / `7200` 秒；
  - Runner 显式返回 `CLI_RUNNER_BUSY`（如与元数据/凭据交接竞争）：在同一事务将记录恢复为 `pending`（保留 `retry_id`、不提前结束补跑批次）并删除该次未实际执行的瞬时 `running` `JobRun`（避免垃圾 `failed` `job_runs` 与后续误判 `INTERRUPTED`），抖动退避 `5/10/15/20/30` 秒，上限 `12` 次 / `600` 秒；任一轨道达上限后写入单条终态 `failed` `JobRun` 与失败记录并收敛批次，不陷入死循环。
  - 真实错误尝试次数按 `max(error_count + 1, arq_try - busy_total)` 独立计算，繁忙排队不消耗 `ENRICH_RETRIES`（共 4 次）或 `TRANSLATE_RETRIES`（共 3 次），`CLI_AUTH_REQUIRED`、`CLI_RUNNER_TIMEOUT`、`QUOTA_EXCEEDED`、`PROVIDER_CALL_LIMIT_EXCEEDED`、`INVALID_MODEL_OUTPUT` 仍在首次尝试即落终态失败。
- **翻译、报告与交互式 CLI 统一槽位协同**：
  - **全文翻译**：在原生 CLI 模式下单篇内采用 `concurrency = 1`，保证 1 个 Worker CLI 槽位严格对应 1 次 Runner 推理，多篇仍按有效并发上限并行并保留逐批落盘的断点续翻能力。
  - **手动与定时报告双层槽位调度**：`generate_report_job`、`run_scheduled_report_job` 与 `claim_report` 复用共享 `CLIRunnerClient`（保留 `capabilities` 单飞缓存）。第一层在预认领前做短事务预检并尝试非阻塞 `acquire_cli_slot`：槽位满时按有界退避（`2/3/5/5/8` 秒抖动，上限 `120` 次 / `900` 秒，`WorkerSettings` 中两项报告任务 `max_tries = 122`）通过 `arq.Retry(defer=...)` 立即释放 Worker 槽位，手动报告保持 `pending` 并写入 `preview_key` 的 `progress["queue"]` 经 SSE 即时推送、定时报告保持 `queued` 不消耗 `RUN_LEASE`；等待耗尽分别落终态 `failed (CLI_RUNNER_BUSY)` 并清理状态；抢到槽位后将首枚租约作为 `initial_lease` 移交首次 CLI 调用（提前结束或 `skipped_empty` 时立即释放）。第二层在报告执行期间（Direct / Map / Reduce）每次 `structured` / `stream_text` 调用均经可取消的 `acquire_cli_slot_waiting()` 持槽运行（首轮消费 `initial_lease`），等待与恢复阶段按 `queue -> direct` / `map` / `reduce` 规范顺序上报 SSE `progress` 防止重连回放倒置，用户取消在 `0.35` 秒内打断等待并立即释放槽位；若持槽后仍偶遇 Runner 返回 `CLI_RUNNER_BUSY`，先释放 Redis 槽位再按有界退避重抢，并严格保持流式已输出首片后不重发语义。超时方面 HTTP 报告维持 `GENERATION_TIMEOUT = 360` 秒，原生 CLI 报告按 `max(360, min(600, cli_timeout + 180))` 计算 `timeout` 与 `generation_deadline`，Worker 报告任务超时、定时租约与预览缓存 TTL 同步按 `CLI_REPORT_GENERATION_TIMEOUT = 600` 秒放宽。
  - **交互式 CLI 调用方**：管理页连通性探针（`probe_llm_provider`）、采集漂移诊断（`drift_service.diagnose`）与 AI 抓取器工作室（`scraper_studio_service.generate_or_refine`）全部复用 `request.app.state.cli_runner` 并传入 `request.app.state.redis`，仅在执行 `cli_native` 推理前经 `acquire_cli_slot_waiting()` 持槽运行（探针等待上限 `8` 秒、步长 `0.5/1.0/1.5` 秒，超时快速返回 `503 CLI_RUNNER_BUSY`；漂移诊断与抓取器工作室等待上限 `25` 秒、步长 `1.0/2.0/3.0` 秒），使后台批量任务通过 Redis 槽位感知占用走健康排队轨道而不误耗 `CLI_RUNNER_BUSY` 兜底退避。
  - **Runner 只读 `/status` 解耦与写操作互斥边界**：Runner 的凭据写与目录轮转端点（`/logout`、`/adopt-staging`、`/handoffs/{id}/resolve`、`/models`）由 `capacity.slot(..., exclusive=True)` 独占控制，采用写者优先等待在途推理与只读探测归零；只读状态接口 `GET /v1/providers/{provider_id}/status` 通过独立的 `capacity.probe()` 与推理槽位（`capacity.total` / `capacity.active`）完全解耦，在目标服务推理在途或全局并发满载期间正常返回真实状态、不占推理配额，且与 `logout`、`adopt-staging`、待决 `.handoffs`、`resolve-handoff` 和 `/models` 保持安全互斥（独占变更期间返回 `503 CLI_RUNNER_BUSY`，`sweep_stale_staging` 同步保护在途 `staged=true` 探测目录）。同时，`capacity.run_status_probe()` 按 `(staged, provider_id, engine)` 提供单飞合并（单等待者断连不中断同行请求、全部取消自动回收子进程）与独立于推理槽位的有界探测并发保护（默认上限 `4`、等待超时 `4` 秒，超限返回 `503 CLI_RUNNER_BUSY` 且绝不阻塞推理）。并发只读安全性方面，`Codex.prepare_home` 对 `config.toml` 采用只读快速路径 + 同目录临时文件（`0600`）`os.replace` 原子幂等写入，`.coranto-rejected-auth` 同样采用同目录临时文件（`0600`）`os.replace` 原子写入，避免并发读到截断文件。
- **全局加工队列可观测性与取消语义（`0021_processing_queue_cancel_states`）**：
  - `/api/v1/processing-queue/summary` 与 `/items` 直接复用 `cli_slots.inspect_cli_slots()`、`CLIRunnerClient.capabilities(ttl=60)` 与单次 Redis pipeline `HMGET coranto:ai:job_state:{job_id}`，向有文章读权限的管理员和普通成员提供脱敏的实时槽位占用、`waiting_slot` 排队态与已等待时长，无需调用管理员接口也不暴露内部地址或凭据。
  - 迁移 `0021` 将 `articles.embedding_status` 检查约束扩展支持 `'cancelled'`，并新增 4 个失败状态局部索引（`article_enrichments`、`article_translations`、`articles`、`job_runs`）。取消 `pending` 向量任务置 `'cancelled'`，Worker `_start_embedding`、`recover_ai_queue_cron` 与 `enricher.py` 均不拉起 `'cancelled'` 行，后续仍可通过队列单条重试接口恢复为 `'pending'`；取消 `pending` 摘要在删除行前先结算关联 `EnrichmentRetryBatchItem` 为 `'cancelled'`，避免批次卡在 `remaining` 或误报 `NOT_FOUND`。`downgrade()` 删除新增索引并将两处 `'cancelled'` 无损归一化为 `'skipped'`，支持安全回退至 `0020`。

调模型前按现有 `Quota.reserve` 预留预算，另按 Provider 加锁，按 UTC 日统计已用和在途调用，阻止并发超发。超出每日次数返回 429 `PROVIDER_CALL_LIMIT_EXCEEDED`。当原生 CLI 调用收到 `CLI_RUNNER_BUSY` 且尚未产生任何实际输出（流式 `output_bytes == 0`）时，后端调用 `Quota.release()`，按与 `reserve()` 一致的事务锁序删除 `LLMQuotaReservation` 与尚未执行的 `status="running"` `LLMUsageLog`，避免产生垃圾 `error` 日志、触发 12 分钟 `running` 误杀或误扣 `daily_call_limit`。其余成功、失败或流式已输出后的中断仍按 `Quota.finish()` 结算，在 `LLMUsageLog` 中记录个人/共享归属、Provider、模型/档位、任务类型、耗时、状态及 token。认证状态和连通性探针分别展示。

CLI 推理优先采用厂商通过 `usage` 返回的 Token 计数。缺少可用的 `usage` 时，后端根据请求输入和已收到的输出估算用量。两种来源共用 `prompt_tokens`（输入）、`completion_tokens`（输出）和 `total_tokens`（总量）三个字段。审计日志只保存最终计数，因此管理员通过用量 API 或管理页查看单条历史记录时，无法判断该条用量来自厂商实报还是本地估算。

## 第三阶段 · 管理员网页登录

浏览器通过同源 Admin 会话和写请求来源校验调用 `/api/v1/admin/llm-providers/{provider_id}/cli-auth`，拒绝 Bearer API Key。backend 校验 Provider 类型、会话与 Provider 的绑定，再向 runner 转发。每配置最多一个活动登录会话，全局最多四个，15 分钟到期或手动关闭时回收进程组与 PTY。

1. POST sessions 启动适配器写死的登录命令。浏览器从 events 读取 SSE 的 output、auth_prompt、status 和 heartbeat。终端仅投影识别到的登录菜单与选项，授权入口与设备码单独呈现。64 KiB 有界缓冲配合 Last-Event-ID 短时续传。反向代理沿用 HTTP，关闭该路由的缓冲、缓存与压缩，读超时覆盖会话 TTL，响应带 no-store、X-Accel-Buffering: no。
2. POST input 仅接受当前登录步骤的单行授权码、菜单输入或枚举控制键，有长度限制。agy 根据 PTY 屏幕重绘同步当前选中项，输入数字会选中对应编号，确认光标位置后提交。登录完成后即关闭交互输入，避免进入交互推理界面。关闭回显，清除输入框，对输出和错误先脱敏。日志禁止记录输入、原始认证输出和回调查询串。
3. POST callback 仅接受属于当前活动登录会话的 HTTP 环回回调。解析 URL 后仅允许 localhost、127.0.0.1、::1 和显式非特权端口，拒绝用户信息及 runner 自身端口 8095。在 Linux 上从该登录进程组的存活 PID 读取 /proc/<pid>/fd 的 socket inode，与 /proc/net/tcp、tcp6 中状态 0A 的监听项匹配，核对环回地址、地址族和端口，连接建立后核对已接受连接的对端套接字。无法确认归属即拒绝。转发前重新核对会话与监听，使用固定环回 IP 单次 GET、禁代理和跳转、限制超时，只返回状态并重新探测登录态。
4. 管理员可查看版本、认证状态、执行一次原生推理探针，或确认注销。「未登录」也允许清除本地残留凭据。凭据仅保存在对应 Provider 的持久卷中。SSE 中仅向活动管理员展示完成当前授权所必需的一次性设备码和厂商链接。

## 升级与验收顺序

先备份数据库，升级 0018 并验证默认策略、显式覆盖、手动计费与向量降级。第二阶段升级至 0020 后按需启用 CLI profile、配置内部共享 Token 和可选的全局向量服务；原纯 HTTP 部署可继续使用原默认模型。第三阶段更新 Nginx 并逐一验证授权、断线重连、注销与卷持久化。回退 CLI 模式前切回可用 HTTP 默认服务并备份 Provider 配置及凭据卷。

第一阶段自动化验证使用 PostgreSQL、Redis 和本地模型夹具。Runner 持续集成使用 stub 二进制校验 argv、隔离、取消和输出解析，登录测试使用有归属的临时监听器。真实订阅授权、运行真实推理与容器重建后复用凭据属于上线前单独验收，本矩阵记录的安装、参数和无头状态探测不能替代这些验收。

固定镜像实测：Codex 和 Grok 的设备码命令可提取授权链接与设备码；agy 的个人 OAuth 与 Cloud 项目菜单可进入授权链接；CodeBuddy 需先确认本次空目录，然后选择站点，企业站点还会提示输入服务地址。Linux 下 CodeBuddy 2.191.0 的文件凭据位于该 HOME 的 `.local/share/CodeBuddyExtension/Data/Public/auth/*.info`，同名 `.info.logged-out` 标记表示已注销。Grok 的 `GROK_SANDBOX` 仅为推理设置，登录、状态探测和注销使用原生认证子命令的默认环境。

网页登录要求两端配置相同的内部共享密钥。事件缓冲最多 500 条、64 KiB。关闭抽屉会终止会话；临时断线时浏览器自动携带事件序号续传。完成或过期后短时保留终态供浏览器读取。回调路径只返回一次 HTTP 状态码，CLI 的重定向响应不会触发第二次请求。Stub 测试覆盖四款引擎、真实 PTY、环回监听器、跨会话拒绝与注销。实机认证入口的检查使用空 HOME，真实订阅登录、付费模型推理和容器重建后的凭据复用需由持有测试账号的运维人员验证。
