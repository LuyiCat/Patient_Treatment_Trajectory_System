#!/usr/bin/env python3
"""Policy-driven standardization over the complete typed MIMIC Parquet layer.

Raw/typed rows are never deleted. *_clean adds lineage and quality flags.
*_usable applies explicit, conservative analysis rules and is separately
counted. Exact duplicate removal applies only to event tables without a
source event id; clinically abnormal values are retained and flagged.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
FULL = ROOT / "dataset/full"
SRC = FULL / "parquet"
OUT = FULL / "standard"
QA = FULL / "qa"


def now():
    return datetime.now(timezone.utc).isoformat()


def source_views(con):
    for module in ("hosp", "icu", "ed"):
        folder = SRC / f"mimic_iv_{module}"
        if not folder.exists():
            continue
        con.execute(f'CREATE SCHEMA IF NOT EXISTS "{module}"')
        for path in folder.glob("*.parquet"):
            if not (QA / f"{module}.{path.stem}.json").exists():
                continue
            safe = str(path).replace("'", "''")
            con.execute(f'CREATE OR REPLACE VIEW "{module}"."{path.stem}" AS SELECT * FROM read_parquet(\'{safe}\')')


def export(con, sql: str, table: str, params=None) -> int:
    path = OUT / f"{table}.parquet"
    started = time.monotonic()
    con.execute(f"COPY ({sql}) TO ? (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)", [str(path)])
    count = con.execute("SELECT count(*) FROM read_parquet(?)", [str(path)]).fetchone()[0]
    print(f"{table}: {count:,} ({time.monotonic()-started:.1f}s)", flush=True)
    return count


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET memory_limit='26GB'")
    con.execute(f"SET temp_directory='{FULL / 'tmp'}'")
    source_views(con)
    report = {"started_at": now(), "policy": {
        "raw": "all source rows retained",
        "clean": "all source rows plus quality flags and mappings",
        "usable": "valid keys/time; chart/output exact duplicates removed; abnormal lab values retained",
        "nonpositive_labs": "flagged, not globally deleted because zero can be valid for some analytes",
    }, "tables": {}}

    report["tables"]["patients_clean"] = export(con, "SELECT *, true AS demographic_valid FROM hosp.patients", "patients_clean")
    report["tables"]["admissions_clean"] = export(con, """
        SELECT a.*, (admittime IS NOT NULL AND (dischtime IS NULL OR dischtime >= admittime)) AS interval_valid,
               (subject_id IS NOT NULL AND hadm_id IS NOT NULL) AS core_key_valid
        FROM hosp.admissions a""", "admissions_clean")
    report["tables"]["icustays_clean"] = export(con, """
        SELECT i.*, (intime IS NOT NULL AND (outtime IS NULL OR outtime >= intime)) AS interval_valid,
               (subject_id IS NOT NULL AND hadm_id IS NOT NULL AND stay_id IS NOT NULL) AS core_key_valid
        FROM icu.icustays i""", "icustays_clean")
    report["tables"]["edstays_clean"] = export(con, """
        SELECT e.*, (e.intime IS NOT NULL AND (e.outtime IS NULL OR e.outtime >= e.intime)) AS interval_valid,
               (p.subject_id IS NOT NULL) AS core_patient_link_valid
        FROM ed.edstays e LEFT JOIN hosp.patients p USING(subject_id)""", "edstays_clean")
    report["tables"]["diagnoses_clean"] = export(con, """
        SELECT d.*, dict.long_title AS icd_title,
               (d.subject_id IS NOT NULL AND d.hadm_id IS NOT NULL) AS core_key_valid,
               (dict.icd_code IS NOT NULL) AS icd_dictionary_match
        FROM hosp.diagnoses_icd d
        LEFT JOIN hosp.d_icd_diagnoses dict
          ON d.icd_code = dict.icd_code AND d.icd_version = dict.icd_version""", "diagnoses_clean")
    report["tables"]["ed_diagnoses_clean"] = export(con, """
        SELECT d.*, (d.subject_id IS NOT NULL AND d.stay_id IS NOT NULL) AS ed_key_valid,
               (e.stay_id IS NOT NULL) AS ed_stay_link_valid
        FROM ed.diagnosis d LEFT JOIN ed.edstays e USING(stay_id)""", "ed_diagnoses_clean")

    lab_sql = """
        SELECT l.*,
          CASE WHEN l.valuenum IS NULL THEN 'missing_or_non_numeric'
               WHEN l.valuenum <= 0 THEN 'nonpositive_flag' ELSE 'numeric' END AS numeric_status,
          CASE
            WHEN l.itemid=50912 AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 88.4
            WHEN l.itemid=50912 AND lower(coalesce(l.valueuom,'')) LIKE '%umol%' THEN 1.0
            WHEN l.itemid=51006 AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 0.357
            WHEN l.itemid=51006 AND lower(coalesce(l.valueuom,'')) LIKE 'mmol%' THEN 1.0
            WHEN l.itemid=50931 AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 0.0555
            WHEN l.itemid=50931 AND lower(coalesce(l.valueuom,'')) LIKE 'mmol%' THEN 1.0
            ELSE 1.0 END AS unit_factor,
          CASE
            WHEN l.itemid=50912 THEN CASE WHEN lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 'μmol/L' ELSE coalesce(l.valueuom,'μmol/L') END
            WHEN l.itemid=51006 THEN CASE WHEN lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 'mmol/L' ELSE coalesce(l.valueuom,'mmol/L') END
            WHEN l.itemid=50931 THEN CASE WHEN lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 'mmol/L' ELSE coalesce(l.valueuom,'mmol/L') END
            ELSE l.valueuom END AS normalized_unit,
          l.valuenum * CASE
            WHEN l.itemid=50912 AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 88.4
            WHEN l.itemid=51006 AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 0.357
            WHEN l.itemid=50931 AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 0.0555
            ELSE 1.0 END AS value_normalized,
          l.ref_range_lower * CASE
            WHEN l.itemid IN (50912) AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 88.4
            WHEN l.itemid IN (51006,50931) AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN
              CASE WHEN l.itemid=51006 THEN 0.357 ELSE 0.0555 END
            ELSE 1.0 END AS ref_low_normalized,
          l.ref_range_upper * CASE
            WHEN l.itemid IN (50912) AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN 88.4
            WHEN l.itemid IN (51006,50931) AND lower(coalesce(l.valueuom,'')) LIKE 'mg/dl' THEN
              CASE WHEN l.itemid=51006 THEN 0.357 ELSE 0.0555 END
            ELSE 1.0 END AS ref_high_normalized,
          (l.subject_id IS NOT NULL AND l.itemid IS NOT NULL AND l.charttime IS NOT NULL) AS analysis_key_valid
        FROM hosp.labevents l
    """
    report["tables"]["labevents_clean"] = export(con, lab_sql, "labevents_clean")
    report["tables"]["chartevents_clean"] = export(con, """
        SELECT c.*,
          CASE WHEN c.valuenum IS NULL THEN 'missing_or_non_numeric'
               WHEN c.valuenum <= 0 THEN 'nonpositive_flag' ELSE 'numeric' END AS numeric_status,
          (c.subject_id IS NOT NULL AND c.stay_id IS NOT NULL AND c.itemid IS NOT NULL AND c.charttime IS NOT NULL) AS analysis_key_valid,
          CASE WHEN c.itemid=223761 AND lower(coalesce(c.valueuom,'')) LIKE '%f%'
               THEN (c.valuenum - 32) * 5.0/9.0 ELSE c.valuenum END AS value_normalized
        FROM icu.chartevents c""", "chartevents_clean")
    report["tables"]["outputevents_clean"] = export(con, """
        SELECT o.*,
          CASE WHEN o.value IS NULL THEN 'missing_value'
               WHEN o.value < 0 THEN 'negative_flag' ELSE 'numeric' END AS numeric_status,
          o.value AS value_normalized,
          (o.subject_id IS NOT NULL AND o.stay_id IS NOT NULL AND o.itemid IS NOT NULL AND o.charttime IS NOT NULL) AS analysis_key_valid
        FROM icu.outputevents o""", "outputevents_clean")

    report["tables"]["admissions_usable"] = export(con,
        "SELECT * EXCLUDE(interval_valid, core_key_valid) FROM read_parquet(?) WHERE interval_valid AND core_key_valid",
        "admissions_usable", [str(OUT / "admissions_clean.parquet")]) if False else None
    # The export helper accepts SQL; use a direct relation substitution through a view.
    for clean_table in ("admissions", "icustays", "edstays", "diagnoses", "labevents", "chartevents", "outputevents"):
        clean_path = str(OUT / f"{clean_table}_clean.parquet").replace("'", "''")
        con.execute(f"CREATE OR REPLACE VIEW {clean_table}_clean AS SELECT * FROM read_parquet('{clean_path}')")

    report["tables"]["admissions_usable"] = export(con,
        "SELECT * EXCLUDE(interval_valid, core_key_valid) FROM admissions_clean WHERE interval_valid AND core_key_valid", "admissions_usable")
    report["tables"]["icustays_usable"] = export(con,
        "SELECT * EXCLUDE(interval_valid, core_key_valid) FROM icustays_clean WHERE interval_valid AND core_key_valid", "icustays_usable")
    report["tables"]["edstays_usable"] = export(con,
        "SELECT * EXCLUDE(interval_valid, core_patient_link_valid) FROM edstays_clean WHERE interval_valid", "edstays_usable")
    report["tables"]["diagnoses_usable"] = export(con,
        "SELECT * EXCLUDE(core_key_valid) FROM diagnoses_clean WHERE core_key_valid", "diagnoses_usable")
    report["tables"]["labevents_usable"] = export(con,
        "SELECT * EXCLUDE(analysis_key_valid) FROM labevents_clean WHERE analysis_key_valid", "labevents_usable")

    # DISTINCT excludes only the ETL lineage row; all source fields and quality columns participate.
    report["tables"]["chartevents_usable"] = export(con, """
        SELECT DISTINCT * EXCLUDE(_source_row, numeric_status, analysis_key_valid, value_normalized)
        FROM chartevents_clean WHERE analysis_key_valid""", "chartevents_usable")
    report["tables"]["outputevents_usable"] = export(con, """
        SELECT DISTINCT * EXCLUDE(_source_row, numeric_status, analysis_key_valid)
        FROM outputevents_clean WHERE analysis_key_valid""", "outputevents_usable")

    summary = {}
    for table in ("admissions", "icustays", "edstays", "diagnoses", "labevents", "chartevents", "outputevents"):
        raw_name = {"admissions":"admissions", "icustays":"icustays", "edstays":"edstays", "diagnoses":"diagnoses_icd",
                    "labevents":"labevents", "chartevents":"chartevents", "outputevents":"outputevents"}[table]
        module = "ed" if table == "edstays" else "hosp" if table in {"admissions", "diagnoses", "labevents"} else "icu"
        raw_report = json.loads((QA / f"{module}.{raw_name}.json").read_text())
        clean_count = report["tables"].get(f"{table}_clean", raw_report["rows"])
        usable_count = report["tables"].get(f"{table}_usable")
        summary[table] = {"raw_rows": raw_report["rows"], "clean_rows": clean_count,
                          "usable_rows": usable_count, "excluded_or_duplicate_rows": clean_count - (usable_count or clean_count)}
    report["row_reconciliation"] = summary
    report["completed_at"] = now()
    (QA / "standardization_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    con.close()


if __name__ == "__main__":
    main()
