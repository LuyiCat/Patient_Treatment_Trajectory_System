#!/usr/bin/env python3
"""Report source completeness and print the exact authenticated download guide.

This script never bypasses PhysioNet credentials or pretends missing tables exist.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FULL = ROOT / "dataset/full"
SOURCE_IV = Path(os.getenv("MIMIC_IV_DIR", ROOT / "dataset/source/mimic-iv"))


def main() -> None:
    coverage_path = FULL / "manifests/coverage.json"
    coverage = json.loads(coverage_path.read_text()) if coverage_path.exists() else {}
    missing = coverage.get("missing_core_tables", [])
    print(f"Official core: {coverage.get('available_core_table_count', '?')}/{coverage.get('official_core_table_count', 31)} available")
    if missing:
        print("\nMissing locally; download only after PhysioNet credentialed access:")
        for table in missing:
            module, name = table.split(".")
            print(f"  {module}/{name}.csv  ->  {SOURCE_IV / module / (name + '.csv')}")
        print("\nAfter placing the full CSV (not a sample) in the source directory:")
        print("  .venv/bin/python scripts/full_etl.py --resume")
        print("  .venv/bin/python scripts/standardize_full.py")
    else:
        print("All official core tables are present locally.")
    print("MIMIC-IV-Note, MIMIC-III and eICU are separate datasets and are not implied by this core coverage.")


if __name__ == "__main__":
    main()
