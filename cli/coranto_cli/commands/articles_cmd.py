from coranto_cli.client import CliError
from coranto_cli.commands import fields, page_options, resource_id

SORTS = ("published_desc", "fetched_desc", "importance_desc")
MODES = ("hybrid", "keyword", "semantic")
WINDOWS = ("24h", "72h", "7d")
ARTICLE_COLUMNS = ("id", "title", "source_title", "importance_score")
FILTERS = (
    "source_id",
    "tag_ids",
    "min_importance",
    "dedupe_clusters",
    "date_from",
    "date_to",
)


def list_articles(args, client):
    params = fields(
        args, *FILTERS, "group_id", "q", "is_read", "is_starred", "sort", "page", "page_size"
    )
    return client.request("GET", "/articles", params=params)


def get_article(args, client):
    article = client.request("GET", f"/articles/{args.id}")
    if not isinstance(article, dict):
        raise CliError("The server returned an invalid article.")
    if not args.content:
        article.pop("content_markdown", None)
        if isinstance(translation := article.get("translation"), dict):
            translation.pop("segments_json", None)
            translation.pop("translated_markdown", None)
    return article


def search_articles(args, client):
    return client.request(
        "GET", "/articles/search", params=fields(args, *FILTERS, "q", "mode", "limit")
    )


def mark_article(args, client):
    patch = fields(args, "is_read", "is_starred", "note")
    if not patch:
        raise CliError("Specify --read, --unread, --star, --unstar or --note.", 2)
    return client.request("PATCH", f"/articles/{args.id}/state", json=patch)


def list_clusters(args, client):
    return client.request(
        "GET", "/clusters", params=fields(args, "window", "multi_source_only", "page", "page_size")
    )


def get_cluster(args, client):
    return client.request("GET", f"/clusters/{args.id}")


def _article_filters(parser):
    parser.add_argument("--source-id", action="append", type=resource_id)
    parser.add_argument("--tag-id", dest="tag_ids", action="append", type=resource_id)
    parser.add_argument("--min-importance", type=int, choices=range(1, 6))
    parser.add_argument("--dedupe", dest="dedupe_clusters", action="store_true", default=None)
    parser.add_argument("--date-from")
    parser.add_argument("--date-to")


def _read_flags(parser):
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--read", dest="is_read", action="store_true", default=None)
    flags.add_argument("--unread", dest="is_read", action="store_false")


def register(commands, add):
    articles = add(commands, "articles", help="Read, search and mark articles.")
    sub = articles.add_subparsers(required=True)
    listing = add(
        sub, "list", list_articles, help="List visible articles.", columns=ARTICLE_COLUMNS
    )
    _article_filters(listing)
    _read_flags(listing)
    listing.add_argument("--group-id", type=resource_id)
    listing.add_argument("--q")
    listing.add_argument("--starred", dest="is_starred", action="store_true", default=None)
    listing.add_argument("--sort", choices=SORTS)
    page_options(listing)

    get = add(sub, "get", get_article, help="Show an article. Add --content for the full text.")
    get.add_argument("id", type=resource_id)
    get.add_argument("--content", action="store_true")

    search = add(
        sub, "search", search_articles, help="Search visible articles.", columns=ARTICLE_COLUMNS
    )
    _article_filters(search)
    search.add_argument("q", metavar="query")
    search.add_argument("--mode", choices=MODES)
    search.add_argument("--limit", type=int)

    mark = add(sub, "mark", mark_article, help="Update reading, star or note state.")
    _read_flags(mark)
    stars = mark.add_mutually_exclusive_group()
    stars.add_argument("--star", dest="is_starred", action="store_true", default=None)
    stars.add_argument("--unstar", dest="is_starred", action="store_false")
    mark.add_argument("id", type=resource_id)
    mark.add_argument("--note")

    clusters = add(commands, "clusters", help="Read event clusters.")
    sub = clusters.add_subparsers(required=True)
    listing = add(
        sub,
        "list",
        list_clusters,
        help="List recent event clusters.",
        columns=("id", "title", "article_count", "source_count"),
    )
    listing.add_argument("--window", choices=WINDOWS)
    listing.add_argument("--multi-source-only", action="store_true", default=None)
    page_options(listing, flexible=True)
    add(sub, "get", get_cluster, help="Show a cluster.").add_argument("id", type=resource_id)
