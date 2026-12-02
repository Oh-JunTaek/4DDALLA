# OCR-POC-01 — RapidOCR 한국어 모델 도입 및 실제 인식 검증

- 기준: `develop` @ `632e91c` (이전 롱런 작업의 미커밋/보존 변경은 별도 취급)
- 목적: Tesseract의 한국어 인식 문제를 우회하기 위한 **Ad hoc 실험**과 OCRProvider 경계 연결 가능성 확인. 실제 운영 채택 결정은 아닙니다.
- 안전한 경계: 외부 OCR API, 외부 이미지 업로드, 클라우드 추론, 유료 API, LLM 호출은 이번 실험에 추가하지 않았습니다.

## 1. 설치

프로젝트의 로컬 `.venv`에 설치했습니다(‘system global’ 아님).

- RapidOCR 3.10.0
- ONNX Runtime 1.32.0 (CPUExecutionProvider 사용 가능)
- Python 3.11.9
- 패키지/모델 경로: `.venv/Lib/site-packages/rapidocr/models` / 회의 runtime default

`pip download`는 없는 상태에서 PyPI만으로 설치했고, ONNX Runtime CPU wheel만 사용했습니다. 모델 가중치는 RapidOCR가 공식 `default_models.yaml`에서 지정한 경로에서 1회 받아 로컬에 캐시했습니다. 이 문서 작성 시점에는 네트워크가 연결된 상태여서, ‘최초 로드 후 오프라인’ 경계를 검증한 것은 아닙니다.

## 2. 실제 모델 선택

RapidOCR 3.10.0의 `default_models.yaml`에서 `PP-OCRv5` 하위 `Rec` 섹션에 `korean_PP-OCRv5_rec_mobile` 항목을 확인했고, `Rec.ocr_version=PP-OCRv5`, `Rec.lang_type=korean`, `Rec.model_type=mobile`로 명시했습니다. 탐지 모델은 `Det.ocr_version=PP-OCRv5`, `Det.lang_type=multi`, `Det.model_type=mobile`을 사용했으며 CLS(회전 분류)는 비활성화해 불필요한 모델 로드를 줄였습니다.

## 3. 실제 연기(smoke) 실행 결과

`D:\Program Files\Tesseract-OCR`는 그대로 둔 상태에서 RapidOCR 전용 스모크 이미지 3장을 생성했고, 실제 `RapidOCR(...)`를 이미지로 호출했습니다. 세 장 모두 한국어 텍스트/가격/날짜를 인식했습니다. 인식 결과는 노드별로 confidence가 0.88~1.0 범위로 반환되었고, 결과는 `RapidOCROutput`의 `boxes`/`txts`/`scores` 형태로 제공되는 것을 확인했습니다. 실제 추론 시간은 대략 0.2~0.4초 수준이었습니다. 이 수치는 형식적으로 참고 가능한 값이지만, 비교 가능한 대규모 통계는 아직 없습니다.

## 4. OCR 결과 형식과 연결 인터페이스

실제 반환된 사각형 좌표 4점을 모두 `OcrFragment.polygon`으로 보존하고, 신뢰도를 그대로 전달하도록 구현했습니다. 이미지 ID와 SHA-256은 `ContentImage`의 해시와 연결해 반환하며, 결과가 비어 있는 경우 `extraction.ocr_empty_result`로 명시합니다. `TesseractOcrProvider`를 삭제하거나 대체하지 않았고, `PromotionExtractor`가 사용하는 `OcrProvider` 프로토콜과의 부합성은 별도 테스트로 확인했습니다.

구현은 `app/promotion/rapid_ocr.py`에 있으며, 모델 초기화는 최초 호출 시점에 한 번만 수행되고 이미지마다 반복되지 않습니다.

## 5. 비교 및 통합 실험

RapidOCR 스모크 이후 이 세션에서는 Tesseract와 동일 이미지에 대한 공식 비교 측정을 수행하지 않았습니다. Tesseract에서 관측된 사용 불가능한 한국어 출력(`?`/`U+FFFD`류)은 엔진 소프트웨어 자체 문제인지, 입력 이미지의 폰트 렌더링 문제인지, 출력 인코딩 문제인지 이번 범위에서는 충분히 분리하지 못했습니다. 재설치를 금지한 조건은 그대로 지켰습니다.

따라서 OCR 정확도, CER, CER과의 상관관계를 수치로 주장하지 않습니다. 이미지 품질 등급만 분리하지 않은 채 비교 수치를 만들어내지 않았습니다. 이 실험이 다음 단계로 넘어가려면 동일한 정답을 가진 15개 이상의 고품질 합성 이미지 세트를 준비한 뒤, 실측을 추가해야 합니다.

## 6. 테스트 및 상태

현실적으로 개별 Provider 경계에 대한 대체 패스(fixture-backed) 테스트를 추가했고, RapidOCR 엔진이 실제로 호출하는 경로에 대한 스모크 실행은 별도로 확인했습니다. 실제 문서 작성 시점의 전체 인증은 아래와 같습니다.

- `app`+`tests`에 대한 Ruff 검사: 통과
- DB-free 전체 suite: 505 passed, 38 skipped
- 신규 OCR/이미지 경계 테스트 포함.

통합 흐름의 이미지 → RapidOCR → validator에 대한 엔드투엔드 자동 테스트는 이번 범위에서 아직 추가하지 않았습니다. 기존 LLM 예산은 사용하지 않았습니다.

## 7. 결론

이 작업은 RapidOCR의 한국어 인식 가능성을 “가능”하다고 표시할 수 있는 증거를 제공했지만, 운영에서 채택할 수준의 성능을 끝냈다고 보기 어렵습니다. 기존 Tesseract와 비교할 수 없고, 15개 이상의 안정성 평가 집합도 없기 때문입니다. 남은 후속 작업은 위 평가 이미지로 동일한 OCR 품질를 측정하는 단계와 OCR 결과를 실제 `PromotionExtractor` 경계에 넣어 검증하는 단계입니다.