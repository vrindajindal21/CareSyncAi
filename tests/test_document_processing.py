import os
import pytest
from fastapi import status

def test_document_validation_and_upload(client):
    # Register user & create patient
    res_reg = client.post("/api/v1/auth/register", json={
        "email": "doc.tester@example.com",
        "password": "password123",
        "full_name": "Doc Tester",
        "role": "CAREGIVER"
    })
    token = res_reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    res_p = client.post("/api/v1/patients", json={"full_name": "Doc Patient"}, headers=headers)
    patient_id = res_p.json()["id"]

    # 1. Reject unsupported file format (.exe)
    res_bad_ext = client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("malicious.exe", b"binarycontent", "application/octet-stream")},
        headers=headers
    )
    assert res_bad_ext.status_code == status.HTTP_400_BAD_REQUEST
    assert "Unsupported file format" in res_bad_ext.json()["detail"]

    # 2. Reject empty file (0 bytes)
    res_empty = client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("empty.pdf", b"", "application/pdf")},
        headers=headers
    )
    assert res_empty.status_code == status.HTTP_400_BAD_REQUEST
    assert "empty" in res_empty.json()["detail"].lower()

    # 3. Successful real PDF upload using sample_discharge_summary.pdf
    sample_pdf_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo_data", "sample_discharge_summary.pdf")
    assert os.path.exists(sample_pdf_path), "Sample PDF should exist"

    with open(sample_pdf_path, "rb") as f:
        pdf_bytes = f.read()

    res_upload = client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("sample_discharge_summary.pdf", pdf_bytes, "application/pdf")},
        headers=headers
    )
    assert res_upload.status_code == status.HTTP_202_ACCEPTED
    doc_data = res_upload.json()
    assert doc_data["processing_status"] == "PARSED"
    assert doc_data["entities_count"] > 0
    doc_id = doc_data["id"]

    # 4. Check renders endpoint returns rendered page image
    res_renders = client.get(f"/api/v1/documents/{doc_id}/renders", headers=headers)
    assert res_renders.status_code == status.HTTP_200_OK
    assert len(res_renders.json()["pages"]) >= 1

    # 5. Check extracted entities with source references
    res_entities = client.get(f"/api/v1/documents/{doc_id}/entities", headers=headers)
    assert res_entities.status_code == status.HTTP_200_OK
    entities = res_entities.json()
    assert len(entities) > 0
    # Every entity must have a source reference
    for ent in entities:
        assert ent["source_reference"] is not None
        assert ent["source_reference"]["page_number"] >= 1
        assert len(ent["source_reference"]["verbatim_source_text"]) > 0
