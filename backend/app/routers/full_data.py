from __future__ import annotations

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from ..deps import CurrentUser, DbSession, audit, validate_purpose
from ..errors import AppError
from ..full_data import FullDataUnavailable, coverage, has_standard_table, quality_summary, query, table_inventory

router = APIRouter(prefix="/full", tags=["全量 MIMIC 数据与知识资产"])


def require_full_access(user, purpose: str) -> str:
    purpose = validate_purpose(user, purpose)
    if user.role not in {"admin", "researcher"} and "full_data:read" not in user.permissions:
        raise AppError(403, "FULL_DATA_FORBIDDEN", "当前角色没有全量研究数据访问权限")
    if purpose == "clinical_care":
        raise AppError(403, "RESEARCH_PURPOSE_REQUIRED", "全量历史数据仅允许研究或质控用途")
    return purpose


def run_query(sql: str, params: list | None = None):
    try:
        return query(sql, params)
    except FullDataUnavailable as exc:
        raise AppError(503, "FULL_DATA_NOT_READY", str(exc)) from exc
    except Exception as exc:
        raise AppError(500, "FULL_QUERY_FAILED", "全量数据查询失败，请查看受控服务端日志") from exc


@router.get("/overview")
def overview(user: CurrentUser, purpose: str = "research"):
    require_full_access(user, purpose)
    inventory = table_inventory()
    return {
        "mode": "full_local_data",
        "sampling": False,
        "table_count": len(inventory),
        "total_rows": sum(item["rows"] or 0 for item in inventory),
        "inventory": inventory,
        "coverage": coverage(),
        "notice": "仅统计本机实际存在并完成处理的表；缺失的官方表单独列出，不以样本或合成数据替代。",
    }


@router.get("/quality")
def quality(user: CurrentUser, purpose: str = "research"):
    require_full_access(user, purpose)
    return quality_summary()


@router.get("/patients")
def patients(user: CurrentUser, purpose: str = "research", q: str = "", limit: int = Query(50, ge=1, le=200),
             offset: int = Query(0, ge=0)):
    require_full_access(user, purpose)
    where = "WHERE CAST(subject_id AS VARCHAR) ILIKE ?" if q.strip() else ""
    term = f"%{q.strip()}%"
    params = [term] if q.strip() else []
    columns, rows = run_query(f"""
        SELECT subject_id, gender, anchor_age, anchor_year, anchor_year_group, dod,
               encounter_count, icu_stay_count, ed_stay_count, diagnosis_count,
               lab_count, chart_count, output_count, last_discharge
        FROM mart_patient_summary {where}
        ORDER BY subject_id LIMIT ? OFFSET ?
    """, params + [limit, offset])
    _, total_rows = run_query(f"SELECT count(*) FROM mart_patient_summary {where}", params)
    return {"items": [dict(zip(columns, row)) for row in rows], "total": total_rows[0][0],
            "limit": limit, "offset": offset, "purpose": purpose}


@router.get("/patients/{subject_id}/timeline")
def patient_timeline(subject_id: int, user: CurrentUser, request: Request, purpose: str = "research",
                      domain: str = Query("lab", pattern="^(lab|chart|output|diagnosis|ed|ecg|cxr)$"),
                      itemid: int | None = None, limit: int = Query(100, ge=1, le=1000),
                      offset: int = Query(0, ge=0)):
    require_full_access(user, purpose)
    specs = {
        "lab": ("standard.labevents_usable", "charttime", "labevent_id", "subject_id = ?",
                ["labevent_id", "hadm_id", "specimen_id", "itemid", "charttime", "storetime",
                 "value", "valuenum", "valueuom", "ref_range_lower", "ref_range_upper", "flag"]),
        "chart": ("standard.chartevents_usable", "charttime", "subject_id, charttime, itemid", "subject_id = ?",
                  ["hadm_id", "stay_id", "charttime", "storetime", "itemid", "value", "valuenum", "valueuom", "warning"]),
        "output": ("standard.outputevents_usable", "charttime", "subject_id, charttime, itemid", "subject_id = ?",
                   ["hadm_id", "stay_id", "charttime", "storetime", "itemid", "value", "valueuom"]),
        "diagnosis": ("standard.diagnoses_usable", "subject_id", "hadm_id, seq_num", "subject_id = ?",
                      ["hadm_id", "seq_num", "icd_code", "icd_version"]),
        "ed": ("ed.edstays", "intime", "stay_id", "subject_id = ?",
               ["stay_id", "hadm_id", "intime", "outtime", "gender", "race", "arrival_transport", "disposition"]),
        "ecg": ("knowledge.ecg_record_list", "ecg_time", "study_id", "subject_id = ?",
                ["study_id", "ecg_time", "file_name", "path"]),
        "cxr": ("knowledge.cxr_metadata", "StudyDate", "dicom_id", "subject_id = ?",
                ["dicom_id", "study_id", "ViewPosition", "StudyDate", "StudyTime", "Rows", "Columns"]),
    }
    table, time_col, _order, condition, fields = specs[domain]
    standard_name = table.split(".")[-1]
    clean_layer = table.startswith("standard.")
    if clean_layer and not has_standard_table(standard_name):
        fallback = {
            "lab": "hosp.labevents", "chart": "icu.chartevents",
            "output": "icu.outputevents", "diagnosis": "hosp.diagnoses_icd",
        }
        table = fallback[domain]
        clean_layer = False
    if domain == "diagnosis" and clean_layer:
        fields = [*fields, "icd_title"] if "icd_title" not in fields else fields
    extra = ""
    params: list = [subject_id]
    if itemid is not None and domain in {"lab", "chart", "output"}:
        extra = " AND itemid = ?"
        params.append(itemid)
    order = f"{time_col} DESC NULLS LAST" if domain not in {"diagnosis"} else "hadm_id, seq_num"
    columns, rows = run_query(f"SELECT {', '.join(fields)} FROM {table} WHERE {condition}{extra} ORDER BY {order} LIMIT ? OFFSET ?",
                              params + [limit, offset])
    _, count_rows = run_query(f"SELECT count(*) FROM {table} WHERE {condition}{extra}", params)
    return {"subject_id": subject_id, "domain": domain, "columns": columns, "clean_layer": clean_layer,
            "items": [dict(zip(columns, row)) for row in rows], "total": count_rows[0][0],
            "limit": limit, "offset": offset}


class SearchRequest(BaseModel):
    q: str = Field(min_length=1, max_length=200)
    domain: str = Field(default="icd", pattern="^(icd|cxr_report|ecg)$")
    limit: int = Field(default=20, ge=1, le=100)


@router.post("/knowledge/search")
def knowledge_search(payload: SearchRequest, user: CurrentUser, purpose: str = "research"):
    require_full_access(user, purpose)
    term = f"%{payload.q.strip()}%"
    if payload.domain == "icd":
        sql = """SELECT icd_version, icd_code, long_title FROM hosp.d_icd_diagnoses
                 WHERE long_title ILIKE ? OR CAST(icd_code AS VARCHAR) ILIKE ? LIMIT ?"""
        params = [term, term, payload.limit]
    elif payload.domain == "cxr_report":
        sql = """SELECT subject_id, study_id, report_path, substr(report_text, 1, 1200) AS excerpt
                 FROM knowledge.cxr_reports WHERE report_text ILIKE ? LIMIT ?"""
        params = [term, payload.limit]
    else:
        sql = """SELECT subject_id, study_id, ecg_time,
                        concat_ws(' | ', report_0, report_1, report_2, report_3, report_4) AS report
                 FROM knowledge.ecg_machine_measurements
                 WHERE concat_ws(' ', report_0, report_1, report_2, report_3, report_4,
                       report_5, report_6, report_7, report_8, report_9) ILIKE ? LIMIT ?"""
        params = [term, payload.limit]
    columns, rows = run_query(sql, params)
    return {"domain": payload.domain, "q": payload.q, "items": [dict(zip(columns, row)) for row in rows]}


@router.get("/test-manifests")
def test_manifests(user: CurrentUser, purpose: str = "research"):
    require_full_access(user, purpose)
    try:
        _, rows = run_query("SELECT task, split, count(*) FROM test.episode_index GROUP BY ALL ORDER BY task, split")
    except AppError:
        rows = []
    manifest_path = __import__("pathlib").Path(__file__).resolve().parents[3] / "dataset/full/manifests/knowledge_and_test_manifest.json"
    import json
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    return {"episode_counts": [{"task": a, "split": b, "count": c} for a, b, c in rows],
            "listfiles": manifest.get("test_listfiles", {}), "notes": manifest.get("notes", []),
            "warning": "这些是 benchmark 测试/派生数据，不得当作额外原始患者事实或与全量患者混为一谈。"}
