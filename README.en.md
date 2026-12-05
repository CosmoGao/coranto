# Coranto (邸报)

[简体中文](./README.md)

**Coranto** is a self-hosted, **AI-native multi-user intelligence aggregation, processing, display, and report generation platform** designed for individuals and small teams (3–20 users).

Named after the 17th-century *coranto* (*currents of news*, the direct forerunner of the modern *gazette*) and paired with the Chinese name **邸报** (*Dibao*, historical curated news dispatches for decision-makers).

> Current status: **Phase 1 is in development. The self-hosted stack and local account management are available.** See [`docs/plan.md`](./docs/plan.md) for the full plan.

## Planned Capabilities

- **AI-Native by Architecture**: AI acts across the full lifecycle — generating and self-healing scrapers (*AI-as-Builder*), enriching incoming articles asynchronously (*AI-in-the-Pipeline*), and synthesizing cited reports (*AI-as-Analyst*), with planned MCP / REST API / CLI access for external AI agents.
- **Multi-User Two-Layer Data Model**: Shared canonical fetching and baseline enrichment for public sources to avoid redundant crawl/token costs; strict per-user isolation for private source credentials, subscriptions, custom tag taxonomies, reading states, prompt templates, and reports.
- **Multi-Source Ingestion & AI-Generated Scrapers**:
  - RSS / Atom (with OPML import and full-text extraction)
  - Web Search monitors (pluggable search providers)
  - WeChat Official Accounts adapter (MVP via WeWe-RSS / RSSHub bridge protocol + single-article link import)
  - AI-generated scrapers (declarative JSON/CSS extractor specs executed safely by default; isolated sandbox scripts for JS-heavy sites in later phases)
- **Async AI Enrichment & Cost Guardrails**: Batched structured output for translated titles, concise summaries, key takeaways, suggested tags, and importance scores; full-text bilingual translation is on-demand or enabled per whitelisted source, paired with model routing and per-user quotas.
- **Dual Views — Reader & Intelligence Wall**: Three-pane RSS-style reader (bilingual view, keyboard shortcuts, bulk actions) alongside a dashboard wall (grouped columns, live stream, trending tags, source health).
- **Filtered Selection & Template-Driven Reports**: Multi-dimensional filtering (tags, date range, sources, keywords) with a cross-filter selection basket, generating streaming summary reports from reusable prompt templates or ad-hoc instructions with clickable inline citations (`[1]`), archived snapshots, and exports.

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

Open `http://localhost:8080` to create the first administrator. Use System Administration to add members, change their daily token quotas, and disable accounts. Quotas follow UTC days, and `0` means unlimited.

Before making a team instance reachable, complete setup and change the password in both `POSTGRES_PASSWORD` and `DATABASE_URL`. For HTTPS behind a reverse proxy, add the public origin to `CORANTO_ALLOWED_ORIGINS` and set `CORANTO_COOKIE_SECURE=true`.

For Vite hot reload, run `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait`. Browser acceptance tests require a separate empty local instance. In `frontend/`, run `npm ci`, `npx playwright install chromium`, then `npm run test:e2e`. Set `CORANTO_E2E_BASE_URL` to use a different local address.

## Roadmap

1. **Phase 1 — MVP**: Multi-user auth/isolation, RSS & web search sources, async AI enrichment (title translation, summary, tagging, on-demand full translation), reader list + basic dashboard, filtered selection basket & cited template reports.
2. **Phase 2 — AI Scrapers & WeChat**: Declarative AI scraper studio (probe, spec generation, sandbox preview, drift detection & repair) and pluggable WeChat adapter.
3. **Phase 3 — Deeper Intelligence**: Sandboxed Playwright scrapers, cross-source event clustering/deduplication, customizable dashboards, and scheduled automated briefings.
4. **Phase 4 — Agent Ecosystem**: Native MCP Server / REST API / CLI with user-scoped keys, OIDC / Feishu OAuth, and team-shared source packs & templates.

## License

Licensed under the [Apache License 2.0](./LICENSE).
