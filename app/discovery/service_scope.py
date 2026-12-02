"""서비스 대상 업종과 공급자 원문 업종 코드의 경계.

The provider's categories are business-classification codes, not product labels.
Only the mappings already documented in the LONG-RUN-03 collection record are
used here: the food-service large class ``I2`` and the two small classes
``I21201`` (cafe) and ``I20501`` (bakery).  A store whose classification is
outside those confirmed codes is not promoted to a product category; an
unrecognised small code inside ``I2`` remains food-service scope but must not
be labelled as a cake shop or a cafe.

This module is deliberately read-only.  It never rewrites provider-supplied
category columns, and it does not infer a second naming taxonomy for a code
whose official meaning has not been confirmed.  A caller that needs a product
view can use the returned label while retaining the raw provider codes.
"""

from __future__ import annotations

from dataclasses import dataclass

FOOD_LARGE_CODE = "I2"


@dataclass(frozen=True, slots=True)
class ServiceCategoryMapping:
    """Mapping detail for one raw provider code."""

    code: str
    category: str
    level: str


#: Exact provider codes that have an established product-facing meaning.
#: I21201 was confirmed as "cafe" and I20501 as "bakery" in the official
#: category-code review; the full I201/I202/... list is not a product taxonomy.
SERVICE_SUB_CATEGORY_CODES: dict[str, str] = {
    "I21201": "카페",
    "I20501": "베이커리",
}


def service_category(
    category_large: str | None,
    category_mid: str | None = None,
    category_small: str | None = None,
) -> str | None:
    """Resolve the product-facing service category, or ``None`` when unknown.

    ``I2`` is the confirmed food-service large class.  Cafe and bakery are
    subclasses of that broad class; they are exposed separately because users can
    filter for them, not because the provider's hierarchy is flattened. A value
    outside the confirmed mapping stays ``None`` (an unclassified observation),
    which is the conservative default for advertising a product category.
    """
    if category_small in SERVICE_SUB_CATEGORY_CODES:
        return SERVICE_SUB_CATEGORY_CODES[category_small]
    if category_large == FOOD_LARGE_CODE:
        return "음식점"
    # ``I2`` membership is authoritative; mid/small values are retained as
    # provider provenance and never used to invent a product category.
    _ = category_mid  # accepted for call-site symmetry; no inference here
    return None


def is_service_target(
    *,
    category_large: str | None,
    category_mid: str | None = None,
    category_small: str | None = None,
) -> bool:
    """Whether an observed provider row belongs to the three product scopes."""
    return service_category(category_large, category_mid, category_small) is not None


def confirmed_category_code(code: str) -> ServiceCategoryMapping | None:
    """Look up a mapping known to 4 DDALLA, without inventing new codes."""
    if code == FOOD_LARGE_CODE:
        return ServiceCategoryMapping(code, "음식점", "large")
    for small_code, label in SERVICE_SUB_CATEGORY_CODES.items():
        if code == small_code:
            return ServiceCategoryMapping(code, label, "small")
    return None


__all__ = [
    "FOOD_LARGE_CODE",
    "SERVICE_SUB_CATEGORY_CODES",
    "ServiceCategoryMapping",
    "confirmed_category_code",
    "is_service_target",
    "service_category",
]
