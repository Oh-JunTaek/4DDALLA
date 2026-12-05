"""Tests for local brand candidate exploration."""

from app.discovery.brand_candidates import (
    BrandCandidateExplorer,
    merge_brand_profiles,
    normalize_store_name,
    rank_brand_candidates,
)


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
    assert by_guess["스타벅스"]["store_ids"] == [1, 2]
    assert by_guess["스타벅스"]["candidate_ids"] == [101, 102, 103]
    assert by_guess["스타벅스"]["store_count"] == 2
    assert by_guess["스타벅스"]["conflict"] is False
    assert by_guess["카페루나"]["store_ids"] == [105, 106]
    assert by_guess["스타벅스/루나"]["merge_candidates"] == ["카페루나"]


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