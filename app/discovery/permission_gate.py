"""Pre-call permission gate for SourceDiscovery (LONG-RUN-05 PART A.3).

The engine cannot decide officiality, but it can refuse to touch a provider
when the registered data policy does not permit the requested collection
purpose.  The gate is injected: production wiring supplies a DB-backed adapter,
while tests use deterministic doubles and never need a network or a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

from sqlalchemy.orm import Session

from app.contracts.enums import PolicyPurpose
from app.storage.policy import resolve_provider_purpose


@runtime_checkable
class SearchPermissionGate(Protocol):
    """Decide whether a provider may be called once, before any network I/O."""

    def allows(self, provider_id: str) -> bool:
        """Return ``True`` only when the provider's current policy permits it."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class PolicySearchPermissionGate:
    """Adapter over the existing authoritative provider-policy gate.

    ``purpose=COLLECTION`` is the default for discovery.  The adapter checks
    the provider row, its applicable dataset/version window and the purpose
    row; an absent or ambiguous policy produces ``False`` (default deny).
    """

    session: Session
    dataset_identifier: str | None = None
    purpose: PolicyPurpose = PolicyPurpose.COLLECTION
    at: datetime | None = None

    def check(self, provider_code: str) -> str | None:
        """Return an opaque reason code, or ``None`` when collection is allowed."""
        checked_at = self.at or datetime.now(UTC)
        _policy_id, reason = resolve_provider_purpose(
            self.session,
            provider_code=provider_code,
            dataset_identifier=self.dataset_identifier,
            purpose=self.purpose,
            at=checked_at,
        )
        return reason

    def allows(self, provider_id: str) -> bool:
        return self.check(provider_id) is None
