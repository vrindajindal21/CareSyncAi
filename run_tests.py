import sys
import os
import traceback
from fastapi.testclient import TestClient

# Ensure current directory is on sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.main import app
from app.database import Base, engine

def run_all_tests():
    print("=" * 60)
    print("CareSync AI MVP -- Automated Verification Suite")
    print("=" * 60)
    
    # Reset DB
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    
    client = TestClient(app)
    passed = 0
    failed = 0

    def test(name, func):
        nonlocal passed, failed
        print(f"\n[RUNNING] {name}...", end=" ", flush=True)
        try:
            func()
            print("PASSED [OK]")
            passed += 1
        except Exception as e:
            print("FAILED [FAIL]")
            traceback.print_exc()
            failed += 1

    # Test 1: User Registration
    def t_registration():
        res = client.post("/api/v1/auth/register", json={
            "email": "caregiver.rajesh@example.com",
            "password": "password123",
            "full_name": "Rajesh Sharma",
            "role": "CAREGIVER"
        })
        assert res.status_code == 201, f"Expected 201, got {res.status_code}: {res.text}"
        data = res.json()
        assert "access_token" in data
        assert data["user"]["email"] == "caregiver.rajesh@example.com"
    test("User Registration & JWT Generation", t_registration)

    # Test 2: User Login
    token = None
    def t_login():
        nonlocal token
        res = client.post("/api/v1/auth/login", json={
            "email": "caregiver.rajesh@example.com",
            "password": "password123"
        })
        assert res.status_code == 200, f"Expected 200, got {res.status_code}: {res.text}"
        token = res.json()["access_token"]
        assert token is not None
    test("User Login & Token Verification", t_login)

    headers = {"Authorization": f"Bearer {token}"}

    # Test 3: Patient Profile Creation
    patient_id = None
    def t_patient_creation():
        nonlocal patient_id
        res = client.post("/api/v1/patients", json={
            "full_name": "Satish Kumar Sharma",
            "date_of_birth": "1958-08-15",
            "primary_diagnosis": "Type 2 Diabetes, Heart Failure",
            "emergency_contact_phone": "+91 98765 43210"
        }, headers=headers)
        assert res.status_code == 201, f"Expected 201, got {res.status_code}: {res.text}"
        patient_id = res.json()["id"]
        assert patient_id is not None
    test("Patient Profile Creation & Caregiver Link", t_patient_creation)

    # Test 4: RBAC & Cross-Patient Boundary
    def t_rbac():
        # Register a second unrelated caregiver
        res_other = client.post("/api/v1/auth/register", json={
            "email": "unrelated.caregiver@example.com",
            "password": "password123",
            "full_name": "Unrelated Caregiver",
            "role": "CAREGIVER"
        })
        other_token = res_other.json()["access_token"]
        other_headers = {"Authorization": f"Bearer {other_token}"}

        # Attempt to access patient_id -> MUST return 403 Forbidden
        res_unauth = client.get(f"/api/v1/tasks/patient/{patient_id}", headers=other_headers)
        assert res_unauth.status_code == 403, f"Expected 403 Forbidden, got {res_unauth.status_code}"
    test("RBAC & Cross-Patient Security Boundary", t_rbac)

    # Test 5: Document Validation (Bad extension & empty file)
    def t_doc_validation():
        res_bad = client.post(
            "/api/v1/documents/upload",
            data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
            files={"file": ("virus.exe", b"malicious", "application/octet-stream")},
            headers=headers
        )
        assert res_bad.status_code == 400, "Bad extension must be rejected"

        res_empty = client.post(
            "/api/v1/documents/upload",
            data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
            files={"file": ("empty.pdf", b"", "application/pdf")},
            headers=headers
        )
        assert res_empty.status_code == 400, "Empty file must be rejected"
    test("File Validation (Bad extension, zero bytes)", t_doc_validation)

    # Test 6: PDF Ingestion & Traceable Extraction
    doc_id = None
    def t_pdf_ingestion():
        nonlocal doc_id
        sample_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_data", "sample_discharge_summary.pdf")
        assert os.path.exists(sample_path), f"Sample PDF not found at {sample_path}"
        with open(sample_path, "rb") as f:
            pdf_bytes = f.read()

        res = client.post(
            "/api/v1/documents/upload",
            data={"patient_id": patient_id, "document_type": "DISCHARGE_SUMMARY"},
            files={"file": ("sample_discharge_summary.pdf", pdf_bytes, "application/pdf")},
            headers=headers
        )
        assert res.status_code == 202, f"Expected 202, got {res.status_code}: {res.text}"
        data = res.json()
        assert data["processing_status"] == "PARSED"
        assert data["entities_count"] > 0
        doc_id = data["id"]
    test("Medical PDF Ingestion & Entity Extraction", t_pdf_ingestion)

    # Test 7: Side-by-Side Renders Generation
    def t_renders():
        res = client.get(f"/api/v1/documents/{doc_id}/renders", headers=headers)
        assert res.status_code == 200
        renders = res.json()
        assert len(renders["pages"]) >= 1, "At least 1 rendered PNG page must be generated"
    test("Document Page Rendering for Split-Screen Viewer", t_renders)

    # Test 8: Zero-Guessing Rule & Ambiguity Flagging
    tasks = []
    def t_zero_guessing():
        nonlocal tasks
        res = client.get(f"/api/v1/tasks/patient/{patient_id}?status_filter=ALL", headers=headers)
        assert res.status_code == 200
        tasks = res.json()
        assert len(tasks) > 0, "Tasks should be generated"

        # Check ambiguous Wysolone: dosage and frequency must be null
        wysolone = next((t for t in tasks if "wysolone" in t["title"].lower()), None)
        assert wysolone is not None, "Wysolone should be parsed"
        assert wysolone["dosage"] is None, "Safety Violation: dosage was fabricated"
        assert wysolone["frequency"] is None, "Safety Violation: frequency was fabricated"
        assert wysolone["verification_status"] == "FLAGGED_AMBIGUOUS"
    test("Zero-Guessing Rule (Missing dosage/frequency marked null & ambiguous)", t_zero_guessing)

    # Test 9: Unanchored Relative Dates Detection
    def t_relative_dates():
        creatinine = next((t for t in tasks if "creatinine" in t["title"].lower()), None)
        assert creatinine is not None, "Creatinine test should be parsed"
        assert creatinine["is_relative_date"] is True, "Relative date should be identified"
        assert creatinine["due_date"] is None, "Due date must not be guessed without anchor"
    test("Relative Date Detection ('in 2 weeks' marked unanchored)", t_relative_dates)

    # Test 10: Operational Conflict Detection
    def t_conflicts():
        conflicted = [t for t in tasks if t.get("conflict_flag")]
        assert len(conflicted) > 0, "Operational conflict detector should flag collisions"
        has_collision = any("Scheduling Collision" in t["conflict_flag"] for t in conflicted)
        assert has_collision, "Colliding appointments on 10-Nov-2026 must be flagged"
    test("Operational Conflict Detection (Appointment Collisions)", t_conflicts)

    # Test 11: 100% Source Reference Traceability
    def t_traceability():
        for t in tasks:
            assert t["source_reference"] is not None, f"Task {t['title']} has no source reference"
            assert t["source_reference"]["page_number"] >= 1
            assert len(t["source_reference"]["verbatim_source_text"]) > 0
    test("100% Source Reference Traceability (Page & Verbatim Text)", t_traceability)

    # Test 12: Human Verification Workflow (Approve Task)
    target_task_id = None
    def t_verify_task():
        nonlocal target_task_id
        target = next(t for t in tasks if t["verification_status"] in ["UNVERIFIED", "FLAGGED_AMBIGUOUS"])
        target_task_id = target["id"]

        res = client.patch(
            f"/api/v1/tasks/{target_task_id}/verify",
            json={"action": "APPROVE", "clarification_notes": "Reviewed against discharge summary page 2"},
            headers=headers
        )
        assert res.status_code == 200
        data = res.json()
        assert data["verification_status"] == "APPROVED"
        assert any("Reviewed against discharge summary" in a["notes"] for a in data["audits"])
    test("Human Verification Gate (Draft -> Approved + Audit Log)", t_verify_task)

    # Test 13: Task Completion & Audit Trail
    def t_complete_task():
        res = client.post(
            f"/api/v1/tasks/{target_task_id}/complete",
            json={"completed": True, "notes": "Administered 1 tab before breakfast"},
            headers=headers
        )
        assert res.status_code == 200
        data = res.json()
        assert data["verification_status"] == "COMPLETED"
    test("Task Completion Logging & Immutable Audit Trail", t_complete_task)

    # Test 14: iCalendar (.ics) Export
    def t_ics_export():
        res = client.get(f"/api/v1/tasks/patient/{patient_id}/export.ics", headers=headers)
        assert res.status_code == 200
        assert "BEGIN:VCALENDAR" in res.text
        assert "END:VCALENDAR" in res.text
    test("iCalendar (.ics) RFC 5545 Export for Approved Tasks", t_ics_export)

    print("\n" + "=" * 60)
    print(f"TEST SUMMARY: {passed} PASSED, {failed} FAILED (TOTAL: {passed + failed})")
    print("=" * 60)

    if failed > 0:
        sys.exit(1)

if __name__ == "__main__":
    run_all_tests()
