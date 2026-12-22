from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.shopping.schemas import (
    DEFAULT_SOURCES, OfferCandidate, OfferEvidence, OfferPrice,
    ShoppingPolicy, ShoppingRequestPreview, ShoppingSource,
)


def test_default_policy_uses_24_months_and_all_six_sources():
    policy = ShoppingPolicy()
    assert policy.history_lookback_months == 24
    assert policy.require_known_delivery_cost is True
    assert set(policy.sources) == set(ShoppingSource)
    assert len(DEFAULT_SOURCES) == 6


def test_request_requires_user_selected_latest_delivery_date():
    request = ShoppingRequestPreview(
        instruction="Kup ponownie filtr",
        latest_delivery_date=date(2026, 12, 28),
        history_lookback_months=None,
    )
    assert request.latest_delivery_date == date(2026, 12, 28)
    assert request.history_lookback_months is None


def test_request_rejects_missing_delivery_date():
    with pytest.raises(ValidationError):
        ShoppingRequestPreview(instruction="Kup filtr")


def test_duplicate_sources_are_rejected():
    with pytest.raises(ValidationError):
        ShoppingRequestPreview(
            instruction="Kup filtr",
            latest_delivery_date=date(2026, 12, 28),
            sources=[ShoppingSource.ALLEGRO, ShoppingSource.ALLEGRO],
        )


def make_offer(delivery_date, delivery=Decimal("9.99"), fees=Decimal("0.00"), availability="available"):
    return OfferCandidate(
        source=ShoppingSource.ALLEGRO,
        product_url="https://allegro.pl/oferta/example",
        product_title="Test product",
        price=OfferPrice(
            item_price=Decimal("40.00"),
            delivery_price=delivery,
            mandatory_fees=fees,
        ),
        evidence=OfferEvidence(declared_delivery_date=delivery_date),
        availability=availability,
    )


def test_delivery_date_must_be_on_or_before_user_deadline():
    deadline = date(2026, 12, 28)
    assert make_offer(date(2026, 12, 27)).delivery_eligible_by(deadline) is True
    assert make_offer(deadline).delivery_eligible_by(deadline) is True
    assert make_offer(date(2026, 12, 29)).delivery_eligible_by(deadline) is False
    assert make_offer(None).delivery_eligible_by(deadline) is False


def test_unknown_delivery_cost_is_not_eligible_or_treated_as_zero():
    offer = make_offer(date(2026, 12, 27), delivery=None)
    assert offer.delivery_eligible_by(date(2026, 12, 28)) is False
    assert offer.comparable_total_by(date(2026, 12, 28)) is None


def test_unknown_mandatory_fees_are_not_eligible_or_treated_as_zero():
    offer = make_offer(date(2026, 12, 27), fees=None)
    assert offer.delivery_eligible_by(date(2026, 12, 28)) is False
    assert offer.comparable_total_by(date(2026, 12, 28)) is None


def test_total_landed_cost_includes_delivery_and_fees():
    price = OfferPrice(item_price=Decimal("40.00"), delivery_price=Decimal("8.99"), mandatory_fees=Decimal("1.00"))
    assert price.landed_cost == Decimal("49.99")


def test_unavailable_offer_is_not_eligible_even_with_early_delivery():
    assert make_offer(date(2026, 12, 27), availability="unavailable").delivery_eligible_by(date(2026, 12, 28)) is False
