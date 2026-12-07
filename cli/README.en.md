# Coranto CLI

[简体中文](README.md)

Use a user API key to manage subscriptions and team source packs, search articles, inspect clusters, generate reports and export Markdown from your Coranto instance. Use Python 3.12 or later and run these installation commands from the repository root.

```sh
uv tool install ./cli
# Or pip install ./cli
# Run directly from the checkout
uv run --directory cli coranto --help
```

## Configure a server and API key

Create a key in **Personal settings → API keys** and grant the scopes required by the commands you use.

```sh
# Enter the key at the hidden prompt
coranto config set --profile work --server https://coranto.example.com
coranto --profile work config show -o json
coranto --profile work whoami -o json
coranto --profile work config clear
```

For automation, inject `CORANTO_API_KEY` from your credential store and run `CORANTO_SERVER=https://coranto.example.com coranto whoami -o json`. To save a key in a profile, pass it through standard input.

```sh
printf '%s\n' "$CORANTO_API_KEY" | coranto config set --api-key-stdin \
  --profile work --server https://coranto.example.com
```

`--server`, `--profile` and `--config` take precedence over `CORANTO_SERVER`, `CORANTO_PROFILE` and `CORANTO_CONFIG`. Server and key environment variables override the selected profile. The default profile is `default`, and the default file is `${XDG_CONFIG_HOME:-~/.config}/coranto/config.json`. On POSIX, the CLI creates the configuration directory with mode `0700` and writes the file atomically with mode `0600`. `config show` displays a masked key. On Windows, use a configuration directory with per-user access controls or inject credentials through the environment.

Cleartext HTTP is allowed by default for loopback addresses such as `http://localhost:8080`. To send credentials over HTTP elsewhere, explicitly pass `--allow-insecure-http` or set `CORANTO_ALLOW_INSECURE_HTTP=1`. The client warns on stderr when it sends a key over cleartext HTTP.

## Command reference

Run `coranto <group> <command> --help` for all options. Use the actual UUIDs returned by the server.

| Command | Scope |
| --- | --- |
| `config set`, `config show`, `config clear` | Local configuration |
| `whoami` | Any valid API key |
| `sources list [--q] [--type] [--health] [--page] [--page-size]`, `sources get <id>` | `read:sources` |
| `sources fetch <id>` | `write:sources` |
| `packs list [--q] [--category] [--page] [--page-size]`, `packs get <id>` | `read:sources` |
| `packs subscribe <id> [--group-id ID \| --create-group NAME] [--source-id ID …]` | `write:sources` |
| `tags list`, `clusters list [--window 24h\|72h\|7d] [--multi-source-only]`, `clusters get <id>` | `read:articles` |
| `articles list [--source-id] [--tag-id] [--q] [--unread\|--read] [--starred] [--min-importance] [--dedupe] [--date-from] [--date-to] [--sort]`, `articles get <id> [--content]`, `articles search <query> [--mode hybrid\|keyword\|semantic] [--limit] [--source-id] [--tag-id]` | `read:articles` |
| `articles mark <id> [--read\|--unread] [--star\|--unstar] [--note]` | `write:articles` |
| `templates list`, `reports list [--page] [--page-size]`, `reports get <id>`, `reports export <id> [--out FILE.md]` | `read:reports` |
| `reports generate [--title] [--template-id] [--extra] [selection options] [--wait\|--async] [--export FILE.md]` | `write:reports`. Export also uses `read:reports` |

```sh
coranto sources list --type rss
coranto packs list --q "infrastructure" -o json
coranto packs get "$PACK_ID" -o json
coranto packs subscribe "$PACK_ID" --create-group "Team monitoring" -o json
coranto articles search "infrastructure" --mode hybrid --limit 10 -o json
coranto reports generate --q "infrastructure" --max-articles 12 \
  --extra "Summarize developments and cite the source articles" --export briefing.md -o json
coranto reports generate --extra "Summarize my current selection basket" --async -o json
coranto reports export "$REPORT_ID" --out briefing.md
```

`packs subscribe` subscribes to all available sources in a pack by default. Repeat `--source-id` to pick a subset. Creating a group reuses a personal group with the same name. Existing subscriptions keep their original groups.

Supply `--template-id` or `--extra` when generating a report. `templates list` returns the built-in, shared, and personal templates you can use. Repeat `--article-id` to choose articles in order, or select articles using `--q`, `--tag-id`, `--source-id`, date bounds and `--dedupe`. Without selection options, the server uses your basket. `--wait` is the default and reads SSE until the report is complete, including citations and usage. With `--async`, use the returned ID to check progress with `reports get` and export after completion. For `reports export` without `--out`, table mode writes Markdown to stdout and JSON mode puts it in `content_markdown`.

The default output mode is `table`. In `--output json` mode (or `-o json`), a successful command writes one JSON value to stdout. Progress, errors and warnings go to stderr. Regular HTTP I/O defaults to a 30-second timeout, and SSE reads default to 600 seconds. Use `--timeout` to set a timeout up to 600 seconds.

| Exit code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Server, network, streaming or file error |
| 2 | Invalid arguments or configuration |
| 3 | Authentication or permission failure (401 / 403) |
| 4 | Resource is missing or inaccessible (404) |
| 5 | Rate or quota limit reached (429 or the corresponding SSE error) |

See the [Coranto API reference](../docs/api.md) for endpoint and reverse proxy details.
