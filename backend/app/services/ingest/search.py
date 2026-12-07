from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.schemas.sources import ProviderOptions, SearchSourceConfig
from app.services.ingest.urls import SecretRedactor

DEFAULT_ENDPOINTS = {
    "tavily": "https://api.tavily.com/search",
    "brave": "https://api.search.brave.com/res/v1/web/search",
}
SAFE_SEARCH = {"off": 0, "moderate": 1, "strict": 2}


@dataclass(frozen=True)
class SearchResult:
    url: str
    title: str


@dataclass(frozen=True)
class SearchBatch:
    items_matched: int
    results: list[SearchResult]


class SearchProviderAdapter(Protocol):
    async def search(self, query: SearchSourceConfig) -> list[SearchResult]: ...
    async def search_batch(self, query: SearchSourceConfig) -> SearchBatch: ...


def provider_unavailable(message: str = "搜索服务暂不可用。") -> AppError:
    return AppError(502, "PROVIDER_UNAVAILABLE", message)


def host_matches(url: httpx.URL, domains: Sequence[str]) -> bool:
    host = url.raw_host.decode().lower().rstrip(".")
    return not domains or any(host == domain or host.endswith("." + domain) for domain in domains)


def _search_query(query: SearchSourceConfig) -> str:
    if not query.site_domains:
        return query.keywords
    sites = " OR ".join(f"site:{host}" for host in query.site_domains)
    return f"{query.keywords} ({sites})"


def _result_items(response: httpx.Response) -> dict:
    if response.status_code != 200:
        raise provider_unavailable()
    try:
        result = response.json()
    except ValueError:
        raise provider_unavailable("搜索服务返回了无效响应。") from None
    if not isinstance(result, dict):
        raise provider_unavailable("搜索服务返回了无效响应。")
    return result


@dataclass(repr=False)
class HttpSearchAdapter:
    client: SafeHttpClient
    base_url: str
    api_key: str | None
    options: ProviderOptions

    def endpoint(self, suffix: str) -> httpx.URL:
        url = self.client.validate_url(self.base_url)
        return (
            url
            if url.path.rstrip("/").endswith("/search")
            else url.copy_with(path=url.path.rstrip("/") + suffix)
        )

    async def search(self, query: SearchSourceConfig) -> list[SearchResult]:
        return (await self.search_batch(query)).results

    async def search_batch(self, query: SearchSourceConfig) -> SearchBatch:
        raise NotImplementedError

    def results(self, payload: object, query: SearchSourceConfig) -> SearchBatch:
        if not isinstance(payload, list):
            raise provider_unavailable("搜索服务返回了无效的结果列表。")
        redact = SecretRedactor([self.api_key] if self.api_key else [])
        found = []
        for item in payload:
            if not isinstance(item, dict) or not isinstance(url := item.get("url"), str):
                continue
            try:
                if not host_matches(httpx.URL(url), query.site_domains) or redact(url) != url:
                    continue
            except (httpx.InvalidURL, ValueError):
                continue
            title = item.get("title")
            found.append(SearchResult(url, redact(title) if isinstance(title, str) else ""))
        return SearchBatch(len(payload), found)

    def bearer_headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers


class SearXNGAdapter(HttpSearchAdapter):
    async def search_batch(self, query: SearchSourceConfig) -> SearchBatch:
        params: dict[str, str | int] = {"q": _search_query(query), "format": "json"}
        if self.options.language:
            params["language"] = self.options.language
        if self.options.engines:
            params["engines"] = self.options.engines
        if self.options.safe_search:
            params["safesearch"] = SAFE_SEARCH[self.options.safe_search]
        url = self.endpoint("/search").copy_merge_params(params)
        response = await self.client.get(str(url), headers=self.bearer_headers())
        return self.results(_result_items(response).get("results"), query)


class TavilyAdapter(HttpSearchAdapter):
    async def search_batch(self, query: SearchSourceConfig) -> SearchBatch:
        if not self.api_key:
            raise provider_unavailable("请先配置 Tavily API Key。")
        payload = {"query": query.keywords, "max_results": query.max_results_per_run}
        if query.site_domains:
            payload["include_domains"] = query.site_domains
        if self.options.safe_search:
            payload["safe_search"] = self.options.safe_search != "off"
        if self.options.language:
            payload["language"] = self.options.language.lower().split("-")[0]
        response = await self.client.request(
            "POST", str(self.endpoint("/search")), headers=self.bearer_headers(), json=payload
        )
        return self.results(_result_items(response).get("results"), query)


class BraveSearchAdapter(HttpSearchAdapter):
    async def search_batch(self, query: SearchSourceConfig) -> SearchBatch:
        if not self.api_key:
            raise provider_unavailable("请先配置 Brave API Key。")
        term = _search_query(query)
        if len(term) > 600 or len(term.split()) > 75:
            raise AppError(422, "INVALID_SEARCH_QUERY", "请缩短 Brave 搜索关键词或减少站点数量。")
        params: dict[str, str | int] = {"q": term, "count": query.max_results_per_run}
        if self.options.language:
            params["search_lang"] = self.options.language.lower().split("-")[0]
        if self.options.safe_search:
            params["safesearch"] = self.options.safe_search
        url = self.endpoint("/res/v1/web/search").copy_merge_params(params)
        response = await self.client.get(
            str(url), headers={"Accept": "application/json", "X-Subscription-Token": self.api_key}
        )
        data = _result_items(response)
        web = data.get("web")
        if web is None and isinstance(data.get("query"), dict):
            return SearchBatch(0, [])
        return self.results(web.get("results") if isinstance(web, dict) else None, query)


@dataclass
class MockSearchAdapter:
    results: Sequence[SearchResult] = ()

    async def search(self, query: SearchSourceConfig) -> list[SearchResult]:
        return list(self.results)

    async def search_batch(self, query: SearchSourceConfig) -> SearchBatch:
        return SearchBatch(len(self.results), await self.search(query))


ADAPTERS = {"searxng": SearXNGAdapter, "tavily": TavilyAdapter, "brave": BraveSearchAdapter}
