"""仅供本地验收的合成 OpenAI 兼容报告服务。"""

import asyncio
import json

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

from tests.fixtures.llm_server import KEY, MockLLM

USAGE = {"prompt_tokens": 53, "completion_tokens": 19, "total_tokens": 72}


class MockReportModel:
    def __init__(self) -> None:
        self.app = FastAPI()
        self.app.post("/v1/chat/completions")(self.chat)
        self.app.get("/fixture/reports")(self.stats)
        self.app.post("/fixture/reports")(self.configure)
        self.map_calls = []
        self.reasoning_calls = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.authorized = 0
        self.cancelled = 0
        self.fail_next = False

    async def stats(self):
        return {"reasoning": len(self.reasoning_calls), "cancelled": self.cancelled}

    async def configure(self, hold: bool, fail_next: bool = False):
        self.fail_next = fail_next
        if hold:
            self.release.clear()
        else:
            self.release.set()
        return await self.stats()

    async def chat(self, request: Request):
        payload = await request.json()
        if request.headers.get("authorization") == f"Bearer {KEY}":
            self.authorized += 1
        material = json.loads(payload["messages"][-1]["content"])
        if not payload.get("stream"):
            self.map_calls.append((payload, material))
            await asyncio.sleep(0.06)
            summary = {
                "notes": [
                    {
                        "source": row["source"],
                        "finding": "独立编辑组已发布记录。",
                        "revisit": i == 0,
                    }
                    for i, row in enumerate(material["articles"])
                ]
            }
            return MockLLM.output(json.dumps(summary, ensure_ascii=False))
        self.reasoning_calls.append((payload, material))
        fail, self.fail_next = self.fail_next, False
        instructions = " ".join(message["content"] for message in payload["messages"][:-1])

        def frame(value) -> str:
            return f"data: {json.dumps(value, ensure_ascii=False)}\r\n\r\n"

        async def frames():
            yield ": mock\r\n\r\n"
            yield frame({"choices": [{"delta": {"content": "## 核心进展\n\n观测记录已公开 "}}]})
            self.started.set()
            try:
                await self.release.wait()
                delay = (
                    2 if "取消演练" in instructions else 0.8 if "流式核验" in instructions else 0.12
                )
                await asyncio.sleep(delay)
                text = "样本来源缺失。[9999]" if fail else "[1]，样本来源可核验。 [9999]\n\n"
                yield frame({"choices": [{"delta": {"content": text}}]})
                if "验证碎片凭据" in instructions:
                    for part in (KEY[:7], KEY[7:15], KEY[15:]):
                        yield frame({"choices": [{"delta": {"content": part}}]})
                yield frame({"choices": [{"delta": {}, "finish_reason": "stop"}]})
                yield frame({"choices": [], "usage": USAGE})
                yield "data: [DONE]\r\n\r\n"
            except asyncio.CancelledError:
                self.cancelled += 1
                raise

        return StreamingResponse(frames(), media_type="text/event-stream")


app = MockReportModel().app
