from fastapi import APIRouter

from app.shopping.schemas import DEFAULT_SOURCES, ShoppingPolicy

router = APIRouter(prefix="/api/shopping", tags=["shopping"])


@router.get("/config", response_model=ShoppingPolicy)
def shopping_config() -> ShoppingPolicy:
    """Expose the effective, read-only Shopping Agent policy."""
    return ShoppingPolicy(sources=tuple(DEFAULT_SOURCES))
