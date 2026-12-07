import json
import logging

from app.core.logging import JsonFormatter, RedactionFilter


def test_log_redacts_headers_nested_credentials_tokens_and_exception_values():
    record = logging.LogRecord(
        "coranto-fixture",
        logging.ERROR,
        __file__,
        1,
        "Authorization: %s\nCookie: %s\n字段 %s，来源 %s",
        (
            "Bearer fixture-access",
            "secret-cookie=fixture-cookie; other=fixture-second",
            {"headers": {"api_key": "fixture-key", "password": "fixture-password"}, "quota": 0},
            "https://user:fixture-userinfo@example.com?token=fixture-query",
        ),
        (ValueError, ValueError("fixture-exception"), None),
    )
    RedactionFilter().filter(record)
    output = json.loads(JsonFormatter().format(record))
    assert output["exception_type"] == "ValueError"
    for secret in (
        "fixture-access",
        "fixture-cookie",
        "fixture-second",
        "fixture-key",
        "fixture-password",
        "fixture-userinfo",
        "fixture-query",
        "fixture-exception",
    ):
        assert secret not in output["message"]
    assert "quota" in output["message"]
    assert "[REDACTED]" in output["message"]


def test_log_redacts_session_and_standalone_provider_key():
    record = logging.LogRecord(
        "fixture",
        logging.INFO,
        "",
        1,
        "coranto_session=fixture-session 独立值 sk-fixture0123456789",
        (),
        None,
    )
    RedactionFilter().filter(record)
    assert "fixture-session" not in record.getMessage()
    assert "sk-fixture" not in record.getMessage()


def test_log_redacts_standalone_coranto_key_without_hiding_the_prefix():
    from app.core.logging import redact

    prefix = "crk_" + "a4b7d9f1"
    sample = prefix + "_" + "t" * 43
    if redact(f"{prefix} {sample}") != f"{prefix} [REDACTED]":
        raise AssertionError("日志未正确脱敏 API Key")
