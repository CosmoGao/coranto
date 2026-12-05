import re
import unicodedata
from dataclasses import dataclass

import trafilatura
from lxml import etree, html
from markdown_it import MarkdownIt
from markdownify import markdownify
from readability import Document

from app.core.errors import AppError
from app.services.ingest.urls import content_url, normalized_url

MARKDOWN = MarkdownIt("commonmark", {"html": False})
DISCARD = {"script", "style", "iframe", "object", "embed", "svg", "math", "template", "img"}
MAX_BODY_CHARS = 150_000


@dataclass(frozen=True)
class Body:
    markdown: str
    text: str


def html_input(raw: bytes | str) -> bytes | str:
    if isinstance(raw, str):
        return raw
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # 保留字节供 lxml 读取站点声明的字符集。
        return raw


def _clean_html(raw: bytes | str, base: str) -> str:
    try:
        root = html.fragment_fromstring(html_input(raw), create_parent="div")
    except (etree.LxmlError, ValueError):
        return ""
    for node in root.iter():
        if not isinstance(node.tag, str):
            node.getparent().remove(node)
            continue
        if node.tag in DISCARD:
            node.drop_tree()
            continue
        link = node.get("href") if node.tag == "a" else None
        markers = {name: node.get(name) for name in ("id", "class") if node.get(name)}
        # 提取器用 ID 与 class 判断正文区域。清除事件、样式和可执行 URL。
        node.attrib.clear()
        node.attrib.update(markers)
        if link:
            try:
                node.set("href", normalized_url(content_url(link, base), omit_sensitive=True))
            except AppError:
                pass
    return html.tostring(root, encoding="unicode", method="html")


def plain_markdown(markdown: str) -> str:
    parts = []
    for token in MARKDOWN.parse(markdown):
        if token.type in ("fence", "code_block"):
            parts.append(token.content)
        if token.type == "inline":
            parts.append(
                "".join(
                    child.content if child.type in ("text", "code_inline") else " "
                    for child in token.children or []
                )
            )
    return " ".join(unicodedata.normalize("NFKC", " ".join(parts)).split())


def _body(markdown: str | None) -> Body:
    cleaned = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", (markdown or "").strip())[:MAX_BODY_CHARS]
    return Body(cleaned, plain_markdown(cleaned))


def feed_body(raw: str, base: str) -> Body:
    cleaned = _clean_html(raw, base)
    return _body(markdownify(cleaned, heading_style="ATX", bullets="-"))


def article_body(raw: bytes | str, base: str) -> Body:
    cleaned = _clean_html(raw, base)
    if not cleaned:
        return Body("", "")
    try:
        extracted = _body(
            trafilatura.extract(
                f"<html><head></head><body>{cleaned}</body></html>",
                output_format="markdown",
                include_links=True,
                include_images=False,
            )
        )
        if extracted.text:
            return extracted
    except (ValueError, etree.LxmlError):
        pass
    try:
        readable = Document(cleaned).summary(html_partial=True)
        return feed_body(readable, base)
    except (ValueError, etree.LxmlError):
        return Body("", "")


def complete_feed_body(body: Body) -> bool:
    return len(body.text) >= 600 and not re.search(
        r"(?:…|\.\.\.|继续阅读|阅读原文|read more|continue reading)\s*$", body.text, re.I
    )
