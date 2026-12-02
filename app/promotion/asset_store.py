"""Authorized local byte access for image-derived evidence.

``ContentImage`` intentionally contains only a digest and metadata; it never
carries bytes.  An OCR provider still needs the actual bytes, so callers bind one
explicit asset store to the same evidence boundary.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from app.discovery.providers import ProviderExecutionError

from .content import ContentImage


@runtime_checkable
class ImageAssetStore(Protocol):
    """Read one immutable image by its evidence reference."""

    def read(self, image: ContentImage) -> bytes:
        raise NotImplementedError


class InMemoryImageAssetStore:
    """Deterministic test/local asset store; keyed by ``ContentImage.image_id``."""

    def __init__(self, blobs: Mapping[str, bytes]) -> None:
        self._blobs = dict(blobs)

    def read(self, image: ContentImage) -> bytes:
        try:
            return self._blobs[image.image_id]
        except KeyError as exc:
            raise ProviderExecutionError(
                "image asset is not available",
                provider_id="image-asset-store",
                error_code="extraction.image_asset_unavailable",
            ) from exc
