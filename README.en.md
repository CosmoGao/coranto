# Coranto (邸报)

[简体中文](./README.md)

**Coranto** is a self-hosted, **AI-native multi-user intelligence aggregation, processing, display, and report generation platform** designed for individuals and small teams (3–20 users).

Named after the 17th-century *coranto* (*currents of news*, the direct forerunner of the modern *gazette*) and paired with the Chinese name **邸报** (*Dibao*, historical curated news dispatches for decision-makers).

> Phases 1–4 are implemented on the main branch. See [GitHub Releases](https://github.com/CosmoGao/coranto/releases) for released images and [`docs/plan.md`](./docs/plan.md) for the full plan.

## Core Features

- Public sources share fetching and baseline enrichment. Private sources, subscription groups, personal tags, reading states, private templates, and reports are isolated per user.
- RSS and Atom support feed discovery, OPML import and export, and full-text extraction. Search sources use configurable providers.
- Build declarative scrapers from natural-language instructions in the AI Scraper Studio. Preview results, refine the rules in conversation, save a scheduled source, and roll back to an earlier rule version.
- Sources and the Intelligence Wall surface consecutive failures, empty results, and drops in parsing rates. For declarative scrapers, run a diagnosis and review the proposed rule changes and preview samples before applying a repair.
- Follow WeChat Official Accounts through WeWe-RSS or RSSHub, or import a single shared article from Sources or Reader. Imported articles are deduplicated, stored in a private subscription, and sent to AI enrichment.
- Asynchronous enrichment produces translated titles, summaries, key points, suggested tags, and importance scores. Full-text bilingual translation is available on demand or automatically per subscription.
- Filter the reader to failed summaries and select the articles to retry on the current page. The confirmation shows how many articles use the personal quota or shared budget. After submission, you can check each result. An administrator with access to a shared article can retry its summary.
- A global **Processing Queue** button and right-side drawer in the sidebar and mobile header unify AI summaries, full-text translations, and embeddings across every page. It shows live active counts, sanitized native CLI concurrency slots, and recent retry batches, with single/bulk retry, one-click retry-all-failed (beyond the 100-article page cap, with personal vs. shared quota breakdown), and safe cancellation of pending jobs.
- The Queue and Basket buttons in the desktop sidebar and mobile header show `99+` for counts above 99. Open either drawer for exact figures. Desktop tooltips and screen reader labels also give the full counts.
- Built on the unified **Editorial Gazette** visual system and an original geometric vermilion brand mark across the entire application—covering Reader, Intelligence Wall, Reports, Sources & AI Scraper Studio, Tags, Personal Settings, System Administration, Processing Queue & Basket drawers, and Login/Setup pages—with paper-and-ink light mode and warm-charcoal dark mode. Powered by a minimal auditable CSS reset (zero CSS framework bloat), shared accessible Tabs and keyboard `ActionMenu`, restrained 120–180ms micro-transitions (strictly honoring `prefers-reduced-motion: reduce`), and four content-shaped skeleton variants. All typography and icons are self-hosted (zero external CDN requests, with `/site.webmanifest` explicitly served as `application/manifest+json`) and verified against WCAG 2.1 AA contrast and site-wide `axe-core` checks.
- The Reader uses a collapsible three-pane desktop layout (reading canvas ≥55% width, opening directly to article prose above the fold). When viewing the original or translation alone, the toolbar, title, summary, and text share a centered column that adapts to the pane up to 800px wide. The Reader also supports one-click immersive bilingual comparison, keyboard shortcuts, and bulk reading actions. The Intelligence Wall uses an independent two-column flow layout with unified hot-event cards, grouped columns, live incoming stream, trending tags, and highlighted unhealthy-source alerts.
- The report workbench combines quick and collapsible advanced filters, a persistent selection basket, and built-in, team-shared, and personal templates. Reports stream over SSE and render in a centered publication measure (`68ch–72ch`) with collapsed generation metadata, compact superscript inline citations, archival snapshots, and Markdown export.

## Phase 3 Features

- **Tier 2 sandboxed scraping**. Render dynamic JavaScript pages in Scraper Studio, preview DOM and JSON extraction, and save the resulting rules as a scheduled, versioned source. [Sandbox configuration and limits](#render-dynamic-sites-in-scraper-studio)
- **Cross-source semantic deduplication and event clustering**. With a compatible 1536-dimensional embedding model, merge near-duplicates in the Reader and compare event coverage on the Intelligence Wall. Clusters and article selections respect each user's subscriptions. Ingestion and reading work without embeddings.
- **Custom Intelligence Wall and presentation mode**. Add, hide, resize, and reorder eight widget types, including tag and source feeds. Layouts are saved per user. Fullscreen presentation supports a theme switch, optional clock, refresh interval, and last-sync time.
- **Scheduled briefings and delivery**. Generate daily, weekly, or Cron briefings with source citations and archive them automatically. Optionally deliver them via Feishu bot, SMTP, or generic Webhook and track the results. [Scheduled briefing setup](#configure-scheduled-briefings-and-delivery)

## Phase 4 Integrations

### API keys, REST API, and MCP

From the sidebar account area, open **Personal settings → API keys**. Grant the scopes your client needs and save the complete key in your credential store when it appears. The REST API uses the `/api/v1` prefix. It searches articles visible to the key owner, lists sources and reports, and can generate reports asynchronously from filtered material.

Connect an MCP client using **Streamable HTTP** at `https://coranto.example.com/api/v1/mcp` with the header `Authorization: Bearer <API Key>`. Grant the `mcp` scope and the scopes for the tools you use, such as `read:articles` for article search or `write:reports` for report generation. Configure streaming on any upstream Zoraxy or Nginx proxy. [REST and MCP reference](./docs/api.md) · [Reverse proxy setup](#https-reverse-proxy-with-zoraxy-or-nginx)

Install the official CLI from the repository root and enter the key at the prompt.

```bash
uv tool install ./cli
coranto config set --server https://coranto.example.com
coranto whoami -o json
coranto articles search "infrastructure" --mode hybrid -o json
coranto packs list -o json
```

For automation, inject `CORANTO_SERVER` and `CORANTO_API_KEY` from your credential store. [CLI installation and commands](./cli/README.en.md)

### Feishu OAuth and OpenID Connect

Complete initial setup with a local account. In **System administration → Single sign-on**, add a Feishu or OIDC provider with its client ID and secret. OIDC also requires an issuer URL. Register the displayed callback at the identity provider, for example `https://coranto.example.com/api/v1/auth/oauth/<slug>/callback`. Match the public hostname and nondefault port exactly. Set `CORANTO_PUBLIC_BASE_URL` to pin the public origin behind an HTTPS proxy.

You can also manage providers through the environment variables below. Their callback slugs are `feishu` and `oidc`. Environment-managed providers appear read-only in the admin UI, and client secrets are write-only. With no provider configured, the external sign-in option is disabled and local password sign-in is available. Automatic registration and verified-email linking are off by default. Existing users can link an identity from **Personal settings → External accounts**.

Feishu user info can include a user email (`email`) and an enterprise email (`enterprise_email`). The endpoint omits the `email_verified` flag. Enable automatic linking for Feishu apps whose email data you trust, and configure **Allowed email domains** as needed. Coranto checks both addresses for a match and applies the domain allowlist to the matching account's email. If the addresses match two different accounts, link manually. Automatic registration and manual linking prefer a valid enterprise email. Generic OIDC still requires the boolean `email_verified: true`. [Feishu user info API](https://open.feishu.cn/document/server-docs/authentication-management/login-state-management/get)

### Team source packs and templates

- In **Sources → Team source packs**, publish a pack from your eligible public subscriptions. Team members can read recommendations and subscribe to several sources in an existing or new group. The new subscriptions reuse the sources and existing articles, while existing subscriptions keep their settings. Authors and admins can edit or delete packs. Admins can mark a pack as official.
- In **Reports → Prompt templates**, choose private or shared visibility. Team members can use a shared template in reports and scheduled briefings, or copy a system or shared template to their personal library. Authors and admins can withdraw a shared template while keeping its original owner. Other members can choose a replacement for affected schedules. Archived reports keep their template snapshots.

## Tech Stack

- **Backend & Workers**: Python (FastAPI + async worker)
- **Frontend**: React + TypeScript (following the pinned `v1.0.0` UI & VI baseline in [`docs/frontend-standard/`](./docs/frontend-standard/) and the Editorial Gazette design & brand layer in [`docs/design-editorial-gazette.md`](./docs/design-editorial-gazette.md), offline-first with zero external CDN requests)
- **Database & Queue**: PostgreSQL (`pgvector`) + Redis
- **Deployment**: Self-hosted via Docker Compose

## Quick Start (Prebuilt GHCR Images)

For a new deployment, copy the example environment file from the repository root. Run the generator below twice to create independent random values for `CORANTO_SECRET_KEY` and `POSTGRES_PASSWORD`. Set them in `.env` and replace the password in `DATABASE_URL` with the same PostgreSQL password. Percent-encode the password in the connection URL if it contains URL reserved characters. Store `.env` and the keys securely.

```bash
cp .env.example .env
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

In production, pin `CORANTO_VERSION` to a published and verified release tag. Build from source to try unreleased features. `backend` and `worker` share `ghcr.io/cosmogao/coranto-backend`. The Web and Tier 2 services use `ghcr.io/cosmogao/coranto-web` and `ghcr.io/cosmogao/coranto-sandbox` respectively. The optional `cli` profile uses the matching `ghcr.io/cosmogao/coranto-cli-runner` image. The default binding is `CORANTO_BIND_ADDR=127.0.0.1`, with the app available at `http://127.0.0.1:8080`.

```bash
docker compose up -d --wait
curl -fsS http://127.0.0.1:8080/api/v1/healthz
curl -fsS http://127.0.0.1:8080/api/v1/readyz
curl -fsS http://127.0.0.1:8080/api/v1/version
```

Both `healthz` and `readyz` should return `{"status":"ok"}`. `readyz` checks PostgreSQL and Redis. `GET /api/v1/version` returns the image's build `version` and `commit` without requiring login. CI images expose a seven-character commit SHA. A default source build returns `{"version":"dev","commit":""}`.

Open `http://127.0.0.1:8080` to create the first administrator. New passwords must contain at least 10 characters. For a team deployment, complete setup through a restricted entry point before opening access. In System Administration → LLM Provider, select a preset (including Xiaomi MiMo pay-as-you-go and China Token Plan) or enter a custom OpenAI-compatible base URL. Enter the API key and fetch the model list to search and select IDs for the light and reasoning models. You can also enter a model or endpoint ID directly. When changing the saved address, supply a new credential or clear the saved one. For private self-hosted endpoints, add the exact hostname to `CORANTO_PROVIDER_HOST_ALLOWLIST`.

The light and reasoning models each have their own thinking mode and low, medium, or high effort when thinking is enabled. The available controls depend on the upstream model. Xiaomi MiMo uses a thinking toggle. Coranto retries with the endpoint's defaults if it rejects the thinking parameters. When upgrading from `v0.2.0`, the backend applies `0014_llm_provider_thinking_config` automatically, and existing providers use their endpoint's default thinking settings. [Xiaomi MiMo thinking mode](https://platform.xiaomimimo.com/docs/en-US/usage-guide/passing-back-reasoning_content)

Add members and set daily token quotas as needed. An individual limit of `0` allows unlimited use, while a shared limit of `0` blocks shared processing. Individual quotas, shared processing quotas, native CLI daily call limits and Token Usage Audit all follow the instance time zone. Changes saved in **System Administration → Users & Daily Quotas → Quota & Audit Timezone** take effect immediately in both the backend and the worker. Without an override, the instance uses `CORANTO_QUOTA_TIMEZONE`, then `TZ`, then `Asia/Shanghai`. Configure a search provider in System Administration before adding search sources.

Starting with v0.5.0, embedding providers have their own global default. Add an OpenAI-compatible service in the optional embedding section on the same page. Choose a preset such as OpenRouter, enter your credentials, and fetch the catalog or type a model ID. Save and test that `/embeddings` returns 1536 dimensions before making it the global embedding default. Embeddings count toward token usage and daily quotas. Ingestion, summaries, translations, reports, and keyword search work without embeddings. Once enabled, the worker backfills skipped articles in batches, even without a default chat provider.

Before upgrading from v0.4.0, [verify your backups](#backup-before-upgrades-and-rollback) and retain the original `CORANTO_SECRET_KEY` and any `CORANTO_SECRET_KEY_PREVIOUS` still in use. The online migration from `0019` to `0020` copies existing embedding configurations, re-encrypts credentials, and preserves only the previously effective default. If embedding providers or usage references exist, restore data, configuration and keys from the same pre-upgrade recovery point to roll back. [Migration details](docs/architecture-embedding-providers.md) · [v0.5.0 image pins and upgrade steps](https://github.com/CosmoGao/coranto/releases/tag/v0.5.0)

## Process articles with a CLI subscription

[v0.3.0](https://github.com/CosmoGao/coranto/releases/tag/v0.3.0) adds browser sign-in for four native CLIs and per-source control over automatic summaries. When upgrading from v0.2.4, back up the deployment, update the Compose file to the tagged version and start the new services before checking the database revision. Existing HTTP providers and default models carry over. Automatic summaries default to enabled, and sources inherit the global setting. [Upgrade from v0.2.4 to v0.3.0](#upgrade-from-v024-to-v030)

1. Use a runner image matching the backend, worker and web versions. Set `CORANTO_CLI_RUNNER_URL=http://cli-runner:8095` and a randomly generated shared `CORANTO_CLI_RUNNER_TOKEN` in the deployment environment, then run `docker compose --profile cli up -d --wait`. If the shared token is blank, the runner's health check stays available and all business endpoints return HTTP 503. Allow outbound access to the vendors’ authentication and inference endpoints. Include the persistent `cli_homes` volume in encrypted backups. Each provider UUID has a separate credential directory.
2. In Admin → LLM providers, create a native CLI provider, select an engine and start browser sign-in. Codex uses a device code, agy asks for an authorization code, CodeBuddy accepts the full localhost callback URL for the selected site, and Grok Build supports both device codes and callbacks. You can resume an unfinished setup from the provider list. Switching engines during creation removes the previous draft and its credentials.
3. After sign-in, select the light and reasoning models or enter their IDs manually. Enter a name and save. The first save checks the account catalog again. If the vendor rejects the credentials, sign in again in the same form. If the catalog is temporarily unavailable, retry saving when it recovers. After saving, test the light model. CodeBuddy may list built-in site models when its configuration service is offline. All four CLI engines can use the global embedding default configured separately on the same page.
4. To generate summaries on demand, turn off automatic AI enrichment on the same admin page. Enable individual sources to keep them on the automatic list. Readers can open other new articles immediately and generate a summary from the article detail using their own quota.

When editing an existing provider, sign in to the new CLI and select its models in an isolated directory. Cancel to keep using the original account and configuration. On save, the runner pauses credential access for that provider and keeps its old directory. It signs out the old account and removes the backup once the database confirms the change. Switching to HTTP follows the same sequence. If cleanup is interrupted, the form reports that the configuration was saved and a worker retries cleanup.

In the native CLI runtime card on the same page, check for updates to compare each running CLI with its official stable release. Select the upgrade action to download and verify the program. Provider cards refresh after activation. Each account keeps its credential directory, and failed upgrades can be retried.

You can check sign-in status and edit existing providers even when batch summaries occupy all inference slots. If the model catalog is busy, retry later or enter model IDs manually. Provider cards distinguish a disconnected runner, a busy runner, a timeout and a failed check. After an error, sign-in and sign-out stay disabled. Select **Check again** and wait for a fresh result. [Upgrade from v0.9.0 and roll back](#upgrade-from-v090-to-v091)

The v0.9.2 runner image includes Codex 0.177.3, agy 1.5.29, CodeBuddy 2.191.0 and Grok Build 1.0.106. Back up the entire `cli_homes` volume to preserve both the account directories and versions installed online under `.cli-runtime/`.

Starting in [v0.6.0](https://github.com/CosmoGao/coranto/releases/tag/v0.6.0), manual and scheduled reports, connection tests, drift diagnostics and AI Scraper Studio share the Redis-managed CLI slots used by summaries and translations. Open **Processing Queue** to see article job states and current CLI slot usage. [Upgrade from v0.5.2 and roll back](#upgrade-from-v052-to-v060)

Upgrading from v0.5.1 to [v0.5.2](https://github.com/CosmoGao/coranto/releases/tag/v0.5.2) requires no database migration. Keep your existing keys and the `cli_homes` credentials volume. If you temporarily lowered `CORANTO_WORKER_MAX_JOBS`, you can restore the default of `16` after upgrading all services together.

Check the runner’s global concurrency limit on the native CLI runtime card or in the provider editor. For example, a provider set to `8` can run at most four requests at a time when the runner limit is `4`. All providers share those four slots. You can still save `8` when the warning appears. Check the container’s available memory and process headroom before raising the global limit.

[v0.5.1](https://github.com/CosmoGao/coranto/releases/tag/v0.5.1) fixes the response parsing error that caused CodeBuddy connection tests and article processing to return HTTP 502. It also removes redundant requests that occurred when structured output depended on a disabled tool. Upgrading from v0.5.0 requires no database migration. Keep your existing keys and the `cli_homes` credentials volume. After upgrading, test the connection with an authorized CodeBuddy account, then process a test article and check the summary and token usage.

Deleting a CLI provider ends its sign-in sessions and clears its local credentials before removing the provider. Retry a failed deletion from the same card. Historical usage remains available.

Before rollout, use a real subscription for each CLI to verify browser sign-in, a paid inference request and reuse of the saved login after recreating the runner.

## Deploy a Portainer Stack

1. In a Docker Standalone environment, open **Stacks → Add stack → Web editor** and paste [`docker-compose.yml`](./docker-compose.yml) as-is. The production Compose file references images directly and injects container settings via `environment:`, so it can be deployed independently of a local `.env` file and source `build:` definitions.
2. Enter the variables below in the **Environment variables** panel. For a first deployment, follow Quick Start to generate an independent random password and key. To change the role password on an existing database volume, update it in PostgreSQL and synchronize `POSTGRES_PASSWORD` and `DATABASE_URL`.
3. Click **Deploy the stack**. From a host that can reach the published Web port, run the three Quick Start probes and confirm the version matches the selected images. Replace the example address with your entry point. [Portainer Stack documentation](https://docs.portainer.io/user/docker/stacks/add)

| Variable | Requirements and defaults |
| --- | --- |
| `CORANTO_VERSION` | Shared tag for all four Coranto images. Defaults to `latest`. Use a verified release tag in production. For digest pins, set the corresponding full `image` references in Compose for `backend`, `worker`, `web`, `sandbox`, and `cli-runner` when enabled. |
| `CORANTO_BIND_ADDR`, `CORANTO_PORT` | Host bind address and port for Web, defaulting to `127.0.0.1` and `8080`. Update the entry point and allowed origins when changing either value. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Initial role, password, and database for the bundled PostgreSQL. The password is required. The role and database both default to `coranto`. |
| `DATABASE_URL` | Required. Use `postgresql+asyncpg://` with the role, password, database name, and bundled address `postgres:5432` as shown in [`.env.example`](./.env.example). |
| `REDIS_URL` | Defaults to `redis://redis:6379/0` and uses the bundled persistent Redis. |
| `CORANTO_SECRET_KEY` | Required. The application encryption key must be at least 32 bytes. Keep it across restarts, upgrades, and restores. |
| `CORANTO_SECRET_KEY_PREVIOUS` | Optional. Leave blank in normal operation. During rotation, set it to the previous key for decrypting existing credentials. |
| `CORANTO_ALLOWED_ORIGINS` | Comma-separated browser origins with scheme, host, and any non-default port. Defaults to `http://localhost:8080,http://127.0.0.1:8080`. |
| `CORANTO_COOKIE_SECURE` | Defaults to `false` for local HTTP trials. Set to `true` for HTTPS. |
| `CORANTO_API_KEY_RATE_LIMIT_PER_MINUTE` | Defaults to `120` requests per minute per API key. `0` disables rate limiting. |
| `CORANTO_SHARED_DAILY_TOKEN_QUOTA`, `CORANTO_DEFAULT_USER_DAILY_TOKEN_QUOTA` | Fallback default shared daily budget and default individual daily budget (`2000000` and `200000`, up to `2^53 - 1`). In environment defaults, a shared budget of `0` pauses shared processing while an individual budget of `0` allows unlimited use. Administrators can also override the shared daily quota in **Admin → Users & Daily Quotas** (`limited`, `unlimited`, or `disabled`, or restore the environment default); database overrides take precedence and apply immediately across backend and worker processes without restarting. |
| `CORANTO_PROVIDER_HOST_ALLOWLIST` | Empty by default. Comma-separated exact hostnames for self-hosted model and search providers on private networks or custom ports. Link-local and cloud metadata addresses are always blocked. |
| `CORANTO_BRIDGE_HOST_ALLOWLIST` | Empty by default. Comma-separated exact hostnames for administrator-managed WeChat bridges, for example `wewe-rss,rsshub`. Matching hosts may use private addresses and custom ports. |
| `CORANTO_SMTP_HOST_ALLOWLIST` | Empty by default, so SMTP connects only to public networks. Set comma-separated exact relay hostnames to allow private SMTP addresses. Allowed ports are `25`, `465`, `587`, and `2525`. Link-local and cloud metadata addresses are always blocked. |
| `CORANTO_PUBLIC_BASE_URL`, `CORANTO_OAUTH_HOST_ALLOWLIST` | Empty by default. Set the public OAuth origin with scheme, hostname and nondefault port, or specify a comma-separated list of exact hosts for private identity providers, respectively. |
| `CORANTO_FEISHU_CLIENT_ID`, `CORANTO_FEISHU_CLIENT_SECRET`, `CORANTO_FEISHU_DISPLAY_NAME` | Empty by default. The ID and secret enable an environment-managed Feishu provider. Its default display name is “飞书”. |
| `CORANTO_FEISHU_AUTHORIZE_URL`, `CORANTO_FEISHU_TOKEN_URL`, `CORANTO_FEISHU_USERINFO_URL` | Empty values use the official Feishu endpoints. |
| `CORANTO_FEISHU_AUTO_REGISTER`, `CORANTO_FEISHU_DEFAULT_ROLE`, `CORANTO_FEISHU_ALLOWED_DOMAINS` | Defaults to `false`, `member`, and an empty allowlist. Set comma-separated domains to restrict the Feishu email used for automatic registration. |
| `CORANTO_OIDC_CLIENT_ID`, `CORANTO_OIDC_CLIENT_SECRET`, `CORANTO_OIDC_ISSUER_URL` | Empty by default. Set all three to enable an environment-managed OIDC provider. |
| `CORANTO_OIDC_DISPLAY_NAME`, `CORANTO_OIDC_SCOPES` | Empty values use “OIDC 单点登录” and `openid email profile`. Separate scopes with spaces. |
| `CORANTO_OIDC_AUTO_REGISTER`, `CORANTO_OIDC_DEFAULT_ROLE`, `CORANTO_OIDC_ALLOWED_DOMAINS` | Defaults to `false`, `member`, and an empty allowlist. Set comma-separated domains to require a matching verified email. |
| `CORANTO_SANDBOX_URL` | Defaults to `http://sandbox:8090` in Compose. Set an empty value to disable Tier 2 calls. |
| `CORANTO_SANDBOX_TOKEN` | Optional internal token. Backend, Worker, and sandbox use the same value. |
| `CORANTO_SANDBOX_MAX_CONCURRENCY` | Concurrent render slots, default `2`. |
| `CORANTO_SANDBOX_TIMEOUT_SECONDS` | Backend-to-sandbox call timeout, default `30` seconds. |
| `CORANTO_CLI_RUNNER_URL`, `CORANTO_CLI_RUNNER_TOKEN` | Optional native CLI runner URL (`http://cli-runner:8095` when using the `cli` profile) and shared high-entropy internal token used by backend, worker, and runner. |
| `CORANTO_CLI_RUNNER_MAX_CONCURRENCY` | Global concurrency cap for the native CLI runner. Defaults to `2` and must be a positive integer (blank or invalid values fall back to `2`). The active value is shown in the Admin **Native CLI runtime** card. Before raising this cap, check container headroom against the `cli-runner` defaults in `docker-compose.yml` (`mem_limit: 2048m`, `pids_limit: 512`, `cpus: 2.0`) so concurrent CLI subprocesses do not hit memory or PID limits. |
| `CORANTO_CLI_RUNNER_TIMEOUT_SECONDS`, `CORANTO_CLI_RUNNER_DEFAULT_TIMEOUT_SECONDS` | Default per-call timeout on the backend and runner sides for native CLI invocations, both `180` seconds (`30–600` supported). |
| `CORANTO_WORKER_MAX_JOBS`, `CORANTO_BASKET_LIMIT` | Worker concurrency and per-user basket capacity. Defaults to `16` and `200`. Keep `CORANTO_WORKER_MAX_JOBS` at `16` even with native CLI enabled: the worker gates CLI jobs through non-blocking Redis slots so fetching, embeddings, and deliveries are not starved during CLI batches. |
| `CORANTO_ENV`, `TZ`, `CORANTO_QUOTA_TIMEZONE` | `CORANTO_ENV` defaults to `production`, `TZ` defaults to `Asia/Shanghai`, and `CORANTO_QUOTA_TIMEZONE` is blank by default. Daily quotas and Token Usage Audit share the instance **Quota & Audit Timezone** with precedence `Admin UI database override > CORANTO_QUOTA_TIMEZONE > TZ > Asia/Shanghai`. Only standard IANA timezone names (such as `Asia/Shanghai`, `UTC`, `America/New_York`) are accepted; invalid environment values fail fast at startup. |

## HTTPS Reverse Proxy with Zoraxy or Nginx

1. Point the proxy at the Web service's published port. A proxy on the Docker host can use `http://127.0.0.1:8080`. Proxies in separate containers or on remote hosts need a reachable private address. Restrict access to this entry point to trusted proxies and keep the backend, PostgreSQL, and Redis on the internal network.
2. Preserve the public `Host`, including any non-default port. The trusted edge sets `X-Forwarded-Proto` and `X-Forwarded-For` from the actual connection, replacing any client-supplied forwarding headers. In Zoraxy's HTTP proxy rule, preserve the original host and verify the forwarded HTTPS scheme and client address. When Nginx terminates TLS directly, use `proxy_set_header Host $http_host;`, `proxy_set_header X-Forwarded-Proto $scheme;`, and `proxy_set_header X-Forwarded-For $remote_addr;`. [Zoraxy forwarding header documentation](https://github.com/tobychui/zoraxy/wiki/Custom-Headers) · [Nginx proxy documentation](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header)
3. Set `CORANTO_ALLOWED_ORIGINS` to the browser's full HTTPS origin using only the scheme, host, and any non-default port. Use `https://coranto.example.com` for standard port `443` and `https://coranto.example.com:5443` for port `5443`. Set `CORANTO_COOKIE_SECURE=true`, then test sign-in and subsequent actions through the HTTPS entry point.
4. Report generation uses SSE at `GET /api/v1/reports/{id}/stream`. Disable response buffering and caching for this path at every upstream proxy, and allow enough read time for events to continue arriving. For this path, Nginx can use `proxy_buffering off;`, `proxy_cache off;`, `gzip off;`, and `proxy_read_timeout 600s;`. The `600s` limit applies between successive reads and matches the bundled Web proxy. Generate a report through the actual HTTPS entry point and confirm that events arrive incrementally until completion. [Bundled Web proxy configuration](./docker/nginx.conf) · [Nginx read timeout documentation](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_read_timeout)
5. For the exact MCP path `/api/v1/mcp`, keep streaming enabled in Zoraxy or Nginx, disable request and response buffering, caching and compression, and use a read and write timeout of at least `600s`. Forward `Authorization`, `Origin`, `Mcp-Session-Id`, `MCP-Protocol-Version`, and `Last-Event-ID`, and pass through the response's `X-Accel-Buffering` and MCP headers. Connect your MCP client and call a read-only tool through the actual entry point. [Streaming proxy configuration and verification](./docs/api.md#zoraxy-与-nginx-流式反代)

## Follow WeChat Official Accounts and Import Articles

1. In System Administration, open WeChat Bridge Configuration to add and test a bridge. For internal endpoints or custom ports, set `CORANTO_BRIDGE_HOST_ALLOWLIST` and make sure both Backend and Worker can resolve and reach the service. Saved credentials can be replaced or cleared. [WeWe-RSS](https://github.com/cooderl/wewe-rss) · [RSSHub](https://github.com/DIYgod/RSSHub)
2. In Sources, create a WeChat Official Account source. For a managed bridge, enter a WeWe-RSS feed ID such as `MP_WXS_123456` or `all`, or enter a relative RSSHub route. You can also enter a public HTTPS feed URL directly. A signed URL or private credentials make that source private automatically.
3. In Sources or Reader, choose Import WeChat Article and paste an `mp.weixin.qq.com` share link. Coranto extracts the article asynchronously, deduplicates by URL and body, and runs AI enrichment against your daily quota.

Managed feed requests and redirects stay on the configured origin. Direct feeds, article fetches, and single-article imports use the public-network policy. Both policies block link-local and cloud metadata addresses. LLM and search services use their own `CORANTO_PROVIDER_HOST_ALLOWLIST`.

## Render Dynamic Sites in Scraper Studio

Open Sources → AI Scraper Studio. Choose Tier 2 or switch to it after Tier 1 detects a page that may need JavaScript. Generate and preview a spec, refine it as needed, then save the source for scheduled collection. Sources offers version history, rollback, and drift diagnosis.

Chromium runs in an isolated, read-only container as UID/GID `10001`. Its loopback proxy only connects to validated public addresses on ports `80` and `443`. Rendering uses bounded declarative actions, with source credentials sent only to the exact origin that owns them. Check `docker compose ps sandbox` if Tier 2 is unavailable. The core stack can start independently, for example with `docker compose up -d --wait web worker`.

## Generate a Report

1. Add a source or import an article. After ingestion, press `B` with an open article in the desktop Reader or use the basket action on the article or the Intelligence Wall.
2. Open Selection and Reports. Combine required, optional, and excluded tags with date, source, keyword, and reading-state filters. Add selected results to the same basket across searches. The basket persists per account and defaults to 200 articles. Set `CORANTO_BASKET_LIMIT` to change the limit.
3. Choose a prompt template and optionally add instructions, or generate using instructions alone. Reports with more than 15 articles or material over the context budget automatically summarize batches and synthesize the full set. You can see progress and cancel generation.
4. Open an inline citation such as `[1]` to inspect its title, source, and summary and jump to the article. Report History preserves the original template and article snapshots. Citations and Markdown exports stay available after an article is removed.
5. The worker keeps generating while you navigate away, reload, or briefly go offline. Return to the workbench or open the same report to resume watching its progress. For a failed or cancelled report, choose Retry Generation in the preview, report details, or Report History to reuse the original articles, template, and instructions.

## Configure Scheduled Briefings and Delivery

1. Optionally create a Feishu, SMTP, or generic Webhook channel under Selection and Reports, then use Test Delivery. Leave credential fields blank while editing to keep their saved values. Select Clear Credentials and save to remove them.
2. Create a briefing schedule with a daily or weekly time, or a five-field Cron expression such as `0 8 * * 1-5`. Cron runs must be at least 60 minutes apart. Set an IANA time zone, such as `Asia/Shanghai`, a lookback window, filters, and a template. Attach channels if desired. In daylight saving transitions, the scheduler skips nonexistent local times and runs once at repeated local times.
3. Use Run Now to check how the plan selects and summarizes articles. Generation uses the same citation checks, batching, and daily token quota as manual reports. With Skip if Empty enabled, empty runs produce no report or delivery. With it disabled, an empty briefing can be archived and sent without a model call.
4. View each delivery result under Run History or the report's Delivery History section, where failed deliveries can be retried. Network failures, HTTP 429/5xx, and SMTP 4xx can be retried up to three times after the initial attempt, with delays of 30, 120, and 300 seconds. Blocked destinations and permanent rejections fail immediately. Send This Report lets you select channels for any completed report.

Channel credentials use record-bound AES-256-GCM encryption. The UI and API expose credential status and masked destination hints. Feishu uses public HTTPS with optional v2 signing. Generic Webhooks accept public HTTP(S). Use HTTPS to send private reports or custom authentication headers. Both Webhook types validate DNS results, pin the connection IP, and block redirects. Generic Webhooks can sign `timestamp.raw_body` using the `X-Coranto-Timestamp` and `X-Coranto-Signature` headers. Receivers can use `X-Coranto-Delivery-Id` to deduplicate. If a connection drops before receipt can be confirmed, retries may cause duplicate delivery.

SMTP supports STARTTLS, TLS, and unauthenticated plaintext relays. SMTP credentials require TLS. DNS results are validated before connecting to the pinned IP, and TLS certificates are verified against the configured hostname. Email includes a plain-text and an escaped HTML body. [Feishu bot signing guide](https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot?lang=en-US)

## Local Source Builds and Hot Reload

Prepare a local `.env` as described in Quick Start, then choose a startup mode.

- Build the production stack (FastAPI, Worker, Nginx Web, and the Tier 2 sandbox) from source with `docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build --wait`.
- Start development with Vite hot reload using `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait`.

Run browser acceptance tests against a separate, empty production stack built from source. Use a dedicated test password and key. Choose an unused Compose project name and port, such as `coranto-browser` and `18081` below, and keep the allowed origin, published port, and test URL in sync.

```bash
CORANTO_PORT=18081 CORANTO_ALLOWED_ORIGINS=http://127.0.0.1:18081 \
  docker compose -p coranto-browser -f docker-compose.yml -f docker-compose.build.yml up -d --build --wait
cd frontend
npm ci
npx playwright install chromium
CORANTO_E2E_BASE_URL=http://127.0.0.1:18081 npm run test:e2e -- \
  tests/browser.spec.ts tests/settings.browser.spec.ts tests/team-sharing.browser.spec.ts
```

On Linux hosts that lack Chromium system dependencies, run `npx playwright install --with-deps chromium`. The command above uses an empty stack to test initial setup, personal settings, team sharing, and core routes. Test cases that require preloaded data or mock services have separate fixtures; in addition, `frontend/tests/editorial-phase1.browser.spec.ts` and `frontend/tests/editorial-phase2.browser.spec.ts` use self-contained API mocks and run standalone against `vite preview` to verify all 10 primary routes and core drawers across five viewports, 200%/400% zoom, light/dark themes, micro-transitions/`prefers-reduced-motion`/`forced-colors`, and `axe-core` accessibility checks. [Browser test fixtures](./backend/tests/fixtures/)

## Backup Before Upgrades and Rollback

### Backup and Upgrade

Before upgrading, record the current pinned Coranto image references, PostgreSQL and Redis image versions, and Compose configuration. Store the original `.env` or Portainer variables in encrypted storage, including `CORANTO_SECRET_KEY` and any `CORANTO_SECRET_KEY_PREVIOUS` still in use. Losing the corresponding key makes stored private source, provider, and notification channel credentials unreadable. During rotation, move the old primary key to `CORANTO_SECRET_KEY_PREVIOUS`. Re-enter existing credentials with the new key in place and verify they work before removing the old key.

Schedule a maintenance window, pause incoming traffic, and wait for in-flight work to finish. These commands assume the bundled PostgreSQL and Redis. For Portainer, confirm the Stack's Compose project name, environment variables, and volumes on the Docker node before proceeding. For external PostgreSQL or Redis, use their backup procedures to obtain consistent backups in the same maintenance window.

```bash
(
  set -e
  umask 077
  backup_dir=$(mktemp -d "$HOME/coranto-backup.XXXXXXXX")
  docker compose stop web worker backend
  docker compose exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > "$backup_dir/postgres.dump"
  docker compose exec -T postgres pg_restore -l < "$backup_dir/postgres.dump" > /dev/null
  docker compose stop --timeout 60 postgres redis
  docker compose run --rm --no-deps -T --user root --entrypoint tar postgres \
    -czf - -C /var/lib/postgresql/data . > "$backup_dir/postgres-volume.tar.gz"
  docker compose run --rm --no-deps -T --user root --entrypoint tar redis \
    -czf - -C /data . > "$backup_dir/redis-volume.tar.gz"
  gzip -t "$backup_dir/postgres-volume.tar.gz" "$backup_dir/redis-volume.tar.gz"
  printf '%s\n' "$backup_dir"
)
```

If CLI access is enabled, stop the runner during the same write freeze and archive `cli_homes`, preserving ownership and permissions. Store the credentials volume archive, logical backup and data volume archives in encrypted storage with their original configuration.

#### Upgrade from v0.9.1 to v0.9.2

This release fixes narrow text and a misaligned toolbar in the Reader’s single-column view on wide screens. **No database migration is required. The backend API and environment variables are unchanged.**

1. Verify that backups taken during the same write freeze are recoverable. Keep the original configuration, keys and persistent volumes, including `cli_homes` if enabled. Switch the backend, worker, web, sandbox and optional runner together to the [pinned v0.9.2 images](https://github.com/CosmoGao/coranto/releases/tag/v0.9.2). If using tags, set `CORANTO_VERSION=v0.9.2`. Recreate the application containers with the existing Compose project and profiles.
2. Check service health. Confirm that `/api/v1/version` returns `v0.9.2 / d4ffb9c` and `docker compose exec backend alembic current` still reports `0021_processing_queue_cancel_states`. In the Reader, switch between the original and the translation. Check that the toolbar, title, summary and text align. Text should adapt to the available width up to 800px. Bilingual mode should retain its previous column widths.
3. **To roll back to v0.9.1**, pause traffic, drain jobs and stop the new application services and optional runner. Review recent writes, keep all keys and volumes, restore the [pinned v0.9.1 images](https://github.com/CosmoGao/coranto/releases/tag/v0.9.1) and original configuration, then recreate the application containers. No database downgrade is required. Confirm `v0.9.1 / d95840d` and healthy services before resuming traffic.

#### Upgrade from v0.9.0 to v0.9.1

**No database migration is required. The backend API and environment variables are unchanged.**

1. Verify that backups from the same write freeze are recoverable. Keep the original configuration, keys and volumes, including `cli_homes` if CLI access is enabled. Switch the backend, worker, web, sandbox and optional runner together to the [pinned v0.9.1 images](https://github.com/CosmoGao/coranto/releases/tag/v0.9.1). If using tags, set `CORANTO_VERSION=v0.9.1`. Recreate the application containers with the existing Compose project and profiles.
2. Check service health. Confirm that `/api/v1/version` returns `v0.9.1 / d95840d` and `docker compose exec backend alembic current` still reports `0021_processing_queue_cancel_states`. If CLI access is enabled, open **LLM providers** during a batch of summaries, check sign-in status and open an existing provider for editing.
3. **To roll back to v0.9.0**, pause traffic, drain jobs and stop the new application services and optional runner. Review recent writes, keep all keys and volumes, restore the [pinned v0.9.0 images](https://github.com/CosmoGao/coranto/releases/tag/v0.9.0) and original configuration, then recreate the application containers. No database downgrade is required. Confirm `v0.9.0 / 0ae4930` and healthy services before resuming traffic.

#### Upgrade from v0.8.2 to v0.9.0

**No database migration or new required environment variables.** Quotas and auditing switch from UTC to the instance time zone, which defaults to `TZ` or `Asia/Shanghai` if unset. Historical usage records stay intact, but daily totals and the date assigned to a record can change. Check the effective environment time zone before upgrading. Invalid values such as `CST` or `+08:00` prevent startup.

1. Verify that backups taken during the same write freeze are recoverable. Keep the configuration, keys and all volumes, including `cli_homes` if enabled. Switch the backend, worker, web, sandbox and optional runner together to the [pinned v0.9.0 images](https://github.com/CosmoGao/coranto/releases/tag/v0.9.0). If using tags, set `CORANTO_VERSION=v0.9.0`. Recreate the application containers with the existing Compose project and profiles.
2. To keep UTC cutoffs, save `UTC` in the admin settings. Alternatively, with no admin override, pass `CORANTO_QUOTA_TIMEZONE=UTC` to both the backend and the worker and recreate those services. Older Compose files need to forward this variable explicitly.
3. Check service health. Confirm that `/api/v1/version` returns `v0.9.0 / 0ae4930` and `docker compose exec backend alembic current` still reports `0021_processing_queue_cancel_states`. Check the active time zone and date in the admin settings. In Token Usage Audit, verify that Today, shared usage, daily totals and timestamps agree. Expect a notice when the browser uses a different time zone.
4. **To roll back to v0.8.2**, pause traffic, drain jobs and stop the new application services and optional runner. Review recent writes, keep all keys and volumes, restore the [pinned v0.8.2 images](https://github.com/CosmoGao/coranto/releases/tag/v0.8.2) and original configuration, then recreate the application containers. No database downgrade is required. Confirm `v0.8.2 / 0e7a84c`, UTC cutoffs and healthy services before resuming traffic.

#### Upgrade from v0.8.1 to v0.8.2

All four date fields in the token usage audit and the custom date range for report selection now use `YYYY-MM-DD`. Type or paste a date, or choose one from the calendar. The audit uses UTC for “Today” and report selection uses the browser’s local time zone. **No database migration, backend API changes or environment variable changes are required.**

1. Verify that backups taken during the same write freeze are recoverable. Keep the existing configuration, keys and all persistent volumes, including `cli_homes` if enabled. Switch the backend, worker, web, sandbox and optional runner together to the [pinned v0.8.2 images](https://github.com/CosmoGao/coranto/releases/tag/v0.8.2). If using tags, set `CORANTO_VERSION=v0.8.2`. Recreate the application containers with the existing Compose project and profiles.
2. Check service health. Confirm that `/api/v1/version` returns `v0.8.2 / 0e7a84c` and `docker compose exec backend alembic current` still reports `0021_processing_queue_cancel_states`. In a browser set to Simplified Chinese, check all four placeholders and verify that invalid dates and reversed ranges block submission.
3. **To roll back to v0.8.1**, pause traffic, drain jobs and stop the new application services and optional runner. Check recent writes, keep the keys and volumes, restore the [pinned v0.8.1 images](https://github.com/CosmoGao/coranto/releases/tag/v0.8.1) and original configuration, then recreate the application containers. No database downgrade is required. Check for `v0.8.1 / 06d6682` and healthy services before resuming traffic.

#### Upgrade from v0.8.0 to v0.8.1

This patch fixes overlapping text on the Queue and Basket buttons when counts are large and the queue failure indicator is visible. **No database migration, backend API changes or environment variable changes are required.**

1. Verify backups from the same recovery point. Keep the existing configuration, keys and all volumes, including `cli_homes` if enabled. Switch the backend, worker, web, sandbox and optional runner together to the [pinned v0.8.1 images](https://github.com/CosmoGao/coranto/releases/tag/v0.8.1). If using tags, set `CORANTO_VERSION=v0.8.1`. Recreate the application containers with the existing Compose project and profiles.
2. Confirm that `/api/v1/version` returns `v0.8.1 / 06d6682` and `docker compose exec backend alembic current` still reports `0021_processing_queue_cancel_states`. Check service health. For counts above 99, verify that the buttons show `99+`, the failure indicator leaves the text legible and the drawers show exact figures.
3. **To roll back to v0.8.0**, pause traffic, let in-flight jobs finish and stop the new application services and optional runner. Keep the keys and volumes. Restore the [pinned v0.8.0 images](https://github.com/CosmoGao/coranto/releases/tag/v0.8.0) and original configuration, then recreate the application containers. No database downgrade is required. Check for `v0.8.0 / 98cb379` and healthy services before resuming traffic.

#### Upgrade from v0.7.1 to v0.8.0

**No database migration is required.** The shared daily quota saved in **Admin → Users & Daily Quotas** takes precedence over the environment variable. The backend and worker apply changes without a restart. If no override exists or you restore the default, the environment value applies. A value of `0` still pauses shared processing.

1. Check that the backend and worker use the same `CORANTO_SHARED_DAILY_TOKEN_QUOTA`. The new startup check enforces an upper bound. Use an integer from `0` through `9007199254740991`.
2. Verify backups from the same recovery point and keep your application keys, shared runner token and all volumes, including `cli_homes` if enabled. Switch the backend, worker, web, sandbox and optional runner together to the [pinned v0.8.0 images](https://github.com/CosmoGao/coranto/releases/tag/v0.8.0). If using tags, set `CORANTO_VERSION=v0.8.0`. Recreate the application containers with the existing Compose project and profiles.
3. Verify that `/api/v1/version` returns `v0.8.0 / 98cb379` and `docker compose exec backend alembic current` still reports `0021_processing_queue_cancel_states`. Check service health. Sign in as an administrator, verify the quota source and daily limit on the quota card, then check usage on the audit page.
4. **To roll back to v0.7.1**, pause traffic, let in-flight jobs finish and stop the new application services. The older version reads the shared limit only from the environment. To keep shared processing paused, set `CORANTO_SHARED_DAILY_TOKEN_QUOTA` to `0` on both the backend and worker before starting the older version. Restore the [previous image pins](https://github.com/CosmoGao/coranto/releases/tag/v0.7.1) and corresponding configuration, then recreate the containers with the same keys and volumes. No database downgrade is required. Check for `v0.7.1 / 05f036e` and healthy services before resuming traffic. Any saved override will apply again on the next upgrade.

#### Upgrade from v0.7.0 to v0.7.1

Editorial Gazette phase two updates sources, administration, settings, sign-in and shared drawers. It also standardizes transitions and loading skeletons. **No database migration is required. The backend API and environment variables are unchanged.**

1. Verify the backups from the same recovery point. Keep the application keys, shared runner token and any existing `cli_homes` credentials volume. Switch the backend, worker, web, sandbox and optional runner together to the [pinned v0.7.1 images](https://github.com/CosmoGao/coranto/releases/tag/v0.7.1). If using tags, set `CORANTO_VERSION=v0.7.1`. Recreate the application containers with the existing Compose project and profiles.
2. Verify that `/api/v1/version` returns `v0.7.1 / 05f036e` and `docker compose exec backend alembic current` still reports `0021_processing_queue_cancel_states`. Check service health. Confirm that `/site.webmanifest` returns HTTP 200 with `Content-Type: application/manifest+json` and retains the `Content-Security-Policy` header. Sign in and check the source actions menu, processing queue and administration tabs.
3. **To roll back to v0.7.0**, pause traffic and let in-flight jobs finish. Restore the [previous image pins](https://github.com/CosmoGao/coranto/releases/tag/v0.7.0) and configuration, then recreate the application containers with the same keys and volumes. No database downgrade is required. Check for `v0.7.0 / 8928e5f` and healthy services before resuming traffic.

#### Upgrade from v0.6.0 to v0.7.0

The first Editorial Gazette release updates the brand icons, reader, report workspace and intelligence wall. **No database migration is required. The backend API and environment variables are unchanged.**

1. Verify backups from the same recovery point. Keep the application keys, shared runner token and any existing `cli_homes` credentials volume. Switch the backend, worker, web, sandbox and optional runner together to the [pinned v0.7.0 images](https://github.com/CosmoGao/coranto/releases/tag/v0.7.0). If using tags, set `CORANTO_VERSION=v0.7.0`. Recreate the application containers with the existing Compose project and profiles.
2. Verify that `/api/v1/version` returns `v0.7.0 / 8928e5f` and `docker compose exec backend alembic current` still reports `0021_processing_queue_cancel_states`. Check service health, `/favicon.svg` and the three updated pages.
3. **To roll back to v0.6.0**, pause traffic and let in-flight jobs finish. Restore the [previous image pins](https://github.com/CosmoGao/coranto/releases/tag/v0.6.0) and configuration, then recreate the application containers with the same volumes and keys. No database downgrade is required. Check for `v0.6.0 / 31ef215` and healthy services before resuming traffic.

#### Upgrade from v0.5.2 to v0.6.0

1. Verify the backups from the same recovery point as described above. Keep the original application keys, shared runner token and any existing `cli_homes` volume. Switch the backend, worker, web, sandbox and optional runner together to the [pinned v0.6.0 images](https://github.com/CosmoGao/coranto/releases/tag/v0.6.0).
2. The backend runs `alembic upgrade head` on startup. Use `docker compose exec backend alembic current` to confirm `0021_processing_queue_cancel_states`. Verify that `/api/v1/version` returns `v0.6.0 / 31ef215`, then open **Processing Queue**.
3. **Roll back the database first.** Pause traffic, let in-flight jobs finish and stop the application services. Keep PostgreSQL running. With the v0.6.0 configuration still in place, run `docker compose run --rm --no-deps backend alembic downgrade 0020_independent_embedding_providers`. Verify the revision before switching to the v0.5.2 images and configuration. The downgrade marks cancelled embedding jobs and retry batch items as `skipped` and clears `embedding_model` for those jobs. For an exact pre-upgrade restore, use the cold backups, configuration and keys from the same recovery point instead. Reconcile any later writes separately.

#### Upgrade from v0.2.4 to v0.3.0

1. Once the backup is verified, update the existing deployment using the tagged `docker-compose.yml`. Keep the project name, volume mappings, ports, networks, environment and keys. Merge local overrides and pin `CORANTO_VERSION=v0.3.0`. The old file lacks the runner service and the runner settings for the backend and worker. [v0.3.0 Compose file](https://github.com/CosmoGao/coranto/blob/v0.3.0/docker-compose.yml)
2. For CLI access, set `CORANTO_CLI_RUNNER_URL=http://cli-runner:8095` and a shared `CORANTO_CLI_RUNNER_TOKEN` for the backend, worker and runner. Start the new version using your deployment method.

   - **Docker Compose**. For HTTP only, run `docker compose up -d --wait`. For CLI access, check that `docker compose --profile cli config --services` lists `cli-runner`, then run `docker compose --profile cli up -d --wait`.
   - **Portainer**. Merge the new definition in the existing stack's Editor or in the configuration repository for a Git-managed stack. Verify the stack variables and redeploy. If CLI access is needed and the deployment interface has no profile selector, remove `profiles: ["cli"]` from the `cli-runner` service in that stack definition so it starts with the stack. [Edit a Portainer stack](https://docs.portainer.io/user/docker/stacks/edit)

3. At startup, the new backend applies `0018_ai_enrichment_controls` followed by `0019_cli_native_providers`. Once the services are ready, run `docker compose exec backend alembic current` (or `alembic current` in the backend container console in Portainer). Confirm the revision is `0019_cli_native_providers`, then check the health, readiness and version endpoints, the worker, and existing subscriptions and reports.

The backend runs `alembic upgrade head` at startup, applying migrations in order from `v0.1.1` (`0003_reports`). When upgrading from `v0.2.2`, the database first reaches `0015_report_generation_attempt`. Upgrading from `v0.2.3` to `v0.2.4` applies `0016_article_enrichment_retry` and then `0017_enrichment_retry_batches`. Existing failed summaries are preserved. The upgrade does not enqueue retries. Run `docker compose exec backend alembic current` to verify the revision. [Migration history](./CHANGELOG.md#部署与升级迁移) · [PostgreSQL file system backup](https://www.postgresql.org/docs/16/backup-file.html) · [Redis persistence](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)

### Rollback

1. Pause incoming traffic. Before rolling back to v0.2.4, switch any default CLI provider to a working HTTP provider. Stop the entire upgraded stack with `docker compose stop`, or `docker compose --profile cli stop` with CLI access enabled. Keep its volumes. Restore the pre-upgrade PostgreSQL and Redis snapshots with their original configuration, encryption keys, and pinned images. The restored deployment returns to the backup point. Writes made after the backup remain on the upgraded volumes.
2. Restore the pre-upgrade Compose file, environment settings, and keys. If the restored version also uses CLI access, restore `cli_homes` and the shared runner token from the same backup point. Use the original PostgreSQL and Redis images to restore both archives from the same backup into a pair of empty volumes. Run the following from the restored Compose directory. Set `backup_dir` to the backup directory and use an unused project name with `-p`.

   ```bash
   (
     set -e
     backup_dir=/path/to/pre-upgrade-backup
     docker compose -p coranto-rollback run --rm --no-deps -T --user root --entrypoint tar postgres \
       -xzf - --numeric-owner -C /var/lib/postgresql/data < "$backup_dir/postgres-volume.tar.gz"
     docker compose -p coranto-rollback run --rm --no-deps -T --user root --entrypoint tar redis \
       -xzf - --numeric-owner -C /data < "$backup_dir/redis-volume.tar.gz"
   )
   ```

   As an alternative to restoring the PostgreSQL volume, use `pg_restore` to load `postgres.dump` into a newly initialized empty PostgreSQL database. Restore the Redis volume from the same maintenance window either way.
3. Confirm the restored project uses its original pinned images. Choose the startup command for the **restored deployment**.

   | Restored deployment | Startup command |
   | --- | --- |
   | HTTP only (including v0.2.4) | `docker compose -p coranto-rollback up -d --wait` |
   | CLI enabled | `docker compose -p coranto-rollback --profile cli up -d --wait` |

   Verify health, readiness, version, sign-in and existing data. For CLI access, also check runner health and reuse of the restored login. Restore proxy traffic after these checks. If the proxy connects directly to a Docker network, point it at the restored Web service first.

## Changelog and Releases

See [`CHANGELOG.md`](./CHANGELOG.md) for version changes, upgrade, and rollback notes and [`docs/releasing.md`](./docs/releasing.md) for release gates and artifact verification. A release produces deployable images. Production deployment and upgrades follow a separate operations process.

## Roadmap

1. **Phase 1 — MVP**: Multi-user auth/isolation, RSS & web search sources, async AI enrichment (title translation, summary, tagging, on-demand full translation), reader list + basic dashboard, filtered selection basket & cited template reports.
2. **Phase 2 — AI Scrapers & WeChat**: Declarative AI scraper studio (probe, spec generation, sandbox preview, drift detection & repair) and pluggable WeChat adapter.
3. **Phase 3 — Deeper Intelligence**: Sandboxed Playwright scrapers, cross-source event clustering/deduplication, customizable dashboards, and scheduled automated briefings.
4. **Phase 4 — Agent Ecosystem**: Native MCP Server / REST API / CLI with user-scoped keys, OIDC / Feishu OAuth, and team-shared source packs & templates.

## License

Licensed under the [Apache License 2.0](./LICENSE).
