import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.shopping.api import router as shopping_router
from app.shopping.auth_api import router as auth_router
from app.shopping.gmail_connection_api import router as gmail_connection_router

app = FastAPI(
    title="AI Shopping Agent",
    description="Independent shopping research service. No autonomous purchasing.",
    version="0.1.0",
)

# The PWA is hosted separately. Allow only its exact origin; session cookies
# are sent explicitly by the frontend with credentials: "include".
frontend_origin = os.getenv("SHOPPING_FRONTEND_ORIGIN")
if frontend_origin:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "X-Shopping-Connect-Key", "X-Requested-With"],
    )

app.include_router(auth_router)
app.include_router(shopping_router)
app.include_router(gmail_connection_router)


@app.get("/")
def root():
    return {"service": "ai-shopping-agent", "status": "running"}


@app.get("/health")
def health():
    return {"status": "ok"}
