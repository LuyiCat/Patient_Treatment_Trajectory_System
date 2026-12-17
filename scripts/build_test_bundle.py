#!/usr/bin/env python3
"""Create a reproducible benchmark test bundle from existing official listfiles.

No resampling, augmentation, random labels or new train/test split is performed.
The output preserves source split and labels and resolves each episode path.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
FULL = ROOT / "dataset/full"
OUT = FULL / "test_bundle"
EXTRACTED = Path(os.getenv("MIMIC_BENCHMARK_DIR", ROOT / "dataset/source/mimic-iv-extracted"))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute("SET memory_limit='12GB'")
    frames = []
    for task in ("in-hospital-mortality", "phenotyping"):
        for split in ("train", "test", "val"):
            src = EXTRACTED / task / f"{split}_listfile.csv"
            if not src.exists():
                continue
            safe = str(src).replace("'", "''")
            table = f"lf_{task.replace('-', '_')}_{split}"
            con.execute(f"""CREATE OR REPLACE TEMP TABLE {table} AS
                SELECT *, '{task}' AS task, '{split}' AS split FROM read_csv('{safe}', header=true, all_varchar=true)""")
            frames.append((task, split, table))
    # Long format is common for both tasks and preserves all 25 phenotyping labels.
    for task, split, table in frames:
        columns = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
        base = ["task", "split", "stay", "period_length", "stay_id"]
        labels = [c for c in columns if c not in base]
        for label in labels:
            safe_label = label.replace('"', '""')
            con.execute(f"""COPY (
                SELECT task, split, stay, period_length, stay_id,
                       '{label}' AS label_name, "{safe_label}" AS label_value,
                       CASE WHEN task='in-hospital-mortality'
                         THEN '{EXTRACTED / task}' || '/' || split || '/' || stay
                         ELSE '{EXTRACTED / task}' || '/' || split || '/' || stay END AS episode_path
                FROM {table}
            ) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)""", [str(OUT / f"{task}_{split}_{abs(hash(label)) % 10**10}.parquet")])
    # A single long-format dataset is more convenient for data loaders; use glob over per-label parts.
    files = sorted(str(p) for p in OUT.glob("*.parquet")
                   if p.name not in {"benchmark_labels_long.parquet", "benchmark_labels_long.tmp.parquet"})
    if files:
        list_sql = ", ".join("'" + p.replace("'", "''") + "'" for p in files)
        merged = OUT / "benchmark_labels_long.parquet"
        tmp = OUT / "benchmark_labels_long.tmp.parquet"
        episode_index = FULL / "parquet/test_data/episode_index.parquet"
        con.execute(f"""COPY (
            SELECT l.*, (e.stay IS NOT NULL) AS episode_available
            FROM read_parquet([{list_sql}], union_by_name=true) l
            LEFT JOIN read_parquet('{str(episode_index).replace("'", "''")}') e
              ON l.task=e.task AND l.split=e.split AND l.stay=e.stay
        ) TO '{str(tmp).replace("'", "''")}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        tmp.replace(merged)
        count = con.execute("SELECT count(*) FROM read_parquet(?)", [str(merged)]).fetchone()[0]
        episodes = con.execute("""SELECT count(*) FROM read_parquet(?) WHERE episode_available""",
                               [str(merged)]).fetchone()[0]
        missing = count - episodes
    else:
        count = episodes = missing = 0
    # Remove per-label shards after consolidated file creation.
    for path in files:
        Path(path).unlink(missing_ok=True)
    manifest = {"rows_long_format": count, "label_rows_with_available_episode": episodes,
                "label_rows_missing_episode_binary": missing,
                "format": "task, split, stay, period_length, stay_id, label_name, label_value, episode_path",
                "source": str(EXTRACTED), "resampling": False, "synthetic_labels": False}
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
