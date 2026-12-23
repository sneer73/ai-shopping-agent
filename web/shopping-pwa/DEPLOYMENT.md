# Standalone PWA deployment

Deploy this directory as a **separate Railway service** from the FastAPI backend.

## Railway settings

- Repository: `sneer73/ai-shopping-agent`
- Branch: `main` after this change is merged
- Root directory: repository root (`/`)
- Builder: Dockerfile
- Dockerfile path: `web/shopping-pwa/Dockerfile`
- No environment variables or backend secrets are required for the current static-only PWA.
- Railway should provide the public HTTPS domain for this service.

The container listens on port 8080. The frontend is static and does not connect to the API yet. Do not add `X-Shopping-Connect-Key`, Gmail credentials, OAuth secrets, or database credentials to this service.

## Verification

1. Open the Railway-generated HTTPS domain.
2. Confirm the form loads and can be used without signing in.
3. On iPhone, open the URL in Safari and use Share → Add to Home Screen.
4. Verify the app shell remains available after a reload.

The form currently prepares a local summary only. API integration and user-scoped authentication are a separate phase.
