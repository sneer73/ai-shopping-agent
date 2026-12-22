# AI Shopping Agent

Standalone shopping research assistant. This repository is deliberately separate from `ai-finance-agents`.

## Current scope
- FastAPI backend with read-only shopping policy endpoint.
- Typed request and offer contracts with strict delivery-date and landed-cost eligibility.
- Mobile-first React + TypeScript + Vite installable PWA.
- Browser speech input where supported, with manual text input fallback.
- Separate frontend/backend dependencies and GitHub Actions checks.

**Not implemented yet:** marketplace search, account connections, purchase history import, scraping, offer retrieval, checkout, order submission or payment. The PWA currently validates and summarizes a request locally; it does not submit it.

## Run locally

Backend:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000/health and http://127.0.0.1:8000/docs.

PWA:
```bash
cd web/shopping-pwa
npm install
npm run dev
```
Build with `npm run build`.

## Tests
```bash
pytest -q
```

## Configuration
Copy `.env.example` to `.env` as needed. The PWA can be served behind the same origin as the API. If deployed separately, set `SHOPPING_FRONTEND_ORIGIN` to the exact trusted origin. No long-lived API key is used by the browser.

## Deployment
Deploy as a separate service (e.g. Railway) with its own service configuration and environment variables. Do not reuse the Finance Agent database or credentials. The included Dockerfile runs the API. Static PWA hosting/routing can be configured as a separate service or reverse-proxy route.

## Safety
- Official APIs and authorized access only; no anti-bot bypass.
- Unknown costs/delivery facts are not treated as zero or guessed.
- Human approval required for any future purchase decision.
- No autonomous order submission or payment authorization.
- Never commit secrets, OAuth tokens, mailbox contents or personal purchase records.

See [Shopping Agent architecture](docs/shopping-agent-architecture.md).
