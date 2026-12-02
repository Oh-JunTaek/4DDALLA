"""The content-evidence contract shared by extraction and validation.

``ContentVersionRef`` in ``app.discovery.source_monitor`` deliberately carries
only hashes; that is enough for a monitor but not for extraction. This module
adds the *evidence envelope* without turning it into a database table:

- normalized text (HTML or plain text) blocks that can actually be delivered
  to the extractor;
- image references with content hashes (the binary is not copied here);
- an access grant that keeps officiality, collection permission and purpose
  approval attached to the content;
- a deterministic content digest that is recomputed before use.

The binary OCR payload remains outside the envelope.  OCR implementations
receive an immutable ``ContentImage`` reference and return their own evidence
with coordinates and confidence; they never mutate the source.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable
from uuid import UUID

from pydantic import Field, StrictInt, field_validator, model_validator

from app.contracts.enums import (
    CollectionPermissionStatus,
    PolicyPurpose,
    SourceIdentityStatus,
)
from app.contracts.envelope import ContractModel
from app.discovery.source_monitor import normalize_html, normalize_text


class ContentBlockKind(StrEnum):
    """Content types that can be handed to the extractor as text."""

    HTML = "html"
    TEXT = "text"


class ContentBlock(ContractModel):
    """One textual content fragment; binary payloads belong to images."""

    block_id: str = Field(min_length=1)
    kind: ContentBlockKind
    text: str = Field(min_length=1)

    @field_validator("block_id")
    @classmethod
    def _block_id_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("block_id must not be blank")
        return value

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must not be blank")
        return value


class ContentImage(ContractModel):
    """Immutable reference to an image asset; bytes live in object storage."""

    image_id: str
    sha256: str
    content_type: str | None = None
    byte_length: int | None = Field(default=None, ge=0)
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)

    @field_validator("image_id", "sha256")
    @classmethod
    def _non_blank_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("image id and sha256 must not be blank")
        return value


class ContentAccessGrant(ContractModel):
    """The permission context under which this content may be processed.

    This is deliberately not an inferred verdict: every field is a recorded
    assessment.  Extraction only consumes it; it never upgrades an UNKNOWN
    officiality to VERIFIED.
    """

    identity_status: SourceIdentityStatus = SourceIdentityStatus.REVIEW_REQUIRED
    collection_permission: CollectionPermissionStatus = (
        CollectionPermissionStatus.UNKNOWN
    )
    permitted_purposes: tuple[PolicyPurpose, ...] = ()

    @property
    def has_processing_permission(self) -> bool:
        return PolicyPurpose.PROCESSING in self.permitted_purposes

    @property
    def has_internal_analysis_permission(self) -> bool:
        return PolicyPurpose.INTERNAL_ANALYSIS in self.permitted_purposes

    @property
    def has_external_ai_transfer_permission(self) -> bool:
        return PolicyPurpose.EXTERNAL_AI_TRANSFER in self.permitted_purposes


class ContentEvidence(ContractModel):
    """The version-specific, auditable payload passed to extraction."""

    content_id: UUID
    version_number: StrictInt = Field(default=1, ge=1)
    source_id: UUID
    store_id: UUID | None = None
    brand_id: UUID | None = None
    url: str = Field(min_length=1)
    content_hash: str = Field(min_length=1)
    content_type: str | None = None
    observed_at: datetime
    blocks: tuple[ContentBlock, ...] = ()
    images: tuple[ContentImage, ...] = ()
    access: ContentAccessGrant = Field(default_factory=ContentAccessGrant)
    extraction_schema_version: str = "1.0"

    @field_validator("url")
    @classmethod
    def _url_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("url must not be blank")
        return value

    @model_validator(mode="after")
    def _require_extractable_material(self) -> ContentEvidence:
        if not self.blocks and not self.images:
            raise ValueError("evidence needs at least one text block or image")
        return self


def normalized_block_text(block: ContentBlock) -> str:
    """Reuse the monitor's deterministic normalization.

    The evidence hash is intentionally byte-stable across Python versions and
    is based on the same visible-content normalization used by SourceMonitor.
    """
    if block.kind is ContentBlockKind.HTML:
        return normalize_html(block.text)
    return normalize_text(block.text)


def evidence_text(evidence: ContentEvidence) -> str:
    """Concatenate normalized blocks in the declared order."""
    return "\n".join(normalized_block_text(block) for block in evidence.blocks)


def content_digest(evidence: ContentEvidence) -> str:
    """SHA-256 over normalized text and all referenced asset hashes.

    A single text content version with no referenced media hashes to exactly
    ``sha256(normalized_text)``; that keeps the monitor's ``content_hash``
    interoperable with the evidence layer.
    """
    parts = [normalized_block_text(block) for block in evidence.blocks]
    parts.extend(
        f"\x00asset:{image.sha256}"
        for image in sorted(evidence.images, key=lambda i: i.sha256)
    )
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


class ContentIntegrityError(ValueError):
    """Raised when supplied bytes no longer match their declared digest."""


def verify_content_integrity(evidence: ContentEvidence) -> None:
    """Fail closed: extraction must not run over mutated or stale evidence."""
    if content_digest(evidence) != evidence.content_hash:
        raise ContentIntegrityError(
            "content hash does not match the supplied blocks and image references"
        )


@runtime_checkable
class ContentRepository(Protocol):
    """Minimal injected lookup boundary; the implementation owns storage."""

    def get(self, content_id: UUID) -> ContentEvidence | None:
        """Return the current version, or ``None`` when it cannot be produced."""
        raise NotImplementedError


class InMemoryContentRepository:
    """Deterministic in-memory repository used by tests and local pilots.

    It never reads files or performs network I/O.  Callers that need to undo a
    permission revocation can remove an entry; older extracted results remain
    auditable and are never silently reauthorized.
    """

    def __init__(self, contents: tuple[ContentEvidence, ...] = ()) -> None:
        self._contents = {content.content_id: content for content in contents}

    def add(self, content: ContentEvidence) -> None:
        self._contents[content.content_id] = content

    def remove(self, content_id: UUID) -> None:
        self._contents.pop(content_id, None)

    def get(self, content_id: UUID) -> ContentEvidence | None:
        return self._contents.get(content_id)

    def __len__(self) -> int:
        return len(self._contents)


__all__ = [
    "ContentAccessGrant",
    "ContentBlock",
    "ContentBlockKind",
    "ContentEvidence",
    "ContentImage",
    "ContentIntegrityError",
    "ContentRepository",
    "InMemoryContentRepository",
    "content_digest",
    "evidence_text",
    "normalized_block_text",
    "verify_content_integrity",
]
