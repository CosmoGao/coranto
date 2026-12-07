import json

import httpx
import pytest

from coranto_cli.main import main

KEY = "crk_a1b2c3d4_example_fixture"
ID = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"
MD = "# 标题\n\n分析 [1]。\n"


@pytest.fixture(autouse=True)
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CORANTO_SERVER", "https://coranto.example.test")
    monkeypatch.setenv("CORANTO_API_KEY", KEY)
    monkeypatch.setenv("CORANTO_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.delenv("CORANTO_PROFILE", raising=False)


@pytest.mark.parametrize(
    ("argv", "method", "path", "params", "body"),
    [
        (["whoami"], "GET", "/auth/me", {}, None),
        (
            [
                "sources",
                "list",
                "--type",
                "rss",
                "--health",
                "healthy",
                "--page-size",
                "50",
                "--q",
                "测试",
                "--page",
                "2",
            ],
            "GET",
            "/sources",
            {
                "source_type": "rss",
                "health_status": "healthy",
                "page_size": "50",
                "q": "测试",
                "page": "2",
            },
            None,
        ),
        (["sources", "get", ID], "GET", f"/sources/{ID}", {}, None),
        (["sources", "fetch", ID], "POST", f"/sources/{ID}/fetch", {}, None),
        (
            ["packs", "list", "--q", "研究", "--category", "科技", "--page", "2"],
            "GET",
            "/source-packs",
            {"q": "研究", "category": "科技", "page": "2"},
            None,
        ),
        (["packs", "get", ID], "GET", f"/source-packs/{ID}", {}, None),
        (["packs", "subscribe", ID], "POST", f"/source-packs/{ID}/subscribe", {}, {}),
        (
            ["packs", "subscribe", ID, "--create-group", "团队订阅", "--source-id", OTHER],
            "POST",
            f"/source-packs/{ID}/subscribe",
            {},
            {"create_group_name": "团队订阅", "source_ids": [OTHER]},
        ),
        (
            ["packs", "subscribe", ID, "--group-id", OTHER],
            "POST",
            f"/source-packs/{ID}/subscribe",
            {},
            {"group_id": OTHER},
        ),
        (["tags", "list"], "GET", "/tags", {}, None),
        (
            ["clusters", "list", "--window", "7d", "--multi-source-only", "--page-size", "10"],
            "GET",
            "/clusters",
            {"window": "7d", "multi_source_only": "true", "page_size": "10"},
            None,
        ),
        (["clusters", "get", ID], "GET", f"/clusters/{ID}", {}, None),
        (
            [
                "articles",
                "list",
                "--unread",
                "--starred",
                "--source-id",
                ID,
                "--min-importance",
                "4",
                "--date-from",
                "2026-12-01",
                "--dedupe",
                "--sort",
                "importance_desc",
            ],
            "GET",
            "/articles",
            {
                "is_read": "false",
                "is_starred": "true",
                "source_id": ID,
                "min_importance": "4",
                "date_from": "2026-12-01",
                "dedupe_clusters": "true",
                "sort": "importance_desc",
            },
            None,
        ),
        (["articles", "get", ID, "--content"], "GET", f"/articles/{ID}", {}, None),
        (
            ["articles", "search", "测试", "--tag-id", ID, "--mode", "semantic", "--limit", "3"],
            "GET",
            "/articles/search",
            {"q": "测试", "tag_ids": ID, "mode": "semantic", "limit": "3"},
            None,
        ),
        (
            ["articles", "mark", ID, "--read", "--unstar", "--note", "检查"],
            "PATCH",
            f"/articles/{ID}/state",
            {},
            {"is_read": True, "is_starred": False, "note": "检查"},
        ),
        (
            ["articles", "mark", ID, "--note", "检查"],
            "PATCH",
            f"/articles/{ID}/state",
            {},
            {"note": "检查"},
        ),
        (["templates", "list"], "GET", "/report-templates", {}, None),
        (
            ["reports", "list", "--page", "2", "--page-size", "100"],
            "GET",
            "/reports",
            {"page": "2", "page_size": "100"},
            None,
        ),
        (["reports", "get", ID], "GET", f"/reports/{ID}", {}, None),
        (
            [
                "reports",
                "generate",
                "--article-id",
                ID,
                "--article-id",
                OTHER,
                "--template-id",
                ID,
                "--async",
            ],
            "POST",
            "/reports",
            {},
            {"article_ids": [ID, OTHER], "template_id": ID, "execution_mode": "async"},
        ),
    ],
)
def test_rest_commands(argv, method, path, params, body, capsys):
    payload = {"id": ID, "status": "pending", "content_markdown": MD}
    calls = []

    def serve(request):
        calls.append(request.url.path)
        assert request.url.path == "/api/v1" + path
        assert request.method == method
        assert request.headers["Authorization"] == f"Bearer {KEY}"
        assert dict(request.url.params) == params
        assert (json.loads(request.content) if request.content else None) == body
        return httpx.Response(200, json=payload)

    assert main(["-o", "json", *argv], transport=httpx.MockTransport(serve)) == 0
    assert calls == ["/api/v1" + path]
    result = capsys.readouterr()
    assert json.loads(result.out) == payload and result.err == ""


def test_article_detail_omits_full_text_by_default(capsys):
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            200,
            json={
                "id": ID,
                "content_markdown": MD,
                "translation": {
                    "target_lang": "zh-CN",
                    "translated_markdown": MD,
                    "segments_json": [],
                },
            },
        )
    )
    assert main(["articles", "get", ID, "-o", "json"], transport=transport) == 0
    assert json.loads(capsys.readouterr().out) == {
        "id": ID,
        "translation": {"target_lang": "zh-CN"},
    }


def test_wait_uses_sse_and_export_writes_markdown(tmp_path, capsys):
    target = tmp_path / "briefing.md"
    calls = []

    def serve(request):
        calls.append(request.url.path)
        if request.method == "POST":
            assert json.loads(request.content) == {
                "filters": {
                    "q": "分析",
                    "tag_ids": [ID],
                    "source_id": [OTHER],
                    "dedupe_clusters": True,
                },
                "title": "标题",
                "extra_instructions": "概述",
                "max_articles": 3,
                "execution_mode": "stream",
            }
            return httpx.Response(201, json={"id": ID, "status": "pending"})
        if request.url.path.endswith("/stream"):
            assert request.headers["Accept"] == "text/event-stream"
            assert request.extensions["timeout"] == {
                "connect": 30,
                "read": 600,
                "write": 30,
                "pool": 30,
            }
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream; charset=utf-8"},
                text=(
                    ": ping\r\n\r\n"
                    'event: meta\r\ndata: {"citations":{"1":{"title":"来源"}}}\r\n\r\n'
                    'event: progress\r\ndata: {"message":"工作中"}\r\n\r\n'
                    'event: delta\r\ndata: {\r\ndata: "text":"分析 [1]。"}\r\n\r\n'
                    'event: done\r\ndata: {"status":"completed","prompt_tokens":12}\r\n\r\n'
                ),
            )
        assert request.headers["Accept"] == "text/markdown"
        assert request.url.params["format"] == "markdown"
        return httpx.Response(
            200, headers={"Content-Type": "text/markdown; charset=utf-8"}, text=MD
        )

    argv = [
        "reports",
        "generate",
        "--title",
        "标题",
        "--extra",
        "概述",
        "--q",
        "分析",
        "--tag-id",
        ID,
        "--source-id",
        OTHER,
        "--max-articles",
        "3",
        "--dedupe",
        "--export",
        str(target),
        "--output",
        "json",
    ]
    assert main(argv, transport=httpx.MockTransport(serve)) == 0
    assert calls == [
        "/api/v1/reports",
        f"/api/v1/reports/{ID}/stream",
        f"/api/v1/reports/{ID}/export",
    ]
    assert target.read_text() == MD
    result = capsys.readouterr()
    assert result.err == "工作中\n"
    assert json.loads(result.out) == {
        "id": ID,
        "status": "completed",
        "report_id": ID,
        "content_markdown": "分析 [1]。",
        "prompt_tokens": 12,
        "citations": {"1": {"title": "来源"}},
        "exported_to": str(target),
    }


def test_export_stdout_and_file(tmp_path, capsys):
    def serve(request):
        assert request.url.path == f"/api/v1/reports/{ID}/export"
        return httpx.Response(200, headers={"Content-Type": "text/markdown"}, text=MD)

    def export(*options):
        return main(["reports", "export", ID, *options], transport=httpx.MockTransport(serve))

    assert export() == 0
    assert capsys.readouterr().out == MD
    assert export("-o", "json") == 0
    assert json.loads(capsys.readouterr().out) == {"report_id": ID, "content_markdown": MD}
    target = tmp_path / "briefing.md"
    assert export("--out", str(target), "-o", "json") == 0
    assert target.read_text() == MD
    assert json.loads(capsys.readouterr().out) == {"report_id": ID, "exported_to": str(target)}


@pytest.mark.parametrize(
    ("http_status", "exit_code"),
    [(302, 1), (400, 2), (401, 3), (403, 3), (404, 4), (422, 2), (429, 5), (500, 1)],
)
def test_exit_codes_and_no_key_in_errors(http_status, exit_code, capsys):
    hits = []

    def serve(request):
        hits.append(request.url.host)
        return httpx.Response(
            http_status,
            headers={"Location": "https://redirect.example.test"},
            json={"error": {"code": "TEST", "message": f"fixture: {KEY}"}},
        )

    assert main(["whoami", "-o", "json"], transport=httpx.MockTransport(serve)) == exit_code
    assert hits == ["coranto.example.test"]
    result = capsys.readouterr()
    assert result.out == "" and KEY not in result.err and "TEST" in result.err


@pytest.mark.parametrize(
    ("frame", "exit_code", "message"),
    [
        ('event: error\ndata: {"code":"QUOTA_EXCEEDED","message":"quota"}\n\n', 5, "quota"),
        ('event: delta\ndata: {"text":"partial"}\n\n', 1, "before completion"),
        ("event: delta\ndata: not JSON\n\n", 1, "invalid JSON"),
    ],
)
def test_wait_failure_stays_on_stderr(frame, exit_code, message, capsys):
    def serve(request):
        if request.method == "POST":
            return httpx.Response(201, json={"id": ID})
        assert request.extensions["timeout"]["read"] == 2
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=frame)

    args = ["reports", "generate", "--extra", "概述", "--wait", "--timeout", "2", "-o", "json"]
    assert main(args, transport=httpx.MockTransport(serve)) == exit_code
    result = capsys.readouterr()
    assert result.out == "" and message in result.err


def test_cli_conflicting_options_stop_before_request(capsys):
    def unexpected(_request):
        pytest.fail("The CLI made a request for conflicting options.")

    transport = httpx.MockTransport(unexpected)
    assert main(["articles", "mark", ID], transport=transport) == 2
    assert main(["reports", "generate", "--async", "--export", "out.md"], transport=transport) == 2
    assert (
        main(["reports", "generate", "--q", "keyword", "--article-id", ID], transport=transport)
        == 2
    )
    with pytest.raises(SystemExit) as failure:
        main(["reports", "generate", "--timeout", "601"], transport=transport)
    assert failure.value.code == 2
    assert capsys.readouterr().out == ""
