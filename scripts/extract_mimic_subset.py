#!/usr/bin/env python3
"""Stream a small, deterministic, local-only MIMIC-IV subset.

The two large event tables are read once with csv.DictReader. They are never
loaded into memory and the source files are never copied in full.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = Path(os.getenv("MIMIC_IV_DIR", ROOT / "dataset/source/mimic-iv"))
DEFAULT_OUTPUT = ROOT / "dataset/mimic_subset"
TABLES = {
    "hosp/patients.csv": "subject_id",
    "hosp/admissions.csv": "subject_id",
    "hosp/diagnoses_icd.csv": "subject_id",
    "hosp/labevents.csv": "subject_id",
    "icu/icustays.csv": "subject_id",
    "icu/chartevents.csv": "subject_id",
    "icu/outputevents.csv": "subject_id",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def choose_subjects(source: Path, count: int) -> tuple[set[str], dict]:
    stays: defaultdict[str, int] = defaultdict(int)
    admissions: defaultdict[str, set[str]] = defaultdict(set)
    with (source / "icu/icustays.csv").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            stays[row["subject_id"]] += 1
            if row.get("hadm_id"):
                admissions[row["subject_id"]].add(row["hadm_id"])
    # Anchor 10000032 makes the extracted example easy to compare with MIMIC docs.
    ranked = sorted(stays, key=lambda sid: (-len(admissions[sid]), -stays[sid], int(sid)))
    if "10000032" in stays:
        ranked = ["10000032", *[sid for sid in ranked if sid != "10000032"]]
    selected = set(ranked[:count])
    return selected, {
        "icu_patients_available": len(stays),
        "selection_rule": "anchor subject 10000032, then most distinct hospital admissions, most ICU stays, numeric subject_id ascending",
        "selected_with_multiple_admissions": sum(len(admissions[sid]) > 1 for sid in selected),
    }


def extract_table(source: Path, output: Path, relative: str, subjects: set[str]) -> dict:
    src = source / relative
    dst = output / relative
    dst.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    source_hash = hashlib.sha256()
    rows_read = rows_written = 0
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    with src.open("rb") as raw:
        # Hash and CSV parsing share the same logical file but not the same handle.
        pass
    with src.open("r", encoding="utf-8-sig", newline="") as handle, \
            tmp.open("w", encoding="utf-8", newline="") as out:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "subject_id" not in reader.fieldnames:
            raise ValueError(f"{relative}: subject_id column missing")
        writer = csv.DictWriter(out, fieldnames=reader.fieldnames, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in reader:
            rows_read += 1
            if row.get("subject_id") in subjects:
                writer.writerow(row)
                rows_written += 1
            if rows_read % 2_000_000 == 0:
                print(f"  {relative}: {rows_read:,} scanned, {rows_written:,} kept, {time.monotonic()-started:.0f}s", flush=True)
    tmp.replace(dst)
    source_hash = sha256_file(src)
    output_hash = sha256_file(dst)
    return {
        "source_bytes": src.stat().st_size, "output_bytes": dst.stat().st_size,
        "source_sha256": source_hash, "output_sha256": output_hash,
        "rows_read": rows_read, "rows": rows_written,
        "columns": reader.fieldnames, "elapsed_seconds": round(time.monotonic() - started, 1),
    }


def validate(output: Path, subjects: set[str]) -> dict:
    report = {}
    with (output / "hosp/admissions.csv").open(encoding="utf-8", newline="") as handle:
        admissions = {row["hadm_id"]: row["subject_id"] for row in csv.DictReader(handle)}
    with (output / "icu/icustays.csv").open(encoding="utf-8", newline="") as handle:
        stays = list(csv.DictReader(handle))
    orphan_stays = [row["stay_id"] for row in stays if row["hadm_id"] not in admissions]
    diagnosis_count = 0
    with (output / "hosp/diagnoses_icd.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            diagnosis_count += 1
            if row["hadm_id"] not in admissions:
                orphan_stays.append(f"diagnosis:{row['hadm_id']}")
    report = {
        "selected_patients": len(subjects), "patients_file_rows": sum(1 for _ in open(output / "hosp/patients.csv")) - 1,
        "admissions": len(admissions), "icu_stays": len(stays), "diagnoses": diagnosis_count,
        "orphan_icu_or_diagnosis_hadm": len(orphan_stays),
        "status": "pass" if not orphan_stays else "warn",
        "note": "labevents may intentionally have an empty hadm_id for outpatient tests.",
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--patients", type=int, default=36)
    args = parser.parse_args()
    if not (args.source / "icu/icustays.csv").exists():
        raise SystemExit(f"MIMIC source not found: {args.source}")
    args.output.mkdir(parents=True, exist_ok=True)
    subjects, selection = choose_subjects(args.source, args.patients)
    print(f"Selected {len(subjects)} subjects; streaming source tables", flush=True)
    manifest = {
        "dataset": "MIMIC-IV v3.1 local subset",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_root": str(args.source),
        "selection": selection,
        "subject_ids": sorted(subjects, key=int),
        "license_notice": "MIMIC-IV is deidentified restricted data. Keep this subset local, follow PhysioNet data use agreement, and do not redistribute.",
        "tables": {},
    }
    for relative in TABLES:
        print(f"Extracting {relative}", flush=True)
        manifest["tables"][relative] = extract_table(args.source, args.output, relative, subjects)
    icd_src = args.source / "hosp/d_icd_diagnoses.csv"
    icd_dst = args.output / "hosp/d_icd_diagnoses.csv"
    shutil.copyfile(icd_src, icd_dst)
    manifest["tables"]["hosp/d_icd_diagnoses.csv"] = {
        "rows": sum(1 for _ in icd_dst.open(encoding="utf-8")) - 1,
        "source_bytes": icd_src.stat().st_size, "output_bytes": icd_dst.stat().st_size,
        "source_sha256": sha256_file(icd_src), "output_sha256": sha256_file(icd_dst),
        "selection": "full dictionary (small reference table)",
    }
    manifest["validation"] = validate(args.output, subjects)
    (args.output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"validation": manifest["validation"],
                      "output_mb": round(sum(t["output_bytes"] for t in manifest["tables"].values()) / 1024**2, 1)},
                     ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
