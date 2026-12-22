import pytest
from fastapi import status

def test_user_registration_and_login(client):
    # 1. Register a new caregiver
    reg_payload = {
        "email": "test.caregiver@example.com",
        "password": "strongPassword123",
        "full_name": "Test Caregiver",
        "role": "CAREGIVER"
    }
    res = client.post("/api/v1/auth/register", json=reg_payload)
    assert res.status_code == status.HTTP_201_CREATED
    data = res.json()
    assert "access_token" in data
    assert data["user"]["email"] == "test.caregiver@example.com"
    token = data["access_token"]

    # 2. Prevent duplicate registration
    res_dup = client.post("/api/v1/auth/register", json=reg_payload)
    assert res_dup.status_code == status.HTTP_400_BAD_REQUEST

    # 3. Login
    login_payload = {
        "email": "test.caregiver@example.com",
        "password": "strongPassword123"
    }
    res_login = client.post("/api/v1/auth/login", json=login_payload)
    assert res_login.status_code == status.HTTP_200_OK
    assert "access_token" in res_login.json()

    # 4. Check profile with token
    res_me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res_me.status_code == status.HTTP_200_OK
    assert res_me.json()["full_name"] == "Test Caregiver"

def test_rbac_and_cross_patient_unauthorized_access(client):
    # Register User A (Caregiver A)
    res_a = client.post("/api/v1/auth/register", json={
        "email": "caregiver.a@example.com",
        "password": "password123",
        "full_name": "Caregiver A",
        "role": "CAREGIVER"
    })
    token_a = res_a.json()["access_token"]

    # Caregiver A creates Patient A
    res_p_a = client.post("/api/v1/patients", json={
        "full_name": "Patient Alpha",
        "date_of_birth": "1950-01-01"
    }, headers={"Authorization": f"Bearer {token_a}"})
    assert res_p_a.status_code == status.HTTP_201_CREATED
    patient_a_id = res_p_a.json()["id"]

    # Register User B (Caregiver B)
    res_b = client.post("/api/v1/auth/register", json={
        "email": "caregiver.b@example.com",
        "password": "password123",
        "full_name": "Caregiver B",
        "role": "CAREGIVER"
    })
    token_b = res_b.json()["access_token"]

    # Caregiver B attempts to view Patient A's timeline -> MUST BE 403 FORBIDDEN
    res_unauth = client.get(
        f"/api/v1/tasks/patient/{patient_a_id}",
        headers={"Authorization": f"Bearer {token_b}"}
    )
    assert res_unauth.status_code == status.HTTP_403_FORBIDDEN
    assert "Access forbidden" in res_unauth.json()["detail"]

    # Now Caregiver A explicitly invites Caregiver B with VIEW_ONLY
    res_invite = client.post(
        f"/api/v1/patients/{patient_a_id}/caregivers",
        json={
            "patient_id": patient_a_id,
            "caregiver_email": "caregiver.b@example.com",
            "permission_level": "VIEW_ONLY"
        },
        headers={"Authorization": f"Bearer {token_a}"}
    )
    assert res_invite.status_code == status.HTTP_201_CREATED

    # Now Caregiver B can VIEW Patient A's timeline -> 200 OK
    res_auth = client.get(
        f"/api/v1/tasks/patient/{patient_a_id}",
        headers={"Authorization": f"Bearer {token_b}"}
    )
    assert res_auth.status_code == status.HTTP_200_OK

    # But Caregiver B cannot perform EDIT_APPROVE actions (e.g. upload document) -> 403 FORBIDDEN
    res_upload_unauth = client.post(
        "/api/v1/documents/upload",
        data={"patient_id": patient_a_id, "document_type": "DISCHARGE_SUMMARY"},
        files={"file": ("test.pdf", b"%PDF-1.4 mock", "application/pdf")},
        headers={"Authorization": f"Bearer {token_b}"}
    )
    assert res_upload_unauth.status_code == status.HTTP_403_FORBIDDEN
