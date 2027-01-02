from datetime import date, datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

class ShoppingSource(StrEnum):
    ALLEGRO = "allegro"
    AMAZON = "amazon"
    OLX = "olx"
    ZALANDO = "zalando"
    PRODUCER = "producer"
    CENEO = "ceneo"
    PEPPER = "pepper"
    OTHER = "other"

DEFAULT_SOURCES = list(ShoppingSource)

class ShoppingPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)
    history_lookback_months: int | None = 24
    sources: tuple[ShoppingSource, ...] = tuple(DEFAULT_SOURCES)
    currency: Literal["PLN"] = "PLN"
    require_known_delivery_cost: bool = True

class ShoppingRequestPreview(BaseModel):
    instruction: str = Field(min_length=3, max_length=2000)
    latest_delivery_date: date
    history_lookback_months: int | None = Field(default=24, ge=1, le=240)
    sources: list[ShoppingSource] = Field(default_factory=lambda: list(DEFAULT_SOURCES))

    @model_validator(mode="after")
    def unique_sources(self):
        if len(self.sources) != len(set(self.sources)):
            raise ValueError("sources must be unique")
        return self

class OfferPrice(BaseModel):
    item_price: Decimal = Field(ge=0)
    delivery_price: Decimal | None = Field(default=None, ge=0)
    mandatory_fees: Decimal | None = Field(default=None, ge=0)
    currency: Literal["PLN"] = "PLN"

    @property
    def landed_cost(self) -> Decimal | None:
        if self.delivery_price is None or self.mandatory_fees is None:
            return None
        return self.item_price + self.delivery_price + self.mandatory_fees

class OfferEvidence(BaseModel):
    captured_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    declared_delivery_text: str | None = None
    declared_delivery_date: date | None = None
    delivery_source_url: HttpUrl | None = None

class OfferCandidate(BaseModel):
    source: ShoppingSource
    product_url: HttpUrl
    seller_name: str | None = None
    product_title: str
    price: OfferPrice
    evidence: OfferEvidence
    availability: Literal["available", "unavailable", "unknown"] = "unknown"

    def delivery_eligible_by(self, latest_delivery_date: date) -> bool:
        declared_date = self.evidence.declared_delivery_date
        return (
            declared_date is not None
            and declared_date <= latest_delivery_date
            and self.availability == "available"
            and self.price.landed_cost is not None
        )

    def comparable_total_by(self, latest_delivery_date: date) -> Decimal | None:
        return self.price.landed_cost if self.delivery_eligible_by(latest_delivery_date) else None
