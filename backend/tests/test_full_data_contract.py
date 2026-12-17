from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from app.config import ROOT_DIR
from app.full_data import coverage, table_inventory

SPEC = importlib.util.spec_from_file_location("full_etl", ROOT_DIR / "scripts/full_etl.py")
full_etl = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(full_etl)


def test_float_types_are_numeric_not_varchar():
    schemas = full_etl.official_schemas()
    assert dict(schemas[("icu", "chartevents")])["valuenum"] == "DOUBLE"
    assert dict(schemas[("hosp", "labevents")])["valuenum"] == "DOUBLE"
    assert dict(schemas[("icu", "outputevents")])["value"] == "DOUBLE"


def test_full_inventory_uses_qa_not_demo_database():
    rows = table_inventory()
    if not rows:
        return  # full layer optional in isolated unit-test checkout
    by_name = {row["table"]: row["rows"] for row in rows}
    assert by_name["patients"] == 364_627
    assert by_name["admissions"] == 546_028
    assert by_name["labevents"] == 158_374_764
    assert by_name["chartevents"] == 432_997_491
    assert sum(row["rows"] for row in rows) > 600_000_000


def test_coverage_does_not_hide_missing_tables():
    info = coverage()
    if not info:
        return
    assert info["official_core_table_count"] == 31
    assert len(info["missing_core_tables"]) == 31 - info["available_core_table_count"]
    assert "hosp.prescriptions" in info["missing_core_tables"]
    assert "icu.inputevents" in info["missing_core_tables"]


def test_test_bundle_marks_missing_episodes():
    path = ROOT_DIR / "dataset/full/test_bundle/manifest.json"
    if not path.exists():
        return
    manifest = json.loads(path.read_text())
    assert manifest["resampling"] is False
    assert manifest["synthetic_labels"] is False
    assert manifest["label_rows_with_available_episode"] + manifest["label_rows_missing_episode_binary"] == manifest["rows_long_format"]
