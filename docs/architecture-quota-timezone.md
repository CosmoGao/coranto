# 实例级配额与审计时区架构说明

管理员可在系统管理「用户与日配额」（`/admin`）的「配额与审计时区」卡片查看当前生效 IANA 时区、动态 UTC 偏移与当前结算自然日，并通过常用时区快捷项或手动输入标准 IANA 时区名免重启动态调整；也可在「Token 用量审计」（`/admin?tab=llm-usage`）页头点击「调整统计时区」直达该卡片并自动聚焦标题。

## 统一覆盖范围（单一事实源）

实例级「配额与审计时区」统一控制全站 4 处按自然日切分逻辑及审计页展示：

1. **个人日配额已用统计与限流**（`backend/app/services/auth_service.py` `usage_today()` / `user_view()` 与 `Quota._budget()`，影响 `GET /api/v1/auth/me`、登录/偏好更新及管理台用户列表 `used_today`）。
2. **共享加工日配额快照与限流**（`backend/app/services/ai/quota.py` `shared_usage_snapshot()` / `shared_usage_today()` 与 `GET/PUT/DELETE /api/v1/admin/shared-quota`）。
3. **原生 CLI 每日调用次数上限**（`backend/app/services/ai/quota.py` `Quota._reserve_cli_call()` 的 `daily_call_limit` 计数）。
4. **Token 用量审计筛选、按日汇总与明细展示**（`GET /api/v1/admin/llm-usage` 的 `date_from`/`date_to` 范围过滤、`groups[].day` 分组及前端明细表 `时间（<timezone>）` 列）。

明确**不改变**的既有时间语义：
- 数据库中全部时间字段维持 `TIMESTAMPTZ`（UTC 绝对时刻存储），切换时区不修改任何历史 `llm_usage_logs.created_at`。
- 「定时简报」（`ReportSchedules`）保留各计划独立 `timezone`；「报告选材 → 自定义日期」（`ArticleSelection`）保留浏览器本地日期语义；全站非审计页面的时间戳继续由 `formatTime()` 按浏览器本地时区渲染。

## 零迁移持久化（维持 `0021_processing_queue_cancel_states`）

- 直接复用 `system_settings` 表（`backend/app/models/providers.py`），**不新增 Alembic 迁移**，数据库 Head 维持 `0021_processing_queue_cancel_states`，支持零迁移升级与回退。
- 使用独立配置键 `QUOTA_TIMEZONE_KEY = "quota_timezone"`，JSONB 负载为 `{"timezone": "<IANA>"}`，与全局自动摘要开关 `ai_enrichment`、共享加工日配额 `shared_daily_token_quota` 及原生 CLI 交接回执 `cli_handoff:*` 完全隔离；既有 `GET/PATCH /api/v1/admin/system-settings` 保持仅处理 `auto_enrich_enabled`。
- 写入与删除均在事务内获取 `SELECT pg_advisory_xact_lock(hashtext('quota_timezone'))` 串行化；`PUT` 显式写入 `updated_at = func.now()` 与 `updated_by_user_id = user.id`，查询侧左连接 `User`（`populate_existing=True`），操作人账号被删除后优雅回退为 `updated_by: null`（前端显示「已删除账号」）；`DELETE` 幂等删行。

## 配置优先级、环境变量早校验与升级行为

- 解析优先级（单一事实源 `env_default_quota_timezone` / `parse_quota_timezone_record`）：
  1. **页面数据库配置**（`system_settings["quota_timezone"]`，最高优先级）；
  2. **`CORANTO_QUOTA_TIMEZONE`**（可选专用环境变量）；
  3. **`TZ`**（自动承接容器环境变量，Compose 默认 `Asia/Shanghai`）；
  4. **代码默认回退值 `Asia/Shanghai`**。
- **启动早校验**：`Settings` 的 `@model_validator(mode="after")` 在启动阶段校验环境变量——若 `CORANTO_QUOTA_TIMEZONE` 非空则校验之（不校验 `TZ`）；否则若 `TZ` 非空则校验 `TZ`。非法值启动即抛 `ValidationError`，避免静默落到错误时区。
- **既有部署平滑升级**：已有部署（如已配 `TZ=Asia/Shanghai`）升级后零迁移、零新增必填变量即平滑切换至实例默认时区 `Asia/Shanghai`；若实例需要维持按 UTC 结算，可在管理页一键切换为 `UTC` 或配置 `CORANTO_QUOTA_TIMEZONE=UTC`（或 `TZ=UTC`）。

## 严格 IANA 双校验、DST 安全自然日边界与容器 `tzdata`

- **Python `zoneinfo` 严格校验**（`backend/app/core/timezone.py` `validate_iana_timezone`）：仅允许精确值 `UTC` / `Etc/UTC` 或标准地理区域前缀（`Africa/`、`America/`、`Antarctica/`、`Arctic/`、`Asia/`、`Atlantic/`、`Australia/`、`Europe/`、`Indian/`、`Pacific/`），且区分大小写存在于 `zoneinfo.available_timezones()` 并可通过 `ZoneInfo(name)` 加载；明确拒绝纯偏移（`+08:00`、`UTC+8`、`GMT+8`）、POSIX 反向偏移（`Etc/GMT+8`）、歧义缩写（`CST`、`EST`、`PST`、`CET`、`GMT`、`PRC`）、大小写不规范（`asia/shanghai`）、`localtime`、`Factory`、`posix/...`、`right/...` 及空/超长（>64 字符）值。
- **PostgreSQL 双向一致性校验**：`set_quota_timezone` 在写入事务内追加执行 `SELECT EXISTS (SELECT 1 FROM pg_timezone_names WHERE name = :tz)`，任一端未识别均返回 `422 VALIDATION_ERROR` 并在 `details.fields.timezone` 给出明确中文提示。
- **DST 安全与极值防溢出的自然日边界算法**（严禁 `start + timedelta(days=1)`）：
  - `local_day_start_utc(day, tz)`：`datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=tz, fold=0).astimezone(UTC)`，正偏移时区在 `0001-01-01` 发生 `OverflowError` 时返回 `None`；
  - `local_day_end_utc(day, tz)`：`day >= date.max` 返回 `None`，否则返回 `local_day_start_utc(day + timedelta(days=1), tz)`；
  - 相邻自然日 `[start(D), start(D+1))` 在 23 小时春跳日、25 小时秋拨日（如 `America/New_York`、`Europe/London`）以及午夜跳时区（如 `America/Havana`、`America/Santiago`）均无缝拼接、不重不漏，与 PostgreSQL `func.timezone(tz_name, LLMUsageLog.created_at).cast(Date)` 100% 吻合。
- **容器 IANA 数据保障**：`backend/pyproject.toml` 显式声明 `"tzdata>=2025.1"` 并锁定至 `uv.lock`；`backend/Dockerfile` 运行阶段构建期及 CI `docker-check` 均校验 `ZoneInfo` 可正常加载 `Asia/Shanghai`、`UTC`、`America/New_York`、`Europe/London`。

## 多进程免重启实时生效、安全边界与前端跨时区一致性

- `effective_quota_timezone()` 不做进程内缓存，每次配额检查与审计查询实时读取 `system_settings`，保证 `backend` 与 `worker` 多进程免重启即时生效。
- `/api/v1/admin/quota-timezone` 的 `GET`/`PUT`/`DELETE` 全部依赖 `Admin`（未登录 `401`、普通成员 `403 FORBIDDEN`、API Key `403 SESSION_REQUIRED`），写请求受 `Origin` CSRF 保护（`403 CSRF_REJECTED`），响应携带 `Cache-Control: no-store`，请求体 `extra="forbid"`。
- 在「Token 用量审计」页内，筛选器日期、日历「今天」（`DateInput` 按 `todayTimeZone` 实时计算并以服务端 `usage_date` 兜底）、共享配额条、按日汇总与明细 `时间（<timezone>）` 列全部统一按当前生效实例时区呈现；当管理员浏览器时区与实例时区不一致时展示清晰的跨时区提示，避免查账割裂。
