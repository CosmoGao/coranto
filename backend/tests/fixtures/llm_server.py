"""只绑定本地回环的 OpenAI 兼容验收服务。"""

import asyncio
import json
from collections import Counter

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

KEY = "local-llm-fixture-credential"
ENGLISH_BODY = (
    "The observatory published its first set of field notes. The independent team "
    "measured nocturnal temperatures at three stations over four weeks."
)
ENGLISH_NEXT = (
    "A second team will compare the observation window and publish a full report "
    "with the baseline, individual observations, and detailed notes next month."
)
ENGLISH_HTML = (
    f"<main><article><h1>Field notes</h1><p>{ENGLISH_BODY}</p>"
    f"<p>{ENGLISH_NEXT}</p></article></main>"
)


class MockLLM:
    def __init__(self):
        self.app = FastAPI()
        self.calls = Counter()
        self.models = Counter()
        self.formats = Counter()
        self.authorized = 0
        self.app.post("/v1/chat/completions")(self.chat)

    async def chat(self, request: Request):
        body = await request.json()
        response_format = body.get("response_format", {}).get("type", "text")
        model = body["model"]
        self.models[model] += 1
        self.formats[response_format] += 1
        key = request.headers.get("authorization")
        if key == f"Bearer {KEY}":
            self.authorized += 1
        if model == "reject":
            return JSONResponse({"error": {"message": key}}, status_code=401)
        if model == "fallback" and response_format == "json_schema":
            return JSONResponse({"error": {"message": "unsupported format"}}, status_code=400)

        payload = {}
        for message in body["messages"]:
            try:
                value = json.loads(message["content"])
            except ValueError:
                continue
            if isinstance(value, dict):
                payload = value
                break

        if "segments" in payload:
            self.calls["translate"] += 1
            await asyncio.sleep(0.2)
            content = {
                "segments": [
                    {
                        "index": item["index"],
                        "translated_md": f"观测记录译文，第 {item['index'] + 1} 段。",
                    }
                    for item in reversed(payload["segments"])
                ]
            }
        elif payload:
            self.calls["enrich"] += 1
            if model == "fallback" and self.calls["enrich"] == 1:
                return self.output("模型第一次没有返回 JSON。")
            title = "观测台现场笔记"
            if model == "echo":
                title += " " + KEY
            content = {
                "detected_language": "en",
                "title_translated": title,
                "one_liner": "观测台发布了独立团队首批夜间记录。",
                "key_points": ["覆盖三座观测站。", "采集持续四周。", "次月发布比对报告。"],
                "suggested_tags": ["天文", "现场记录"],
                "importance_score": 4,
            }
        else:
            self.calls["probe"] += 1
            content = "OK"
        return self.output(
            json.dumps(content, ensure_ascii=False) if isinstance(content, dict) else content
        )

    @staticmethod
    def output(content):
        return {
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 17, "completion_tokens": 6, "total_tokens": 23},
        }


app = MockLLM().app
