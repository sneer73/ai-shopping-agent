# AI Shopping Agent

Standalone shopping research assistant. This repository is deliberately separate from `ai-finance-agents`.

## Current scope
- FastAPI backend with read-only shopping policy endpoint.
- Typed request and offer contracts with strict delivery-date and landed-cost eligibility.
- Mobile-first React + TypeScript + Vite installable PWA.
- Browser speech input where supported, with manual text input fallback.
- Purchase-history persistence foundation: source connections, orders, items, costs, evidence references and import-run audit.
- Separate frontend/backend dependencies and GitHub Actions checks.

**Current integration boundary:** a server-side SerpApi Google Shopping adapter is available behind `SERPAPI_API_KEY`; it is not yet exposed through an authenticated search endpoint or connected to the PWA. Gmail mailbox search/import, Allegro buyer account integration, offer ranking, checkout, order submission and payment are not implemented. The PWA currently validates and summarizes a request locally; it does not submit it.

## Run locally

Backend:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL='postgresql+psycopg://user:password@localhost:5432/ai_shopping_agent'
alembic upgrade head
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000/health and http://127.0.0.1:8000/docs.

PWA:
```bash
cd web/shopping-pwa
npm ci
npm run dev
```
Build with `npm run build`.

## Tests
```bash
pytest -q
```

## Configuration
Copy `.env.example` to `.env` as needed. `DATABASE_URL` must point to a dedicated Shopping Agent PostgreSQL database and must never reuse Finance Agent credentials or storage. The PWA can be served behind the same origin as the API. If deployed separately, set `SHOPPING_FRONTEND_ORIGIN` to the exact trusted origin. No long-lived API key is used by the browser.

## Deployment
Deploy as a separate service (e.g. Railway) with its own service configuration, environment variables and PostgreSQL database. The included Dockerfile runs the API. Run `alembic upgrade head` as a controlled release step before enabling database-backed features. Static PWA hosting/routing can be configured as a separate service or reverse-proxy route.

## Safety
- Official APIs and authorized access only; no anti-bot bypass.
- Unknown costs/delivery facts are not treated as zero or guessed.
- Human approval required for any future purchase decision.
- No autonomous order submission or payment authorization.
- Never commit secrets, OAuth tokens, mailbox contents or personal purchase records.
- Store only a secret-manager reference for OAuth credentials, never raw access or refresh tokens in these tables.
- Gmail message bodies are not part of the purchase-history schema; retain structured facts and source message identifiers only.

See [Shopping Agent architecture](docs/shopping-agent-architecture.md).
