"""P2-STORE-06(A.1): policy version <-> purpose composite primary key.

`data_usage_policy_purposes` previously had a single-column primary key
(``policy_id``) plus a redundant unique constraint on (policy_id, purpose),
which allowed only one purpose row per policy version. That makes "STORAGE and
SERVICE_DISPLAY allowed on the same version" unrepresentable.

This revision makes the natural key the table primary key:
``(policy_id, purpose)``. Additive/preserving: no row is dropped or rewritten;
the (policy_id, purpose) uniqueness the old unique constraint provided is kept
by the new primary key; existing data remains valid.

- Revision 001-004 are intentionally not modified.
- ORM (``app.db.models.DataSourcePolicyPurpose``) and DDL stay aligned.
- Downgrade restores the 003 shape (single-column PK + unique constraint).
- No secrets: policy rows carry purpose decisions and optional note text only.
"""

from __future__ import annotations

from alembic import op

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None

_TABLE = "data_usage_policy_purposes"
_OLD_PK = "data_usage_policy_purposes_pkey"
_OLD_UNIQUE = "uq_policy_purposes_policy_purpose"


def upgrade() -> None:
    op.drop_constraint(_OLD_UNIQUE, _TABLE, type_="unique", if_exists=True)
    op.drop_constraint(_OLD_PK, _TABLE, type_="primary", if_exists=True)
    op.create_primary_key(_OLD_PK, _TABLE, ["policy_id", "purpose"])


def downgrade() -> None:
    op.drop_constraint(_OLD_PK, _TABLE, type_="primary", if_exists=True)
    op.create_primary_key(_OLD_PK, _TABLE, ["policy_id"])
    op.create_unique_constraint(_OLD_UNIQUE, _TABLE, ["policy_id", "purpose"])
