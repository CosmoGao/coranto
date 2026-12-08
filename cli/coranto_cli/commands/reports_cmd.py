import sys
from contextlib import closing
from pathlib import Path
from uuid import UUID

from coranto_cli.client import CliError, api_error, safe_message
from coranto_cli.commands import fields, page_options, resource_id


def list_templates(_args, client):
    return client.request("GET", "/report-templates")


def list_reports(args, client):
    return client.request("GET", "/reports", params=fields(args, "page", "page_size"))


def get_report(args, client):
    return client.request("GET", f"/reports/{args.id}")


def _export(client, report_id: str, output: Path | None) -> dict:
    text = client.export(report_id)
    if output is None:
        return {"report_id": report_id, "content_markdown": text}
    output.write_text(text, encoding="utf-8")
    return {"report_id": report_id, "exported_to": str(output)}


def export_report(args, client):
    return _export(client, args.id, args.out)


def _wait_for_report(client, report_id: str) -> dict:
    metadata = {}
    deltas = []
    with closing(client.report_events(report_id)) as events:
        for event, data in events:
            if event == "meta":
                metadata.update(data)
            elif event == "delta":
                text = data.get("text")
                if not isinstance(text, str):
                    raise CliError("The report stream returned an invalid text fragment.")
                deltas.append(text)
            elif event == "progress" and isinstance(data.get("message"), str):
                print(safe_message(data["message"]), file=sys.stderr)
            elif event == "error":
                raise api_error(data)
            elif event == "done":
                if data.get("status") != "completed":
                    raise CliError("The server did not complete the report.")
                markdown = data.get("content_markdown")
                if not isinstance(markdown, str):
                    markdown = "".join(deltas)
                return {**metadata, **data, "content_markdown": markdown}
    raise CliError("The report stream closed before completion.")


def generate_report(args, client):
    filters = fields(args, "q", "tag_ids", "source_id", "date_from", "date_to", "dedupe_clusters")
    if args.article_ids and filters:
        raise CliError("Select articles by ID or by filters.", 2)
    if args.export and not args.wait:
        raise CliError("Use --export with --wait. Export async reports after completion.", 2)
    body = fields(args, "title", "template_id", "extra_instructions", "article_ids", "max_articles")
    if filters:
        body["filters"] = filters
    body["execution_mode"] = "stream" if args.wait else "async"
    report = client.request("POST", "/reports", json=body)
    try:
        report_id = str(UUID(report["id"]))
    except (AttributeError, KeyError, TypeError, ValueError):
        raise CliError("The server returned an invalid report ID.") from None
    if args.wait:
        report.update(_wait_for_report(client, report_id))
        if args.export:
            report.update(_export(client, report_id, args.export))
    return report


def register(commands, add):
    templates = add(commands, "templates", help="Read report templates.")
    add(
        templates.add_subparsers(required=True),
        "list",
        list_templates,
        help="List available templates.",
        columns=("id", "name", "description"),
    )

    reports = add(commands, "reports", help="Read, generate and export reports.")
    sub = reports.add_subparsers(required=True)
    listing = add(
        sub,
        "list",
        list_reports,
        help="List reports.",
        columns=("id", "title", "status", "article_count", "created_at"),
    )
    page_options(listing)
    add(sub, "get", get_report, help="Read a report.").add_argument("id", type=resource_id)
    export = add(
        sub, "export", export_report, help="Export a completed report as Markdown.", markdown=True
    )
    export.add_argument("id", type=resource_id)
    export.add_argument("--out", type=Path)

    generate = add(
        sub, "generate", generate_report, help="Generate a report from selected articles."
    )
    mode = generate.add_mutually_exclusive_group()
    mode.add_argument(
        "--wait",
        dest="wait",
        action="store_true",
        default=True,
        help="Wait for the report using SSE (default).",
    )
    mode.add_argument(
        "--async", dest="wait", action="store_false", help="Queue the report and exit."
    )
    generate.add_argument("--title")
    generate.add_argument("--template-id", type=resource_id)
    generate.add_argument("--extra", dest="extra_instructions")
    generate.add_argument("--article-id", dest="article_ids", action="append", type=resource_id)
    generate.add_argument("--q")
    generate.add_argument("--tag-id", dest="tag_ids", action="append", type=resource_id)
    generate.add_argument("--source-id", action="append", type=resource_id)
    generate.add_argument("--date-from")
    generate.add_argument("--date-to")
    generate.add_argument("--dedupe", dest="dedupe_clusters", action="store_true", default=None)
    generate.add_argument("--max-articles", type=int)
    generate.add_argument("--export", type=Path, metavar="FILE.md")
