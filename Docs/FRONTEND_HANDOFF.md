# Frontend Handoff — Store Discovery/Read API (2026-12-02)

## Status

This document describes the backend read contract that is implemented and
verified in this workspace. It is a **development/operations verification API**,
not a public discount API and not a frontend product contract. No frontend code
or design was changed for LONG-RUN-03.

The existing `GET /api/v1/stores` and `GET /api/v1/stores/{store_id}` endpoints
are the only store-facing endpoints in this phase. They return rights-checked
place observations; they do not return promotions, prices, coupon conditions, or
"discount in progress" claims. A future promotion/coupon API is a separate
design and must not be introduced by reusing this response shape.

## Route Availability

The router is mounted only when `4DDALLA_STORES_API_ENABLED` is explicitly truthy
(`1`, `true`, `yes`, `on`). Without that switch the routes are not exposed. This
is an operational/dev guard; it is not a user-facing permission system.

## Request Contract

### `GET /api/v1/stores`

Query parameters:

- `center_latitude` (required, float): WGS84 latitude, `-90.0..90.0`.
- `center_longitude` (required, float): WGS84 longitude, `-180.0..180.0`.
- `radius_m` (optional, default `800`): product radii only — **800 or 1000**.
  Any other value is rejected with HTTP 422.
- `category` (optional string): exact match against the stored category label.
  It filters before duplicate-store removal and before `limit`.
- `limit` (optional, default `50`): integer `1..200`. Rejected outside that
  range with HTTP 422.

The response is a list/geometry-free projection, ordered by distance ascending:

```json
{
  "center": {"latitude": 37.3851167, "longitude": 127.1232944},
  "radius_m": 800,
  "stores": [
    {
      "store_id": "0c9a8a6e-9b40-4d9e-9a96-3d2e6f8f9d71",
      "display_name": "Example Store",
      "address": "경기도 성남시 분당구",
      "category": "카페",
      "latitude": 37.3852,
      "longitude": 127.1233,
      "distance_m": 43.1,
      "provider_stated_period": "202609",
      "latest_observation_at": "2026-12-02T12:00:00+00:00",
      "provider_refs": [
        {"provider_id": "semas", "external_id": "BIZ-EXAMPLE-1"}
      ]
    }
  ],
  "count": 1
}
```

### `GET /api/v1/stores/{store_id}`

Returns the same single-store object, without the `center`/`radius`/`count`
envelope. HTTP 404 is returned when the store does not exist or when no
observation is currently enabled for display; storage alone is not enough to
expose a record.

## Response and Data Boundaries

- `store_id` is the internal UUID. Never use a provider's `external_id` as an
  internal identifier.
- `provider_refs` lists opaque `(provider_id, external_id)` references. They are
  references, not proof of mandate or ownership.
- `provider_stated_period` is the supplier's month label preserved as-is; it is
  not a collection timestamp and is not rendered as a precise date.
- `latest_observation_at` is the observation's collection timestamp, not a
  refresh guarantee.
- Internal policy identifiers, raw trace data, and internal-availability fields are
  deliberately excluded from the wire payload.
- The read path requires the provider's `ACTIVE` registration plus a current
  `SERVICE_DISPLAY` policy. A successful storage decision does not imply display
  permission; that is the separate display gate.

## Error and Status Behavior

| Status | Meaning |
|---|---|
| `200` | Valid result (possibly `count: 0`) or single-store projection. |
| `422` | Invalid radius, coordinates, or `limit` value. |
| `404` | Unknown `store_id`, or no currently displayable observation. |
| `503` | Database unavailable (static, credential-free response). |
| `500` | Unexpected server/config failure (not a "not found"). |

Do not treat `404` as a retryable transport failure. Do not treat `0` results as
an error.

## Synthetic, Non-Product Example

The example above is schematic. A fixture can be used for frontend fixture
work, e.g.:

```json
{
  "center": {"latitude": 37.3851, "longitude": 127.1233},
  "radius_m": 800,
  "stores": [],
  "count": 0
}
```

An empty result is valid, not an error. A temporary fixture must not be reported
to users as production data.

## Current Gaps / Not Included

- No cursor pagination; use `limit` and the current bounded response.
- No category taxonomy endpoint; `category` is caller-supplied text.
- No promotion/coupon/attack-price fields and no future price representation.
- No write endpoint: this API is read-only.
- No OCR/LLM/text extraction in this path.
- Frontend-side fixtures, route registration, and visual design remain outside the
  scope of this handoff and must be handled by the frontend owner.
