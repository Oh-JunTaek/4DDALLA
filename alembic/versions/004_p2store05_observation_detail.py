"""P2-STORE-05/06: place_observations 상세 필드(추가형, revision 004).

가이드 필드표의 지점명·주소·업종 코드·건물·층/호·공급자 기준년월·데이터셋
식별자를 보존하기 위한 **additive** 변경. `address`(기존 003 컬럼)는 도로명주소
후보 계약으로 채우고, 지번주소는 별도 컬럼으로 둔다. `provider_stated_period`는
원시 월 문자열(예: "202503")이며 임의의 일자/시각 변환·추론을 하지 않는다.

- Additive only: 기존 리비전(001/002/003)과 기존 데이터 untouched, 기본값
  없음(NULL = 미제공/미확인), UNIQUE/FK/CHECK 변경 없음.
- 비밀정보 없음. 선택 필드 누락은 NULL.
- ORM(``app/db/models.py``)과 정합.
- 다운그레이드는 컬럼 제거만 한다(행/값 보존 정책 아님 — 표준 Alembic 의미).
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None

_OBS = "place_observations"

_COLUMNS = (
    "branch_name",
    "jibun_address",
    "building_name",
    "floor",
    "unit",
    "category_large",
    "category_mid",
    "category_small",
    "service_category",
    "provider_stated_period",
    "dataset_identifier",
)


def upgrade() -> None:
    for name in _COLUMNS:
        op.add_column(_OBS, sa.Column(name, sa.Text(), nullable=True))


def downgrade() -> None:
    for name in reversed(_COLUMNS):
        op.drop_column(_OBS, name)
