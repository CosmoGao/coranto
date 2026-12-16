from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

DEFAULT_QUOTA_TIMEZONE = "Asia/Shanghai"
MAX_TIMEZONE_LENGTH = 64

ALLOWED_EXACT_TIMEZONES = frozenset({"UTC", "Etc/UTC"})
ALLOWED_REGION_PREFIXES = (
    "Africa/",
    "America/",
    "Antarctica/",
    "Arctic/",
    "Asia/",
    "Atlantic/",
    "Australia/",
    "Europe/",
    "Indian/",
    "Pacific/",
)


def utc_now() -> datetime:
    return datetime.now(UTC)


@lru_cache(maxsize=1)
def _available_iana_timezones() -> frozenset[str]:
    return frozenset(available_timezones())


def validate_iana_timezone(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("时区名称必须为字符串。")
    name = raw.strip()
    if not name:
        raise ValueError("请输入标准 IANA 时区名称（例如 Asia/Shanghai、UTC）。")
    if len(name) > MAX_TIMEZONE_LENGTH:
        raise ValueError(f"时区名称长度不能超过 {MAX_TIMEZONE_LENGTH} 个字符。")
    if any(ch.isspace() for ch in name):
        raise ValueError("时区名称不能包含空白字符。")
    if name not in ALLOWED_EXACT_TIMEZONES and not name.startswith(ALLOWED_REGION_PREFIXES):
        raise ValueError(
            "请输入标准 IANA 地理时区名称或 UTC（例如 Asia/Shanghai、UTC、America/New_York），"
            "不支持纯偏移、POSIX 反向偏移或歧义缩写。"
        )
    if name not in _available_iana_timezones():
        raise ValueError(f"未识别的标准 IANA 时区：{name}（区分大小写）。")
    try:
        ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError(f"无法加载 IANA 时区：{name}。") from exc
    return name


def format_utc_offset(tz: ZoneInfo, now: datetime | None = None) -> str:
    current = (utc_now() if now is None else now.astimezone(UTC)).astimezone(tz)
    offset = current.utcoffset() or timedelta(0)
    total_seconds = int(round(offset.total_seconds()))
    sign = "+" if total_seconds >= 0 else "-"
    abs_minutes = abs(total_seconds) // 60
    hours, minutes = divmod(abs_minutes, 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


def local_day_start_utc(day: date, tz: ZoneInfo) -> datetime | None:
    try:
        return datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=tz, fold=0).astimezone(UTC)
    except OverflowError:
        return None


def local_day_end_utc(day: date, tz: ZoneInfo) -> datetime | None:
    if day >= date.max:
        return None
    return local_day_start_utc(day + timedelta(days=1), tz)


def current_day_bounds_utc(
    tz: ZoneInfo, now: datetime | None = None
) -> tuple[date, datetime, datetime]:
    current = (utc_now() if now is None else now.astimezone(UTC)).astimezone(tz)
    today = current.date()
    start_utc = local_day_start_utc(today, tz)
    end_utc = local_day_end_utc(today, tz)
    if start_utc is None or end_utc is None:
        raise OverflowError(f"无法计算 {today.isoformat()} 在 {tz.key} 下的自然日边界。")
    return today, start_utc, end_utc
