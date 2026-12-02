"""Tesseract OCR adapter with explicit local bytes and region output."""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from collections.abc import Callable

from app.discovery.providers import ProviderExecutionError

from .asset_store import ImageAssetStore
from .content import ContentImage
from .contracts import OcrFragment, OcrResult

Runner = Callable[..., subprocess.CompletedProcess[bytes]]


def _parse_tsv(output: bytes, image_id: str) -> tuple[OcrFragment, ...]:
    """Group line-level TSV rows into OCR fragments with bboxes."""
    if output.startswith(b"\xff\xfe"):
        text = output.decode("utf-16", errors="replace")
    else:
        text = output.decode("utf-8", errors="replace")
    grouped: dict[
        tuple[int, int, int, int], list[tuple[int, int, int, int, float, str]]
    ] = {}
    for raw_line in text.splitlines():
        fields = raw_line.split("\t")
        if len(fields) < 12 or fields[0] != "5":
            continue
        try:
            page, block, paragraph, line = (
                int(fields[1]),
                int(fields[2]),
                int(fields[3]),
                int(fields[4]),
            )
            left, top, width, height = (
                int(fields[6]),
                int(fields[7]),
                int(fields[8]),
                int(fields[9]),
            )
            confidence = float(fields[10])
            text = fields[11]
        except (TypeError, ValueError):
            continue
        if not text.strip() or width < 0 or height < 0:
            continue
        key = (page, block, paragraph, line)
        grouped.setdefault(key, []).append((left, top, width, height, confidence, text))
    fragments: list[OcrFragment] = []
    for rows in grouped.values():
        text = " ".join(row[5] for row in rows if row[5].strip())
        if not text.strip():
            continue
        left = min(row[0] for row in rows)
        top = min(row[1] for row in rows)
        right = max(row[0] + row[2] for row in rows)
        bottom = max(row[1] + row[3] for row in rows)
        confidence = sum(row[4] for row in rows) / len(rows)
        fragments.append(
            OcrFragment(
                text=text,
                confidence=max(0.0, min(1.0, confidence)),
                bbox=(left, top, right, bottom),
            )
        )
    return tuple(fragments)


class TesseractOcrProvider:
    """OCR provider for a local Tesseract executable; never installs anything."""

    provider_id = "tesseract"
    version = "tesseract-cli"

    def __init__(
        self,
        asset_store: ImageAssetStore,
        *,
        executable: str = "tesseract",
        timeout: float = 30.0,
        language: str = "kor+eng",
        tessdata_prefix: str | None = None,
        psm: int = 6,
        runner: Runner | None = None,
    ) -> None:
        self._assets = asset_store
        self._executable = executable
        self._timeout = timeout
        self._language = language
        self._tessdata_prefix = tessdata_prefix
        self._psm = psm
        self._runner = runner or subprocess.run

    def recognize(self, image: ContentImage) -> OcrResult:
        data = self._assets.read(image)
        digest = hashlib.sha256(data).hexdigest()
        if digest != image.sha256:
            raise ProviderExecutionError(
                "image bytes do not match the declared hash",
                provider_id=self.provider_id,
                error_code="extraction.ocr_hash_mismatch",
            )

        temp_path: str | None = None
        try:
            handle = tempfile.NamedTemporaryFile(  # noqa: SIM115
                prefix="4ddalla-ocr-",
                suffix=".png",
                delete=False,
            )
            try:
                handle.write(data)
                handle.flush()
                temp_path = handle.name
            finally:
                handle.close()
            command = [
                self._executable,
                temp_path,
                "stdout",
                "-l",
                self._language,
                "--psm",
                str(self._psm),
                "tsv",
            ]
            env = dict(os.environ)
            if self._tessdata_prefix:
                env["TESSDATA_PREFIX"] = self._tessdata_prefix
            try:
                completed = self._runner(
                    command,
                    capture_output=True,
                    timeout=self._timeout,
                    check=False,
                    env=env,
                )
            except TimeoutError as exc:
                raise ProviderExecutionError(
                    "OCR process timed out",
                    provider_id=self.provider_id,
                    error_code="extraction.ocr_timeout",
                    retryable=False,
                ) from exc
            except FileNotFoundError as exc:
                raise ProviderExecutionError(
                    "OCR executable is not installed",
                    provider_id=self.provider_id,
                    error_code="extraction.ocr_unavailable",
                ) from exc
            except (OSError, subprocess.SubprocessError) as exc:
                raise ProviderExecutionError(
                    "OCR process failed",
                    provider_id=self.provider_id,
                    error_code="extraction.ocr_unavailable",
                    retryable=False,
                ) from exc
        finally:
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

        if completed.returncode != 0:
            raise ProviderExecutionError(
                "OCR process returned a non-zero status",
                provider_id=self.provider_id,
                error_code="extraction.ocr_unavailable",
                retryable=False,
            )
        fragments = _parse_tsv(completed.stdout or b"", image.image_id)
        if not fragments:
            raise ProviderExecutionError(
                "OCR returned no readable fragments",
                provider_id=self.provider_id,
                error_code="extraction.ocr_empty_result",
            )
        return OcrResult(
            image_id=image.image_id,
            image_hash=digest,
            fragments=fragments,
            provider_id=self.provider_id,
            provider_version=self.version,
        )
