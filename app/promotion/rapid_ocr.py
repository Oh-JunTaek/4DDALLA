"""RapidOCR adapter for the existing OCR evidence boundary.

RapidOCR is imported lazily so the default development test environment does
not require the optional OCR runtime.  The provider uses the project's Python
package lock/venv; it never installs packages or downloads models at runtime.
"""

from __future__ import annotations

import hashlib
import io
import threading
from collections.abc import Callable
from typing import Any

from PIL import Image

from app.discovery.providers import ProviderExecutionError
from app.promotion.contracts import OcrFragment, OcrResult

from .asset_store import ImageAssetStore
from .content import ContentImage

EngineFactory = Callable[[], Any]
DEFAULT_MODEL = "korean_PP-OCRv5_rec_mobile"
DEFAULT_VERSION = "rapidocr-pp-ocrv5-korean-mobile"


def _default_engine() -> Any:
    from rapidocr import RapidOCR
    from rapidocr.utils.typings import LangDet, LangRec, ModelType, OCRVersion

    return RapidOCR(
        params={
            "Global.use_cls": False,
            "Global.use_det": True,
            "Global.use_rec": True,
            "Global.log_level": "warning",
            "Det.ocr_version": OCRVersion.PPOCRV5,
            "Det.lang_type": LangDet.MULTI,
            "Det.model_type": ModelType.MOBILE,
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.lang_type": LangRec.KOREAN,
            "Rec.model_type": ModelType.MOBILE,
        }
    )


class RapidOcrProvider:
    """Local RapidOCR provider bound to the same OcrProvider contract."""

    provider_id = "rapidocr"
    version = DEFAULT_VERSION

    def __init__(
        self,
        asset_store: ImageAssetStore,
        *,
        engine_factory: EngineFactory | None = None,
        language: str = "korean",
        max_image_bytes: int = 16 * 1024 * 1024,
    ) -> None:
        self._assets = asset_store
        self._engine_factory = engine_factory or _default_engine
        self._language = language
        self._max_image_bytes = max_image_bytes
        self._engine: Any | None = None
        self._engine_lock = threading.Lock()
        self._engine_model = DEFAULT_MODEL

    def _get_engine(self) -> Any:
        if self._engine is not None:
            return self._engine
        with self._engine_lock:
            if self._engine is not None:
                return self._engine
            try:
                self._engine = self._engine_factory()
            except Exception as exc:
                raise ProviderExecutionError(
                    "RapidOCR model could not be initialized",
                    provider_id=self.provider_id,
                    error_code="extraction.ocr_unavailable",
                    retryable=False,
                ) from exc
            if not callable(self._engine):
                raise ProviderExecutionError(
                    "RapidOCR engine is not callable",
                    provider_id=self.provider_id,
                    error_code="extraction.ocr_unavailable",
                    retryable=False,
                )
            return self._engine

    @staticmethod
    def _coerce_model_points(box: Any) -> tuple[tuple[float, float], ...]:
        points: list[tuple[float, float]] = []
        if box is None:
            return ()
        for point in box:
            try:
                points.append((float(point[0]), float(point[1])))
            except (TypeError, IndexError, ValueError):
                continue
        if len(points) < 3:
            return ()
        return tuple(points)

    def _recognize(self, image: ContentImage) -> OcrResult:
        data = self._assets.read(image)
        digest = hashlib.sha256(data).hexdigest()
        if digest != image.sha256:
            raise ProviderExecutionError(
                "image bytes do not match the declared hash",
                provider_id=self.provider_id,
                error_code="extraction.ocr_hash_mismatch",
            )
        if len(data) > self._max_image_bytes:
            raise ProviderExecutionError(
                "image exceeds the configured size limit",
                provider_id=self.provider_id,
                error_code="extraction.ocr_image_too_large",
            )
        try:
            with Image.open(io.BytesIO(data)) as raw_image:
                raw_image.load()
                pil_image = raw_image.convert("RGB")
        except Exception as exc:
            raise ProviderExecutionError(
                "image bytes could not be decoded",
                provider_id=self.provider_id,
                error_code="extraction.image_invalid",
                retryable=False,
            ) from exc
        try:
            output = self._get_engine()(pil_image)
        except ProviderExecutionError:
            raise
        except Exception as exc:
            raise ProviderExecutionError(
                "RapidOCR inference failed",
                provider_id=self.provider_id,
                error_code="extraction.ocr_unavailable",
                retryable=False,
            ) from exc

        fragments: list[OcrFragment] = []
        for box, text, score in zip(
            getattr(output, "boxes", []),
            getattr(output, "txts", []),
            getattr(output, "scores", []),
        ):
            cleaned = str(text or "").strip()
            if not cleaned:
                continue
            points = self._coerce_model_points(box)
            if len(points) < 3:
                continue
            try:
                confidence = max(0.0, min(1.0, float(score)))
            except (TypeError, ValueError):
                confidence = 0.0
            fragments.append(
                OcrFragment(
                    text=cleaned,
                    confidence=confidence,
                    polygon=points,
                )
            )
        if not fragments:
            raise ProviderExecutionError(
                "RapidOCR returned no readable fragments",
                provider_id=self.provider_id,
                error_code="extraction.ocr_empty_result",
            )
        return OcrResult(
            image_id=image.image_id,
            image_hash=digest,
            fragments=tuple(fragments),
            provider_id=self.provider_id,
            provider_version=self.version,
        )

    def recognize(self, image: ContentImage) -> OcrResult:
        return self._recognize(image)
