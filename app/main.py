import os
from fastapi import FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from app.shopping.api import router as shopping_router

app = FastAPI(
    title="AI Shopping Agent",
    description="Independent shopping research service. No autonomous purchasing.",
    version="0.1.0",
)

# The PWA is intended to be served from the same origin. CORS is disabled by default.
# When a separate trusted frontend origin is configured, allow only that exact origin.
frontend_origin = os.getenv("SHOPPING_FRONTEND_ORIGIN")
if frontend_origin:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

app.include_router(shopping_router)


@app.get("/")
def root():
    return {"service": "ai-shopping-agent", "status": "running"}


@app.get("/health")
def health():
    return {"status": "ok"}
