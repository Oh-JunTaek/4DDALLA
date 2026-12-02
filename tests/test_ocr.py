"""Tests for the local OCR boundary parser and hash binding."""

from __future__ import annotations

import hashlib
import subprocess

import pytest

from app.discovery.providers import ProviderExecutionError
from app.promotion.asset_store import InMemoryImageAssetStore
from app.promotion.content import ContentImage
from app.promotion.ocr import TesseractOcrProvider, _parse_tsv


def _image(data: bytes = b"not-a-real-image") -> ContentImage:
    return ContentImage(
        image_id="synthetic-image-1",
        sha256=hashlib.sha256(data).hexdigest(),
        content_type="image/png",
        byte_length=len(data),
        width=100,
        height=40,
    )


def test_tsv_parsing_preserves_bbox_and_combined_text() -> None:
    output = (
        b"level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
        b"width\theight\tconf\ttext\n"
        b"5\t1\t1\t1\t1\t1\t10\t20\t30\t12\t90\tLatte\n"
        b"5\t1\t1\t1\t1\t2\t43\t20\t20\t12\t80\t4,000\n"
        b"5\t1\t1\t2\t2\t1\t10\t38\t20\t12\t70\toff\n"
    )
    fragments = _parse_tsv(output, "image-1")
    assert len(fragments) == 2
    assert fragments[0].text == "Latte 4,000"
    assert fragments[0].bbox == (10, 20, 63, 32)
    assert fragments[1].text == "off"


def test_hash_mismatch_is_structured_error() -> None:
    store = InMemoryImageAssetStore({_image().image_id: b"different"})
    provider = TesseractOcrProvider(store)
    with pytest.raises(ProviderExecutionError) as excinfo:
        provider.recognize(_image())
    assert excinfo.value.error_code == "extraction.ocr_hash_mismatch"


def test_missing_asset_is_structured_error() -> None:
    provider = TesseractOcrProvider(InMemoryImageAssetStore({}))
    with pytest.raises(ProviderExecutionError) as excinfo:
        provider.recognize(_image())
    assert excinfo.value.error_code == "extraction.image_asset_unavailable"


def test_provider_returns_ocr_result_with_structured_fragments() -> None:
    data = b"not-a-real-image"
    image = _image(data)
    store = InMemoryImageAssetStore({image.image_id: data})
    output = (
        b"5\t1\t1\t1\t1\t1\t10\t20\t30\t12\t90\tLatte\n"
        b"5\t1\t1\t1\t1\t2\t43\t20\t20\t12\t80\t4,000\n"
    )

    def fake_runner(
        *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(
            args=["tesseract"], returncode=0, stdout=output
        )

    provider = TesseractOcrProvider(store, runner=fake_runner)  # type: ignore[arg-type]
    result = provider.recognize(image)
    assert result.image_hash == image.sha256
    assert result.fragments[0].text == "Latte 4,000"
    assert result.fragments[0].bbox is not None
