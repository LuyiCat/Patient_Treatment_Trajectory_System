from __future__ import annotations

import time


def test_cohort_attrition_conservation(client, headers):
    payload = {"name": "老年感染队列", "rules": [
        {"field": "age_min", "value": 65},
        {"field": "diagnosis", "value": "感染"},
    ]}
    response = client.post("/api/v1/cohorts/evaluate", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["steps"][0]["input_count"] == 4
    for previous, current in zip(body["steps"], body["steps"][1:]):
        assert previous["remaining_count"] == current["input_count"]
        assert current["input_count"] - current["excluded_count"] == current["remaining_count"]
    assert body["patient_count"] == body["steps"][-1]["remaining_count"]
    assert any(member["patient_id"] == "P-SYNTH-0001" for member in body["members"])
    snapshot = client.get(f"/api/v1/cohorts/{body['snapshot_id']}", headers=headers)
    assert snapshot.status_code == 200


def wait_task(client, headers, task_id):
    for _ in range(50):
        response = client.get(f"/api/v1/nlq/tasks/{task_id}", headers=headers)
        assert response.status_code == 200
        body = response.json()
        if body["status"] in {"succeeded", "failed", "clarification_required"}:
            return body
        time.sleep(0.05)
    raise AssertionError("task did not finish")


def test_nlq_patient_trend_and_clarification(client, headers):
    response = client.post("/api/v1/nlq/tasks", headers=headers, json={
        "question": "P-SYNTH-0001 入院后 7 天肌酐趋势如何？", "purpose": "clinical_care",
    })
    assert response.status_code == 202, response.text
    task = wait_task(client, headers, response.json()["task_id"])
    assert task["status"] == "succeeded", task
    assert task["plan"]["intent"] == "lab_trend_after_index"
    assert task["result"]["stats"]["count"] >= 2
    assert task["result"]["evidence_ids"]
    clarify = client.post("/api/v1/nlq/tasks", headers=headers, json={
        "question": "查看肌酐趋势", "purpose": "clinical_care",
    })
    task = wait_task(client, headers, clarify.json()["task_id"])
    assert task["status"] == "clarification_required"
    assert len(task["clarification"]["options"]) == 4


def test_nlq_cohort_count_and_csv_export(client, headers):
    response = client.post("/api/v1/nlq/tasks", headers=headers, json={
        "question": "肌酐异常的患者有多少人？", "purpose": "clinical_care",
    })
    task = wait_task(client, headers, response.json()["task_id"])
    assert task["status"] == "succeeded", task
    assert task["plan"]["intent"] == "cohort_count"
    assert task["result"]["stats"]["patient_count"] >= 1
    export = client.post("/api/v1/exports", headers=headers, json={
        "export_type": "timeline", "patient_id": "P-SYNTH-0001", "purpose": "clinical_care",
    })
    assert export.status_code == 200, export.text
    export_id = export.json()["export_id"]
    download = client.get(f"/api/v1/exports/{export_id}/download", headers=headers)
    assert download.status_code == 200
    assert "text/csv" in download.headers["content-type"]
    assert "event_id" in download.content.decode("utf-8-sig")
    audits = client.get("/api/v1/audit", headers=headers)
    assert audits.status_code == 200
    assert audits.json()["total"] > 0
