import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from itertools import islice
from re import _parser as regex_parser
from time import perf_counter

import httpx
import regex
from cssselect import HTMLTranslator, SelectorError, parse
from cssselect.parser import (
    Attrib,
    Class,
    CombinedSelector,
    Element,
    Function,
    Hash,
    Negation,
    Pseudo,
    Selector,
    parse_series,
)
from lxml import etree, html
from pydantic import TypeAdapter, ValidationError

from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.schemas.scraper import (
    Click,
    FieldRule,
    PreviewDiagnostics,
    PreviewResult,
    PreviewSample,
    SandboxExtractorSpec,
    ScraperSpec,
    ScraperTier,
    WaitSelector,
)
from app.services.ingest.extractor import (
    DISCARD,
    MAX_BODY_CHARS,
    Body,
    article_body,
    feed_body,
    html_input,
)
from app.services.ingest.prober import cleaned_text, display_url, response_markup
from app.services.ingest.rss import feed_headers
from app.services.ingest.urls import (
    SecretRedactor,
    content_url,
    credential_values,
    digest,
    normalized_url,
    origin,
    public_target,
    sensitive_params,
)

PREVIEW_LIMIT = 5
PREVIEW_DETAILS = 3
PREVIEW_TIMEOUT = 15
MAX_DOM_NODES = 30_000
PARALLEL_DETAILS = 6
EMPTY_BODY = Body("", "")
CSS_ATTRIBUTES = {
    "id",
    "class",
    "href",
    "src",
    "datetime",
    "title",
    "content",
    "role",
    "aria-label",
    "itemprop",
}
CSS_COMBINATORS = {" ", ">", "+", "~"}
PATH_PART = re.compile(r"([A-Za-z0-9_$-]+)(?:\[([0-9]{1,3})\])?")
DATE_DIRECTIVE = re.compile(r"%(?:[YymdHIMSfzZabBp%])")
REGEX_CHAR = {
    regex_parser.LITERAL,
    regex_parser.NOT_LITERAL,
    regex_parser.ANY,
    regex_parser.IN,
    regex_parser.CATEGORY,
}


def invalid_spec() -> AppError:
    return AppError(422, "SPEC_INVALID", "抓取规范包含不受支持的地址、选择器、路径或过滤规则。")


def check_spec_proposal(
    spec: ScraperSpec, entry: str, credentials: dict, redact: SecretRedactor
) -> ScraperSpec:
    target = content_url(spec.entry_url)
    # 模型只接收脱敏定位符，签名地址仍绑定原有的加密配置。
    if (
        origin(target) != origin(entry)
        or sensitive_params(target)
        or ("entry_url" in credentials and target != content_url(entry))
        or redact(spec.model_dump_json()) != spec.model_dump_json()
    ):
        raise invalid_spec()
    spec = spec.model_copy(update={"entry_url": target})
    validate_spec_safety(spec)
    return spec


def _simple_selector(tree, *, inside_not: bool = False) -> None:
    if isinstance(tree, Element):
        if tree.namespace is not None:
            raise invalid_spec()
        return
    if isinstance(tree, Attrib):
        if (
            tree.namespace is not None
            or tree.operator not in {"exists", "=", "~=", "|=", "^=", "$=", "*="}
            or not (tree.attrib in CSS_ATTRIBUTES or tree.attrib.startswith("data-"))
        ):
            raise invalid_spec()
    elif isinstance(tree, Pseudo) and not inside_not:
        if tree.ident not in {"first-child", "last-child"}:
            raise invalid_spec()
    elif isinstance(tree, Function) and not inside_not:
        if tree.name != "nth-child" or any(abs(n) > 1000 for n in parse_series(tree.arguments)):
            raise invalid_spec()
    elif isinstance(tree, Negation) and not inside_not:
        _simple_selector(tree.subselector, inside_not=True)
    elif not isinstance(tree, Class | Hash):
        raise invalid_spec()
    _simple_selector(tree.selector, inside_not=inside_not)


def _strip_positions(tree, positions: list[tuple[int, int] | str]):
    if isinstance(tree, Pseudo):
        positions.append(tree.ident)
        return _strip_positions(tree.selector, positions)
    if isinstance(tree, Function):
        positions.append(parse_series(tree.arguments))
        return _strip_positions(tree.selector, positions)
    if not isinstance(tree, Element):
        tree.selector = _strip_positions(tree.selector, positions)
    return tree


@dataclass
class CSSStep:
    combinator: str
    xpath: etree.XPath
    positions: list[tuple[int, int] | str]

    def matching(self, root) -> list:
        nodes = self.xpath(root)
        if not self.positions:
            return nodes
        offsets = {}

        def follows(node, condition) -> bool:
            if condition == "first-child":
                return node.getprevious() is None
            if condition == "last-child":
                return node.getnext() is None
            if node not in offsets:
                parent = node.getparent()
                siblings = parent if parent is not None else (node,)
                offsets.update((sibling, index) for index, sibling in enumerate(siblings, 1))
            step, start = condition
            offset = offsets[node] - start
            return offset == 0 if step == 0 else offset % step == 0 and offset // step >= 0

        return [node for node in nodes if all(follows(node, value) for value in self.positions)]


def _css_steps(selector: str) -> list[CSSStep]:
    parsed = parse(selector)
    if len(parsed) != 1 or parsed[0].pseudo_element is not None:
        raise invalid_spec()
    steps = []
    tree = parsed[0].parsed_tree
    while isinstance(tree, CombinedSelector):
        if tree.combinator not in CSS_COMBINATORS or len(steps) == 12:
            raise invalid_spec()
        steps.append((tree.combinator, tree.subselector))
        tree = tree.selector
    steps.append(("", tree))
    translator = HTMLTranslator()
    compiled = []
    for combinator, compound in reversed(steps):
        _simple_selector(compound)
        # 位置伪类共享兄弟节点索引，避免 XPath 为每个节点重复扫描前序兄弟。
        positions: list[tuple[int, int] | str] = []
        simple = _strip_positions(compound, positions)
        compiled.append(
            CSSStep(
                combinator, etree.XPath(translator.selector_to_xpath(Selector(simple))), positions
            )
        )
    return compiled


def _related(nodes, previous: set, combinator: str) -> set:
    if combinator == ">":
        return {node for node in nodes if node.getparent() in previous}
    if combinator == "+":
        return {node for node in nodes if node.getprevious() in previous}
    # 一次顺序遍历求后代或后续兄弟，不在 XPath 中展开后代组合。
    matching, seen = set(), set()
    for node in nodes:
        parent = node.getparent()
        if combinator == " ":
            if parent in previous or parent in seen:
                seen.add(node)
                matching.add(node)
        else:
            if parent in seen:
                matching.add(node)
            if node in previous:
                seen.add(parent)
    return matching


def _select(root, steps, limit: int) -> list:
    nodes = list(root.iter()) if len(steps) > 1 else []
    matches = set()
    for step in steps:
        selected = step.matching(root)
        if step.combinator:
            related = _related(nodes, matches, step.combinator)
            selected = [node for node in selected if node in related]
        if not selected:
            return []
        matches = set(selected)
    return selected[:limit]


def _path(expression: str, *, root_array: bool = False) -> tuple:
    if not expression and root_array:
        return ()
    segments = []
    for part in expression.split("."):
        match = PATH_PART.fullmatch(part)
        if not match:
            raise invalid_spec()
        key, position = match.groups()
        segments.append(key)
        if position is not None:
            segments.append(int(position))
    if len(segments) > 10:
        raise invalid_spec()
    return tuple(segments)


def _value(item, path: tuple):
    for key in path:
        if isinstance(key, str) and isinstance(item, dict):
            item = item.get(key)
        elif isinstance(key, int) and isinstance(item, list) and key < len(item):
            item = item[key]
        else:
            return None
    return item


def _regex_subset(tree) -> None:
    for op, arg in tree:
        if op in REGEX_CHAR or op == regex_parser.AT:
            continue
        if op in {regex_parser.MAX_REPEAT, regex_parser.MIN_REPEAT}:
            low, high, repeated = arg
            if (
                len(repeated) != 1
                or repeated[0][0] not in REGEX_CHAR
                or low > 2048
                or (high != regex_parser.MAXREPEAT and high > 2048)
            ):
                raise invalid_spec()
        elif op == regex_parser.BRANCH:
            for branch in arg[1]:
                _regex_subset(branch)
        elif op == regex_parser.SUBPATTERN:
            if arg[1] or arg[2]:
                raise invalid_spec()
            _regex_subset(arg[3])
        else:
            raise invalid_spec()


def _url_regex(pattern: str | None):
    if pattern is None:
        return None
    parsed = regex_parser.parse(pattern, 0)
    if parsed.state.flags != re.UNICODE:
        raise invalid_spec()
    _regex_subset(parsed)
    return regex.compile(pattern, regex.VERSION0)


@dataclass
class Rules:
    list_rule: list | tuple
    fields: dict[str, tuple[FieldRule, list | tuple | None]]
    body: list | None
    include: regex.Pattern | None
    exclude: regex.Pattern | None

    def accepts(self, url: str) -> bool:
        try:
            return (self.include is None or bool(self.include.search(url, timeout=0.02))) and (
                self.exclude is None or not self.exclude.search(url, timeout=0.02)
            )
        except TimeoutError:
            raise invalid_spec() from None


def require_spec_tier(spec: ScraperSpec, tier: ScraperTier) -> None:
    if isinstance(spec, SandboxExtractorSpec) != (tier == "sandbox_t2"):
        raise invalid_spec()


def validate_spec_safety(spec: ScraperSpec) -> Rules:
    content_url(spec.entry_url)
    try:
        if isinstance(spec, SandboxExtractorSpec):
            selectors = [spec.render.wait_for_selector]
            selectors.extend(
                action.selector
                for action in spec.render.actions
                if isinstance(action, (WaitSelector, Click))
            )
            for selector in filter(None, selectors):
                if ">>" in selector:
                    raise invalid_spec()
                _css_steps(selector)
            _url_regex(spec.render.xhr_url_pattern)
        html_mode = spec.is_html
        fields = {}
        for name, rule in spec.fields:
            if rule is None:
                continue
            if rule.date_format and "%" in DATE_DIRECTIVE.sub("", rule.date_format):
                raise invalid_spec()
            if html_mode:
                locator = None if rule.selector == "." else _css_steps(rule.selector)
            else:
                locator = _path(rule.json_path)
            fields[name] = (rule, locator)
        return Rules(
            list_rule=_css_steps(spec.list_selector)
            if html_mode
            else _path(spec.json_items_path, root_array=True),
            fields=fields,
            body=_css_steps(spec.detail_fetch.body_selector)
            if spec.detail_fetch.body_selector
            else None,
            include=_url_regex(spec.url_filters.include_regex),
            exclude=_url_regex(spec.url_filters.exclude_regex),
        )
    except (SelectorError, ValueError, etree.LxmlError, re.error, regex.error, OverflowError):
        raise invalid_spec() from None


SPEC_ADAPTER = TypeAdapter(ScraperSpec)


def stored_spec(data: dict, tier: ScraperTier = "declarative_t1") -> ScraperSpec:
    try:
        spec = SPEC_ADAPTER.validate_python(data)
        require_spec_tier(spec, tier)
        return spec
    except ValidationError:
        raise invalid_spec() from None


def _html_document(markup: str | bytes):
    try:
        document = html.fromstring(
            html_input(markup),
            parser=html.HTMLParser(no_network=True, remove_comments=True, remove_pis=True),
        )
    except (etree.LxmlError, ValueError):
        return None
    if sum(1 for _ in islice(document.iter(), MAX_DOM_NODES + 1)) > MAX_DOM_NODES:
        raise AppError(502, "RESPONSE_TOO_LARGE", "页面的 DOM 节点数超出抓取上限。")
    return document


def _date(value: str, date_format: str | None) -> datetime | None:
    if not value or len(value) > 128:
        return None
    try:
        if date_format:
            result = datetime.strptime(value, date_format)
        elif re.fullmatch(r"[0-9]{10}(?:[0-9]{3})?", value):
            timestamp = int(value)
            result = datetime.fromtimestamp(timestamp / (1000 if len(value) == 13 else 1), UTC)
        else:
            try:
                result = datetime.fromisoformat(value)
            except ValueError:
                result = parsedate_to_datetime(value)
        return result.replace(tzinfo=UTC) if result.tzinfo is None else result.astimezone(UTC)
    except (ValueError, OverflowError, OSError):
        return None


def _element_field(item, location, attr: str):
    if location is None:
        node = item
    elif result := _select(item, location, 1):
        node = result[0]
    else:
        return None
    if attr == "html":
        return html.tostring(node, encoding="unicode", with_tail=False)
    if attr == "text":
        return "".join(
            element
            for element in node.xpath(
                ".//text()[not(ancestor::script or ancestor::style or ancestor::iframe)]"
            )
        )
    return node.get(attr)


@dataclass
class Entry:
    url: str
    title: str
    author: str | None
    published_at: datetime | None
    body: Body


@dataclass
class Extraction:
    items_matched: int
    items_parsed: int
    entries: list[tuple[Entry, str | None]]
    warnings: list[str] = field(default_factory=list)
    not_modified: bool = False

    def preview(self, duration_ms: int) -> PreviewResult:
        return PreviewResult(
            samples=[
                PreviewSample(
                    title=entry.title,
                    published_at=entry.published_at,
                    link=link,
                    body_excerpt=entry.body.text[:480],
                )
                for entry, link in self.entries
            ],
            diagnostics=PreviewDiagnostics(
                items_matched=self.items_matched,
                items_parsed=self.items_parsed,
                duration_ms=duration_ms,
                warnings=self.warnings,
            ),
        )


def _list_rows(
    response: httpx.Response,
    spec: ScraperSpec,
    rules: Rules,
    limit: int,
    stored: set[str],
    *,
    preview: bool,
    shared: bool,
    redact: SecretRedactor,
) -> tuple[int, list[Entry], int]:
    if spec.is_html:
        document = _html_document(response_markup(response))
        if document is None:
            return 0, [], 0
        items = _select(document, rules.list_rule, MAX_DOM_NODES)
    else:
        try:
            items = _value(response.json(), rules.list_rule)
        except (ValueError, RecursionError):
            raise AppError(502, "SPEC_INVALID", "上游响应无法按 JSON 读取。") from None
        if not isinstance(items, list):
            return 0, [], 0

    rows = []
    cached = 0
    base = str(response.request.url)
    for item in islice(items, 4 * limit) if preview else items:
        values = {}
        for name, (rule, location) in rules.fields.items():
            raw = (
                _element_field(item, location, rule.attr)
                if spec.is_html
                else _value(item, location)
            )
            value = str(raw).replace("\0", "").strip() if type(raw) in {str, int, float} else ""
            if name == "published_at":
                value = _date(value, rule.date_format)
            values[name] = value
        if (
            not values["title"]
            or not values["link"]
            or any(rule.required and not values[name] for name, (rule, _) in rules.fields.items())
        ):
            continue
        try:
            url = content_url(values["link"], base)
        except AppError:
            if preview:
                raise
            continue
        target = httpx.URL(url)
        if spec.url_filters.same_domain_only and target.host != httpx.URL(base).host:
            continue
        canonical = normalized_url(url, omit_sensitive=True)
        if len(canonical) > 2048 or not rules.accepts(canonical):
            continue
        if digest(canonical) in stored:
            if (not shared or public_target(target)) and redact(canonical) == canonical:
                cached += 1
            continue
        if len(rows) == limit:
            continue
        markup = values.get("content") or values.get("summary")
        rows.append(
            Entry(
                url,
                values["title"][:4096],
                values.get("author"),
                values.get("published_at"),
                feed_body(markup[:MAX_BODY_CHARS], url) if markup else EMPTY_BODY,
            )
        )
        if preview and len(rows) == limit:
            break
    return len(items), rows, cached


def _detail_body(response: httpx.Response, rules: Rules, spec: ScraperSpec) -> Body:
    markup = response_markup(response)
    base = str(response.request.url)
    if rules.body:
        document = _html_document(markup)
        if document is not None and (nodes := _select(document, rules.body, 1)):
            if nodes[0].tag not in DISCARD:
                selected = html.tostring(nodes[0], encoding="unicode", with_tail=False)
                if (body := feed_body(selected, base)).text:
                    return body
    return article_body(markup, base) if spec.detail_fetch.fallback_trafilatura else EMPTY_BODY


PageLoader = Callable[[str], Awaitable[httpx.Response]]


async def extract(
    spec: ScraperSpec,
    client: SafeHttpClient,
    credentials: dict,
    *,
    shared: bool,
    preview: bool = False,
    existing_urls: set[str] | None = None,
    same_entry_origin: bool = False,
    load_list: PageLoader | None = None,
    load_detail: PageLoader | None = None,
) -> Extraction:
    rules = validate_spec_safety(spec)
    if shared and credentials:
        raise invalid_spec()
    entry_url = content_url(credentials.get("entry_url") or spec.entry_url)
    access_origin = origin(entry_url)
    secrets = set(credential_values(credentials))
    headers = feed_headers(credentials)
    if spec.http.accept_language and "accept-language" not in httpx.Headers(headers):
        headers["Accept-Language"] = spec.http.accept_language

    def allowed(target: httpx.URL) -> bool:
        found = sensitive_params(target)
        secrets.update(found)
        return not shared or public_target(target)

    def entry_allowed(target: httpx.URL) -> bool:
        return allowed(target) and (
            not (credentials or same_entry_origin) or origin(target) == access_origin
        )

    if not entry_allowed(client.validate_url(entry_url)):
        raise AppError(400, "SSRF_BLOCKED", "列表地址超出允许访问的范围。")
    response = (
        await load_list(entry_url)
        if load_list
        else await client.get(entry_url, headers=headers, target_allowed=entry_allowed)
    )
    if not entry_allowed(response.request.url):
        raise AppError(400, "SSRF_BLOCKED", "列表地址超出允许访问的范围。")
    if response.status_code == 304 and not preview:
        return Extraction(0, 0, [], not_modified=True)
    if response.status_code != 200:
        raise AppError(502, "PROVIDER_UNAVAILABLE", "无法读取列表页面，请检查地址或凭据。")
    base = content_url(str(response.request.url))
    host = httpx.URL(base).host

    def article_allowed(target: httpx.URL) -> bool:
        return allowed(target) and (not spec.url_filters.same_domain_only or target.host == host)

    limit = min(spec.max_items, PREVIEW_LIMIT) if preview else spec.max_items
    matched, rows, cached = await asyncio.to_thread(
        _list_rows,
        response,
        spec,
        rules,
        limit,
        existing_urls or set(),
        preview=preview,
        shared=shared,
        redact=SecretRedactor(secrets),
    )
    seen = set()
    details_left = (
        (2 if preview else 10) if load_detail else (PREVIEW_DETAILS if preview else limit)
    )

    async def check_entry(entry: Entry, detail: bool) -> tuple[Entry, bool]:
        target = client.validate_url(entry.url)
        if not article_allowed(target):
            raise AppError(400, "SSRF_BLOCKED", "正文链接超出允许访问的范围。")
        await client.validate_target(target)
        if not detail:
            return entry, False
        try:
            page = (
                await load_detail(entry.url)
                if load_detail
                else await client.get(
                    entry.url,
                    headers=headers if origin(target) == access_origin else None,
                    target_allowed=article_allowed,
                )
            )
            if not article_allowed(page.request.url):
                raise AppError(400, "SSRF_BLOCKED", "正文链接超出允许访问的范围。")
            if page.status_code != 200:
                return entry, True
            body = await asyncio.to_thread(_detail_body, page, rules, spec)
        except AppError as error:
            if error.code == "SSRF_BLOCKED":
                raise
            return entry, True
        if body.text:
            entry.body = body
            return entry, False
        return entry, True

    results: list[tuple[Entry, bool, bool, str]] = []
    # 单个采集任务逐篇渲染详情，避免占满沙箱并发名额。
    parallel = 1 if load_detail else PARALLEL_DETAILS
    for offset in range(0, len(rows), parallel):
        pending = []
        duplicates = []
        for row in rows[offset : offset + parallel]:
            key = digest(normalized_url(row.url, omit_sensitive=True))
            duplicate = key in seen
            seen.add(key)
            duplicates.append((duplicate, key))
            detail = (
                details_left > 0
                and not duplicate
                and spec.detail_fetch.enabled
                and (
                    not row.body.text or len(row.body.text) < spec.detail_fetch.min_list_body_chars
                )
            )
            details_left -= int(detail)
            pending.append(check_entry(row, detail))
        # 等待整批结束，避免出错后让同批网络请求脱离本次试跑生命周期。
        for result, (duplicate, key) in zip(
            await asyncio.gather(*pending, return_exceptions=True), duplicates, strict=True
        ):
            if isinstance(result, BaseException):
                raise result
            entry, failed = result
            results.append((entry, duplicate, failed, key))

    redact = SecretRedactor(secrets)
    warnings = []
    if not rows and not cached:
        warnings.append("没有匹配到含有效标题和链接的条目，请调整抓取规范。")
    if any(failed for _, _, failed, _ in results):
        warnings.append("部分详情未返回可提取的正文，已尽可能保留列表内容。")
    entries = []
    parsed = cached
    counted = set()
    for entry, duplicate, _, key in results:
        if duplicate:
            parsed += not preview and key in counted
            continue
        link = display_url(entry.url, redact, canonical=True)
        body = Body(
            cleaned_text(entry.body.markdown, redact), cleaned_text(entry.body.text, redact)
        )
        clean = Entry(
            entry.url,
            cleaned_text(entry.title, redact)[:1024],
            cleaned_text(entry.author, redact)[:255] if entry.author else None,
            entry.published_at,
            body,
        )
        if body.text and link:
            counted.add(key)
            parsed += 1
        if preview or (link and body.text):
            entries.append((clean, link))
    return Extraction(matched, parsed, entries, warnings)


async def run_preview(
    spec: ScraperSpec,
    client: SafeHttpClient,
    credentials: dict,
    *,
    shared: bool,
    same_entry_origin: bool = False,
) -> PreviewResult:
    started = perf_counter()
    try:
        async with asyncio.timeout(PREVIEW_TIMEOUT):
            result = await extract(
                spec,
                client,
                credentials,
                shared=shared,
                preview=True,
                same_entry_origin=same_entry_origin,
            )
    except TimeoutError:
        raise AppError(504, "FETCH_TIMEOUT", "抓取试跑超过 15 秒，请缩小规则范围后重试。") from None
    return result.preview(round((perf_counter() - started) * 1000))
