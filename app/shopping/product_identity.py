"""Conservative product identity normalization and matching."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum


class ProductMatch(StrEnum):
    EXACT = "exact"
    STRONG = "strong"
    SIMILAR = "similar"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ProductIdentity:
    title: str
    ean_gtin: str | None = None
    manufacturer: str | None = None
    brand: str | None = None
    variant: str | None = None
    package_size: str | None = None


def normalize_product_text(value: str | None) -> str:
    if not value:
        return ""
    # Polish ł/Ł do not decompose under NFKD, so transliterate them explicitly.
    value = value.translate(str.maketrans({"ł": "l", "Ł": "l"}))
    normalized = unicodedata.normalize("NFKD", value.casefold())
    normalized = "".join(c for c in normalized if not unicodedata.combining(c))
    # Treat joined and separated number/unit forms (e.g. 400g and 400 g) alike.
    normalized = re.sub(r"(?<=[a-z])(?=[0-9])|(?<=[0-9])(?=[a-z])", " ", normalized)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    return " ".join(normalized.split())


def normalize_gtin(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"[\s-]", "", value)
    if not digits.isdigit() or len(digits) not in {8, 12, 13, 14}:
        return None
    body, supplied = digits[:-1], int(digits[-1])
    weighted = sum(
        int(digit) * (3 if (len(body) - index) % 2 else 1)
        for index, digit in enumerate(body)
    )
    expected = (10 - weighted % 10) % 10
    return digits if expected == supplied else None


def _known_conflict(left: ProductIdentity, right: ProductIdentity) -> bool:
    for field in ("manufacturer", "brand", "variant", "package_size"):
        a = normalize_product_text(getattr(left, field))
        b = normalize_product_text(getattr(right, field))
        if a and b and a != b:
            return True
    return False


def classify_product_match(left: ProductIdentity, right: ProductIdentity) -> ProductMatch:
    left_gtin = normalize_gtin(left.ean_gtin)
    right_gtin = normalize_gtin(right.ean_gtin)
    if left_gtin and right_gtin and left_gtin == right_gtin:
        return ProductMatch.SIMILAR if _known_conflict(left, right) else ProductMatch.EXACT
    if _known_conflict(left, right):
        return ProductMatch.SIMILAR

    left_title = normalize_product_text(left.title)
    right_title = normalize_product_text(right.title)
    if not left_title or not right_title:
        return ProductMatch.UNKNOWN

    same_title = left_title == right_title
    shared_brand = bool(
        normalize_product_text(left.brand)
        and normalize_product_text(left.brand) == normalize_product_text(right.brand)
    )
    shared_manufacturer = bool(
        normalize_product_text(left.manufacturer)
        and normalize_product_text(left.manufacturer) == normalize_product_text(right.manufacturer)
    )
    package_agrees = bool(
        normalize_product_text(left.package_size)
        and normalize_product_text(left.package_size) == normalize_product_text(right.package_size)
    )
    variant_agrees = bool(
        normalize_product_text(left.variant)
        and normalize_product_text(left.variant) == normalize_product_text(right.variant)
    )

    # Concise user queries may omit variant and package details.
    if set(left_title.split()).issubset(set(right_title.split())):
        return ProductMatch.STRONG

    if same_title and (shared_brand or shared_manufacturer) and (
        package_agrees or variant_agrees or (not left.package_size and not right.package_size)
    ):
        return ProductMatch.EXACT
    if same_title or (shared_brand and shared_manufacturer):
        return ProductMatch.STRONG

    left_tokens, right_tokens = set(left_title.split()), set(right_title.split())
    overlap = len(left_tokens & right_tokens) / max(len(left_tokens | right_tokens), 1)
    return ProductMatch.SIMILAR if overlap >= 0.6 else ProductMatch.UNKNOWN
