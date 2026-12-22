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

def test_edit_approved_task_extraction_accuracy_and_assistant(client):
    res_reg = client.post("/api/v1/auth/register", json={
        "email": "editor.tester@example.com",
        "password": "password123",
        "full_name": "Editor Tester",
        "role": "CAREGIVER"
    })
    headers = {"Authorization": f"Bearer {res_reg.json()['access_token']}"}
    patient_id = client.post("/api/v1/patients", json={"full_name": "Editor Patient"}, headers=headers).json()["id"]

    sample_pdf_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo_data", "sample_discharge_summary.pdf")
    with open(sample_pdf_path, "rb") as f:
        client.post(
            "/api/v1/documents/upload",
            data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
            files={"file": ("sample_discharge_summary.pdf", f.read(), "application/pdf")},
            headers=headers
        )

    tasks = client.get(f"/api/v1/tasks/patient/{patient_id}?status_filter=ALL", headers=headers).json()

    # Section headings and misclassifications must be fixed
    titles_lower = [t["title"].lower() for t in tasks]
    assert not any("investigations & laboratory follow-up" in tl for tl in titles_lower)
    assert not any("follow-up clinic appointments" in tl for tl in titles_lower)
    salt_task = next(t for t in tasks if "salt restriction" in t["title"].lower() or "low-sodium" in t["title"].lower())
    assert salt_task["task_type"] == "GENERAL"
    emergency_task = next(t for t in tasks if "emergency" in t["title"].lower())
    assert emergency_task["task_type"] == "GENERAL"

    # Approve Wysolone, then edit its dosage/frequency while keeping APPROVED status
    wysolone = next(t for t in tasks if "wysolone" in t["title"].lower())
    res_app = client.patch(f"/api/v1/tasks/{wysolone['id']}/verify", json={"action": "APPROVE"}, headers=headers)
    assert res_app.json()["verification_status"] == "APPROVED"

    res_edit = client.patch(
        f"/api/v1/tasks/{wysolone['id']}",
        json={
            "title": "Tab Wysolone 10mg",
            "dosage": "10mg",
            "frequency": "Once Daily (OD)",
            "duration": "7 days",
            "notes": "Confirmed with Dr. Mehta"
        },
        headers=headers
    )
    assert res_edit.status_code == status.HTTP_200_OK
    edited = res_edit.json()
    assert edited["verification_status"] == "APPROVED"
    assert edited["title"] == "Tab Wysolone 10mg"
    assert edited["dosage"] == "10mg"
    assert edited["frequency"] == "Once Daily (OD)"
    assert any(a["action"] == "EDITED" for a in edited["audits"])

    # Edit relative-date task to a concrete date -> clears relative flag and unanchored conflict
    creat = next(t for t in tasks if "creatinine" in t["title"].lower())
    res_creat = client.patch(
        f"/api/v1/tasks/{creat['id']}",
        json={"due_date": "2026-11-08"},
        headers=headers
    )
    assert res_creat.status_code == status.HTTP_200_OK
    assert res_creat.json()["due_date"] == "2026-11-08"
    assert res_creat.json()["is_relative_date"] is False
    assert res_creat.json()["conflict_flag"] is None

    # Reject one colliding appointment -> collision clears on the remaining one
    dietician = next(t for t in tasks if "dietician" in t["title"].lower())
    diabetes = next(t for t in tasks if "diabetes clinic" in t["title"].lower())
    client.patch(f"/api/v1/tasks/{dietician['id']}/verify", json={"action": "REJECT"}, headers=headers)
    refreshed = client.get(f"/api/v1/tasks/patient/{patient_id}?status_filter=ALL", headers=headers).json()
    diabetes_after = next(t for t in refreshed if t["id"] == diabetes["id"])
    assert diabetes_after["conflict_flag"] is None

    # Complete Pantocid and verify AI assistant labels it Completed and hides rejected Dietician
    pantocid = next(t for t in tasks if "pantocid" in t["title"].lower())
    client.post(f"/api/v1/tasks/{pantocid['id']}/complete", json={"completed": True}, headers=headers)

    med_reply = client.post(
        "/api/v1/assistant/chat",
        json={"patient_id": patient_id, "message": "What meds do I take?"},
        headers=headers
    ).json()["reply"]
    assert "Tab Wysolone 10mg" in med_reply
    assert "✓ Completed" in med_reply

    appt_reply = client.post(
        "/api/v1/assistant/chat",
        json={"patient_id": patient_id, "message": "When is my next doctor visit?"},
        headers=headers
    ).json()["reply"]
    assert "Dietician" not in appt_reply

    rem_reply = client.post(
        "/api/v1/assistant/chat",
        json={"patient_id": patient_id, "message": "Set my reminder for tomorrow"},
        headers=headers
    ).json()["reply"]
    assert "Reminders for Editor Patient" in rem_reply
