# 共享加工日配额动态配置

管理员可在系统管理「用户与日配额」（`/admin`）顶部的「共享加工日配额」卡片查看当前实例时区当日共享加工用量并动态调整日限额，也可在「Token 用量审计」（`/admin?tab=llm-usage`）筛选 `计费归属 = 共享加工` 时查看只读状态并一键跳转回配额卡片。配额与审计切日时区由同页的「配额与审计时区」统一控制，详见 [实例级配额与审计时区架构说明](architecture-quota-timezone.md)。

## 零迁移持久化（维持 `0021_processing_queue_cancel_states`）

- 直接复用 `system_settings` 表（`backend/app/models/providers.py`），**不新增 Alembic 迁移**，数据库版本保持 `0021_processing_queue_cancel_states`，支持零迁移升级与回退。
- 使用独立配置键 `SHARED_QUOTA_KEY = "shared_daily_token_quota"`，与全局自动摘要开关 `ai_enrichment` 及原生 CLI 交接回执 `cli_handoff:*` 完全隔离；既有 `GET/PATCH /api/v1/admin/system-settings` 保持仅处理 `auto_enrich_enabled`，100% 向后兼容。
- `value_json`（JSONB）按三种显式模式存储，消除「个人配额 0 表示不限、共享配额 0 表示拦截」的语义混淆：
  - 按日限额：`{"mode": "limited", "daily_token_quota": <1..2^53-1>}`
  - 不限：`{"mode": "unlimited", "daily_token_quota": null}`
  - 暂停共享加工：`{"mode": "disabled", "daily_token_quota": 0}`
- `updated_by_user_id` 记录操作管理员 `users.id`（外键 `ON DELETE SET NULL`）；当操作人账号后续被删除时，查询侧通过左连接优雅回退为 `updated_by: null`，前端显示「已删除账号」。每次 `PUT` 显式写入 `updated_at = func.now()`。
- 写入与重置均在数据库事务内获取 `SELECT pg_advisory_xact_lock(hashtext('shared_daily_token_quota'))` 串行化，避免多管理员并发写入竞态。「恢复环境变量默认」直接幂等删除该键对应记录。

## 配置优先级与零漂移兼容

- 环境变量 `CORANTO_SHARED_DAILY_TOKEN_QUOTA` 范围对齐 `0 <= N <= 2^53 - 1`（默认 `2000000`）。
- 统一解析规则（单一事实源 `parse_shared_quota_record`）：
  1. 当 `system_settings` 存在 `shared_daily_token_quota` 记录时，以数据库记录为准：`limited` → `int(daily_token_quota)`、`unlimited` → `None`、`disabled` → `0`。
  2. 当数据库无记录（未自定义或已恢复默认）时，回退至实例环境变量 `CORANTO_SHARED_DAILY_TOKEN_QUOTA`：`> 0` 按日限额、`== 0` 暂停拦截共享加工，确保既有部署升级后行为零漂移。

## 多进程免重启实时生效与并发闭环

- `backend/app/services/ai/quota.py` 不在进程内缓存共享日配额：`Quota._budget()` 每次针对 `charge.user_id is None`（`billed_scope == "system_shared"`）实时读取数据库 `shared_daily_token_quota`，因此 `backend` 与 `worker` 多进程（含自动摘要、向量化、阅读器/加工队列重试、定时任务与 MCP 调用点）无需重启即可立即按最新策略执行。
- 当日共享加工用量统一经 `quota.py` 内的 `shared_usage_today` / `shared_usage_snapshot` 按当前生效实例配额时区（默认 `Asia/Shanghai`，每日 00:00 按 DST 安全自然日边界重置，详见 [实例级配额与审计时区架构说明](architecture-quota-timezone.md)）计算，计费范围仅覆盖 `billed_scope == "system_shared"`，个人手动触发、全文翻译、报告生成及私有源加工仍计入个人日配额。API 主字段返回 `usage_date` 与 `timezone`，并短期向后兼容保留已废弃的 `usage_date_utc`（真实 UTC 自然日）。
- **不限模式**：`Quota._budget()` 返回 `(None, 0)`，`reserve()` 跳过 `LLMQuotaReservation` 写入与旧预留阻塞；`finish()` 仍照常写入 `LLMUsageLog` 供用量审计统计；原生 CLI 服务的 `daily_call_limit` 计数与 `running` 预登记继续生效。
- **调低或暂停**：不修改历史 `LLMUsageLog`，仅拦截后续新的 `check()` / `reserve()`；已持有 `reservation` 的在途任务正常完成 `finish()` 或 `release()` 并清理 `LLMQuotaReservation`，不会泄露预留。
- **429 文案区分**：拦截均维持 HTTP `429`、`code = "QUOTA_EXCEEDED"` 与 `details = {"daily_quota": limit, "used_today": used}`；当共享限额为 `0`（暂停）时返回「共享加工已暂停（当前共享日限额为 0），请联系管理员调整后再试。」，当 `limit > 0` 且已耗尽时保持「今日共享加工 Token 预算已用尽。」。从暂停或已用尽调高/切为不限后，新共享任务及失败重试立即可执行。

## 安全与前端门禁

- `/api/v1/admin/shared-quota` 的 `GET`、`PUT`、`DELETE` 全部依赖 `Admin`（仅限管理员浏览器会话；未登录 `401`、普通成员 `403 FORBIDDEN`、API Key `403 SESSION_REQUIRED`），写请求受既有 `Origin` CSRF 保护并返回 `Cache-Control: no-store`。
- 前端入口保持系统管理顶部 6 个 Tab 及 `H1 → H2 → H3` 无跳级标题结构，切至暂停与恢复默认均提供防误触二次确认弹窗及完整焦点回焦，遵循 Editorial Gazette 语义令牌与 WCAG 2.1 AA 门禁。
