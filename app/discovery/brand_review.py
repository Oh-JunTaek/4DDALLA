"""Local review material for dictionary-derived brand candidates.

The review layer keeps three separate questions apart: the status of the
dictionary vocabulary itself (for example ``UNVERIFIED``), the operator's
decision about one store's association, and a compatibility warning such as a
service-category mismatch. None of those judgements is inferred or approved
by the generator; a fresh export starts as pending review.
"""

from __future__ import annotations

import csv
import hashlib
import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.discovery.brand_candidates import (
    BrandDictionaryEntry,
    StoreBrandDictionaryMatch,
)

DEFAULT_REVIEW_STATUS = "PENDING"
REVIEW_STATUS_VALUES = ("PENDING", "ON_HOLD", "APPROVED", "REJECTED")
CATEGORY_MATCH = "일치"
CATEGORY_MISMATCH = "불일치"
CATEGORY_UNKNOWN = "정보 없음"
REVIEW_EXPORT_DIRECTORY = "brand-review"
DATA_HANDLING_NOTICE = (
    "Review exports contain store-level identifiers and display names. Confirm "
    "that the applicable provider terms and local data-handling policy permit a "
    "local copy before creating it; do not commit, publish, or share the file."
)


class ReviewExportError(ValueError):
    """Raised when a review destination is unsafe or would overwrite data."""

REVIEW_COLUMNS = (
    "review_id",
    "brand_name",
    "store_identifier",
    "store_display_name",
    "matched_alias",
    "match_basis",
    "observed_service_category",
    "expected_service_categories",
    "category_state",
    "category_warning",
    "ambiguous",
    "conflict",
    "dictionary_verification_status",
    "dictionary_verification_note",
    "official_evidence",
    "review_decision",
    "review_status",
    "operator_note",
)


@dataclass(frozen=True, slots=True)
class BrandReviewRecord:
    """One store/brand pair prepared for operator review."""

    review_id: str
    brand_name: str
    store_id: str
    store_display_name: str
    matched_alias: str
    match_basis: str
    observed_service_category: str | None
    expected_service_categories: tuple[str, ...]
    category_state: str
    category_warning: str
    ambiguous: bool
    conflict: bool
    dictionary_verification_status: str
    dictionary_verification_note: str
    official_evidence: str = ""
    review_decision: str = ""
    review_status: str = DEFAULT_REVIEW_STATUS
    operator_note: str = ""

    @property
    def requires_operator_review(self) -> bool:
        """Every dictionary match stays a candidate even when only one brand matched."""

        return True


def _lookup(source: Any, name: str) -> Any:
    if isinstance(source, Mapping):
        return source.get(name)
    return getattr(source, name, None)


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _review_id(store_id: str, brand_name: str, alias: str) -> str:
    digest = hashlib.sha256(
        f"{store_id}|{brand_name.casefold()}|{alias.casefold()}".encode()
    ).hexdigest()
    return f"BR-{digest[:12].upper()}"


def build_review_records(
    stores: Sequence[Any],
    matches: Sequence[StoreBrandDictionaryMatch],
    *,
    brand_dictionary: Sequence[BrandDictionaryEntry] = (),
    ambiguous_store_ids: set[str] | None = None,
    conflict_store_ids: set[str] | None = None,
) -> list[BrandReviewRecord]:
    """Pair dictionary matches with observed store metadata.

    Every match is retained, including matches whose category is unknown or
    conflicts with the dictionary entry. The function emits a review warning for
    a mismatch; it never removes, approves, or rewrites a candidate.
    """

    store_by_id: dict[str, Any] = {}
    for store in stores:
        store_id = _clean(_lookup(store, "store_id") or _lookup(store, "id"))
        if store_id:
            store_by_id.setdefault(store_id, store)

    entry_by_brand: dict[str, BrandDictionaryEntry] = {}
    for entry in brand_dictionary:
        entry_by_brand.setdefault(entry.brand_name.casefold(), entry)

    ambiguous_ids = ambiguous_store_ids or set()
    conflict_ids = conflict_store_ids or set()
    records: list[BrandReviewRecord] = []

    for store_match in matches:
        store_id = _clean(store_match.store_id)
        if not store_id:
            continue
        store = store_by_id.get(store_id)
        display_name = _clean(_lookup(store, "name") if store is not None else None)
        if not display_name:
            display_name = _clean(_lookup(store, "display_name") if store is not None else None)
        if not display_name:
            display_name = _clean(store_match.store_name)
        observed_category = _clean(
            _lookup(store, "service_category") if store is not None else None
        )
        multiple_matches = len(store_match.matches) > 1

        for matched in store_match.matches:
            entry = entry_by_brand.get(matched.brand_name.casefold())
            if entry is None:
                entry = BrandDictionaryEntry(
                    brand_name=matched.brand_name,
                    aliases=(matched.matched_alias,),
                )
            expected_categories = tuple(
                dict.fromkeys(
                    category
                    for category in (
                        str(item).strip() for item in entry.service_categories
                    )
                    if category
                )
            )

            if observed_category and expected_categories:
                observed_fold = observed_category.casefold()
                if observed_fold in {
                    category.casefold() for category in expected_categories
                }:
                    category_state = CATEGORY_MATCH
                    category_warning = ""
                else:
                    category_state = CATEGORY_MISMATCH
                    category_warning = (
                        "업종 불일치 "
                        f"(사전: {', '.join(expected_categories)}; "
                        f"관측: {observed_category})"
                    )
            else:
                category_state = CATEGORY_UNKNOWN
                category_warning = ""

            warnings: list[str] = (
                [category_warning] if category_warning else []
            )
            if multiple_matches:
                warnings.append("복수 브랜드 후보")
            elif store_id in ambiguous_ids:
                warnings.append("동일 매장의 토큰 그룹이 겹칩니다")

            records.append(
                BrandReviewRecord(
                    review_id=_review_id(store_id, matched.brand_name, matched.matched_alias),
                    brand_name=matched.brand_name,
                    store_id=store_id,
                    store_display_name=display_name,
                    matched_alias=matched.matched_alias,
                    match_basis=matched.match_basis or "unknown",
                    observed_service_category=observed_category or None,
                    expected_service_categories=expected_categories,
                    category_state=category_state,
                    category_warning=" / ".join(warnings),
                    ambiguous=multiple_matches or store_id in ambiguous_ids,
                    conflict=store_id in conflict_ids,
                    dictionary_verification_status=(
                        str(entry.verification_status or "UNVERIFIED").strip()
                        or "UNVERIFIED"
                    ),
                    dictionary_verification_note=_clean(entry.verification_note),
                )
            )

    return records


def _expected_text(record: BrandReviewRecord) -> str:
    return ", ".join(record.expected_service_categories)


def _csv_row(record: BrandReviewRecord) -> dict[str, str]:
    basis = "정규화 토큰 경계" if record.match_basis == "token" else "연속 문자열"
    return {
        "review_id": record.review_id,
        "brand_name": record.brand_name,
        "store_identifier": record.store_id,
        "store_display_name": record.store_display_name,
        "matched_alias": record.matched_alias,
        "match_basis": basis,
        "observed_service_category": record.observed_service_category or "",
        "expected_service_categories": ", ".join(record.expected_service_categories),
        "category_state": record.category_state,
        "category_warning": record.category_warning,
        "ambiguous": "Y" if record.ambiguous else "N",
        "conflict": "Y" if record.conflict else "N",
        "dictionary_verification_status": record.dictionary_verification_status,
        "dictionary_verification_note": record.dictionary_verification_note,
        "official_evidence": record.official_evidence,
        "review_decision": record.review_decision,
        "review_status": record.review_status,
        "operator_note": record.operator_note,
    }


def _safe_csv_value(value: str) -> str:
    """Neutralize spreadsheet formula prefixes in untrusted review text."""
    stripped = value.lstrip()
    if value.startswith(("=", "+", "-", "@")) or (
        stripped and stripped[0] in {"=", "+", "-", "@"}
    ):
        return "'" + value
    return value


def _review_target(
    path: str | Path,
    *,
    allowed_dir: str | Path | None = None,
    overwrite: bool = False,
) -> Path:
    target = Path(path).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    target = target.resolve()
    if allowed_dir is not None:
        root = Path(allowed_dir).expanduser().resolve()
        if target == root:
            raise ReviewExportError("review destination must be a file below the review directory")
        try:
            target.relative_to(root)
        except ValueError as error:
            raise ReviewExportError(
                f"review destination must be inside the review directory ({root})"
            ) from error
    if target.exists() and not overwrite:
        raise FileExistsError("review destination already exists; refusing to overwrite")
    return target


def review_export_path(
    path: str | Path,
    *,
    allowed_dir: str | Path | None = None,
    overwrite: bool = False,
) -> Path:
    """Validate a review destination before any read or export work begins."""

    return _review_target(path, allowed_dir=allowed_dir, overwrite=overwrite)


def write_review_csv(
    records: Sequence[BrandReviewRecord],
    path: str | Path,
    *,
    allowed_dir: str | Path | None = None,
    overwrite: bool = False,
) -> Path:
    """Write a UTF-8 CSV review sheet for local review."""

    target = _review_target(path, allowed_dir=allowed_dir, overwrite=overwrite)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REVIEW_COLUMNS)
        writer.writeheader()
        for record in records:
            safe_values = {
                key: _safe_csv_value(value)
                for key, value in _csv_row(record).items()
            }
            writer.writerow(safe_values)
    return target


def _html_table(records: Sequence[BrandReviewRecord]) -> str:
    header = (
        "<tr><th>검토 ID</th><th>브랜드 후보</th><th>매장 식별자</th>"
        "<th>매장 표시명</th><th>매칭 별칭</th><th>매칭 근거</th>"
        "<th>관측 업종</th><th>사전 업종</th><th>업종 판정</th>"
        "<th>경고</th><th>모호성</th><th>충돌</th><th>사전 상태</th>"
        "<th>사전 비고</th><th>공식 근거</th><th>결정</th><th>검수 상태</th>"
        "<th>검수 메모</th></tr>"
    )
    sketches: list[str] = []
    for record in records:
        sketches.append(
            "<tr>"
            f"<td>{html.escape(record.review_id)}</td>"
            f"<td>{html.escape(record.brand_name)}</td>"
            f"<td>{html.escape(record.store_id)}</td>"
            f"<td>{html.escape(record.store_display_name or '—')}</td>"
            f"<td>{html.escape(record.matched_alias)}</td>"
            f"<td>{html.escape(record.match_basis)}</td>"
            f"<td>{html.escape(record.observed_service_category or '—')}</td>"
            f"<td>{html.escape(_expected_text(record) or '—')}</td>"
            f"<td>{html.escape(record.category_state)}</td>"
            f"<td>{html.escape(record.category_warning or '')}</td>"
            f"<td>{'예' if record.ambiguous else '아니오'}</td>"
            f"<td>{'예' if record.conflict else '아니오'}</td>"
            f"<td>{html.escape(record.dictionary_verification_status)}</td>"
            f"<td>{html.escape(record.dictionary_verification_note or '')}</td>"
            "<td></td><td></td>"
            f"<td>{html.escape(record.review_status)}</td>"
            f"<td>{html.escape(record.operator_note)}</td>"
            "</tr>"
        )
    return f"<table><thead>{header}</thead><tbody>{''.join(sketches)}</tbody></table>"


def write_review_html(
    records: Sequence[BrandReviewRecord],
    path: str | Path,
    *,
    allowed_dir: str | Path | None = None,
    overwrite: bool = False,
) -> Path:
    """Write a self-contained, offline HTML review sheet."""

    target = _review_target(path, allowed_dir=allowed_dir, overwrite=overwrite)
    target.parent.mkdir(parents=True, exist_ok=True)
    count = len(records)
    notice = (
        "<div class=\"notice\"><strong>로컬 전용 파일입니다.</strong> 사전의 "
        "<code>UNVERIFIED</code> 상태는 매장 소속 승인과 같지 않습니다. 새 행은 "
        "<code>PENDING</code>이며, 확인 후 <code>APPROVED</code>·<code>ON_HOLD</code>·"
        "<code>REJECTED</code> 중 하나로 별도 기록하세요. 업종 불일치는 경고이며 자동 "
        "확정이나 삭제를 뜻하지 않습니다.</div>"
    )
    doc = (
        "<!doctype html>\n<html lang=\"ko\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>브랜드 후보 검수</title>"
        "<style>body{font-family:system-ui,-apple-system,'Noto Sans KR',sans-serif;"
        "max-width:1200px;margin:2rem auto;padding:0 1rem;line-height:1.55}"
        "table{border-collapse:collapse;width:100%;min-width:1100px}"
        "th,td{border:1px solid #bbb;padding:.35rem .45rem;font-size:.8rem;"
        "vertical-align:top;text-align:left}th{background:#f2f2f2}"
        ".notice{background:#fff4d6;border-left:4px solid #d9a300;padding:.75rem 1rem}"
        "code{background:#f2f2f2;padding:0 .2rem}</style></head>"
        f"<body><h1>브랜드 후보 검수 목록</h1>"
        f"<p><strong>{count}</strong>개 후보 · 읽기 전용 스냅샷 · 생성된 파일은 "
        "이 대시보드의 기록을 대체하지 않습니다.</p>"
        f"{notice}{_html_table(records)}"
        "</body></html>\n"
    )
    target.write_text(doc, encoding="utf-8")
    return target


__all__ = [
    "BrandReviewRecord",
    "build_review_records",
    "write_review_csv",
    "write_review_html",
]
