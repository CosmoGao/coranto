from coranto_cli.commands import fields, page_options, resource_id


def list_packs(args, client):
    return client.request(
        "GET", "/source-packs", params=fields(args, "q", "category", "page", "page_size")
    )


def get_pack(args, client):
    return client.request("GET", f"/source-packs/{args.id}")


def subscribe(args, client):
    return client.request(
        "POST",
        f"/source-packs/{args.id}/subscribe",
        json=fields(args, "group_id", "create_group_name", "source_ids"),
    )


def register(commands, add):
    packs = add(commands, "packs", help="Browse and subscribe to team source packs.")
    sub = packs.add_subparsers(required=True)
    listing = add(
        sub,
        "list",
        list_packs,
        help="List source packs.",
        columns=("id", "name", "category", "source_count", "is_official"),
    )
    listing.add_argument("--q")
    listing.add_argument("--category")
    page_options(listing)
    add(sub, "get", get_pack, help="Show a source pack.").add_argument("id", type=resource_id)
    subscribing = add(sub, "subscribe", subscribe, help="Subscribe to sources from a pack.")
    subscribing.add_argument("id", type=resource_id)
    group = subscribing.add_mutually_exclusive_group()
    group.add_argument("--group-id", type=resource_id)
    group.add_argument("--create-group", dest="create_group_name", metavar="NAME")
    subscribing.add_argument(
        "--source-id",
        dest="source_ids",
        type=resource_id,
        action="append",
        help="Subscribe to this source only. Repeat to select multiple sources.",
    )
