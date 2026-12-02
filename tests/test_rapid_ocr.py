"""Tests for the optional RapidOCR adapter."""

from __future__ import annotations

import hashlib
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from app.discovery.providers import ProviderExecutionError
from app.promotion.asset_store import InMemoryImageAssetStore
from app.promotion.content import ContentImage
from app.promotion.rapid_ocr import RapidOcrProvider


class FakeEngine:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def __call__(self, image):
        self.calls += 1
        return self.payload


def _payload():
    return SimpleNamespace(
        boxes=[
            [[0.0, 0.0], [100.0, 0.0], [100.0, 40.0], [0.0, 40.0]],
            [[0.0, 50.0], [200.0, 50.0], [200.0, 90.0], [0.0, 90.0]],
        ],
        txts=["Synth drink 3,500", "Discount 1+1"],
        scores=[0.99, 0.91],
    )


def _buffer() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def _image(data: bytes | None = None) -> ContentImage:
    if data is None:
        data = _buffer()
    return ContentImage(
        image_id="synthetic-image-1",
        sha256=hashlib.sha256(data).hexdigest(),
        content_type="image/png",
        byte_length=len(data),
        width=40,
        height=20,
    )


def test_maps_real_rapidocr_output_to_ocr_contract() -> None:
    data = _buffer()
    image = _image(data)
    engine = FakeEngine(_payload())
    provider = RapidOcrProvider(
        InMemoryImageAssetStore({image.image_id: data}),
        engine_factory=lambda: engine,
    )
    result = provider.recognize(image)
    assert result.image_hash == image.sha256
    assert result.provider_id == "rapidocr"
    assert result.provider_version == "rapidocr-pp-ocrv5-korean-mobile"
    assert [fragment.text for fragment in result.fragments] == [
        "Synth drink 3,500",
        "Discount 1+1",
    ]
    assert result.fragments[0].polygon


def test_hash_mismatch_is_structured_error() -> None:
    image = _image()
    store = InMemoryImageAssetStore({image.image_id: b"different-bytes"})
    provider = RapidOcrProvider(store, engine_factory=lambda: FakeEngine(_payload()))
    with pytest.raises(ProviderExecutionError) as excinfo:
        provider.recognize(image)
    assert excinfo.value.error_code == "extraction.ocr_hash_mismatch"


def test_blank_result_is_structured_error() -> None:
    image = _image()
    payload = SimpleNamespace(
        boxes=[[[0, 0], [1, 0], [1, 1], [0, 1]]], txts=[""], scores=[0.5]
    )
    provider = RapidOcrProvider(
        InMemoryImageAssetStore({image.image_id: _buffer()}),
        engine_factory=lambda: FakeEngine(payload),
    )
    with pytest.raises(ProviderExecutionError) as excinfo:
        provider.recognize(image)
    assert excinfo.value.error_code == "extraction.ocr_empty_result"


def test_missing_asset_fails() -> None:
    provider = RapidOcrProvider(InMemoryImageAssetStore({}))
    with pytest.raises(ProviderExecutionError) as excinfo:
        provider.recognize(_image())
    assert excinfo.value.error_code == "extraction.image_asset_unavailable"
