import json
import re
from collections.abc import Iterator

import httpx

AUTH_FAILURES = {"UNAUTHORIZED", "INSUFFICIENT_SCOPE", "SESSION_REQUIRED", "FORBIDDEN"}
LIMITS = {"RATE_LIMITED", "QUOTA_EXCEEDED", "EMBEDDING_RATE_LIMITED"}
INPUT_ERRORS = {"VALIDATION_ERROR", "BASKET_EMPTY", "BASKET_LIMIT"}
KEY_PATTERN = re.compile(r"crk_[a-zA-Z0-9_-]+")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


class CliError(Exception):
    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


def safe_message(text: str) -> str:
    return KEY_PATTERN.sub("crk_…", CONTROL.sub("", text))


def api_error(error: dict, status: int = 0) -> CliError:
    code = error.get("code") if isinstance(error.get("code"), str) else None
    if status in {401, 403} or code in AUTH_FAILURES:
        exit_code = 3
    elif status == 404 or code == "NOT_FOUND":
        exit_code = 4
    elif status == 429 or code in LIMITS:
        exit_code = 5
    elif status in {400, 422} or code in INPUT_ERRORS:
        exit_code = 2
    else:
        exit_code = 1
    fallback = f"HTTP {status}" if status else "Report generation failed."
    return CliError(f"{code}: {error.get('message') or fallback}" if code else fallback, exit_code)


def json_body(response: httpx.Response):
    try:
        return response.json()
    except ValueError:
        raise CliError("The server returned invalid JSON.") from None


def check_response(response: httpx.Response) -> None:
    if response.is_success:
        return
    try:
        payload = response.json()
    except ValueError:
        payload = None
    error = payload.get("error") if isinstance(payload, dict) else None
    raise api_error(error if isinstance(error, dict) else {}, response.status_code)


def _events(lines: Iterator[str]) -> Iterator[tuple[str, dict]]:
    event = "message"
    data = []
    for line in lines:
        if not line:
            if data:
                try:
                    payload = json.loads("\n".join(data))
                except ValueError:
                    raise CliError("The report stream returned invalid JSON.") from None
                if not isinstance(payload, dict):
                    raise CliError("The report stream returned an invalid event.")
                yield event, payload
            event, data = "message", []
            continue
        key, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if key == "event":
            event = value
        elif key == "data":
            data.append(value)


class Client:
    def __init__(self, http: httpx.Client, report_timeout: float):
        self.http = http
        self.report_timeout = report_timeout

    def request(self, method: str, path: str, **kwargs):
        response = self.http.request(method, f"/api/v1{path}", **kwargs)
        check_response(response)
        return json_body(response)

    def export(self, report_id) -> str:
        response = self.http.get(
            f"/api/v1/reports/{report_id}/export",
            params={"format": "markdown"},
            headers={"Accept": "text/markdown"},
        )
        check_response(response)
        if (
            response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "text/markdown"
        ):
            raise CliError("The server did not return Markdown.")
        return response.text

    def report_events(self, report_id) -> Iterator[tuple[str, dict]]:
        with self.http.stream(
            "GET",
            f"/api/v1/reports/{report_id}/stream",
            headers={"Accept": "text/event-stream"},
            timeout=httpx.Timeout(
                self.report_timeout,
                connect=self.http.timeout.connect,
                write=self.http.timeout.write,
                pool=self.http.timeout.pool,
            ),
        ) as response:
            if not response.is_success:
                response.read()
                check_response(response)
            content_type = response.headers.get("content-type", "").split(";", 1)[0]
            if content_type.strip().lower() != "text/event-stream":
                raise CliError("The server did not return a report event stream.")
            yield from _events(response.iter_lines())
