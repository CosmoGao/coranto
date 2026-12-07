from coranto_cli.commands import fields, page_options, resource_id

SOURCE_TYPES = ("rss", "search", "ai_declarative", "ai_sandbox", "wechat_bridge")
HEALTH = ("healthy", "degraded", "failing", "paused")


def list_sources(args, client):
    return client.request(
        "GET",
        "/sources",
        params=fields(args, "q", "source_type", "health_status", "page", "page_size"),
    )


def get_source(args, client):
    return client.request("GET", f"/sources/{args.id}")


def fetch_source(args, client):
    return client.request("POST", f"/sources/{args.id}/fetch")


def list_tags(_args, client):
    return client.request("GET", "/tags")


def register(commands, add):
    sources = add(commands, "sources", help="Read subscriptions and request a fetch.")
    sub = sources.add_subparsers(required=True)
    listing = add(
        sub,
        "list",
        list_sources,
        help="List subscriptions.",
        columns=("id", "title", "source_type", "health_status", "unread_count"),
    )
    listing.add_argument("--q")
    listing.add_argument("--type", dest="source_type", choices=SOURCE_TYPES)
    listing.add_argument("--health", dest="health_status", choices=HEALTH)
    page_options(listing)
    add(sub, "get", get_source, help="Show a source.").add_argument("id", type=resource_id)
    add(sub, "fetch", fetch_source, help="Queue a source fetch.").add_argument(
        "id", type=resource_id
    )

    tags = add(commands, "tags", help="Read personal tags.")
    add(
        tags.add_subparsers(required=True),
        "list",
        list_tags,
        help="List tags.",
        columns=("id", "name", "parent_id", "article_count"),
    )
