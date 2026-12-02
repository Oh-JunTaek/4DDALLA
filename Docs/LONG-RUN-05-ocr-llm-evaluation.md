# 4 DDALLA — LONG-RUN-05: OCR and Structured Extraction Candidate Evaluation

- Status: evaluation criteria only; **no provider installed, no external model called, no accuracy claim**.
- Scope: image OCR and one structured extraction model. Prompt/transport implementation is a separate ticket.

## 1. Purpose

The current extraction path accepts both Markdown-style text and image evidence. The image path is intentionally optional; this document defines what must be measured before an OCR or model provider is selected. It is not a benchmark result and must not be used as a performance claim.

## 2. Evaluation method

All samples must be synthetic or rights-cleared. A sample set should cover:

- high-confidence Korean price strings (`4,500원`, `4천원`, `4,500￦`);
- percentage and fixed-amount discounts;
- 1+1, 2+1, free-gift constructions;
- coupon and payment-condition clauses;
- time-slot restrictions;
- year-less dates and undated promotions;
- partial store exclusions;
- multi-offer cards and illegible/cropped images;
- explicitly non-promotion pages (menus, store notices).

The report must separate **claim-level accuracy** (is the price/benefit correctly recognised?) from **entity-level recall** (was the event found?) and **hallucination rate** (was a field invented?). A single aggregate “accuracy” number is prohibited before these axes and the test set are fixed.

## 3. OCR candidates

| Candidate | Relevant strengths | Risks / checks |
|---|---|---|
| Tesseract (Korean traineddata) | Widely available, local, no model call | small text and mixed Korean/digits; layout analysis is weak; confidence calibration needs measurement |
| PaddleOCR / PP-OCR-family | Korean model options, detection+recognition pipeline | model/runtime size; dependency and license review; binary/asset handling; confidence semantics |
| Cloud OCR (deferred) | often strong layout handling | external transmission; explicit content rights; no approval in this ticket |

Every OCR response must preserve the image ID, bbox/polygon, text, and confidence. The engine must never silently merge a region with unrelated text; an OCR result with no bounding box is not accepted by the current contract.

## 4. Structured model candidates

Open candidates are deliberately not ranked until real samples exist:

- local open-weight extraction model;
- K-EXAONE-family local/endpoint model;
- an external hosted model (only after explicit approval of content transfer).

Selection criteria:

1. Korean price and menu-term recognition;
2. ability to keep numeric values verbatim rather than “rounding” them;
3. schema-constrained JSON output;
4. local execution and memory footprint;
5. license and commercial-use terms;
6. data residency/external-transfer options;
7. whether the provider exposes token-level confidence or a deterministic refusal.

A model output is always a candidate draft. The validator, not the model, decides whether a price/date can be accepted.

## 5. Acceptance checks

A future implementation may claim “works with this candidate” only after the following checks:

- offline consistency: same input hashes to the same normalized extraction payload;
- schema-valid rate on synthetic/cleared samples;
- unbudgeted date/price hallucination test: fields not present in the source must remain `None` or `unresolved`, not be filled by common-sense defaults;
- exclusion completeness test: an incomplete list must be flagged, never silently treated as “all stores”;
- OCR bounding-box test: an OCR phrase outside the declared region is not accepted as evidence;
- permission boundary test: the extractor still refuses non-VERIFIED/non-ALLOWED content before any provider call.

## 6. Decision required

The actual candidate installation and model selection are outside this ticket. A later ticket needs a fixed sample set, a written scoring rubric, and a reviewer; until then, no supplier comparison numbers should be inserted into the repository.
