"""Read-only diagnostics for the existing local PostgreSQL database."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping
from pathlib import Path

from sqlalchemy.engine import URL
from sqlalchemy.exc import SQLAlchemyError

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.db.engine import create_db_engine

_COMPOSE_ENV = _ROOT / "docker" / ".env"


def _load_compose_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def _database_url(values: Mapping[str, str]) -> URL:
    username = values.get("POSTGRES_USER", "").strip()
    password = values.get("POSTGRES_PASSWORD", "").strip()
    database = values.get("POSTGRES_DB", "").strip()
    missing = [
        name
        for name, value in (
            ("POSTGRES_USER", username),
            ("POSTGRES_PASSWORD", password),
            ("POSTGRES_DB", database),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(
            "docker/.env is missing required keys: " + ", ".join(missing)
        )
    return URL.create(
        "postgresql+psycopg",
        username=username,
        password=password,
        host="127.0.0.1",
        port=5432,
        database=database,
    )


def _one(connection, sql: str) -> object:
    return connection.exec_driver_sql(sql).scalar_one()


def _diagnostics() -> dict[str, object]:
    values = _load_compose_env(_COMPOSE_ENV)
    url = _database_url(values)
    engine = create_db_engine(url)
    try:
        with engine.connect() as connection:
            connection = connection.execution_options(isolation_level="AUTOCOMMIT")
            connection.exec_driver_sql("BEGIN TRANSACTION READ ONLY")
            try:
                diagnostics: dict[str, object] = {
                    "select_1": _one(connection, "SELECT 1"),
                    "postgresql_version": _one(connection, "SELECT version()"),
                }
                try:
                    diagnostics["postgis_version"] = _one(
                        connection, "SELECT PostGIS_Full_Version()"
                    )
                except SQLAlchemyError:
                    diagnostics["postgis_version"] = "unavailable"

                try:
                    diagnostics["alembic_version"] = _one(
                        connection,
                        "SELECT version_num FROM alembic_version "
                        "ORDER BY version_num DESC LIMIT 1",
                    )
                except SQLAlchemyError:
                    diagnostics["alembic_version"] = "unavailable"

                diagnostics["store_count"] = _one(
                    connection, "SELECT COUNT(*) FROM stores"
                )
                diagnostics["observation_row_count"] = _one(
                    connection, "SELECT COUNT(*) FROM place_observations"
                )
                diagnostics["branded_store_count"] = _one(
                    connection,
                    "SELECT COUNT(*) FROM stores WHERE brand_id IS NOT NULL",
                )
            finally:
                connection.exec_driver_sql("ROLLBACK")
    finally:
        engine.dispose()
    return diagnostics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)

    try:
        diagnostics = _diagnostics()
    except (OSError, RuntimeError, SQLAlchemyError) as exc:
        print(
            "database diagnostic failed: "
            f"{type(exc).__name__} (credentials not printed)",
            file=sys.stderr,
        )
        return 2

    for key in (
        "select_1",
        "postgresql_version",
        "postgis_version",
        "alembic_version",
        "store_count",
        "observation_row_count",
        "branded_store_count",
    ):
        if key in diagnostics:
            print(f"{key}: {diagnostics[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
