# Shopping Agent PWA

Mobile-first React + TypeScript + Vite interface for the Shopping Agent.

## Run locally
```bash
npm install
npm run dev
```
Build with `npm run build`.

## Current scope
- Product request text field, maximum 2,000 characters.
- Browser speech recognition in Polish where supported; manual text entry always available.
- Six selectable source groups.
- Purchase history: last 24 months or all available history.
- Required inclusive "Dostarcz najpóźniej do" date.
- Local validation and review summary.
- Installable PWA manifest and app-shell service worker.

The current form does not submit requests or fetch offers. The backend has no browser API key. Implement short-lived user-scoped sessions or secure same-site cookies before connecting the PWA to account data.

Microphone access requires HTTPS (or localhost) and user permission. Service worker caches only app shell/assets and never API requests.
