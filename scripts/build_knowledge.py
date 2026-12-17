#!/usr/bin/env python3
"""Build full knowledge indexes and benchmark test-data manifests.

Knowledge sources: ICD dictionary/mappings, CXR metadata/labels/splits/reports,
ECG measurements/record list/waveform-note links. Test sources: derived MIMIC
benchmark stays/diagnoses and mortality/phenotyping listfiles + episode index.
No synthetic patients are created.
"""
from __future__ import annotations

import csv
import gzip
import json
import os
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
FULL = ROOT / "dataset/full"
RAW = FULL / "raw/knowledge"
TEST_RAW = FULL / "raw/test_data"
PARQUET = FULL / "parquet"
CXR = Path(os.getenv("MIMIC_CXR_DIR", ROOT / "dataset/source/mimic-cxr"))
ECG = Path(os.getenv("MIMIC_ECG_DIR", ROOT / "dataset/source/mimic-ecg"))
EXTRACTED = Path(os.getenv("MIMIC_BENCHMARK_DIR", ROOT / "dataset/source/mimic-iv-extracted"))
MAPPING = Path(os.getenv("MIMIC_MAPPING_DIR", ROOT / "dataset/terminology/mimic_mapping"))


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def link(src: Path, dst_dir: Path) -> Path:
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / src.name
    if not dst.exists():
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    return dst


def ingest_csv(con: duckdb.DuckDBPyConnection, src: Path, schema: str, table: str,
               out_dir: Path, all_varchar: bool = True) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{table}.parquet"
    con.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
    safe = str(src).replace("'", "''")
    options = "header=true, all_varchar=true, strict_mode=false, null_padding=true" if all_varchar else "header=true, strict_mode=false, null_padding=true"
    con.execute(f'''CREATE OR REPLACE TABLE "{schema}"."{table}" AS
                    SELECT * FROM read_csv('{safe}', {options}, null_padding=true)''')
    count = con.execute(f'SELECT count(*) FROM "{schema}"."{table}"').fetchone()[0]
    con.execute(f'COPY "{schema}"."{table}" TO ? (FORMAT PARQUET, COMPRESSION ZSTD)', [str(out)])
    print(f"{schema}.{table}: {count:,}", flush=True)
    return count


def build_cxr_reports(con: duckdb.DuckDBPyConnection) -> int:
    archive = CXR / "mimiccxr_reports.zip"
    out = PARQUET / "knowledge/cxr_reports.parquet"
    if out.exists():
        return con.execute("SELECT count(*) FROM read_parquet(?)", [str(out)]).fetchone()[0]
    con.execute("CREATE OR REPLACE TABLE knowledge.cxr_reports (subject_id BIGINT, study_id BIGINT, report_path VARCHAR, report_text VARCHAR)")
    total = 0
    batch = []
    pattern = re.compile(r"p(\d+)/s(\d+)\.txt$")
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            match = pattern.search(name)
            if not match:
                continue
            text = z.read(name).decode("utf-8", errors="replace")
            subject = int(match.group(1))
            study = int(match.group(2))
            batch.append((subject, study, name, text))
            total += 1
            if len(batch) >= 1000:
                con.executemany("INSERT INTO knowledge.cxr_reports VALUES (?, ?, ?, ?)", batch)
                batch.clear()
                if total % 25000 == 0:
                    print(f"  CXR reports {total:,}", flush=True)
        if batch:
            con.executemany("INSERT INTO knowledge.cxr_reports VALUES (?, ?, ?, ?)", batch)
    con.execute("COPY knowledge.cxr_reports TO ? (FORMAT PARQUET, COMPRESSION ZSTD)", [str(out)])
    print(f"knowledge.cxr_reports: {total:,}", flush=True)
    return total


def build_episode_index(con: duckdb.DuckDBPyConnection) -> dict:
    rows = []
    for task in ("in-hospital-mortality", "phenotyping"):
        base = EXTRACTED / task
        for split in ("train", "test", "val"):
            directory = base / split
            if not directory.exists():
                continue
            for path in directory.glob("*_timeseries.csv"):
                match = re.match(r"(\d+)_episode(\d+)_timeseries\.csv$", path.name)
                rows.append((task, split, path.name, int(match.group(1)) if match else None,
                             int(match.group(2)) if match else None, str(path), path.stat().st_size))
    con.execute("""CREATE OR REPLACE TABLE test.episode_index (
        task VARCHAR, split VARCHAR, stay VARCHAR, subject_id BIGINT,
        episode INTEGER, source_path VARCHAR, bytes BIGINT)""")
    con.executemany("INSERT INTO test.episode_index VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    out = PARQUET / "test_data/episode_index.parquet"
    con.execute("COPY test.episode_index TO ? (FORMAT PARQUET, COMPRESSION ZSTD)", [str(out)])
    counts = {(task, split): count for task, split, count in con.execute(
        "SELECT task, split, count(*) FROM test.episode_index GROUP BY ALL ORDER BY ALL").fetchall()}
    print(f"test.episode_index: {len(rows):,} {counts}", flush=True)
    return {"episodes": len(rows), "by_task_split": {f"{k[0]}.{k[1]}": v for k, v in counts.items()}}


def main() -> None:
    for directory in (RAW, TEST_RAW, PARQUET / "knowledge", PARQUET / "test_data"):
        directory.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(FULL / "medtrace_knowledge.duckdb"))
    con.execute("SET memory_limit='12GB'")
    manifest = {"built_at": now(), "sources": {}, "tables": {}, "scope": "full local knowledge and benchmark test data"}

    cxr_files = {
        "cxr_metadata": "mimic-cxr-2.0.0-metadata.csv",
        "cxr_chexpert": "mimic-cxr-2.0.0-chexpert.csv",
        "cxr_negbio": "mimic-cxr-2.0.0-negbio.csv",
        "cxr_split": "mimic-cxr-2.0.0-split.csv",
    }
    for table, name in cxr_files.items():
        src = link(CXR / name, RAW)
        manifest["tables"][table] = ingest_csv(con, src, "knowledge", table, PARQUET / "knowledge")
    manifest["tables"]["cxr_reports"] = build_cxr_reports(con)

    for table, name in {
        "ecg_machine_measurements": "machine_measurements.csv",
        "ecg_record_list": "record_list.csv",
        "ecg_waveform_note_links": "waveform_note_links.csv",
    }.items():
        src = link(ECG / name, RAW)
        manifest["tables"][table] = ingest_csv(con, src, "knowledge", table, PARQUET / "knowledge")

    for src in sorted(MAPPING.glob("*.csv")):
        table = "map_" + re.sub(r"[^a-z0-9_]+", "_", src.stem.lower())
        manifest["tables"][table] = ingest_csv(con, src, "knowledge", table, PARQUET / "knowledge")

    # Unified terminology registry preserves source system and source version.
    con.execute("""CREATE OR REPLACE TABLE knowledge.concept_registry AS
        SELECT 'ICD-' || icd_version AS system, icd_code AS code,
               'MIMIC-IV ICD dictionary' AS source, long_title AS display_name
        FROM read_parquet(?)
        UNION ALL
        SELECT 'CXR-LABEL', column_name, 'CheXpert/NeoBio', column_name
        FROM (DESCRIBE SELECT * FROM knowledge.cxr_chexpert)
        WHERE column_name NOT IN ('subject_id','study_id')
    """, [str(PARQUET / "mimic_iv_hosp/d_icd_diagnoses.parquet")])
    con.execute("COPY knowledge.concept_registry TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",
                [str(PARQUET / "knowledge/concept_registry.parquet")])
    manifest["tables"]["concept_registry"] = con.execute("SELECT count(*) FROM knowledge.concept_registry").fetchone()[0]

    listfile_counts = {}
    for task in ("in-hospital-mortality", "phenotyping"):
        for split in ("train", "test", "val"):
            name = f"{split}_listfile.csv"
            src = EXTRACTED / task / name
            if not src.exists():
                continue
            table = f"{task.replace('-', '_')}_{split}_listfile"
            count = ingest_csv(con, src, "test", table, PARQUET / "test_data")
            listfile_counts[f"{task}.{split}"] = count
    for table, name in {
        "benchmark_all_stays": "all_stays.csv",
        "benchmark_all_diagnoses": "all_diagnoses.csv",
        "benchmark_diagnosis_counts": "diagnosis_counts.csv",
        "phenotype_labels_unkeyed": "phenotype_labels.csv",
    }.items():
        src = EXTRACTED / "root" / name
        if src.exists():
            manifest["tables"][table] = ingest_csv(con, src, "test", table, PARQUET / "test_data")
    manifest["test_listfiles"] = listfile_counts
    manifest["episode_index"] = build_episode_index(con)
    manifest["notes"] = [
        "CXR JPG and ECG waveform binaries remain at their source paths; this build indexes metadata, labels, reports and measurements.",
        "Benchmark train/test/val splits are test assets, not additional clinical fact rows and must not be mixed into training without split-aware patient grouping.",
        "phenotype_labels.csv has no visible stable subject key in the source; row order is preserved only through CSV ingestion and it is not joined to patients.",
    ]
    (FULL / "manifests/knowledge_and_test_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    con.close()


if __name__ == "__main__":
    main()
