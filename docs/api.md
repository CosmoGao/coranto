# Coranto REST API v1

所有业务路径均以 `/api/v1` 开头。本文表格省略该前缀。外部脚本使用 HTTPS 和用户级 API Key。响应使用 JSON，报告流、Markdown 导出和 OPML 导出使用各自的媒体类型。

## 凭据、权限与限频

从侧栏账号区进入「个人设置 → API Key 与接入」，命名密钥、勾选所需权限并选择有效期。创建弹窗只展示一次完整密钥。将副本保存在客户端的凭据存储中，后续可在设置页查看前缀、权限、状态和最近使用记录。每位用户最多保有 20 个活跃密钥，有效期可选，最长 3650 天。吊销或停用所属账号后，下一次 API 请求将收到 `401 UNAUTHORIZED`。

```sh
CORANTO_URL=https://coranto.example.com
# 从客户端凭据存储加载 CORANTO_API_KEY。下面的固定值仅作示例。
CORANTO_API_KEY=crk_example_placeholder

curl --fail-with-body \
  -H "Authorization: Bearer $CORANTO_API_KEY" \
  "$CORANTO_URL/api/v1/auth/me"
```

身份响应包含 `id`、`username`、`display_name`、`role`、`daily_token_quota` 和 `used_today` 等账号信息。任意有效 API Key 均可调用该接口。密钥始终使用所属用户的订阅、可见性、角色和个人日 Token 配额。读写 Scope 分别授予，脚本需要读写时应勾选两项。

| Scope | 端点范围 |
| --- | --- |
| `read:articles` | `GET /articles*`、`/tags*`、`/clusters*`、`/wall/*`、`/basket` |
| `write:articles` | 状态、标签、精翻、选材篮写入和大屏布局写入 |
| `read:sources` | 信息源、团队源包和分组读取、采集健康、漂移告警、微信公众号导入记录、抓取器版本 |
| `write:sources` | 建源和订阅变更、团队源包发布与订阅、抓取、OPML 导入与导出、抓取器工作室、微信公众号导入、漂移处理 |
| `read:reports` | 报告列表、详情和导出、模板、计划、推送通道、运行与投递记录 |
| `write:reports` | 创建、流式生成、取消、删除和推送报告，发布或复制模板，管理计划和通道，以及投递重试 |
| `mcp` | 原生 MCP 入口的基础权限，工具同时检查相应领域 Scope |

浏览器使用 HttpOnly 会话 Cookie 调用接口，写操作须来自允许的 Origin。请求携带 `Authorization` 时采用 Bearer 身份。密钥管理、账号偏好、退出和管理端点要求浏览器会话。密钥管理客户端可以通过浏览器会话调用以下接口。

| 方法和路径 | 请求及结果 |
| --- | --- |
| `GET /api-keys` | 返回本人的密钥数组，字段包括 `id`、`name`、`key_prefix`、`scopes`、`status`、`created_at`、`expires_at`、`last_used_at`、`last_used_ip`、`revoked_at` |
| `POST /api-keys` | `{"name":"采集脚本","scopes":["read:articles"],"expires_at":null}` → `201`，返回上述字段及仅本次出现的 `secret_key`，响应含 `Cache-Control: no-store` |
| `DELETE /api-keys/{id}` | 吊销本人指定密钥，返回 `204` |

`CORANTO_API_KEY_RATE_LIMIT_PER_MINUTE` 默认 120，按密钥独立计数，设为 0 时关闭。超限返回 `429 RATE_LIMITED` 与 `Retry-After` 秒数。语义检索、精翻和报告生成另受用户日配额限制。日配额与请求限频分别计算。

### 飞书 OAuth 与 OIDC

以下入口供浏览器登录和绑定使用。登录流不要求已有会话，但标记为绑定或管理的操作须使用浏览器 Cookie。OAuth 端点拒绝携带 `Authorization` 头的请求。

| 方法和路径 | 行为 |
| --- | --- |
| `GET /auth/oauth/providers` | 返回已启用提供商的显示名、类型和 slug。默认返回空数组 |
| `GET /auth/oauth/{slug}/start?intent=login` | 发起授权并返回 `302`。绑定时使用 `intent=link`，可指定允许的站内 `next` |
| `GET /auth/oauth/{slug}/callback` | 校验授权响应与绑定 Cookie，返回站内 `302` |
| `GET /auth/oauth/identities`、`DELETE /auth/oauth/identities/{id}` | 管理本人的绑定。只有一个登录方式时，先设置本地密码或绑定另一身份再解绑 |
| `GET/POST /admin/oauth-providers`、`PATCH/DELETE /admin/oauth-providers/{id}`、`POST /admin/oauth-providers/{id}/test` | 管理员管理和验证提供商。环境变量托管项只读，Client Secret 只写入 |

回调地址和托管变量见 [飞书 OAuth 与通用 OIDC 配置](../README.md#飞书-oauth-与通用-oidc)。

## 统一错误响应

使用 HTTP 状态码和 `error.code` 分支处理。`X-Request-ID` 与响应体中的 `request_id` 相同，便于排查请求。

```json
{
  "error": {
    "code": "INSUFFICIENT_SCOPE",
    "message": "此 API Key 缺少所需权限。",
    "details": {},
    "request_id": "req_example"
  }
}
```

| HTTP | 常用错误码 | 含义 |
| --- | --- | --- |
| 401 | `UNAUTHORIZED` | 缺少有效身份，或密钥过期、已吊销、账号停用 |
| 403 | `INSUFFICIENT_SCOPE`、`SESSION_REQUIRED`、`CSRF_REJECTED`、`FORBIDDEN` | 对应权限、浏览器会话、请求来源或业务角色校验失败 |
| 404 | `NOT_FOUND` | 资源不存在或调用者不可见 |
| 409 | `CONFLICT`、`API_KEY_LIMIT` | 资源状态冲突，或活跃密钥已达上限 |
| 422 | `VALIDATION_ERROR`、`BASKET_EMPTY`、`BASKET_LIMIT`、`PRIVATE_SOURCE_FORBIDDEN` | 参数、选材或源包成员不合规，字段提示见 `error.details.fields` |
| 429 | `RATE_LIMITED`、`QUOTA_EXCEEDED`、`EMBEDDING_RATE_LIMITED` | 请求限频、用户配额或上游向量服务限频 |
| 502 / 503 | `PROVIDER_UNAVAILABLE`、`EMBEDDING_UNSUPPORTED`、`EMBEDDING_NOT_CONFIGURED`、`SERVICE_UNAVAILABLE` | 上游服务、模型配置或依赖服务异常 |

分页接口通常返回 `{"items":[],"total":0,"page":1,"page_size":20,"has_next":false}`。文章、信息源、源包和报告归档列表的 `page_size` 取 20、50 或 100。表中的 `{id}` 等路径参数使用资源实际 UUID。

## 文章与检索

```sh
curl --fail-with-body -G \
  -H "Authorization: Bearer $CORANTO_API_KEY" \
  --data-urlencode 'q=开源模型' \
  --data-urlencode 'mode=hybrid' \
  --data-urlencode 'limit=10' \
  "$CORANTO_URL/api/v1/articles/search"
```

`GET /articles/search` 的 `q` 为 1–500 字符，默认 `mode=hybrid`、`limit=20`、`min_similarity=0.55`。`limit` 范围 1–50，`min_similarity` 范围 0–1。模式支持 `keyword`、`semantic` 和 `hybrid`。关键词基于全文索引与标题、译文、摘要、正文子串排名。语义仅匹配当前默认模型生成的向量。混合采用倒数排名融合，`score` 用于同一次查询的排序。结果包含文章列表字段以及 `match_type`、`score` 和可空的 `semantic_similarity`。

响应示例使用无命中的混合请求降级结果。

```json
{
  "items": [],
  "mode_used": "keyword",
  "semantic_available": false,
  "fallback_reason": "EMBEDDING_NOT_CONFIGURED"
}
```

混合模式遇到向量未配置、上游异常或配额问题时，`fallback_reason` 给出错误码，`mode_used` 变为 `keyword`。显式指定 `semantic` 时收到对应的 `503`、`502` 或 `429` 错误。`semantic_available` 表示此次搜索已成功执行语义检索。显式使用 `keyword` 时其值为 `false`，`fallback_reason` 为 `null`。

文章列表、检索和筛选成稿使用同一组过滤字段。`source_id`、`tag_ids`、`exclude_tag_ids` 在查询字符串中可重复传入，在 JSON 请求体中用数组。选择 `tag_mode=and` 要求全部标签命中，默认 `or`。支持 `group_id`、`date_from`、`date_to`、`date_field`（默认 `published_at`，也可用 `fetched_at`）、`is_read`、`is_starred`、`min_importance`（1–5）、`in_basket` 和 `dedupe_clusters`。日期支持 `YYYY-MM-DD` 或带时区的 ISO 8601 时间，纯日期按 UTC 日界解释。普通筛选中的 `q` 最多 255 字符。

| 方法和路径 | 请求及结果 |
| --- | --- |
| `GET /articles?is_read=false&sort=published_desc` | 分页文章，包含来源、摘要、标签、阅读状态与聚类。排序亦可用 `fetched_desc` 或 `importance_desc` |
| `GET /articles/{id}` | 文章详情，包含 `original_url`、`content_markdown`、`enrichment` 和 `translation` |
| `GET /articles/{id}/related` | `items` 是相关报道，另有 `cluster` 和 `embedding_available` |
| `PATCH /articles/{id}/state` | `{"is_read":true,"is_starred":false,"note":"核对数据"}`，返回更新的阅读状态 |
| `POST /articles/batch-state` | `{"filters":{"is_starred":true},"is_read":true}` 或使用 `article_ids` 指定选集，返回 `{"updated":3}` |
| `PUT /articles/{id}/tags` | `{"tag_ids":[],"adopt_suggestions":["模型"]}`，返回更新的文章标签 |
| `POST /articles/{id}/translate`、`GET /articles/{id}/translation` | 触发精翻或查询任务，字段包含 `status`、`segments_json`、`completed_parts`。正在处理的触发请求返回 `202` |
| `GET /tags`、`GET /tags/{id}` | 个人标签列表或详情，含 `parent_id` 与 `article_count` |
| `POST /tags`、`PATCH /tags/{id}`、`DELETE /tags/{id}` | 传 `{"name":"模型"}` 创建或重命名，删除返回 `204` |
| `POST /tags/merge` | 传 `source_id` 和 `target_id`，返回合并后的目标标签 |
| `GET /clusters?window=72h&multi_source_only=true`、`GET /clusters/{id}` | 分页事件簇与含可见文章的聚类详情 |
| `GET /wall/feed`、`/wall/overview`、`/wall/columns`、`/wall/stream`、`/wall/trending-tags`、`/wall/clusters`、`/wall/source-health` | 大屏情报、计数和健康数据。`/wall/stream` 返回 JSON 增量列表 |
| `GET /wall/layout`、`PUT /wall/layout`、`DELETE /wall/layout` | 读取、保存或重置布局。保存示例 `{"presentation":{},"widgets":[{"id":"summary","type":"overview","span":"full","config":{}}]}` |
| `GET /basket`、`POST /basket/items`、`POST /basket/items/batch` | 读取或选材，传 `article_id` 或 `article_ids`，返回 `{items,limit}` |
| `DELETE /basket/items/{article_id}`、`DELETE /basket` | 移除或清空选材，返回更新的选材篮 |

## 信息源与订阅

| 方法和路径 | 请求及结果 |
| --- | --- |
| `GET /sources?source_type=rss&page=1`、`GET /sources/{id}` | 本人订阅的信息源，详情附 `job_runs`。`subscription.id` 用于更新或取消订阅 |
| `GET /sources/{id}/articles`、`GET /sources/{id}/health` | 文章预览分页或采集健康详情 |
| `GET /sources/search-providers`、`GET /sources/wechat-bridges` | 可选 Provider 或桥接列表，凭据为只写字段 |
| `POST /sources/discover` | `{"url":"https://example.org/news"}`，返回 `candidates` |
| `POST /sources` | `{"source_type":"rss","title":"发布日志","feed_url":"https://example.org/feed.xml"}`，返回信息源及本人的 `subscription` |
| `PATCH /sources/{id}`、`POST /sources/{id}/fetch` | 传 `{"paused":true}` 暂停采集，手动抓取返回 `202` 和 `job_id` |
| `POST /sources/opml/import`、`GET /sources/opml/export` | 以 multipart 的 `file` 字段导入，返回订阅统计。导出返回 XML |
| `GET /subscription-groups`、`GET /subscription-groups/{id}` | 本人分组列表或详情 |
| `POST /subscription-groups`、`PATCH /subscription-groups/{id}`、`DELETE /subscription-groups/{id}` | 传 `{"name":"跟踪"}` 创建或重命名，删除返回 `204` |
| `PATCH /subscriptions/{id}`、`DELETE /subscriptions/{id}` | 传 `{"is_muted":true}` 更新订阅，取消订阅返回 `204` |
| `GET /drift-alerts` | 本人可见的漂移告警分页 |
| `POST /sources/{id}/drift/diagnose`、`/drift/apply`、`/drift/dismiss` | 对该源当前告警执行诊断、应用建议或忽略，应用建议时传 `alert_id` |
| `GET /sources/studio/capabilities`、`GET /sources/studio/sessions/{id}` | 工作室能力与本人会话 |
| `POST /sources/studio/sessions` | 传 `{"url":"https://example.org/news","requirement":"收集新闻标题"}` 启动工作室会话 |
| `POST /sources/studio/sessions/{id}/probe-sandbox`、`/generate`、`/refine`、`/preview`、`/save` | 探测、生成、细化、预览和保存抓取器。细化可传 `{"instruction":"保留原文链接"}`，保存可传 `{"title":"新闻","visibility":"shared"}` |
| `GET /sources/{id}/extractor-specs`、`POST /sources/{id}/extractor-specs/{version}/rollback` | 查看抓取器版本或回退 |
| `POST /wechat/import-article` | 传真实的微信文章分享地址 `{"url":"https://mp.weixin.qq.com/s/ARTICLE_ID"}`。返回 `202`，重复导入返回 `200`。`/wechat/import` 同样可用 |
| `GET /wechat/imports`、`GET /wechat/imports/{job_id}` | 查询本人导入列表或指定任务的 `status` |

### 团队共享源包

| 方法和路径 | Scope | 请求及结果 |
| --- | --- | --- |
| `GET /source-packs` | `read:sources` | 支持按名称或说明搜索 `q`、精确匹配 `category` 及分页。官方推荐置顶，其次按更新时间倒序 |
| `GET /source-packs/{id}` | `read:sources` | 返回包信息与当前可用的公开源，成员源包含 `id`、`title`、`source_type`、公开链接、`health_status`、`note` 和调用者的 `already_subscribed` |
| `POST /source-packs` | `write:sources` | 传 `name`、`source_ids`，可附 `description`、`category`、`notes`。成功返回 `201` 与详情 |
| `PATCH /source-packs/{id}`、`DELETE /source-packs/{id}` | `write:sources` | 作者或管理员更新、删除。删除返回 `204`，已添加的订阅保留 |
| `POST /source-packs/{id}/subscribe` | `write:sources` | 传 `{}` 订阅全部可用源。可传 `source_ids` 选定部分源，或传 `group_id` / `create_group_name` 分组，两种分组参数互斥 |

列表返回 `source_count`、`created_by_user_id`、`owner_display_name`、`can_edit` 与 `is_official`。管理员可以设定 `is_official`。写入的 `source_ids` 为 1–50 个 UUID，须为提交者当前已订阅的、无归属无凭据的有效公开源。任一源不符合条件时整个提交返回 `422 PRIVATE_SOURCE_FORBIDDEN`。可用 `GET /sources?pack_eligible=true` 查看本人能加入源包的订阅。`notes` 是以提交的源 ID 为键的推荐说明，每条最多 255 字。PATCH 省略 `source_ids` 时仅更新元数据。

订阅响应为 `{"subscribed":2,"existing":1,"skipped":0,"group_id":null}`。同名分组按当前用户创建或复用，已有订阅保留原来的分组和偏好。失效源从列表计数和详情剔除。订阅时，无法使用的项目或传入的非包成员计为 `skipped`。响应使用 `Cache-Control: no-store`。

## 模板、报告与推送

报告至少需要模板 `template_id` 或临时要求 `extra_instructions`。可传 `filters` 直接选材，或传 `article_ids` 保留自定义文章顺序。两项都省略时使用当前选材篮。筛选选材按重要度、发布时间、入库时间、文章 ID 排序，最多取 `max_articles` 篇（1–200，默认 30），同时受 `CORANTO_BASKET_LIMIT` 约束。既有 `filter_snapshot` 可用于保存手动选材上下文，筛选成稿会保存实际使用的 `filters`。`clear_basket_after=true` 在成功后清理已选且在篮中的条目。

```sh
curl --fail-with-body -X POST \
  -H "Authorization: Bearer $CORANTO_API_KEY" \
  -H 'Content-Type: application/json' \
  --data '{
    "title": "开源模型观察",
    "extra_instructions": "按模型和发布时间整理进展",
    "filters": {"q": "开源", "min_importance": 3, "dedupe_clusters": true},
    "max_articles": 15,
    "execution_mode": "async"
  }' \
  "$CORANTO_URL/api/v1/reports"
```

`POST /reports` 返回 `201`，响应含 `id`、`status`、`generation_attempt`（初始为 1）、`synthesis_strategy`（`direct` 或 `map_reduce`）和以编号为键的 `citations`。引用条目含 `article_id`、`title`、`source_name`、`original_url` 等可核验字段。默认的 `stream` 和显式的 `async` 都由 Worker 成稿，后者的归档标记为 `trigger_mode=api`。如队列短暂不可用，Worker 会补投递持久化的 `pending` 报告。

客户端可通过 `GET /reports/{id}/stream` 订阅进度，或轮询 `GET /reports/{id}`。`pending` 和 `streaming` 表示仍在处理，`completed` 后可读取 `content_markdown` 和 `citations` 或下载 Markdown。`failed` 和 `cancelled` 的详情包含 `error_code` 和 `error_message`，可按当前 `generation_attempt` 发起新一轮生成。

| 方法和路径 | 请求及结果 |
| --- | --- |
| `GET /report-templates`、`GET /report-templates/{id}` | 系统模板、团队共享模板和调用者的私有模板 |
| `POST /report-templates`、`PATCH /report-templates/{id}`、`DELETE /report-templates/{id}` | 创建示例 `{"name":"每日综述","system_prompt":"你是简报编辑。","user_prompt_template":"汇总 {{article_count}} 篇材料。","visibility":"shared"}`。省略可见性时新模板默认为私有。删除返回 `204` |
| `POST /report-templates/{id}/fork` | 使用 `write:reports` 将系统或共享模板派生为调用者的私有模板，返回 `201` |
| `GET /reports?page=1&page_size=20`、`GET /reports/{id}` | 本人的概览分页或正文、引用、模板快照和用量详情 |
| `GET /reports/{id}/stream` | `write:reports`，返回 SSE，详见下文 |
| `POST /reports/{id}/cancel?generation_attempt=1` | 使用 `write:reports` 取消本轮，返回 `{"status":"cancelled"}`。查询参数缺省时指第一轮 |
| `POST /reports/{id}/retry` | 使用 `write:reports` 为本人的失败或已取消报告重试，传 `{"generation_attempt":1}` 指明待重试的轮次。成功返回 `202`、相同报告 ID 和新的 `generation_attempt`。状态或轮次过期返回 `409`，个人配额不足返回 `429` |
| `GET /reports/{id}/export?format=markdown` | 完成后下载 `text/markdown`，附带原文参考文献 |
| `DELETE /reports/{id}` | 删除非生成中的报告，返回 `204` |
| `GET /report-schedules`、`GET /report-schedules/{id}`、`GET /report-schedules/{id}/runs` | 计划、详情和运行记录 |
| `POST /report-schedules`、`PATCH /report-schedules/{id}`、`DELETE /report-schedules/{id}` | 创建示例 `{"name":"早报","schedule_type":"daily","schedule_config":{"hour":8},"extra_instructions":"整理今日要点"}`。删除返回 `204` |
| `POST /report-schedules/{id}/run-now` | 试跑，返回 `202` 和运行对象 |
| `GET /notification-channels`、`GET /notification-channels/{id}` | 推送通道列表和详情，包含脱敏的 `target_hint` |
| `POST /notification-channels`、`PATCH /notification-channels/{id}`、`DELETE /notification-channels/{id}` | 创建示例 `{"name":"团队推送","channel_type":"generic_webhook","credentials":{"webhook_url":"https://example.org/hooks/coranto"}}`。删除返回 `204` |
| `POST /notification-channels/{id}/test` | 测试推送，成功返回 `{"status":"succeeded","http_status":200}` |
| `POST /reports/{id}/deliver`、`GET /reports/{id}/deliveries` | 传 `channel_ids` 发起推送，返回 `202` 及投递数组。查询返回该报告的投递分页 |
| `GET /report-deliveries?status=failed`、`POST /report-deliveries/{id}/retry` | 分页查询本人的投递，重试返回 `202` 和更新的投递记录 |

### SSE 事件

用 `curl --no-buffer` 或支持自定义 `Authorization` 请求头的流客户端读取 `GET /reports/{id}/stream`。响应类型为 `text/event-stream`，事件数据均为 JSON，按空行分隔。

```text
event: meta
data: {"report_id":"...","generation_attempt":1,"status":"streaming","synthesis_strategy":"direct","article_count":1,"citations":{"1":{"article_id":"...","title":"发布日志","original_url":"https://example.org/news"}}}

event: delta
data: {"text":"## 进展\n\n发布了首批公开数据 [1]。"}

: ping

event: done
data: {"report_id":"...","generation_attempt":1,"status":"completed","prompt_tokens":53,"completion_tokens":19,"invalid_citations_stripped":0,"content_markdown":"## 进展\n\n发布了首批公开数据 [1]。"}
```

`meta` 提供生成轮次、状态和引用。分层成稿时，`progress` 报告 `stage`（`map` 或 `reduce`）、`message` 和适用的批次计数。每次连接从头接收当前可用的预览，在该连接内按顺序拼接 `delta.text`。`done.content_markdown` 提供已归档的完整正文，可替换预览。`error` 携带 `code` 和 `message`。连接期间可收到 SSE 注释心跳，断开连接后 Worker 会继续成稿。

## 原生 MCP 接入

在 MCP 客户端中选择 **Streamable HTTP**，将地址设为 `https://coranto.example.com/api/v1/mcp`。通过客户端的凭据存储为每次请求添加 `Authorization: Bearer <API Key>`。创建密钥时选择 `mcp` 和所需的领域 Scope。浏览器发来的 `Origin` 必须精确匹配 `CORANTO_ALLOWED_ORIGINS` 中的允许来源。鉴权仅使用 Bearer API Key，吊销密钥或停用所属用户后，下一次请求即返回 `401`。

```sh
curl --no-buffer --fail-with-body \
  -H "Authorization: Bearer $CORANTO_API_KEY" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"coranto-example","version":"1"}}}' \
  'https://coranto.example.com/api/v1/mcp'
```

`POST` 接受单条 JSON-RPC 2.0 消息，通过 `Accept` 协商 JSON 或 SSE。浏览器和脚本可同时声明两种类型，等权时优先 SSE。初始化响应中的 `protocolVersion` 应作为后续请求的 `MCP-Protocol-Version`。通知返回 `202`，带 `Accept: text/event-stream` 的 `GET` 可打开独立 SSE 连接，`DELETE` 返回 `204`。服务采用无状态传输，报告等调用结果沿原 POST 返回，无会话 ID 或事件续传游标。协议细节见 [MCP Streamable HTTP 规范](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)。

缺少 `mcp` 或领域 Scope 返回 HTTP `403 INSUFFICIENT_SCOPE`，非法来源返回 `403 ORIGIN_REJECTED`。工具调用的业务错误通过 `isError` 与 `structuredContent.error.code` 返回。不可见资源与不存在资源均为 `NOT_FOUND`，资源读取错误在 JSON-RPC 的 `error.data.code` 中返回。语义搜索与报告生成使用所属用户的日 Token 配额和现有检索、筛选与成稿逻辑。

### Tools

| Tool | 领域 Scope | 参数与返回 |
| --- | --- | --- |
| `search_articles` | `read:articles` | `q`、`mode`（默认 `hybrid`）、文章筛选、`limit`（1–30，默认 10），返回检索结果及降级原因 |
| `list_articles` | `read:articles` | 文章筛选、`sort`、`page`、`page_size`，返回文章分页及聚类摘要 |
| `get_article` | `read:articles` | `article_id`、`include_content`（默认开启）、`max_content_chars`（1000–64000，默认 16000）、`include_translation`（默认关闭），含摘要要点和截断标记 |
| `list_sources` | `read:sources` | `q`、`source_type`、`health_status`、分页，返回本人订阅的名称、类型、状态和文章计数 |
| `list_tags` | `read:articles` | 返回个人标签树与文章计数 |
| `list_clusters` | `read:articles` | `window`（`24h`、`72h`、`7d`，默认 `72h`）、`multi_source_only`（默认开启）、分页 |
| `get_cluster` | `read:articles` | `cluster_id`，返回事件簇及其可见成员 |
| `list_reports` | `read:reports` | 返回本人报告归档分页 |
| `get_report` | `read:reports` | `report_id`、`format`（默认 `structured`），也可用 `markdown` 导出已完成报告 |
| `list_report_templates` | `read:reports` | 返回系统、团队共享和当前用户的私有模板 |
| `generate_report` | `write:reports` | 支持 `title`、`template_id`、`extra_instructions`、`article_ids` 或 `filters`、`max_articles`（默认 20）、`wait` |

文章筛选的 `source_id` 支持单个 UUID 或 UUID 数组，`tag_ids` 使用数组。分页参数默认 `page=1`、`page_size=20`，MCP 支持每页 1–100 条。报告 `wait=true` 为默认值，返回完整正文和可核验的 `[n]` 引用。传 `wait=false` 将任务提交给 Worker，立即返回 `report_id` 与状态，可用 `get_report` 或 REST 查询后续状态。

### Resources

| URI 或模板 | 领域 Scope | 内容类型 |
| --- | --- | --- |
| `coranto://sources` | `read:sources` | 订阅信息源首页，`application/json` |
| `coranto://tags` | `read:articles` | 个人标签树，`application/json` |
| `coranto://clusters/recent` | `read:articles` | 近 72 小时多源事件簇，`application/json` |
| `coranto://reports/recent` | `read:reports` | 最近 20 份报告摘要，`application/json` |
| `coranto://articles/{article_id}` | `read:articles` | 可见文章的标题、来源、摘要与正文，`text/markdown` |
| `coranto://reports/{report_id}` | `read:reports` | 已完成报告与参考文献，`text/markdown` |

### Zoraxy 与 Nginx 流式反代

内置 Nginx 已为 `/api/v1/mcp` 配置专用 HTTP/1.1 代理。若前方还有 Zoraxy 或 Nginx，请对 `/api/v1/mcp` 和 `/api/v1/reports/*/stream` 关闭响应缓冲、缓存和压缩，并将流式读写超时设为至少 600 秒。MCP 的请求缓冲也应关闭。保留请求的 `Host`、`X-Forwarded-*`、`Authorization`、`Origin`、`Mcp-Session-Id`、`MCP-Protocol-Version`、`Last-Event-ID`，响应侧透传 `X-Accel-Buffering`、`Mcp-Session-Id`、`MCP-Protocol-Version`。Nginx 的 MCP location 继承 server 级 `proxy_set_header`。如需在 location 中额外设置请求头，应同时声明原有的全部 server 级请求头。

## CLI 速查

在仓库根目录执行 `uv tool install ./cli`。交互配置用 `coranto config set --server https://coranto.example.com`，自动化可由密钥管理器注入 `CORANTO_SERVER` 与 `CORANTO_API_KEY`。

```sh
coranto whoami -o json
coranto articles search "基础设施" --mode hybrid -o json
coranto reports generate --q "基础设施" --extra "按原文引用整理" --export briefing.md
coranto packs list --q "观察" -o json
coranto packs subscribe "$PACK_ID" --create-group "团队观测" -o json
```

完整命令、权限、配置及退出码见 [中文 CLI 手册](../cli/README.md) 和 [英文 CLI 手册](../cli/README.en.md)。

## 入库摘要与 CLI 模型服务

以下路径相对于 `/api/v1`。管理员以 `GET/PATCH /admin/system-settings` 读取或更新布尔字段 `auto_enrich_enabled`（仅负责全局自动摘要开关，与共享配额完全隔离）。源的 `auto_enrich_mode` 支持 `inherit`、`enabled`、`disabled`，源视图返回 `effective_auto_enrich`。有文章写权限且可见该文章的用户可发起 `POST /articles/{id}/enrichment`。排队或正在执行返回 202，已有结果返回 200，个人配额或限流返回 429。

## 共享加工日配额

下列路径相对于 `/api/v1`，仅允许管理员浏览器会话（未登录返回 `401 UNAUTHORIZED`，普通成员返回 `403 FORBIDDEN`，API Key 返回 `403 SESSION_REQUIRED`）。写请求须通过 `Origin` 校验（失败返回 `403 CSRF_REJECTED`），全部响应携带 `Cache-Control: no-store`。数据库保存的配置优先于部署环境变量 `CORANTO_SHARED_DAILY_TOKEN_QUOTA`，在后端与 Worker 间免重启实时生效；切日口径遵循实例「配额与审计时区」，架构细节见 [共享加工日配额架构说明](architecture-shared-quota.md) 与 [实例级配额与审计时区架构说明](architecture-quota-timezone.md)。

| 方法与路径 | 行为 |
| --- | --- |
| `GET /admin/shared-quota` | 返回当前生效共享日配额视图（`mode`、`daily_token_quota`、`used_today`、`usage_date`、`timezone`、`usage_date_utc`（deprecated）、`source`、`env_default_mode`、`env_default_quota`、`updated_at`、`updated_by`）。若最近操作人账号已被删除，`updated_by` 回退为 `null`。 |
| `PUT /admin/shared-quota` | 更新共享日配额覆盖配置（`extra="forbid"`），返回更新后的 `SharedQuotaView`。 |
| `DELETE /admin/shared-quota` | 幂等清除数据库覆盖配置，立即回退至环境变量 `CORANTO_SHARED_DAILY_TOKEN_QUOTA` 默认语义与数值，返回 HTTP 200 及更新后的 `SharedQuotaView`。 |

`PUT /admin/shared-quota` 请求体与跨字段校验规则（违例统一返回 `422 VALIDATION_ERROR`，并在 `error.details.fields.daily_token_quota` 返回明确提示；布尔值、字符串、小数、负数、超 `2^53 - 1`、未知模式或多余字段均返回 `422`）：

- **按日限额**：`{"mode": "limited", "daily_token_quota": 2000000}`，`daily_token_quota` 必填且须为 `1 <= N <= 9007199254740991` 的严格整数（传 `0` 或 `null` 返回 `422`）。
- **不限**：`{"mode": "unlimited", "daily_token_quota": null}`（可省略 `daily_token_quota`；传入 `0` 或任意整数返回 `422`）。不限模式下仍正常写入 `llm_usage_logs`，且原生 CLI 服务的 `daily_call_limit` 限制继续生效。
- **暂停共享加工（0）**：`{"mode": "disabled", "daily_token_quota": 0}`（`daily_token_quota` 仅接受 `null` 或 `0`；传入正整数返回 `422`）。暂停后，新的 `system_shared` 调用拦截并返回 HTTP `429 QUOTA_EXCEEDED`（提示「共享加工已暂停（当前共享日限额为 0），请联系管理员调整后再试。」）；按日限额已耗尽时仍返回 HTTP `429 QUOTA_EXCEEDED`（提示「今日共享加工 Token 预算已用尽。」）。

> 字段过渡说明：`usage_date`（当前生效实例时区自然日 `YYYY-MM-DD`，与 `used_today` 严格对齐）与 `timezone` 为规范主字段；`usage_date_utc` 标注为 **deprecated**，短期保留并返回真实 UTC 自然日以维持语义一致与向后兼容，新调用方应使用 `usage_date` 与 `timezone`。

响应示例（`GET /api/v1/admin/shared-quota`）：

```json
{
  "mode": "limited",
  "daily_token_quota": 2000000,
  "used_today": 12450,
  "usage_date": "2026-12-16",
  "timezone": "Asia/Shanghai",
  "usage_date_utc": "2026-12-15",
  "source": "environment",
  "env_default_mode": "limited",
  "env_default_quota": 2000000,
  "updated_at": null,
  "updated_by": null
}
```

## 配额与审计时区

下列路径相对于 `/api/v1`，权限与安全边界与 `/admin/shared-quota` 一致（仅限管理员浏览器会话：未登录 `401 UNAUTHORIZED`、普通成员 `403 FORBIDDEN`、API Key `403 SESSION_REQUIRED`；写请求校验 `Origin`，失败返回 `403 CSRF_REJECTED`；全部响应携带 `Cache-Control: no-store`）。解析优先级为「页面数据库配置 > `CORANTO_QUOTA_TIMEZONE` > `TZ` > `Asia/Shanghai`」，修改后在后端与 Worker 间免重启实时生效，架构细节见 [实例级配额与审计时区架构说明](architecture-quota-timezone.md)。

| 方法与路径 | 行为 |
| --- | --- |
| `GET /admin/quota-timezone` | 返回当前生效实例时区视图（`timezone`、`usage_date`、`utc_offset`、`source`、`env_default_timezone`、`updated_at`、`updated_by`）。若操作人账号已删除，`updated_by` 回退为 `null`。 |
| `PUT /admin/quota-timezone` | 更新数据库时区覆盖配置（请求体 `{"timezone": "<IANA>"}`，`extra="forbid"`，严格字符串且上限 64 字符），先后执行 Python `zoneinfo` 严格标准 IANA 校验与 PostgreSQL `pg_timezone_names` 校验，非法值返回 `422 VALIDATION_ERROR`（并在 `error.details.fields.timezone` 返回中文提示），成功返回更新后的 `QuotaTimezoneView`。 |
| `DELETE /admin/quota-timezone` | 幂等清除数据库覆盖配置，立即回退至环境变量默认时区（`CORANTO_QUOTA_TIMEZONE` > `TZ` > `Asia/Shanghai`），返回 HTTP 200 及更新后的 `QuotaTimezoneView`。 |

响应示例（`GET /api/v1/admin/quota-timezone`）：

```json
{
  "timezone": "Asia/Shanghai",
  "usage_date": "2026-12-16",
  "utc_offset": "+08:00",
  "source": "environment",
  "env_default_timezone": "Asia/Shanghai",
  "updated_at": null,
  "updated_by": null
}
```

### Token 用量审计查询

`GET /admin/llm-usage`（仅管理员浏览器会话，`Cache-Control: no-store`）支持 `user_id`、`billed_scope`、`task_type`、`model_tier`、`date_from`、`date_to`（`YYYY-MM-DD`）、`page`、`page_size`（`20`/`50`/`100`）：

- `date_from` / `date_to` 统一按当前生效实例时区的 DST 安全自然日半开区间 `[start_utc, end_utc)` 过滤，起止逆序返回 `422 VALIDATION_ERROR`（「开始日期须早于或等于结束日期。」）。
- `groups[].day` 按 `timezone(<effective_tz>, created_at)::date` 分组输出 `YYYY-MM-DD`，与日配额 `used_today` 100% 一致；响应体向后兼容返回 `timezone`（当前生效 IANA 时区）与 `usage_date`（当前实例自然日 `YYYY-MM-DD`）。

在 `POST /admin/llm-providers` 或对应 PATCH 中指定 `provider_type=cli_native`、`cli_engine`、轻量/推理模型及可选 `cli_config`（`max_concurrency`、`timeout_seconds`、`daily_call_limit`）。引擎标识为 `codex`、`agy`、`codebuddy`、`grok_build`。`GET /admin/cli-runner/capabilities` 返回 `enabled`、`healthy`、`max_concurrency`（当前生效的 Runner 全局并发上限，未启用、离线或旧版 Runner 为 `null`）与 `engines`（各引擎安装状态和版本），离线或异常时另返回错误码 `code`。`POST /admin/llm-providers/{id}/test` 仅测试对话模型，成功返回 `ok` 和 `latency_ms`；原生 CLI 遇 `503 CLI_RUNNER_BUSY` 时快速失败且不写入错误用量日志、不扣减 `daily_call_limit`。从 `0020` 起，对话服务的创建、更新和视图移除向量模型与绑定字段。旧客户端需改用下方独立接口。

`DELETE /admin/llm-providers/{id}` 删除原生 CLI 服务时返回 204。向同一路径发送 PATCH 可将服务改为 HTTP，成功返回 200。两项操作都会先按原 CLI 引擎终止登录会话、清除本地凭据，并保留历史用量。Runner 不可用或清理未获确认时返回错误，原 CLI 配置保留，恢复后可重试同一请求。清理期间可独立删除其他 HTTP 服务。

网页登录路径前缀为 `/admin/llm-providers/{provider_id}/cli-auth`。仅允许管理员浏览器会话，写请求须通过来源检查，带 Authorization 头返回 403。响应使用 `Cache-Control: no-store`。

| 方法与路径 | 请求与响应 |
| --- | --- |
| GET /status | 返回 installed、version、authenticated；只读探测与推理执行槽位解耦，不受推理满载阻塞，仅在凭据注销、目录交接、模型目录独占刷新或独立探测并发超限时返回 `503 CLI_RUNNER_BUSY` |
| POST /sessions | JSON 对象，可选 mode；默认依引擎选择 device、authorization_code 或 callback，Grok 可选 oauth。201 返回 session_id、provider_id、engine、mode、status、expires_at |
| GET /sessions/{id}/events | SSE 事件 output、auth_prompt、status、heartbeat，断线携带 Last-Event-ID 续传。终态 authenticated、failed、expired、closed |
| POST /sessions/{id}/input | 单个 text 或 key。当前登录步骤接受单行文本或 enter、up、down、tab、escape、ctrl_c |
| POST /sessions/{id}/callback | JSON 字段 callback_url；仅回递给当前会话持有的环回监听器。返回 ok 和 status_code，校验失败返回 400 CALLBACK_PORT_NOT_OWNED |
| DELETE /sessions/{id} | 终止进程组、回收会话 |
| POST /logout | 清除该配置的本地凭据、记录时间并返回刷新后的状态 |

## 独立向量模型服务

下列路径相对于 `/api/v1`，仅限管理员浏览器会话。写请求须通过 Origin 校验。

| 方法与路径 | 行为 |
|---|---|
| `GET /admin/embedding-providers` | 列出服务，默认项优先，其余按名称排序 |
| `GET /admin/embedding-providers/presets` | 返回 `id`、`name`、`base_url` 预设数组，含自定义项 |
| `POST /admin/embedding-providers/models` | 接受 `base_url`、可选 `api_key` 和已保存向量服务的 `provider_id`，返回 `{"models": [...]}` |
| `POST /admin/embedding-providers` | 创建并返回服务视图，状态码 201 |
| `GET /admin/embedding-providers/{id}` | 返回单个服务视图 |
| `PATCH /admin/embedding-providers/{id}` | 更新指定字段，返回服务视图 |
| `DELETE /admin/embedding-providers/{id}` | 删除服务并返回 204，历史用量与文章向量保留 |
| `POST /admin/embedding-providers/{id}/test` | 仅调用该服务的向量接口，按当前管理员的日配额计费 |

创建请求示例可直接使用手填的模型 ID。

```json
{
  "name": "检索向量",
  "base_url": "https://openrouter.ai/api/v1",
  "embedding_model": "openai/text-embedding-3-small",
  "is_enabled": true,
  "is_default": false
}
```

必填 `name`、`base_url`、`embedding_model`。默认启用，默认不设为全局默认。名称冲突返回 409。停用时自动取消默认，停用服务不能设为默认。可选的 `api_key` 只写，视图另含 `id`、`credential_configured`、`credential_updated_at` 和 `updated_at`。PATCH 省略 Key 时保留原值，`clear_credentials=true` 与新 Key 互斥。改址时须更换或清空凭据。目录发现优先使用 `/embeddings/models`，必要时回退 `/models` 并优先显示向量候选。地址不同不能复用已保存的 Key。

向量测试返回 `ok`、`status`、`latency_ms`、可空的 `dimensions` 和 `message`。状态包括 `ok`、`unsupported`、`dimension_mismatch`、`auth_failed`、`rate_limited` 和 `error`。成功时维度为 1536，维度不符时返回实测值。个人配额拦截返回 HTTP 429 和 `QUOTA_EXCEEDED`。

`GET /admin/llm-usage?task_type=embed&model_tier=embedding` 可同时查询新旧用量。明细增加可空的 `embedding_provider_id`，旧记录保留原 `provider_id`，聚合与日配额口径不变。详见[向量服务架构及迁移](architecture-embedding-providers.md)。

## 全局加工队列 API

以下路径相对于 `/api/v1`，全部附带 `Cache-Control: no-store`。只读查询与预览需要 `read:articles`，重试与取消变更需要 `write:articles`（浏览器会话均具备读写权限）。

**可见性与权限隔离**：
- 管理员可见全站共享文章（`Article.visibility = 'shared'` 且 `Source.visibility = 'shared'` 且未删除，覆盖全部目标语言）及本人私有文章，**绝不暴露**任何其他成员的私有源、私有文章或私有任务。
- 普通成员严格限定在本人有效订阅的共享源与本人私有源，且摘要/翻译限定在本人偏好语言或本人发起的任务。
- 所有响应均不返回其他用户的 `user_id`、`requested_by_user_id` 或账号名；仅 `status = "failed"` 返回脱敏 `error_code` / `error_message`，`pending` / `waiting_slot` / `processing` 恒为 `null`。

| 方法与路径 | 权限 Scope | 行为 |
| --- | --- | --- |
| `GET /processing-queue/summary` | `read:articles` | 返回可见范围任务计数（`pending`、`waiting_slot`、`processing`、`failed`、`active` 及按类型统计）、`can_write` 与脱敏运行时并发态（原生 CLI 返回实时槽位占用与全局/生效上限；HTTP、未配置或 Runner 不可达时优雅降级） |
| `GET /processing-queue/items` | `read:articles` | 支持 `task_type`（`enrich`/`translate`/`embed`）、`status`（`all`/`active`/`pending`/`processing`/`failed`）、`page`、`page_size`（`20`/`50`/`100`）；按 `processing` → `pending` FIFO → `failed` 最新优先排序，标注 `queue_state`（`queued`/`waiting_slot`/`waiting_enrichment`/`processing`/`failed`）、`waiting_since`、`defer_count`、`article_accessible`、`billed_scope`、`retry_billed_scope`、`failure_version`、`can_retry`、`can_cancel` 与 `action_hint` |
| `GET /processing-queue/batches` | `read:articles` | 返回当前用户最近的摘要补跑批次（`limit` 1–20，默认 10），含 `queued`/`remaining`/`succeeded`/`failed`/`skipped`/`cancelled` 汇总与逐篇明细 |
| `POST /processing-queue/retry` | `write:articles` | 状态码 `202`；单条或勾选批量重试（上限 100 项），含摘要重试时按语言创建 `EnrichmentRetryBatch`，向量化支持重试 `failed` 与 `cancelled` 状态 |
| `POST /processing-queue/retry-failed/preview` | `read:articles` | 按可选 `task_type` 预估全部有权操作的失败任务，返回 `total_failed`、`eligible`、`capped_limit`（500）、`truncated`、`user_billed`、`shared_billed`、`skipped_permission`、`skipped_unavailable` 与 `by_type` 拆分 |
| `POST /processing-queue/retry-failed` | `write:articles` | 状态码 `202`；按可选 `task_type` 一键重排全部有权操作的失败任务（单次上限 500 项，超出置 `truncated=true`；按用户限频每分钟 5 次，超限返回 `429 RATE_LIMITED`） |
| `POST /processing-queue/cancel` | `write:articles` | 状态码 `200`；单条或批量取消 `pending` 任务（上限 100 项）。`processing` 返回 `skipped`（`TASK_PROCESSING`，不强行中止）；取消 `pending` 摘要会先结算关联批次项为 `cancelled`（`TASK_CANCELLED`），取消 `pending` 向量化置 `embedding_status = 'cancelled'` 防止被定时恢复重新入队 |
