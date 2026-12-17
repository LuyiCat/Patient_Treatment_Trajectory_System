from __future__ import annotations


def test_timeline_cursor_pagination_and_tamper_detection(client, headers):
    params = {"start": "2026-03-01T00:00:00", "end": "2026-03-12T00:00:00", "limit": 5}
    seen = []
    cursor = None
    pages = 0
    while True:
        query = {**params}
        if cursor:
            query["cursor"] = cursor
        response = client.get("/api/v1/patients/P-SYNTH-0001/timeline", params=query, headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        ids = [event["event_id"] for event in body["events"]]
        assert len(ids) == len(set(ids))
        seen.extend(ids)
        pages += 1
        cursor = body["next_cursor"]
        if not cursor:
            break
        assert pages < 20
    assert len(seen) == 19
    assert len(seen) == len(set(seen))
    tampered = client.get("/api/v1/patients/P-SYNTH-0001/timeline",
                          params={**params, "cursor": cursor or "invalid.token"}, headers=headers)
    assert tampered.status_code == 400


def test_labs_graph_and_evidence(client, headers):
    labs = client.get("/api/v1/patients/P-SYNTH-0001/labs",
                      params={"concept_ids": "LOINC:2160-0"}, headers=headers)
    assert labs.status_code == 200, labs.text
    series = labs.json()["series"][0]
    assert len(series["points"]) == 4
    assert abs(series["points"][0]["value"] - 88.4) < 0.01
    graph = client.get("/api/v1/patients/P-SYNTH-0001/graph", headers=headers)
    assert graph.status_code == 200
    assert graph.json()["meta"]["node_count"] > 10
    evidence_id = series["points"][0]["evidence_ref"]
    evidence = client.get(f"/api/v1/evidence/{evidence_id}", headers=headers)
    assert evidence.status_code == 200
    assert "肌酐" in evidence.json()["excerpt"]


def test_optimistic_review_and_permissions(client, headers):
    researcher = client.post("/api/v1/auth/login", json={"username": "researcher", "password": "research123"}).json()
    research_headers = {"Authorization": f"Bearer {researcher['access_token']}", "X-Purpose": "research"}
    forbidden = client.post("/api/v1/claims/CLAIM-CR-RISE/reviews", headers=research_headers,
                            json={"action": "approve", "expected_version": 1})
    assert forbidden.status_code == 403
    response = client.post("/api/v1/claims/CLAIM-CR-RISE/reviews", headers=headers,
                           json={"action": "approve", "expected_version": 1, "reason": "核对原始数值"})
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2
    stale = client.post("/api/v1/claims/CLAIM-CR-RISE/reviews", headers=headers,
                        json={"action": "reject", "expected_version": 1})
    assert stale.status_code == 409
    reason_required = client.post("/api/v1/claims/CLAIM-CKD/reviews", headers=headers,
                                  json={"action": "request_change", "expected_version": 1})
    assert reason_required.status_code == 422
