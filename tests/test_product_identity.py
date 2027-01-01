from app.shopping.product_identity import (
    ProductIdentity,
    ProductMatch,
    classify_product_match,
    normalize_gtin,
    normalize_product_text,
)


def test_normalize_gtin_accepts_valid_ean13_and_rejects_bad_check_digit():
    assert normalize_gtin("590 6827 014532") == "5906827014532"
    assert normalize_gtin("5906827014533") is None
    assert normalize_gtin("not-an-ean") is None


def test_normalize_product_text_ignores_case_accents_and_punctuation():
    assert normalize_product_text("Płatki Śniadaniowe – JAGLANE!") == "platki sniadaniowe jaglane"


def test_same_gtin_is_exact_when_no_known_attribute_conflicts():
    left = ProductIdentity("Płatki jaglane błyskawiczne 400 g", "5906827014532", brand="Melvit")
    right = ProductIdentity("Melvit płatki jaglane 400g", "5906827014532", brand="Melvit")
    assert classify_product_match(left, right) == ProductMatch.EXACT


def test_same_gtin_with_conflicting_variant_is_not_exact():
    left = ProductIdentity("Płatki jaglane błyskawiczne 400 g", "5906827014532", variant="błyskawiczne")
    right = ProductIdentity("Płatki jaglane tradycyjne 400 g", "5906827014532", variant="tradycyjne")
    assert classify_product_match(left, right) == ProductMatch.SIMILAR


def test_exact_title_and_brand_with_package_size_is_exact():
    left = ProductIdentity("Melvit płatki jaglane", brand="Melvit", package_size="400 g")
    right = ProductIdentity("MELVIT PŁATKI JAGLANE", brand="Melvit", package_size="400g")
    assert classify_product_match(left, right) == ProductMatch.EXACT


def test_different_package_size_is_not_exact():
    left = ProductIdentity("Melvit płatki jaglane", brand="Melvit", package_size="400 g")
    right = ProductIdentity("Melvit płatki jaglane", brand="Melvit", package_size="1 kg")
    assert classify_product_match(left, right) == ProductMatch.SIMILAR


def test_insufficient_identity_returns_unknown():
    left = ProductIdentity("mystery item")
    right = ProductIdentity("unrelated object")
    assert classify_product_match(left, right) == ProductMatch.UNKNOWN



def test_query_terms_all_present_in_merchant_title_are_strong_match():
    query = ProductIdentity("Melvit płatki jaglane")
    result = ProductIdentity("Płatki Jaglane błyskawiczne 500g Melvit")
    assert classify_product_match(query, result) == ProductMatch.STRONG


def test_oat_flakes_are_not_a_match_for_millet_flakes_query():
    query = ProductIdentity("Melvit płatki jaglane")
    result = ProductIdentity("Melvit Secret Family Płatki owsiane błyskawiczne")
    assert classify_product_match(query, result) == ProductMatch.UNKNOWN
