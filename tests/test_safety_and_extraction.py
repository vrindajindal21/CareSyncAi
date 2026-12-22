import os
import pytest
from datetime import date
from fastapi import status

def test_zero_guessing_and_ambiguity_safety_rules(client):
    # Setup user and patient
    res_reg = client.post("/api/v1/auth/register", json={
        "email": "safety.officer@example.com",
        "password": "password123",
        "full_name": "Safety Officer",
        "role": "CLINICIAN"
    })
    token = res_reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    res_p = client.post("/api/v1/patients", json={"full_name": "Satish Kumar Sharma"}, headers=headers)
    patient_id = res_p.json()["id"]

    sample_pdf_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo_data", "sample_discharge_summary.pdf")
    with open(sample_pdf_path, "rb") as f:
        pdf_bytes = f.read()

    res_upload = client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("sample_discharge_summary.pdf", pdf_bytes, "application/pdf")},
        headers=headers
    )
    assert res_upload.status_code == status.HTTP_202_ACCEPTED

    # Fetch patient timeline
    res_timeline = client.get(f"/api/v1/tasks/patient/{patient_id}?status_filter=ALL", headers=headers)
    assert res_timeline.status_code == status.HTTP_200_OK
    tasks = res_timeline.json()

    # 1. Verify Zero-Guessing Rule on ambiguous Wysolone
    wysolone_task = next((t for t in tasks if "wysolone" in t["title"].lower()), None)
    assert wysolone_task is not None, "Wysolone should be extracted"
    assert wysolone_task["dosage"] is None, "Safety violation: Dosage was guessed when absent from source"
    assert wysolone_task["frequency"] is None, "Safety violation: Frequency was guessed when absent from source"
    assert wysolone_task["verification_status"] == "FLAGGED_AMBIGUOUS"

    # 2. Verify Relative Date Detection on Serum Creatinine
    creatinine_task = next((t for t in tasks if "creatinine" in t["title"].lower()), None)
    assert creatinine_task is not None, "Creatinine test should be extracted"
    assert creatinine_task["is_relative_date"] is True
    assert creatinine_task["due_date"] is None, "Safety violation: Relative date assigned arbitrary calendar date without anchor"

    # 3. Verify Operational Conflict Flag on colliding appointments
    # Diabetes Clinic and Dietician OPD are both on 10-Nov-2026 at 10:00 AM
    conflicted_tasks = [t for t in tasks if t.get("conflict_flag") is not None]
    assert len(conflicted_tasks) > 0, "Conflict detector should identify operational collisions"
    collision_msg = next((t["conflict_flag"] for t in conflicted_tasks if "Scheduling Collision" in t["conflict_flag"]), None)
    assert collision_msg is not None, "Appointment collision on 10-Nov-2026 should be explicitly flagged"

    # 4. Verify Traceability: Every task links to an exact source reference
    for t in tasks:
        assert t["source_reference"] is not None
        assert t["source_reference"]["page_number"] >= 1
        assert len(t["source_reference"]["verbatim_source_text"]) > 0

def test_human_verification_and_completion_workflow(client):
    res_reg = client.post("/api/v1/auth/register", json={
        "email": "verifier@example.com",
        "password": "password123",
        "full_name": "Caregiver Verifier",
        "role": "CAREGIVER"
    })
    token = res_reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    res_p = client.post("/api/v1/patients", json={"full_name": "Verification Patient"}, headers=headers)
    patient_id = res_p.json()["id"]

    sample_pdf_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo_data", "sample_discharge_summary.pdf")
    with open(sample_pdf_path, "rb") as f:
        pdf_bytes = f.read()

    client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("sample_discharge_summary.pdf", pdf_bytes, "application/pdf")},
        headers=headers
    )

    timeline = client.get(f"/api/v1/tasks/patient/{patient_id}?status_filter=ALL", headers=headers).json()
    unverified_task = next(t for t in timeline if t["verification_status"] in ["UNVERIFIED", "FLAGGED_AMBIGUOUS"])
    task_id = unverified_task["id"]

    # 1. Approve task via verification endpoint
    res_approve = client.patch(
        f"/api/v1/tasks/{task_id}/verify",
        json={"action": "APPROVE", "clarification_notes": "Checked with hospital staff"},
        headers=headers
    )
    assert res_approve.status_code == status.HTTP_200_OK
    assert res_approve.json()["verification_status"] == "APPROVED"
    assert len(res_approve.json()["audits"]) > 0

    # 2. Mark task complete
    res_complete = client.post(
        f"/api/v1/tasks/{task_id}/complete",
        json={"completed": True, "notes": "Medication taken on time"},
        headers=headers
    )
    assert res_complete.status_code == status.HTTP_200_OK
    assert res_complete.json()["verification_status"] == "COMPLETED"

    # 3. Export iCalendar
    res_ics = client.get(f"/api/v1/tasks/patient/{patient_id}/export.ics", headers=headers)
    assert res_ics.status_code == status.HTTP_200_OK
    assert "BEGIN:VCALENDAR" in res_ics.text
    assert "END:VCALENDAR" in res_ics.text
