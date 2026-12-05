"""Tests for local brand candidate exploration."""

from app.discovery.brand_candidates import (
    BrandCandidateExplorer,
    BrandDictionaryEntry,
    find_brand_dictionary_matches,
    merge_brand_profiles,
    normalize_store_name,
    rank_brand_candidates,
)
from app.discovery.brand_dictionary import INITIAL_BRAND_DICTIONARY


def test_name_normalization_preserves_brand_tokens():
    assert normalize_store_name("리리베이커리 서현점 #2") == ["리리베이커리", "서현점"]
    assert normalize_store_name("Caffe Luna 팀신촌") == ["caffe", "luna", "팀신촌"]
    assert normalize_store_name("  베이커리 리리   서현점 ") == [
        "베이커리",
        "리리",
        "서현점",
    ]


def test_candidate_ranking_deduplicates_phonetics_and_conflicts():
    candidates = rank_brand_candidates(
        [
            {
                "normalized_name": ["starbucks", "서현역"],
                "brand_guess": "스타벅스",
                "store_ids": [101, 102],
                "score": 100,
                "confidence": 0.4,
            },
            {
                "normalized_name": ["starbucks", "서현점"],
                "brand_guess": "스타벅스",
                "store_ids": [103],
                "score": 95,
                "confidence": 0.5,
            },
            {
                "normalized_name": ["starbucks", "야탑점"],
                "brand_guess": "스타벅스",
                "store_ids": [104],
                "score": 90,
                "confidence": 0.4,
            },
            {
                "normalized_name": ["caffe", "luna"],
                "brand_guess": "카페루나",
                "store_ids": [105, 106],
                "score": 80,
                "confidence": 0.7,
            },
            {
                "normalized_name": ["starbucks", "luna"],
                "brand_guess": "스타벅스/루나",
                "store_ids": [107],
                "score": 70,
                "confidence": 0.3,
            },
        ]
    )

    by_guess = {candidate["canonical_brand"]: candidate for candidate in candidates}
    assert by_guess["스타벅스"]["store_ids"] == [101, 102, 103]
    assert by_guess["스타벅스"]["candidate_ids"] == [101, 102, 103]
    assert by_guess["스타벅스"]["store_count"] == 3
    assert by_guess["스타벅스"]["conflict"] is False
    assert by_guess["카페루나"]["store_ids"] == [105, 106]
    assert by_guess["스타벅스/루나"]["merge_candidates"] == ["카페루나"]
    assert by_guess["스타벅스"]["deferred_store_ids"] == [104]


def test_brand_profile_merge_reports_ambiguous_shared_tokens():
    existing = {
        "profile_id": "brand-1",
        "canonical_brand": "스타벅스",
        "aliases": ["starbucks", "스벅"],
    }
    candidate = merge_brand_profiles(
        existing,
        {
            "canonical_brand": "스타벅스",
            "aliases": ["starbucks", "서현점"],
            "ambiguous": True,
        },
    )

    assert candidate["canonical_brand"] == "스타벅스"
    assert candidate["conflict"] is True
    assert candidate["ambiguous"] is True
    assert "서현점" in candidate["aliases"]


def test_existing_canonical_brand_is_not_overwritten():
    existing = {
        "profile_id": "brand-1",
        "canonical_brand": "카페루나",
        "aliases": ["cafe luna"],
    }
    candidate = {
        "canonical_brand": "스타벅스",
        "aliases": ["starbucks"],
    }

    result = merge_brand_profiles(existing, candidate)

    assert result["canonical_brand"] == "카페루나"
    assert result["conflict"] is True
    assert set(result["aliases"]) == {"cafe luna", "starbucks"}


def test_local_brand_label_never_purports_network_visibility():
    candidate = rank_brand_candidates(
        [
            {
                "normalized_name": ["로컬브루", "서현역"],
                "brand_guess": "로컬브루",
                "store_ids": [800],
                "score": 50,
                "confidence": 0.4,
            }
        ]
    )[0]
    assert candidate["canonical_brand"] == "로컬브루"
    assert candidate["needs_operator_review"] is True


def test_rank_preserves_exact_uuid_store_identifiers() -> None:
    store_a = "0c9a8a6e-9b40-4d9e-9a96-3d2e6f8f9d71"
    store_b = "f3a1c2d4-5e6f-4071-8293-a4b5c6d7e8f9"
    candidate = rank_brand_candidates(
        [
            {
                "normalized_name": ["starbucks", "서현동"],
                "brand_guess": "스타벅스",
                "store_ids": [store_a, store_b],
                "score": 100,
                "confidence": 0.5,
            }
        ]
    )[0]
    assert candidate["store_ids"] == [store_a, store_b]
    assert candidate["candidate_ids"] == [store_a, store_b]
    assert candidate["store_count"] == 2


def test_single_store_alias_and_spacing_variant_is_reviewable():
    store_uid = "0c9a8a6e-9b40-4d9e-9a96-3d2e6f8f9d71"
    store = {
        "store_id": store_uid,
        "display_name": "카페 루나 서현",
    }
    brands = [BrandDictionaryEntry("카페루나")]

    result = find_brand_dictionary_matches([store], brands)

    assert len(result) == 1
    assert result[0].store_id == store_uid
    assert result[0].needs_operator_review is False
    assert result[0].matches[0].brand_name == "카페루나"


def test_multiple_dictionary_brands_require_operator_review():
    store_uid = "1d4b7f2a-3c4d-4e5f-8a6b-7c8d9e0f1a2b"
    store = {"store_id": store_uid, "name": "스타벅스 카페루나 서현"}
    brands = [
        BrandDictionaryEntry("스타벅스", ("스벅",)),
        BrandDictionaryEntry("카페루나", ("Cafe Luna",)),
    ]

    result = find_brand_dictionary_matches([store], brands)

    assert len(result) == 1
    assert len(result[0].matches) == 2
    assert result[0].needs_operator_review is True
    assert [match.brand_name for match in result[0].matches] == [
        "스타벅스",
        "카페루나",
    ]


def test_partial_alias_is_not_mistaken_for_a_whole_token():
    store = {"store_id": "store-1", "name": "카페루나 서현"}
    brands = [BrandDictionaryEntry("카페")]

    assert find_brand_dictionary_matches([store], brands) == []


def test_initial_dictionary_is_unverified_and_not_generic():
    assert len(INITIAL_BRAND_DICTIONARY) >= 25
    generic_terms = {"카페", "커피", "베이커리", "음식점"}
    for entry in INITIAL_BRAND_DICTIONARY:
        assert entry.brand_name.strip()
        assert entry.verification_status == "UNVERIFIED"
        assert entry.verification_note
        assert entry.service_categories
        terms = (entry.brand_name, *entry.aliases)
        assert all(not term.casefold() in generic_terms for term in terms)


def test_radius_filter_uses_meter_geography_and_radius_value() -> None:
    statements: list[object] = []

    class CapturingSession:
        def execute(self, statement):
            statements.append(statement)
            return []

    explorer = BrandCandidateExplorer(CapturingSession())  # type: ignore[arg-type]
    explorer.load_observation_candidates(
        37.3851167, 127.1232944, 800, service_only=True
    )
    explorer.load_observation_candidates(
        37.3851167, 127.1232944, 1000, service_only=True
    )

    for statement, radius in zip(statements, ("800", "1000"), strict=True):
        sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
        assert "geography(POINT,4326)" in sql
        assert "ST_DWithin" in sql
        assert radius in sql