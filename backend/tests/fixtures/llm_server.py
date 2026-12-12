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
        self.embedding_requests = []
        self.app.get("/v1/models")(self.catalog)
        self.app.post("/v1/chat/completions")(self.chat)
        self.app.post("/v1/embeddings")(self.embed)
        self.app.get("/fixture/calls")(self.call_counts)

    async def call_counts(self):
        return dict(self.calls)

    async def catalog(self, request: Request):
        await asyncio.sleep(0.2)
        if request.headers.get("authorization") != f"Bearer {KEY}":
            return JSONResponse({"error": {"message": "fixture rejection"}}, status_code=401)
        return {
            "data": [
                {"id": model}
                for model in ("fixture-think", "fixture-chat", "bge-fixture", "fixture-embedding")
            ]
        }

    async def embed(self, request: Request):
        body = await request.json()
        self.embedding_requests.append(body)
        model = body["model"]
        if model == "embedding-fallback" and "dimensions" in body:
            return JSONResponse(
                {"error": {"param": "dimensions", "message": "unknown parameter"}},
                status_code=400,
            )
        rejection = {
            "embedding-401": 401,
            "embedding-403": 403,
            "embedding-404": 404,
            "embedding-500": 500,
            "embedding-405": 405,
            "embedding-429": 429,
            "embedding-501": 501,
        }.get(model)
        if rejection:
            return JSONResponse({"error": {"message": "fixture rejection"}}, status_code=rejection)
        # 第二共享源略有差异，便于验证私有报道不影响另一用户的质心。
        vector = [3, int("共用比对" in body["input"])] + [0] * 1534
        return {
            "data": [{"embedding": vector if model != "embedding-short" else vector[:2]}],
            "usage": {"prompt_tokens": 11, "total_tokens": 11},
        }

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
            if payload.get("title") == "Observatory field notes 25":
                # 保留浏览器通过详情轮询观测处理中的时间。
                await asyncio.sleep(5)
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
