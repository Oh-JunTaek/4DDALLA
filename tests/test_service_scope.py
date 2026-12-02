"""DB-free tests for the confirmed provider-category to product-scope mapping."""

from __future__ import annotations

from app.discovery.service_scope import (
    FOOD_LARGE_CODE,
    SERVICE_SUB_CATEGORY_CODES,
    confirmed_category_code,
    is_service_target,
    service_category,
)


def test_large_code_and_confirmed_small_classes_map_to_product_scopes() -> None:
    assert service_category("I2", "I212", "I21201") == "카페"
    assert service_category("I2", "I205", "I20501") == "베이커리"
    assert service_category("I2", "I201", "I20101") == "음식점"
    assert service_category("G2", "G209", "G20901") is None


def test_unknown_small_class_within_confirmed_food_large_class_is_not_promoted() -> (
    None
):
    assert service_category("I2", "I212", "I21202") == "음식점"
    assert service_category("I2", "I212", "I21299") == "음식점"
    assert service_category("I212", "I212", "I21201") == "카페"


def test_unknown_or_non_food_values_are_not_classified() -> None:
    for values in (
        (None, None, None),
        ("", "", ""),
        ("I2", None, None),
    ):
        assert service_category(*values) == ("음식점" if values[0] == "I2" else None)


def test_scope_predicate_and_confirmed_lookup() -> None:
    assert is_service_target(category_large="I2")
    assert is_service_target(category_large="I2", category_small="I21201")
    assert not is_service_target(category_large="G2", category_small="G20901")
    assert confirmed_category_code("I2").category == "음식점"
    assert confirmed_category_code("I21201").category == "카페"
    assert confirmed_category_code("G20901") is None


def test_mapping_table_is_the_one_recorded_in_long_run_03() -> None:
    assert set(SERVICE_SUB_CATEGORY_CODES) == {"I21201", "I20501"}
    assert FOOD_LARGE_CODE == "I2"
