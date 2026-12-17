from __future__ import annotations

from conftest import login


def test_health_and_authentication(client):
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/patients").status_code == 401
    bad = client.post("/api/v1/auth/login", json={"username": "clinician", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "INVALID_CREDENTIALS"
    headers = login(client)
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["username"] == "clinician"
    assert me.json()["user"]["username"] == "clinician"


def test_patient_scope_hides_unauthorized_resource(client, headers, limited_headers):
    patients = client.get("/api/v1/patients", headers=headers)
    assert patients.status_code == 200
    assert patients.json()["total"] == 4
    hidden = client.get("/api/v1/patients/P-SYNTH-0001", headers=limited_headers)
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "RESOURCE_HIDDEN"
    visible = client.get("/api/v1/patients/P-SYNTH-0002", headers=limited_headers)
    assert visible.status_code == 200
    forbidden_purpose = client.get("/api/v1/patients", headers={**headers, "X-Purpose": "research"})
    assert forbidden_purpose.status_code == 403
    researcher = login(client, "researcher", "research123")
    research_headers = {**researcher, "X-Purpose": "research"}
    assert client.get("/api/v1/patients", headers=research_headers).status_code == 200
    assert client.get("/api/v1/dashboard", headers=research_headers).status_code == 200
    assert client.get("/api/v1/patients", headers=researcher).status_code == 403


def test_dashboard_and_patient_detail(client, headers):
    response = client.get("/api/v1/dashboard", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stats"]["patient_count"] == 4
    assert body["stats"]["evidence_count"] > 20
    assert body["dataset"]["synthetic_patients"] == 4
    detail = client.get("/api/v1/patients/P-SYNTH-0001", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["patient"]["encounter_count"] == 1
