import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.shopping.api import router as shopping_router
from app.shopping.gmail_connection_api import router as gmail_connection_router

app = FastAPI(
    title="AI Shopping Agent",
    description="Independent shopping research service. No autonomous purchasing.",
    version="0.1.0",
)

# Prefer same-origin hosting. When the PWA is hosted separately, permit only one
# explicitly configured origin; never use wildcard CORS with credentials.
frontend_origin = os.getenv("SHOPPING_FRONTEND_ORIGIN")
if frontend_origin:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "X-Shopping-Connect-Key"],
    )

app.include_router(shopping_router)
app.include_router(gmail_connection_router)


@app.get("/")
def root():
    return {"service": "ai-shopping-agent", "status": "running"}


@app.get("/health")
def health():
    return {"status": "ok"}
