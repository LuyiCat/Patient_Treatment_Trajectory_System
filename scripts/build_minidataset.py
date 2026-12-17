#!/usr/bin/env python3
"""Build minidataset: first 100 records from every structured table in use.

"First 100" means source/file order for CSV/JSON/ZIP members and Parquet scan
order for derived tables. No random sampling, label generation, or imputation.
Each output table is provided as CSV and Parquet; source provenance is recorded.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "dataset"
FULL = DATASET / "full"
OUT = DATASET / "minidataset"
LIMIT = 100


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def safe_name(value: str) -> str:
    return value.replace("/", "__").replace("\\", "__")


class MiniBuilder:
    def __init__(self) -> None:
        if OUT.exists():
            raise SystemExit(f"Refusing to overwrite existing {OUT}; remove it explicitly to rebuild")
        (OUT / "tables").mkdir(parents=True)
        (OUT / "documents/cxr_reports").mkdir(parents=True)
        (OUT / "episodes").mkdir(parents=True)
        (OUT / "reference").mkdir(parents=True)
        (OUT / "manifests").mkdir(parents=True)
        self.con = duckdb.connect()
        self.con.execute("SET memory_limit='8GB'")
        self.entries: list[dict] = []

    def add_table(self, *, group: str, name: str, source: Path, source_format: str,
                  order_by: str | None = None, note: str = "") -> None:
        target_dir = OUT / "tables" / group
        target_dir.mkdir(parents=True, exist_ok=True)
        stem = safe_name(name)
        parquet_path = target_dir / f"{stem}.parquet"
        csv_path = target_dir / f"{stem}.csv"
        safe_source = str(source).replace("'", "''")
        if source_format == "parquet":
            relation = f"read_parquet('{safe_source}')"
        elif source_format in {"csv", "csv.gz"}:
            relation = f"read_csv('{safe_source}', header=true, all_varchar=true, strict_mode=false, null_padding=true)"
        else:
            raise ValueError(source_format)
        order = f" ORDER BY {order_by}" if order_by else ""
        self.con.execute(f"CREATE OR REPLACE TEMP TABLE mini AS SELECT * FROM {relation}{order} LIMIT {LIMIT}")
        count = self.con.execute("SELECT count(*) FROM mini").fetchone()[0]
        self.con.execute("COPY mini TO ? (FORMAT PARQUET, COMPRESSION ZSTD)", [str(parquet_path)])
        self.con.execute("COPY mini TO ? (FORMAT CSV, HEADER true)", [str(csv_path)])
        columns = [row[0] for row in self.con.execute("DESCRIBE mini").fetchall()]
        entry = {
            "group": group, "name": name, "source_path": str(source), "source_format": source_format,
            "selection": f"first {LIMIT} in source/scan order" if not order_by else f"first {LIMIT} ordered by {order_by}",
            "rows": count, "columns": columns, "parquet": str(parquet_path.relative_to(OUT)),
            "csv": str(csv_path.relative_to(OUT)), "parquet_sha256": sha256(parquet_path),
            "csv_sha256": sha256(csv_path), "note": note,
        }
        self.entries.append(entry)
        print(f"{group}/{name}: {count}", flush=True)

    def copy_reference(self, source: Path, target_name: str) -> None:
        if not source.exists():
            return
        target = OUT / "reference" / target_name
        shutil.copy2(source, target)
        self.entries.append({"group": "reference", "name": target_name, "source_path": str(source),
                             "bytes": target.stat().st_size, "sha256": sha256(target)})

    def copy_cxr_reports(self) -> int:
        """Copy the first 100 report members in ZIP order and map them to studies."""
        archive = Path(os.getenv(
            "MIMIC_CXR_REPORTS_ZIP",
            os.getenv("MIMIC_CXR_DIR", str(ROOT / "dataset/source/mimic-cxr")) + "/mimiccxr_reports.zip",
        ))
        if not archive.exists():
            return 0
        index = []
        with zipfile.ZipFile(archive) as z:
            names = [n for n in z.namelist() if n.endswith(".txt")]
            for name in names[:LIMIT]:
                target = OUT / "documents/cxr_reports" / Path(name).name
                target.write_bytes(z.read(name))
                index.append({"member": name, "file": str(target.relative_to(OUT)),
                              "sha256": sha256(target), "bytes": target.stat().st_size})
        (OUT / "documents/cxr_report_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2))
        self.entries.append({"group": "documents", "name": "cxr_report_files", "source_path": str(archive),
                             "rows": len(index), "selection": f"first {LIMIT} ZIP members",
                             "index": "documents/cxr_report_index.json"})
        return len(index)

    def copy_episodes(self) -> int:
        index_path = FULL / "parquet/test_data/episode_index.parquet"
        if not index_path.exists():
            return 0
        rows = self.con.execute(f"""
            SELECT task, split, stay, subject_id, episode, source_path
            FROM read_parquet('{str(index_path).replace("'", "''")}') LIMIT {LIMIT}
        """).fetchall()
        index = []
        for task, split, stay, subject, episode, source in rows:
            src = Path(source)
            if not src.exists():
                index.append({"task": task, "split": split, "stay": stay, "source_path": source, "copied": False})
                continue
            target = OUT / "episodes" / task / split / src.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
            index.append({"task": task, "split": split, "stay": stay, "subject_id": subject,
                          "episode": episode, "source_path": source, "copied": True,
                          "file": str(target.relative_to(OUT)), "sha256": sha256(target)})
        (OUT / "episodes/episode_file_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2))
        copied = sum(1 for row in index if row.get("copied"))
        self.entries.append({"group": "documents", "name": "benchmark_episode_files", "source_path": str(index_path),
                             "rows": len(index), "copied_files": copied, "selection": f"first {LIMIT} index rows",
                             "index": "episodes/episode_file_index.json"})
        return copied

    def finish(self) -> None:
        manifest = {
            "name": "MedTrace MiniDataset", "created_at": now(), "limit_per_table": LIMIT,
            "selection_policy": "first 100 source/scan rows; no random sampling, synthesis, labels or imputation",
            "table_count": sum(1 for e in self.entries if e.get("rows") is not None and e.get("csv")),
            "entries": self.entries,
            "privacy": "Contains restricted MIMIC-derived records for local development only. Do not redistribute.",
            "usage": "CSV is portable; Parquet preserves typed values. Tables are small and are not statistically representative.",
        }
        (OUT / "manifests/minidataset_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
        lines = ["group,name,rows,source_path,csv,parquet"]
        for e in manifest["entries"]:
            if e.get("csv"):
                lines.append(",".join(csv_escape(v) for v in [e["group"], e["name"], e["rows"], e["source_path"], e["csv"], e["parquet"]]))
        (OUT / "manifests/tables.csv").write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
        (OUT / "SHA256SUMS.txt").write_text("\n".join(
            f"{e['csv_sha256']}  {e['csv']}" for e in self.entries if e.get("csv_sha256")
        ) + "\n")
        print(f"MiniDataset ready: {manifest['table_count']} tables", flush=True)


def csv_escape(value) -> str:
    text = str(value).replace('"', '""')
    return f'"{text}"'


def main() -> None:
    builder = MiniBuilder()
    parquet_root = FULL / "parquet"
    for path in sorted(parquet_root.glob("mimic_iv_*/*.parquet")):
        module = path.parent.name.replace("mimic_iv_", "")
        builder.add_table(group=module, name=path.stem, source=path, source_format="parquet",
                          order_by="_source_row" if path.stem in {"labevents", "chartevents", "outputevents"} else None,
                          note="typed full-layer first rows; _source_row refers to original full CSV order")
    for path in sorted((FULL / "standard").glob("*.parquet")):
        builder.add_table(group="standard", name=path.stem, source=path, source_format="parquet")
    for path in sorted((FULL / "parquet/knowledge").glob("*.parquet")):
        builder.add_table(group="knowledge", name=path.stem, source=path, source_format="parquet")
    for path in sorted((FULL / "parquet/test_data").glob("*.parquet")):
        builder.add_table(group="test", name=path.stem, source=path, source_format="parquet")
    mart = parquet_root / "mart_patient_summary.parquet"
    if mart.exists():
        builder.add_table(group="mart", name=mart.stem, source=mart, source_format="parquet", order_by="subject_id")
    long_bundle = FULL / "test_bundle/benchmark_labels_long.parquet"
    if long_bundle.exists():
        builder.add_table(group="test", name="benchmark_labels_long", source=long_bundle, source_format="parquet")
    for path in sorted((DATASET / "mimic_subset").glob("**/*.csv")):
        builder.add_table(group="legacy_subset", name=path.stem, source=path, source_format="csv",
                          note="earlier 36-patient test subset; retained for reproducibility, not full data")
    builder.copy_reference(DATASET / "MIMIC-IV全字段字典.csv", "MIMIC-IV全字段字典.csv")
    for path in sorted((DATASET / "terminology").glob("*.csv")):
        builder.copy_reference(path, path.name)
    builder.copy_cxr_reports()
    builder.copy_episodes()
    builder.finish()


if __name__ == "__main__":
    main()
