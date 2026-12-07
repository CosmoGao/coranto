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
| `read:sources` | 信息源和分组读取、采集健康、漂移告警、微信公众号导入记录、抓取器版本 |
| `write:sources` | 建源和订阅变更、抓取、OPML 导入与导出、抓取器工作室、微信公众号导入、漂移处理 |
| `read:reports` | 报告列表、详情和导出、模板、计划、推送通道、运行与投递记录 |
| `write:reports` | 创建、流式生成、取消、删除和推送报告，管理模板、计划和推送通道，以及投递重试 |
| `mcp` | 原生 MCP 入口的基础权限，工具同时检查相应领域 Scope |

浏览器使用 HttpOnly 会话 Cookie 调用接口，写操作须来自允许的 Origin。请求携带 `Authorization` 时采用 Bearer 身份。密钥管理、账号偏好、退出和管理端点要求浏览器会话。密钥管理客户端可以通过浏览器会话调用以下接口。

| 方法和路径 | 请求及结果 |
| --- | --- |
| `GET /api-keys` | 返回本人的密钥数组，字段包括 `id`、`name`、`key_prefix`、`scopes`、`status`、`created_at`、`expires_at`、`last_used_at`、`last_used_ip`、`revoked_at` |
| `POST /api-keys` | `{"name":"采集脚本","scopes":["read:articles"],"expires_at":null}` → `201`，返回上述字段及仅本次出现的 `secret_key`，响应含 `Cache-Control: no-store` |
| `DELETE /api-keys/{id}` | 吊销本人指定密钥，返回 `204` |

`CORANTO_API_KEY_RATE_LIMIT_PER_MINUTE` 默认 120，按密钥独立计数，设为 0 时关闭。超限返回 `429 RATE_LIMITED` 与 `Retry-After` 秒数。语义检索、精翻和报告生成另受用户日配额限制。日配额与请求限频分别计算。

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
| 422 | `VALIDATION_ERROR`、`BASKET_EMPTY`、`BASKET_LIMIT` | 参数或选材无效，字段提示见 `error.details.fields` |
| 429 | `RATE_LIMITED`、`QUOTA_EXCEEDED`、`EMBEDDING_RATE_LIMITED` | 请求限频、用户配额或上游向量服务限频 |
| 502 / 503 | `PROVIDER_UNAVAILABLE`、`EMBEDDING_UNSUPPORTED`、`EMBEDDING_NOT_CONFIGURED`、`SERVICE_UNAVAILABLE` | 上游服务、模型配置或依赖服务异常 |

分页接口通常返回 `{"items":[],"total":0,"page":1,"page_size":20,"has_next":false}`。文章、信息源和报告归档列表的 `page_size` 取 20、50 或 100。表中的 `{id}` 等路径参数使用资源实际 UUID。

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

`POST /reports` 返回 `201`，响应含 `id`、`status`、`synthesis_strategy`（`direct` 或 `map_reduce`）和以编号为键的 `citations`。引用条目含 `article_id`、`title`、`source_name`、`original_url` 等可核验字段。`async` 由 Worker 生成，报告归档标记为 `trigger_mode=api`。如队列短暂不可用，Worker 会补投递持久化的 `pending` 报告。

异步客户端轮询 `GET /reports/{id}`，可逐步拉长间隔。`pending` 和 `streaming` 表示仍在处理，`completed` 后读取 `content_markdown` 和 `citations` 或下载 Markdown。`failed` 和 `cancelled` 是终态，可读取 `error_code` 和 `error_message`。`stream` 为默认执行方式，通过 `GET /reports/{id}/stream` 驱动成稿。

| 方法和路径 | 请求及结果 |
| --- | --- |
| `GET /report-templates`、`GET /report-templates/{id}` | 可用模板列表和详情 |
| `POST /report-templates`、`PATCH /report-templates/{id}`、`DELETE /report-templates/{id}` | 创建示例 `{"name":"每日综述","system_prompt":"你是简报编辑。","user_prompt_template":"汇总 {{article_count}} 篇材料。"}`。删除个人模板返回 `204` |
| `GET /reports?page=1&page_size=20`、`GET /reports/{id}` | 本人的概览分页或正文、引用、模板快照和用量详情 |
| `GET /reports/{id}/stream` | `write:reports`，返回 SSE，详见下文 |
| `POST /reports/{id}/cancel` | 取消报告，返回 `{"status":"cancelled"}` |
| `GET /reports/{id}/export?format=markdown` | 完成后下载 `text/markdown`，附带原文参考文献 |
| `DELETE /reports/{id}` | 删除非生成中的报告，返回 `204` |
| `GET /report-schedules`、`GET /report-schedules/{id}`、`/report-schedules/{id}/runs` | 计划、详情和运行记录 |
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
data: {"report_id":"...","synthesis_strategy":"direct","article_count":1,"citations":{"1":{"article_id":"...","title":"发布日志","original_url":"https://example.org/news"}}}

event: delta
data: {"text":"## 进展\n\n发布了首批公开数据 [1]。"}

: ping

event: done
data: {"report_id":"...","status":"completed","prompt_tokens":53,"completion_tokens":19,"invalid_citations_stripped":0}
```

`meta` 提供选材和引用。分层成稿时用 `progress` 报告 `stage`（`map` 或 `reduce`）、`message` 和适用的批次计数。按顺序拼接 `delta.text`。`done` 表示报告已归档，`error` 携带 `code` 和 `message`。已完成报告重连时会重放全文。观察异步报告时可收到心跳和终态，生成由 Worker 完成。

## MCP 客户端

支持原生 MCP 的部署使用 `https://coranto.example.com/api/v1/mcp`、Streamable HTTP 和同样的 Bearer 请求头。创建密钥时选择 `mcp` 以及客户端要调用的领域 Scope。MCP 客户端连接需部署原生 MCP 端点。协议与工具规划见 [Phase 4 技术架构](architecture-phase4.md)。
