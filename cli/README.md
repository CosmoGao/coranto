# Coranto CLI

[English](README.en.md)

使用用户级 API Key 从终端访问自部署的 Coranto，包括信息源、团队源包、文章检索、事件簇、报告生成和 Markdown 导出。需要 Python 3.12 或更新版本。以下安装命令从仓库根目录执行。

```sh
uv tool install ./cli
# 或 pip install ./cli
# 也可以直接运行
uv run --directory cli coranto --help
```

## 配置服务与 API Key

在 Coranto 的「个人设置 → API Key 与接入」创建 API Key，并为它授予相应命令所需的 Scope。

```sh
# 安全终端中输入 API Key，输入内容不会显示
coranto config set --profile work --server https://coranto.example.com
coranto --profile work config show -o json
coranto --profile work whoami -o json
coranto --profile work config clear
```

自动化任务可由密钥管理器注入 `CORANTO_API_KEY`，然后使用 `CORANTO_SERVER=https://coranto.example.com coranto whoami -o json`。如需将密钥保存到 Profile，可从标准输入传给 `config set --api-key-stdin`。示例直接使用环境变量，配置文件保留各 Profile 的独立凭据。

```sh
printf '%s\n' "$CORANTO_API_KEY" | coranto config set --api-key-stdin \
  --profile work --server https://coranto.example.com
```

命令行的 `--server`、`--profile`、`--config` 优先于对应的 `CORANTO_SERVER`、`CORANTO_PROFILE`、`CORANTO_CONFIG` 环境变量。服务地址和密钥环境变量优先于所选 Profile 中的值。默认 Profile 名为 `default`，默认路径为 `${XDG_CONFIG_HOME:-~/.config}/coranto/config.json`。在 POSIX 上，新建配置目录权限为 `0700`，配置文件原子写入且权限为 `0600`。日志与 `config show` 仅显示脱敏 API Key。Windows 下请使用个人目录的访问控制或由密钥管理器注入环境变量。

明文 HTTP 默认仅用于回环地址，例如 `http://localhost:8080`。访问其他明文 HTTP 地址须显式传 `--allow-insecure-http` 或设置 `CORANTO_ALLOW_INSECURE_HTTP=1`，CLI 会在发送时向 stderr 输出告警。

## 命令速查

用 `coranto <命令组> <子命令> --help` 查看完整参数。以下 UUID 位置使用服务返回的实际值。

| 命令 | Scope |
| --- | --- |
| `config set`、`config show`、`config clear` | 本地配置 |
| `whoami` | 任意有效 API Key |
| `sources list [--q] [--type] [--health] [--page] [--page-size]`、`sources get <id>` | `read:sources` |
| `sources fetch <id>` | `write:sources` |
| `packs list [--q] [--category] [--page] [--page-size]`、`packs get <id>` | `read:sources` |
| `packs subscribe <id> [--group-id ID \| --create-group NAME] [--source-id ID …]` | `write:sources` |
| `tags list`、`clusters list [--window 24h\|72h\|7d] [--multi-source-only]`、`clusters get <id>` | `read:articles` |
| `articles list [--source-id] [--tag-id] [--q] [--unread\|--read] [--starred] [--min-importance] [--dedupe] [--date-from] [--date-to] [--sort]`、`articles get <id> [--content]`、`articles search <query> [--mode hybrid\|keyword\|semantic] [--limit] [--source-id] [--tag-id]` | `read:articles` |
| `articles mark <id> [--read\|--unread] [--star\|--unstar] [--note]` | `write:articles` |
| `templates list`、`reports list [--page] [--page-size]`、`reports get <id>`、`reports export <id> [--out FILE.md]` | `read:reports` |
| `reports generate [--title] [--template-id] [--extra] [选材参数] [--wait\|--async] [--export FILE.md]` | `write:reports`，带 `--export` 时还需 `read:reports` |

```sh
coranto sources list --type rss
coranto packs list --q "观察" -o json
coranto packs get "$PACK_ID" -o json
coranto packs subscribe "$PACK_ID" --create-group "团队观察" -o json
coranto articles search "基础设施" --mode hybrid --limit 10 -o json
coranto reports generate --q "基础设施" --max-articles 12 \
  --extra "整理进展并标出引用" --export briefing.md -o json
coranto reports generate --extra "整理选材篮中的文章" --async -o json
coranto reports export "$REPORT_ID" --out briefing.md
```

`packs subscribe` 默认订阅包内全部可用源。重复传 `--source-id` 可选部分源。新建分组时复用同名个人分组，已有订阅保留原分组。

生成报告时，`--template-id` 或 `--extra` 至少填一项。`templates list` 返回可使用的系统、团队共享和个人模板。重复传 `--article-id` 可按顺序选材，也可用 `--q`、`--tag-id`、`--source-id`、日期和 `--dedupe` 筛选。省略选材参数时使用当前选材篮。`--wait` 为默认模式，消费 SSE 并输出成稿、引用与用量。`--async` 返回报告 ID，可用 `reports get` 查看状态，再导出已完成的报告。单独运行 `reports export` 时，省略 `--out` 会把 Markdown 输出到 stdout。在 JSON 模式下，正文放在 `content_markdown` 字段。

默认输出 `table`。`--output json`（或 `-o json`）在成功时只向 stdout 写一个 JSON 值，进度、错误和告警写入 stderr。普通 HTTP I/O 默认超时 30 秒，SSE 读取默认等待 600 秒。通过 `--timeout` 可设置最长 600 秒的超时。

| 退出码 | 含义 |
| --- | --- |
| 0 | 成功 |
| 1 | 服务、网络、流式成稿或文件错误 |
| 2 | 参数或配置错误 |
| 3 | 鉴权或权限被拒绝（401 / 403） |
| 4 | 资源不存在或不可见（404） |
| 5 | 限频或配额耗尽（429 或对应的 SSE 错误） |

完整接口与代理配置见 [Coranto API](../docs/api.md)。
