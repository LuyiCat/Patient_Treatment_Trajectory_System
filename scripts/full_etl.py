#!/usr/bin/env python3
"""Full local MIMIC-IV / MIMIC-IV-ED audit, typing and columnar cleaning.

No subject sampling and no synthetic row generation occur here.
Raw CSV files are linked into dataset/full/raw when possible. Every source row
is retained in a typed Parquet table; failed casts are counted in QA rather
than silently converted or deleted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset"
FULL = DATA / "full"
SOURCE_IV = Path(os.getenv("MIMIC_IV_DIR", DATA / "source/mimic-iv"))
SOURCE_ED = Path(os.getenv("MIMIC_ED_DIR", DATA / "source/mimic-iv-ed"))
DDL = Path(os.getenv("MIMIC_IV_DDL", ROOT / "deploy/mimic_iv_create.sql"))

DUCK_TYPES = {
    "INTEGER": "BIGINT", "BIGINT": "BIGINT", "SMALLINT": "BIGINT",
    "TIMESTAMP": "TIMESTAMP", "DATE": "DATE", "NUMERIC": "DOUBLE",
    "REAL": "DOUBLE", "DOUBLE": "DOUBLE", "FLOAT": "DOUBLE", "NUMERIC": "DOUBLE",
    "DECIMAL": "DOUBLE", "BOOLEAN": "BOOLEAN",
}

ED_SCHEMAS = {
    "edstays": [("subject_id", "INTEGER"), ("hadm_id", "INTEGER"), ("stay_id", "INTEGER"),
                ("intime", "TIMESTAMP"), ("outtime", "TIMESTAMP"), ("gender", "VARCHAR"),
                ("race", "VARCHAR"), ("arrival_transport", "VARCHAR"), ("disposition", "VARCHAR")],
    "diagnosis": [("subject_id", "INTEGER"), ("stay_id", "INTEGER"), ("seq_num", "INTEGER"),
                  ("icd_code", "VARCHAR"), ("icd_version", "INTEGER"), ("icd_title", "VARCHAR")],
    "medrecon": [("subject_id", "INTEGER"), ("stay_id", "INTEGER"), ("charttime", "TIMESTAMP"),
                 ("name", "VARCHAR"), ("gsn", "VARCHAR"), ("ndc", "VARCHAR"), ("etc_rn", "INTEGER"),
                 ("etccode", "VARCHAR"), ("etcdescription", "VARCHAR")],
    "pyxis": [("subject_id", "INTEGER"), ("stay_id", "INTEGER"), ("charttime", "TIMESTAMP"),
              ("med_rn", "INTEGER"), ("name", "VARCHAR"), ("gsn_rn", "INTEGER"), ("gsn", "VARCHAR")],
    "triage": [("subject_id", "INTEGER"), ("stay_id", "INTEGER"), ("temperature", "DOUBLE"),
               ("heartrate", "DOUBLE"), ("resprate", "DOUBLE"), ("o2sat", "DOUBLE"),
               ("sbp", "DOUBLE"), ("dbp", "DOUBLE"), ("pain", "DOUBLE"), ("acuity", "DOUBLE"),
               ("chiefcomplaint", "VARCHAR")],
    "vitalsign": [("subject_id", "INTEGER"), ("stay_id", "INTEGER"), ("charttime", "TIMESTAMP"),
                  ("temperature", "DOUBLE"), ("heartrate", "DOUBLE"), ("resprate", "DOUBLE"),
                  ("o2sat", "DOUBLE"), ("sbp", "DOUBLE"), ("dbp", "DOUBLE"),
                  ("rhythm", "VARCHAR"), ("pain", "DOUBLE")],
}

PRIMARY_KEYS = {
    "patients": ["subject_id"], "admissions": ["hadm_id"], "diagnoses_icd": ["subject_id", "hadm_id", "seq_num", "icd_code", "icd_version"],
    "labevents": ["labevent_id"], "icustays": ["stay_id"], "outputevents": [],
    "chartevents": [], "edstays": ["stay_id"], "diagnosis": ["subject_id", "stay_id", "seq_num", "icd_code", "icd_version"],
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def official_schemas() -> dict[tuple[str, str], list[tuple[str, str]]]:
    text = DDL.read_text()
    schemas = {}
    for module, table, body in re.findall(r"CREATE TABLE mimiciv_(hosp|icu)\.(\w+)\s*\((.*?)\);", text, re.S):
        columns = []
        for line in body.splitlines():
            line = line.strip().rstrip(",")
            match = re.match(r"(\w+)\s+([A-Z]+)(?:\(\d+\))?", line)
            if match and not line.upper().startswith(("PRIMARY", "FOREIGN", "CONSTRAINT", "UNIQUE")):
                columns.append((match.group(1), DUCK_TYPES.get(match.group(2), "VARCHAR")))
        schemas[(module, table)] = columns
    return schemas


def link_source(src: Path, module: str) -> Path:
    dst = FULL / "raw" / ("mimic_iv_ed" if module == "ed" else "mimic_iv") / module / src.name
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    return dst


def cast_expression(column: str, dtype: str) -> str:
    quoted = f'"{column}"'
    if dtype in {"TIMESTAMP", "DATE", "BIGINT", "DOUBLE", "BOOLEAN"}:
        return f"TRY_CAST(NULLIF(TRIM({quoted}), '') AS {dtype})"
    return f"NULLIF({quoted}, '')"


def process_table(con: duckdb.DuckDBPyConnection, module: str, table: str, src: Path,
                  columns: list[tuple[str, str]], resume: bool) -> dict:
    started = time.monotonic()
    out_dir = FULL / "parquet" / f"mimic_iv_{module}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{table}.parquet"
    report_path = FULL / "qa" / f"{module}.{table}.json"
    if resume and out.exists() and report_path.exists():
        report = json.loads(report_path.read_text())
        if report.get("source_bytes") == src.stat().st_size and report.get("status") == "pass_with_quality_flags":
            print(f"SKIP {module}.{table}: {report['rows']:,} rows", flush=True)
            return report

    names = [name for name, _ in columns]
    schema_sql = "{" + ", ".join(f'"{name}": \'VARCHAR\'' for name in names) + "}"
    con.execute(f'DROP TABLE IF EXISTS temp."stage_{table}"')
    print(f"READ {module}.{table} ({src.stat().st_size/1024**3:.2f} GiB)", flush=True)
    con.execute(f'''
        CREATE TEMP TABLE "stage_{table}" AS
        SELECT *, row_number() OVER () AS _source_row
        FROM read_csv(?, header=true, columns={schema_sql}, null_padding=true,
                      ignore_errors=false, quote='"', escape='"')
    ''', [str(src)])
    raw_count = con.execute(f'SELECT count(*) FROM "stage_{table}"').fetchone()[0]

    select_cols = [f"{cast_expression(name, dtype)} AS \"{name}\"" for name, dtype in columns]
    con.execute(f'DROP VIEW IF EXISTS "{module}"."{table}"')
    con.execute(f'DROP TABLE IF EXISTS "{module}"."{table}"')
    con.execute(f'CREATE SCHEMA IF NOT EXISTS "{module}"')
    con.execute(f'''
        CREATE TABLE "{module}"."{table}" AS
        SELECT {", ".join(select_cols)}, _source_row FROM "stage_{table}"
    ''')

    # One aggregate pass computes completeness and invalid-cast counts for every typed field.
    metrics = []
    for name, dtype in columns:
        raw = f'NULLIF(TRIM(CAST("{name}" AS VARCHAR)), \'\')'
        if dtype in {"TIMESTAMP", "DATE", "BIGINT", "DOUBLE", "BOOLEAN"}:
            metrics.append(f'count(TRY_CAST({raw} AS {dtype})) AS "{name}__nonnull"')
            metrics.append(f'''coalesce(sum(CASE WHEN {raw} IS NOT NULL
                AND TRY_CAST({raw} AS {dtype}) IS NULL THEN 1 ELSE 0 END), 0) AS "{name}__invalid_cast"''')
        else:
            metrics.append(f'count({raw}) AS "{name}__nonnull"')
    qa_row = con.execute(f'SELECT {", ".join(metrics)} FROM temp."stage_{table}"').fetchone()
    qa_names = [item[0] for item in con.description]
    qa = dict(zip(qa_names, qa_row))

    duplicate_keys = None
    keys = PRIMARY_KEYS.get(table, [])
    if keys and all(key in names for key in keys):
        key_list = ", ".join(f'"{key}"' for key in keys)
        duplicate_keys = con.execute(f'''
            SELECT count(*) FROM (
                SELECT {key_list}, count(*) AS n FROM "{module}"."{table}"
                WHERE {" AND ".join(f'"{key}" IS NOT NULL' for key in keys)}
                GROUP BY {key_list} HAVING count(*) > 1
            )
        ''').fetchone()[0]

    con.execute(f'COPY "{module}"."{table}" TO ? (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)', [str(out)])
    con.execute(f'DROP TABLE temp."stage_{table}"')
    con.execute(f'DROP TABLE "{module}"."{table}"')
    report = {
        "dataset": f"mimic_iv_{module}", "table": table, "source_path": str(src),
        "linked_raw_path": str(FULL / "raw" / ("mimic_iv_ed" if module == "ed" else "mimic_iv") / module / src.name),
        "output_path": str(out), "source_bytes": src.stat().st_size,
        "rows": raw_count, "columns": len(columns), "completeness_and_casts": qa,
        "duplicate_key_groups": duplicate_keys, "primary_key": keys,
        "status": "pass_with_quality_flags", "elapsed_seconds": round(time.monotonic() - started, 1),
        "processed_at": now(),
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"DONE {module}.{table}: {raw_count:,} rows, {report['elapsed_seconds']}s", flush=True)
    return report


def build_marts(con: duckdb.DuckDBPyConnection, reports: list[dict]) -> None:
    print("BUILD patient summary mart", flush=True)
    required = {"patients", "admissions", "icustays", "chartevents", "labevents", "diagnoses_icd", "outputevents"}
    existing = {path.stem for path in (FULL / "parquet/mimic_iv_hosp").glob("*.parquet")} | \
               {path.stem for path in (FULL / "parquet/mimic_iv_icu").glob("*.parquet")}
    if not required.issubset(existing):
        print(f"Skip full marts until core tables are available: missing {sorted(required-existing)}", flush=True)
        return
    con.execute("CREATE SCHEMA IF NOT EXISTS mart")
    con.execute('CREATE OR REPLACE TABLE mart.patient AS SELECT * FROM hosp.patients') if False else None
    # Tables were dropped after export; create views over the canonical Parquet files.
    for module in ("hosp", "icu", "ed"):
        folder = FULL / "parquet" / f"mimic_iv_{module}"
        if not folder.exists():
            continue
        for path in folder.glob("*.parquet"):
            safe_path = str(path).replace("'", "''")
            con.execute(f"CREATE OR REPLACE VIEW \"{module}\".\"{path.stem}\" AS SELECT * FROM read_parquet('{safe_path}')")

    con.execute('''
        CREATE OR REPLACE TABLE mart.patient_summary AS
        WITH base AS (
            SELECT subject_id, gender, anchor_age, anchor_year, anchor_year_group, dod FROM hosp.patients
        ),
        adm AS (SELECT subject_id, count(*) AS encounter_count, max(dischtime) AS last_discharge FROM hosp.admissions GROUP BY subject_id),
        icu AS (SELECT subject_id, count(*) AS icu_stay_count FROM icu.icustays GROUP BY subject_id),
        ed AS (SELECT subject_id, count(*) AS ed_stay_count FROM ed.edstays GROUP BY subject_id),
        dx AS (SELECT subject_id, count(*) AS diagnosis_count FROM hosp.diagnoses_icd GROUP BY subject_id),
        lab AS (SELECT subject_id, count(*) AS lab_count FROM hosp.labevents GROUP BY subject_id),
        ce AS (SELECT subject_id, count(*) AS chart_count FROM icu.chartevents GROUP BY subject_id),
        out AS (SELECT subject_id, count(*) AS output_count FROM icu.outputevents GROUP BY subject_id)
        SELECT b.*, coalesce(adm.encounter_count,0) encounter_count, adm.last_discharge,
               coalesce(icu.icu_stay_count,0) icu_stay_count, coalesce(ed.ed_stay_count,0) ed_stay_count,
               coalesce(dx.diagnosis_count,0) diagnosis_count, coalesce(lab.lab_count,0) lab_count,
               coalesce(ce.chart_count,0) chart_count, coalesce(out.output_count,0) output_count
        FROM base b
        LEFT JOIN adm USING(subject_id) LEFT JOIN icu USING(subject_id) LEFT JOIN ed USING(subject_id)
        LEFT JOIN dx USING(subject_id) LEFT JOIN lab USING(subject_id)
        LEFT JOIN ce USING(subject_id) LEFT JOIN out USING(subject_id)
    ''')
    con.execute('COPY mart.patient_summary TO ? (FORMAT PARQUET, COMPRESSION ZSTD)', [str(FULL / "parquet/mart_patient_summary.parquet")])

    checks = {}
    def scalar(sql: str):
        try:
            return con.execute(sql).fetchone()[0]
        except Exception as exc:
            return f"not_available: {type(exc).__name__}"
    checks["admissions_orphan_subject"] = scalar('SELECT count(*) FROM hosp.admissions a LEFT JOIN hosp.patients p USING(subject_id) WHERE p.subject_id IS NULL')
    checks["admissions_discharge_before_admit"] = scalar('SELECT count(*) FROM hosp.admissions WHERE dischtime IS NOT NULL AND dischtime < admittime')
    checks["icustays_orphan_hadm"] = scalar('SELECT count(*) FROM icu.icustays i LEFT JOIN hosp.admissions a USING(hadm_id) WHERE a.hadm_id IS NULL')
    checks["icustays_out_before_in"] = scalar('SELECT count(*) FROM icu.icustays WHERE outtime IS NOT NULL AND outtime < intime')
    checks["diagnoses_orphan_hadm"] = scalar('SELECT count(*) FROM hosp.diagnoses_icd d LEFT JOIN hosp.admissions a USING(hadm_id) WHERE a.hadm_id IS NULL')
    checks["labevents_orphan_subject"] = scalar('SELECT count(*) FROM hosp.labevents l LEFT JOIN hosp.patients p USING(subject_id) WHERE p.subject_id IS NULL')
    checks["labevents_nonpositive_valuenum"] = scalar('SELECT count(*) FROM hosp.labevents WHERE valuenum <= 0')
    checks["edstays_orphan_subject"] = scalar('SELECT count(*) FROM ed.edstays e LEFT JOIN hosp.patients p USING(subject_id) WHERE p.subject_id IS NULL')
    (FULL / "qa/referential_and_time_checks.json").write_text(json.dumps(checks, ensure_ascii=False, indent=2))

    official = official_schemas()
    available = {f"{m}.{t}" for m, t in official if (FULL / "parquet" / f"mimic_iv_{m}" / f"{t}.parquet").exists()}
    coverage = {
        "official_core_table_count": len(official),
        "available_core_table_count": len(available),
        "missing_core_tables": [f"{m}.{t}" for m, t in official if f"{m}.{t}" not in available],
        "available_ed_tables": list(ED_SCHEMAS),
        "scope_note": "Full row counts for every locally available table; missing tables were not downloaded or fabricated.",
    }
    (FULL / "manifests/coverage.json").write_text(json.dumps(coverage, ensure_ascii=False, indent=2))
    summary = {
        "completed_at": now(), "mode": "full_local_data_no_sampling",
        "table_rows": [{k: r[k] for k in ("dataset", "table", "rows", "source_bytes", "duplicate_key_groups", "status")} for r in reports],
        "total_rows_processed": sum(r["rows"] for r in reports),
        "coverage": coverage, "cross_table_checks": checks,
    }
    (FULL / "qa/full_etl_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps({"tables": len(reports), "rows": summary["total_rows_processed"], "checks": checks}, ensure_ascii=False, indent=2), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--only", nargs="*", help="Optional table names for recovery; default all available")
    parser.add_argument("--memory-limit", default="28GB")
    args = parser.parse_args()
    for path in [FULL / "parquet", FULL / "qa", FULL / "manifests", FULL / "tmp"]:
        path.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(FULL / "medtrace_full.duckdb"))
    con.execute(f"SET memory_limit='{args.memory_limit}'")
    con.execute(f"SET temp_directory='{FULL / 'tmp'}'")
    con.execute("SET preserve_insertion_order=false")
    schemas = official_schemas()
    jobs = []
    for (module, table), columns in schemas.items():
        src = SOURCE_IV / module / f"{table}.csv"
        if src.exists() and (not args.only or table in args.only):
            linked = link_source(src, module)
            jobs.append((module, table, linked, columns))
    for table, columns in ED_SCHEMAS.items():
        src = SOURCE_ED / f"{table}.csv"
        if src.exists() and (not args.only or table in args.only):
            linked = link_source(src, "ed")
            jobs.append(("ed", table, linked, columns))
    reports = []
    for module, table, src, columns in jobs:
        try:
            reports.append(process_table(con, module, table, src, columns, args.resume))
        except Exception as exc:
            failure = {"dataset": module, "table": table, "status": "failed", "error": f"{type(exc).__name__}: {exc}", "failed_at": now()}
            (FULL / "qa" / f"{module}.{table}.failed.json").write_text(json.dumps(failure, ensure_ascii=False, indent=2))
            print(f"FAILED {module}.{table}: {exc}", file=sys.stderr, flush=True)
            raise
    build_marts(con, reports)
    con.close()


if __name__ == "__main__":
    main()
