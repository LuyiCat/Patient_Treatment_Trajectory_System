from __future__ import annotations

"""Read-only access to the full local MIMIC Parquet fact layer.

No sampling or fabricated facts. Completed-table QA files gate registration so
an in-progress Parquet export is never queried as if it were complete.
"""

import json
from typing import Any

import duckdb

from .config import ROOT_DIR

FULL_DIR = ROOT_DIR / "dataset/full"
PARQUET_DIR = FULL_DIR / "parquet"
_con: duckdb.DuckDBPyConnection | None = None
_registered: set[str] = set()


class FullDataUnavailable(RuntimeError):
    pass


def _safe(path: Path) -> str:
    return str(path).replace("'", "''")


def _register_view(con: duckdb.DuckDBPyConnection, schema: str, table: str, path: Path) -> None:
    key = f"{schema}.{table}:{path.stat().st_mtime_ns}:{path.stat().st_size}"
    if key in _registered:
        return
    if schema:
        con.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
        con.execute(f'CREATE OR REPLACE VIEW "{schema}"."{table}" AS SELECT * FROM read_parquet(\'{_safe(path)}\')')
    else:
        con.execute(f'CREATE OR REPLACE VIEW "{table}" AS SELECT * FROM read_parquet(\'{_safe(path)}\')')
    _registered.add(key)


def connection() -> duckdb.DuckDBPyConnection:
    global _con
    if not PARQUET_DIR.exists():
        raise FullDataUnavailable("全量 Parquet 数据尚未构建")
    if _con is None:
        _con = duckdb.connect(":memory:")
        _con.execute("SET memory_limit='8GB'")
    con = _con
    for module in ("hosp", "icu", "ed"):
        folder = PARQUET_DIR / f"mimic_iv_{module}"
        if not folder.exists():
            continue
        for path in folder.glob("*.parquet"):
            if not (FULL_DIR / f"qa/{module}.{path.stem}.json").exists():
                continue
            _register_view(con, module, path.stem, path)
    standard = FULL_DIR / "standard"
    if standard.exists():
        for path in standard.glob("*.parquet"):
            _register_view(con, "standard", path.stem, path)
    mart = PARQUET_DIR / "mart_patient_summary.parquet"
    if mart.exists():
        _register_view(con, "", "mart_patient_summary", mart)
    knowledge = PARQUET_DIR / "knowledge"
    if knowledge.exists():
        for path in knowledge.glob("*.parquet"):
            if path.name == "cxr_reports.parquet" and not (FULL_DIR / "manifests/knowledge_and_test_manifest.json").exists():
                continue
            _register_view(con, "knowledge", path.stem, path)
    test = PARQUET_DIR / "test_data"
    if test.exists():
        for path in test.glob("*.parquet"):
            _register_view(con, "test", path.stem, path)
    return con


def has_standard_table(name: str) -> bool:
    return (FULL_DIR / f"standard/{name}.parquet").exists()


def query(sql: str, params: list[Any] | None = None) -> tuple[list[str], list[tuple]]:
    con = connection()
    result = con.execute(sql, params or [])
    return [item[0] for item in result.description], result.fetchall()


def table_inventory() -> list[dict[str, Any]]:
    rows = []
    ignored = {"full_etl_report.json", "referential_and_time_checks.json", "standardization_report.json"}
    for path in sorted((FULL_DIR / "qa").glob("*.json")):
        if path.name in ignored or path.name.endswith(".failed.json"):
            continue
        try:
            report = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if "rows" not in report:
            continue
        rows.append({
            "dataset": report.get("dataset"), "table": report.get("table"),
            "rows": report.get("rows"), "columns": report.get("columns"),
            "source_bytes": report.get("source_bytes"), "output_path": report.get("output_path"),
            "duplicate_key_groups": report.get("duplicate_key_groups"),
            "status": report.get("status"), "processed_at": report.get("processed_at"),
            "completeness_and_casts": report.get("completeness_and_casts", {}),
        })
    return rows


def coverage() -> dict[str, Any]:
    path = FULL_DIR / "manifests/coverage.json"
    return json.loads(path.read_text()) if path.exists() else {}


def quality_summary() -> dict[str, Any]:
    path = FULL_DIR / "qa/full_etl_report.json"
    standard_path = FULL_DIR / "qa/standardization_report.json"
    return {
        "report": json.loads(path.read_text()) if path.exists() else {},
        "standardization": json.loads(standard_path.read_text()) if standard_path.exists() else {},
        "cross_table_checks": json.loads((FULL_DIR / "qa/referential_and_time_checks.json").read_text())
            if (FULL_DIR / "qa/referential_and_time_checks.json").exists() else {},
        "inventory": table_inventory(),
    }
