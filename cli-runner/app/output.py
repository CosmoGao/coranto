import json
import re
from typing import TYPE_CHECKING

import regex

if TYPE_CHECKING:
    from app.adapters import Engine

SECRET = regex.compile(
    r"""(?i)(?:Bearer\s+[\w./+=~-]+|(?:sk-|xai-|AIza)[\w-]+|eyJ[\w-]+\.[\w-]+\.[\w-]+|"""
    r"""(?:access_token|refresh_token)["']?\s*[:=]\s*["']?[^&\s"',}]+|\bcode=[^&\s"',}]+)"""
)


class SecretRedactor:
    def __init__(self):
        self.tail = ""

    def feed(self, text, *, final=False):
        value = self.tail + text
        self.tail = ""
        result = []
        start = 0
        for match in SECRET.finditer(value, partial=not final):
            result.append(value[start : match.start()])
            start = match.end()
            if not final and match.end() == len(value):
                self.tail = match.group()
                break
            result.append("[已隐藏]")
        return "".join(result) + value[start:]


def clean(value):
    if isinstance(value, str):
        return SECRET.sub("[已隐藏]", value)
    if isinstance(value, list):
        return [clean(item) for item in value]
    if isinstance(value, dict):
        return {
            clean(key): "[已隐藏]"
            if key.lower() in {"access_token", "refresh_token"}
            else clean(item)
            for key, item in value.items()
        }
    return value


AUTH_ERROR = re.compile(
    rb"authentication required|authentication failed|"
    rb"not authenticated|not (?:logged|signed) in|please (?:log|sign) in|unauthorized",
    re.I,
)


class RunnerError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class Output:
    def __init__(self, engine: "Engine"):
        self.engine = engine
        self.usage = None
        self.structured = None
        self.content = ""
        self.has_delta = False
        self.saw_result = False
        self.snapshots = {}

    def _error_code(self, frame) -> str:
        if self.engine == "codebuddy":
            errors_info = frame.get("errors_info")
            if isinstance(errors_info, list):
                has_explicit_status = False
                for entry in errors_info:
                    if not isinstance(entry, dict):
                        continue
                    status = entry.get("status")
                    if (type(status) is int and status == 401) or entry.get(
                        "category"
                    ) == "auth":
                        return "CLI_AUTH_REQUIRED"
                    if type(status) is int:
                        has_explicit_status = True
                if has_explicit_status:
                    return "CLI_EXECUTION_FAILED"
            errors = frame.get("errors")
            if isinstance(errors, list) and any(
                isinstance(item, str) and re.match(r"^\s*401\b", item) for item in errors
            ):
                return "CLI_AUTH_REQUIRED"
        return (
            "CLI_AUTH_REQUIRED"
            if AUTH_ERROR.search(json.dumps(frame).encode())
            else "CLI_EXECUTION_FAILED"
        )

    def _codebuddy_model_usage(self, frame) -> tuple[bool, dict[str, int] | None]:
        model_usage = frame.get("modelUsage")
        if not isinstance(model_usage, dict) or not model_usage:
            return False, None
        prompt = 0
        completion = 0
        valid = False
        for entry in model_usage.values():
            if not isinstance(entry, dict):
                continue
            inp = entry.get("inputTokens")
            out = entry.get("outputTokens")
            if not (type(inp) is int and type(out) is int and min(inp, out) >= 0):
                continue
            valid = True
            cache_read = entry.get("cacheReadInputTokens")
            cache_write = entry.get("cacheCreationInputTokens")
            prompt += inp + sum(
                n for n in (cache_read, cache_write) if type(n) is int and n >= 0
            )
            completion += out
        if not valid:
            return False, None
        usage = (
            dict(
                prompt_tokens=prompt,
                completion_tokens=completion,
                total_tokens=prompt + completion,
            )
            if prompt or completion
            else None
        )
        return True, usage

    def parse(self, frame):
        kind = frame.get("type")
        result = frame.get("result")
        envelope = result if isinstance(result, dict) else frame
        if (
            kind in {"error", "turn.failed"}
            or frame.get("is_error")
            or envelope.get("error")
            or envelope.get("status") == "ERROR"
            or envelope.get("stopReason")
            in {"max_tokens", "max_turn_requests", "refusal", "cancelled"}
        ):
            raise RunnerError(self._error_code(frame))
        if kind == "result":
            self.saw_result = True
        used_model_usage = False
        if self.engine == "codebuddy":
            used_model_usage, model_usage = self._codebuddy_model_usage(frame)
            if used_model_usage and model_usage is not None:
                self.usage = model_usage
        usage = None if used_model_usage else (envelope.get("usage") or frame.get("usage"))
        if isinstance(usage, dict):
            prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
            completion = usage.get("completion_tokens", usage.get("output_tokens"))
            cache_read = usage.get("cache_read_input_tokens")
            cache_write = usage.get("cache_creation_input_tokens")
            if self.engine == "grok_build":
                prompt = usage.get("inputTokens", prompt)
                completion = usage.get("outputTokens", completion)
                # 普通结果同时包含两套字段名，流式结束帧仅包含驼峰字段。
                cache_read = usage.get("cacheReadTokens", cache_read)
                cache_write = usage.get("cacheWriteTokens", cache_write)
            if type(prompt) is int and type(completion) is int and min(prompt, completion) >= 0:
                cache_total = sum(
                    n for n in (cache_read, cache_write) if type(n) is int and n >= 0
                )
                if self.engine == "codebuddy":
                    # CodeBuddy 2.191.0 的 result.usage.input_tokens 已包含缓存 token。
                    prompt = max(prompt, cache_total)
                else:
                    prompt += cache_total
                total = usage.get("total_tokens", prompt + completion)
                self.usage = (
                    dict(
                        prompt_tokens=prompt,
                        completion_tokens=completion,
                        total_tokens=total if type(total) is int else prompt + completion,
                    )
                    if prompt or completion
                    else None
                )
        structured = envelope.get("structured_output")
        if structured is not None:
            self.structured = clean(structured)
        event = frame["event"] if isinstance(frame.get("event"), dict) else frame
        delta = (
            (event.get("delta") or {}).get("text")
            if isinstance(event.get("delta"), dict)
            else event.get("delta")
        )
        step = frame.get("step_update") or frame
        fragment = (
            step.get("text_delta")
            if step.get("step_type") in (None, "agent_response")
            else None
        )
        fragment = fragment or delta
        if isinstance(fragment, str) and fragment:
            self.has_delta = True
            return fragment
        item = frame.get("item") or {}
        text = (
            envelope.get("response")
            or envelope.get("text")
            or (result if isinstance(result, str) else None)
        )
        if kind in {"item.updated", "item.completed"} and item.get("type") == "agent_message":
            text = item.get("text", "")
            key = item.get("id", "")
            previous = self.snapshots.get(key, "")
            self.snapshots[key] = text
            self.content = text
            if text.startswith(previous) and text != previous:
                self.has_delta = True
                return text[len(previous) :]
        if kind == "assistant":
            parts = (frame.get("message") or {}).get("content", [])
            text = "".join(p.get("text", "") for p in parts if p.get("type") == "text")
            # Grok 1.0.106 给增量帧标注时间戳，随后另发没有时间戳的全文。
            if self.engine == "grok_build" and "timestamp_ms" in frame and text:
                self.has_delta = True
                return text
        if isinstance(text, str):
            self.content = text
        return ""
