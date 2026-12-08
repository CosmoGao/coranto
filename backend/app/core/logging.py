import json
import logging
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime

REDACTED = "[REDACTED]"
KEYS = (
    r"(?:[\w-]*[-_])?(?:authorization|cookie|cookies|password(?:[_-]hash)?"
    r"|api[-_]?key|token(?:[-_]hash)?|secret(?:[-_]key)?(?:[-_]previous)?"
    r"|credentials|session|sig|signature)"
)
SENSITIVE_KEY = re.compile(KEYS, re.IGNORECASE)
HEADER = re.compile(
    r"\b(?:authorization|proxy-authorization|cookie|set-cookie)[ \t]*:[ \t]*[^\r\n]*",
    re.IGNORECASE,
)
FIELD = re.compile(
    rf"""(?P<key>["']?\b{KEYS}\b["']?\s*[:=]\s*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;\]}}&]+)""",
    re.IGNORECASE,
)
STANDALONE = re.compile(
    r"\b(?:sk-[a-z0-9_-]{10,}|crk_[a-z0-9_-]{12,}|Bearer\s+[a-z0-9._~+/=-]+)", re.IGNORECASE
)
URL_USERINFO = re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^/\s@]+@", re.IGNORECASE)


def redact(message: str) -> str:
    message = HEADER.sub(REDACTED, message)
    message = FIELD.sub(lambda m: m.group("key") + REDACTED, message)
    message = STANDALONE.sub(REDACTED, message)
    return URL_USERINFO.sub(r"\1[REDACTED]@", message)


def _clean(value):
    if isinstance(value, Mapping):
        return {
            key: REDACTED if SENSITIVE_KEY.fullmatch(str(key)) else _clean(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return type(value)(_clean(item) for item in value)
    return redact(value) if isinstance(value, str) else value


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not isinstance(record.msg, str):
            record.msg = _clean(record.msg)
        record.args = _clean(record.args)
        record.msg = redact(record.getMessage())
        record.args = ()
        # 外部异常正文和栈帧可能含有未标注的凭据。
        if record.exc_info:
            record.exception_type = record.exc_info[0].__name__
        record.exc_info = record.exc_text = record.stack_info = None
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in (
            "request_id",
            "exception_type",
            "task_type",
            "model_name",
            "status_code",
            "stage",
        ):
            value = getattr(record, key, None)
            if value is not None:
                data[key] = _clean(value)
        return json.dumps(data, ensure_ascii=False)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RedactionFilter())
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for name in ("uvicorn", "uvicorn.error", "arq"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    # 保留入口的 no-access-log 设置，避免将用户查询字符串写入日志。
    logging.getLogger("uvicorn.access").disabled = True
    # HTTPX 的 INFO 日志含完整请求 URL，抓取源可能有敏感查询参数。
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    # 解析器诊断可能包含正文、输入链接和来源站返回的凭据。
    for name in ("feedparser", "trafilatura", "readability", "courlan", "htmldate"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)
