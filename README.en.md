# Coranto (邸报)

[简体中文](./README.md)

**Coranto** is a self-hosted, **AI-native multi-user intelligence aggregation, processing, display, and report generation platform** designed for individuals and small teams (3–20 users).

Named after the 17th-century *coranto* (*currents of news*, the direct forerunner of the modern *gazette*) and paired with the Chinese name **邸报** (*Dibao*, historical curated news dispatches for decision-makers).

> The **Phase 1 MVP** is available. See [`docs/plan.md`](./docs/plan.md) for the full plan.

## Core Features

- Public sources share fetching and baseline enrichment. Private sources, subscription groups, personal tags, reading states, prompt templates, and reports are isolated per user.
- RSS and Atom support feed discovery, OPML import and export, and full-text extraction. Search sources use configurable providers.
- Asynchronous enrichment produces translated titles, summaries, key points, suggested tags, and importance scores. Full-text bilingual translation is available on demand or automatically per subscription.
- Use the Reader for bilingual articles, keyboard shortcuts, and bulk reading actions. The Intelligence Wall shows grouped cards, incoming articles, trending tags, and source health.
- The report workbench combines filters, a persistent selection basket, four built-in templates, and personal templates. Reports stream over SSE and support clickable citations, archival snapshots, and Markdown export.

## Tech Stack

- **Backend & Workers**: Python (FastAPI + async worker)
- **Frontend**: React + TypeScript (following the pinned `v1.0.0` UI & VI standard in [`docs/frontend-standard/`](./docs/frontend-standard/))
- **Database & Queue**: PostgreSQL (`pgvector`) + Redis
- **Deployment**: Self-hosted via Docker Compose

## Run Coranto

```bash
cp .env.example .env
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
# Set CORANTO_SECRET_KEY in .env to the generated value.
docker compose up -d --build --wait
curl -fsS http://localhost:8080/api/v1/healthz
curl -fsS http://localhost:8080/api/v1/readyz
```

Open `http://localhost:8080` to create the first administrator. In System Administration, configure the base URL, light model, and reasoning model for the default OpenAI-compatible provider. You can also add members and set daily token quotas. Quotas follow UTC days, and `0` means unlimited. Configure a search provider there before adding search sources.

Before making a team instance reachable, complete setup and change the password in both `POSTGRES_PASSWORD` and `DATABASE_URL`. For HTTPS behind a reverse proxy, add the public origin to `CORANTO_ALLOWED_ORIGINS` and set `CORANTO_COOKIE_SECURE=true`.

## Generate a Report

1. Add an RSS, Atom, or search source. After ingestion, press `B` with an open article in the desktop Reader or use the basket action on the article or the Intelligence Wall.
2. Open Selection and Reports. Combine required, optional, and excluded tags with date, source, keyword, and reading-state filters. Add selected results to the same basket across searches. The basket persists per account and defaults to 200 articles. Set `CORANTO_BASKET_LIMIT` to change the limit.
3. Choose a prompt template and optionally add instructions, or generate using instructions alone. Reports with more than 15 articles or material over the context budget automatically summarize batches and synthesize the full set. You can see progress and cancel generation.
4. Open an inline citation such as `[1]` to inspect its title, source, and summary and jump to the article. Report History preserves the original template and article snapshots. Citations and Markdown exports stay available after an article is removed.

## Local Development

For Vite hot reload, run `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait`. Browser acceptance tests require a separate empty local instance. In `frontend/`, run `npm ci`, `npx playwright install chromium`, then `npm run test:e2e`. Set `CORANTO_E2E_BASE_URL` to use a different local address.

## Roadmap

1. **Phase 1 — MVP**: Multi-user auth/isolation, RSS & web search sources, async AI enrichment (title translation, summary, tagging, on-demand full translation), reader list + basic dashboard, filtered selection basket & cited template reports.
2. **Phase 2 — AI Scrapers & WeChat**: Declarative AI scraper studio (probe, spec generation, sandbox preview, drift detection & repair) and pluggable WeChat adapter.
3. **Phase 3 — Deeper Intelligence**: Sandboxed Playwright scrapers, cross-source event clustering/deduplication, customizable dashboards, and scheduled automated briefings.
4. **Phase 4 — Agent Ecosystem**: Native MCP Server / REST API / CLI with user-scoped keys, OIDC / Feishu OAuth, and team-shared source packs & templates.

## License

Licensed under the [Apache License 2.0](./LICENSE).
