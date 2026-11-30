"""DB-free tests for the store storage foundation (P2-STORE-05 §9).

The pure decision layer (``plan_candidate``) is exercised without SQLAlchemy;
the ORM/migration structure is checked offline via SQLAlchemy metadata and the
Alembic script directory. Behaviors that need a live PostgreSQL (transactional
flush/rollback, unique-constraint enforcement, isolation round-trip) are
covered by the opt-in isolated-migration verification in ``test_db_layer``
(which now includes revision 003) and remain environment-dependent.
"""

from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa

from app.db.base import Base
from app.storage import (
    SKIP_PROVIDER,
    SKIP_PROVIDER_INACTIVE,
    SKIP_RIGHTS,
    SaveDisposition,
    SaveReport,
    plan_candidate,
)

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"


def test_plan_new_when_no_ref_and_allowed() -> None:
    assert (
        plan_candidate(ref_store_id=None, storage_allowed=True).disposition
        == SaveDisposition.CREATED
    )


def test_plan_update_when_ref_exists() -> None:
    assert (
        plan_candidate(ref_store_id="s", storage_allowed=True).disposition
        == SaveDisposition.UPDATED
    )


def test_plan_unchanged_for_same_batch_observation() -> None:
    plan = plan_candidate(
        ref_store_id="s", storage_allowed=True, observation_exists=True
    )
    assert plan.disposition == SaveDisposition.UNCHANGED


def test_plan_blocked_without_storage_permission() -> None:
    plan = plan_candidate(ref_store_id=None, storage_allowed=False)
    assert plan.disposition == SaveDisposition.SKIPPED
    assert plan.skip_reason == SKIP_RIGHTS


def test_unknown_right_is_not_upgraded_to_allowed() -> None:
    """Same as above, stated separately: unconfirmed never becomes allowed."""
    for ref in (None, "s"):
        assert (
            plan_candidate(ref_store_id=ref, storage_allowed=False).disposition
            == SaveDisposition.SKIPPED
        )


def test_provider_skip_reasons_are_stable_codes() -> None:
    assert SKIP_RIGHTS and SKIP_PROVIDER and SKIP_PROVIDER_INACTIVE


def test_report_tallies_match_outcomes() -> None:
    report = SaveReport(
        batch_id="b",
        outcomes=(),
        created=1,
        updated=2,
        unchanged=3,
        skipped=4,
    )
    assert report.persisted == 3


class TestStructuralConstraints:
    def _table(self, name: str) -> sa.Table:
        return Base.metadata.tables[name]

    def test_expected_tables_registered(self) -> None:
        assert {
            "data_providers",
            "data_usage_policies",
            "data_usage_policy_purposes",
            "provider_place_refs",
            "place_observations",
        } <= set(Base.metadata.tables)

    def test_primary_keys_are_uuid(self) -> None:
        from sqlalchemy.dialects.postgresql import UUID as PGUUID

        for name in (
            "data_providers",
            "data_usage_policies",
            "data_usage_policy_purposes",
            "provider_place_refs",
            "place_observations",
        ):
            pk = next(
                column for column in self._table(name).columns if column.primary_key
            )
            assert isinstance(pk.type, PGUUID), name

    def test_provider_ref_unique_provider_external(self) -> None:
        unique = {
            tuple(column.name for column in constraint.columns)
            for constraint in self._table("provider_place_refs").constraints
            if isinstance(constraint, sa.UniqueConstraint)
        }
        assert ("provider_id", "external_id") in unique

    def test_observation_idempotency_key(self) -> None:
        unique = {
            tuple(column.name for column in constraint.columns)
            for constraint in self._table("place_observations").constraints
            if isinstance(constraint, sa.UniqueConstraint)
        }
        assert ("batch_id", "ref_id") in unique

    def test_foreign_keys_restrict(self) -> None:
        for table_name, expected in (
            ("data_usage_policies", "data_providers.id"),
            ("data_usage_policy_purposes", "data_usage_policies.id"),
            ("provider_place_refs", "data_providers.id"),
            ("provider_place_refs", "stores.id"),
            ("place_observations", "provider_place_refs.id"),
            ("place_observations", "data_usage_policies.id"),
        ):
            actions = {
                (element.target_fullname, constraint.ondelete)
                for constraint in self._table(table_name).foreign_key_constraints
                for element in constraint.elements
            }
            assert (expected, "RESTRICT") in actions, (table_name, expected)

    def test_policy_purpose_allowed_column(self) -> None:
        column = self._table("data_usage_policy_purposes").c.allowed
        assert str(column.type) == "BOOLEAN"

    def test_time_columns_are_tz_aware(self) -> None:
        for name in (
            "data_providers",
            "data_usage_policies",
            "provider_place_refs",
            "place_observations",
        ):
            for column in self._table(name).columns:
                if isinstance(column.type, sa.DateTime):
                    assert column.type.timezone is True, (name, column.name)

    def test_migration_head_is_003_and_parented_to_002(self) -> None:
        import importlib.util

        def load(name: str, path: Path) -> object:
            spec = importlib.util.spec_from_file_location(f"_p2store05_{name}", path)
            assert spec and spec.loader
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

        revisions = {
            module.revision: module.down_revision
            for module in (
                load("001", VERSIONS / "001_p1db02_migration_probe.py"),
                load("002", VERSIONS / "002_p1data01_domain_tables.py"),
                load("003", VERSIONS / "003_p2store05_provider_storage.py"),
            )
        }
        assert revisions == {"001": None, "002": "001", "003": "002"}
