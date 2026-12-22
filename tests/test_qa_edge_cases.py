import os
import sys
import pytest

from app.main import app
from app.models.models import MedicalDocument, CareTimelineTask

def test_corrupted_pdf_handling(client):
    """Test how the system handles a file with .pdf extension containing random garbage bytes."""
    res_reg = client.post("/api/v1/auth/register", json={
        "email": "corrupt.tester@example.com",
        "password": "password123",
        "full_name": "Corrupt Tester",
        "role": "CAREGIVER"
    })
    token = res_reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    
    res_p = client.post("/api/v1/patients", json={"full_name": "Corrupt Patient"}, headers=headers)
    patient_id = res_p.json()["id"]

    garbage_bytes = b"NOT_A_REAL_PDF_HEADER_JUST_GARBAGE_BYTES_1234567890" * 100
    res_upload = client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("corrupt_file.pdf", garbage_bytes, "application/pdf")},
        headers=headers
    )
    assert res_upload.status_code == 202
    data = res_upload.json()
    assert data["processing_status"] == "FAILED"
    assert data["error_message"] is not None
    assert "Failed to parse PDF" in data["error_message"]

def test_large_file_size_rejection(client):
    """Test rejection of files exceeding the 10 MB limit."""
    res_reg = client.post("/api/v1/auth/register", json={
        "email": "large.tester@example.com",
        "password": "password123",
        "full_name": "Large Tester",
        "role": "CAREGIVER"
    })
    token = res_reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    res_p = client.post("/api/v1/patients", json={"full_name": "Large Patient"}, headers=headers)
    patient_id = res_p.json()["id"]

    large_bytes = b"A" * (11 * 1024 * 1024)
    res_large = client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("large_scan.pdf", large_bytes, "application/pdf")},
        headers=headers
    )
    assert res_large.status_code == 400
    assert "exceeds maximum allowed limit" in res_large.json()["detail"]

def test_tampered_and_expired_jwt(client):
    """Test that malformed or tampered JWT returns 401."""
    res = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer fake.tampered.jwt.signature"})
    assert res.status_code == 401
    assert "Could not validate credentials" in res.json()["detail"]

def test_prevent_self_caregiver_invitation(client):
    """Test that a user cannot invite their own email as their caregiver."""
    res_reg = client.post("/api/v1/auth/register", json={
        "email": "self.inviter@example.com",
        "password": "password123",
        "full_name": "Self Inviter",
        "role": "CAREGIVER"
    })
    token = res_reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    res_p = client.post("/api/v1/patients", json={"full_name": "Self Patient"}, headers=headers)
    patient_id = res_p.json()["id"]

    res_invite = client.post(
        f"/api/v1/patients/{patient_id}/caregivers",
        json={
            "patient_id": patient_id,
            "caregiver_email": "self.inviter@example.com",
            "permission_level": "EDIT_APPROVE"
        },
        headers=headers
    )
    assert res_invite.status_code == 400
    assert "Cannot invite yourself" in res_invite.json()["detail"]

def test_document_deletion_cascades_unverified_tasks(client):
    """Test that deleting a document purges unverified draft tasks originating from it."""
    res_reg = client.post("/api/v1/auth/register", json={
        "email": "cascade.tester@example.com",
        "password": "password123",
        "full_name": "Cascade Tester",
        "role": "CAREGIVER"
    })
    token = res_reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    res_p = client.post("/api/v1/patients", json={"full_name": "Cascade Patient"}, headers=headers)
    patient_id = res_p.json()["id"]

    sample_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo_data", "sample_discharge_summary.pdf")
    with open(sample_path, "rb") as f:
        pdf_bytes = f.read()

    res_upload = client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("to_delete.pdf", pdf_bytes, "application/pdf")},
        headers=headers
    )
    doc_id = res_upload.json()["id"]

    tasks_before = client.get(f"/api/v1/tasks/patient/{patient_id}?status_filter=UNVERIFIED", headers=headers).json()
    assert len(tasks_before) > 0

    res_del = client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
    assert res_del.status_code == 200

    tasks_after = client.get(f"/api/v1/tasks/patient/{patient_id}?status_filter=UNVERIFIED", headers=headers).json()
    assert len(tasks_after) == 0

def test_ai_assistant_chat_and_report_summary(client):
    """Test that the AI Assistant accurately answers medication, test, and summary queries."""
    res_reg = client.post("/api/v1/auth/register", json={
        "email": "assistant.user@example.com",
        "password": "password123",
        "full_name": "Assistant User",
        "role": "PATIENT"
    })
    token = res_reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    res_p = client.post("/api/v1/patients", json={
        "full_name": "Satish Kumar Sharma",
        "primary_diagnosis": "Type 2 Diabetes, Heart Failure"
    }, headers=headers)
    patient_id = res_p.json()["id"]

    # Upload real sample PDF
    sample_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo_data", "sample_discharge_summary.pdf")
    with open(sample_path, "rb") as f:
        pdf_bytes = f.read()

    client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("discharge_note.pdf", pdf_bytes, "application/pdf")},
        headers=headers
    )

    # 1. Ask about medicines
    res_chat_meds = client.post("/api/v1/assistant/chat", json={
        "patient_id": patient_id,
        "message": "What medications do I take?"
    }, headers=headers)
    assert res_chat_meds.status_code == 200
    med_reply = res_chat_meds.json()["reply"]
    assert "medication schedule" in med_reply.lower()

    # 2. Ask about doctor appointments
    res_chat_appts = client.post("/api/v1/assistant/chat", json={
        "patient_id": patient_id,
        "message": "When is my next doctor appointment?"
    }, headers=headers)
    assert res_chat_appts.status_code == 200
    assert "upcoming doctor visits" in res_chat_appts.json()["reply"].lower()

    # 3. Fetch structured report summary
    res_summary = client.get(f"/api/v1/assistant/report-summary/{patient_id}", headers=headers)
    assert res_summary.status_code == 200
    summary_data = res_summary.json()
    assert summary_data["active_medications_count"] > 0
    assert summary_data["pending_tests_count"] > 0
    assert summary_data["upcoming_appointments_count"] > 0
    assert summary_data["total_documents"] == 1
