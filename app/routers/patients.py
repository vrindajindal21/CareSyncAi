import os
import shutil
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.models import (
    User, PatientProfile, CaregiverRelationship, MedicalDocument,
    RelationshipStatus, PermissionLevel, UserRole
)
from app.schemas.schemas import (
    PatientCreate, PatientOut, CaregiverInvite, CaregiverOut
)
from app.services.auth_service import get_current_user, check_patient_access

router = APIRouter(prefix="/patients", tags=["Patients & Caregivers"])

@router.get("", response_model=List[PatientOut])
def list_authorized_patients(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Returns all patient profiles that the current user has authorization to access:
    - Own profile
    - Profiles where user is an ACTIVE caregiver
    - All profiles if user is CLINICIAN or ADMIN
    """
    if current_user.role in [UserRole.CLINICIAN.value, UserRole.ADMIN.value]:
        return db.query(PatientProfile).all()

    # User's own profile
    patients = []
    own_profile = db.query(PatientProfile).filter(PatientProfile.user_id == current_user.id).first()
    if own_profile:
        patients.append(own_profile)

    # Caregiver links
    links = db.query(CaregiverRelationship).filter(
        CaregiverRelationship.caregiver_user_id == current_user.id,
        CaregiverRelationship.status == RelationshipStatus.ACTIVE.value
    ).all()

    for link in links:
        p = db.query(PatientProfile).filter(PatientProfile.id == link.patient_id).first()
        if p and p not in patients:
            patients.append(p)

    return patients

@router.post("", response_model=PatientOut, status_code=status.HTTP_201_CREATED)
def create_patient_profile(
    patient_in: PatientCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Creates a new patient profile.
    If the current user is a CAREGIVER, they become an active EDIT_APPROVE caregiver for this patient.
    """
    # If the user is a PATIENT and already has a profile linked to their user_id, update it
    if current_user.role == UserRole.PATIENT.value:
        existing_profile = db.query(PatientProfile).filter(PatientProfile.user_id == current_user.id).first()
        if existing_profile:
            existing_profile.full_name = patient_in.full_name
            if patient_in.date_of_birth:
                existing_profile.date_of_birth = patient_in.date_of_birth
            if patient_in.primary_diagnosis:
                existing_profile.primary_diagnosis = patient_in.primary_diagnosis
            if patient_in.emergency_contact_phone:
                existing_profile.emergency_contact_phone = patient_in.emergency_contact_phone
            db.commit()
            db.refresh(existing_profile)
            return existing_profile

    profile = PatientProfile(
        user_id=current_user.id if current_user.role == UserRole.PATIENT.value else None,
        full_name=patient_in.full_name,
        date_of_birth=patient_in.date_of_birth,
        primary_diagnosis=patient_in.primary_diagnosis,
        emergency_contact_phone=patient_in.emergency_contact_phone
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)

    # If created by caregiver, create caregiver relationship
    if current_user.role == UserRole.CAREGIVER.value or profile.user_id != current_user.id:
        rel = CaregiverRelationship(
            patient_id=profile.id,
            caregiver_user_id=current_user.id,
            permission_level=PermissionLevel.EDIT_APPROVE.value,
            status=RelationshipStatus.ACTIVE.value
        )
        db.add(rel)
        db.commit()

    return profile

@router.get("/{patient_id}", response_model=PatientOut)
def get_patient(
    patient_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return check_patient_access(patient_id, current_user, db, required_permission="VIEW_ONLY")

@router.get("/{patient_id}/caregivers", response_model=List[CaregiverOut])
def get_patient_caregivers(
    patient_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    check_patient_access(patient_id, current_user, db, required_permission="VIEW_ONLY")
    links = db.query(CaregiverRelationship).filter(CaregiverRelationship.patient_id == patient_id).all()
    results = []
    for l in links:
        caregiver_user = db.query(User).filter(User.id == l.caregiver_user_id).first()
        results.append(CaregiverOut(
            id=l.id,
            patient_id=l.patient_id,
            caregiver_user_id=l.caregiver_user_id,
            caregiver_email=caregiver_user.email if caregiver_user else None,
            caregiver_name=caregiver_user.full_name if caregiver_user else None,
            permission_level=l.permission_level,
            status=l.status,
            created_at=l.created_at
        ))
    return results

@router.post("/{patient_id}/caregivers", response_model=CaregiverOut, status_code=status.HTTP_201_CREATED)
def invite_caregiver(
    patient_id: str,
    invite_in: CaregiverInvite,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Requires EDIT_APPROVE access on patient
    check_patient_access(patient_id, current_user, db, required_permission="EDIT_APPROVE")

    target_user = db.query(User).filter(User.email == invite_in.caregiver_email).first()
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No registered CareSync user found with email '{invite_in.caregiver_email}'. The caregiver must register first."
        )

    if target_user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot invite yourself as a caregiver for this patient profile."
        )

    # Check existing relationship
    existing = db.query(CaregiverRelationship).filter(
        CaregiverRelationship.patient_id == patient_id,
        CaregiverRelationship.caregiver_user_id == target_user.id
    ).first()

    perm = invite_in.permission_level.upper()
    if perm not in [p.value for p in PermissionLevel]:
        perm = PermissionLevel.VIEW_ONLY.value

    if existing:
        existing.status = RelationshipStatus.ACTIVE.value
        existing.permission_level = perm
        db.commit()
        db.refresh(existing)
        target_rel = existing
    else:
        new_rel = CaregiverRelationship(
            patient_id=patient_id,
            caregiver_user_id=target_user.id,
            permission_level=perm,
            status=RelationshipStatus.ACTIVE.value
        )
        db.add(new_rel)
        db.commit()
        db.refresh(new_rel)
        target_rel = new_rel

    return CaregiverOut(
        id=target_rel.id,
        patient_id=target_rel.patient_id,
        caregiver_user_id=target_rel.caregiver_user_id,
        caregiver_email=target_user.email,
        caregiver_name=target_user.full_name,
        permission_level=target_rel.permission_level,
        status=target_rel.status,
        created_at=target_rel.created_at
    )

@router.delete("/{patient_id}/caregivers/{relationship_id}", status_code=status.HTTP_200_OK)
def revoke_caregiver(
    patient_id: str,
    relationship_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    check_patient_access(patient_id, current_user, db, required_permission="EDIT_APPROVE")
    rel = db.query(CaregiverRelationship).filter(
        CaregiverRelationship.id == relationship_id,
        CaregiverRelationship.patient_id == patient_id
    ).first()
    if not rel:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relationship not found")

    rel.status = RelationshipStatus.REVOKED.value
    db.commit()
    return {"message": "Caregiver permission revoked successfully."}

@router.delete("/{patient_id}", status_code=status.HTTP_200_OK)
def delete_patient_profile(
    patient_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Deletes a patient profile and cascades removal of all linked documents,
    rendered previews, extracted entities, tasks, audits, reminders, and caregiver links.
    """
    patient = check_patient_access(patient_id, current_user, db, required_permission="EDIT_APPROVE")

    # Remove physical uploaded files and rendered PNG folders
    docs = db.query(MedicalDocument).filter(MedicalDocument.patient_id == patient_id).all()
    for doc in docs:
        if doc.file_path and os.path.exists(doc.file_path):
            try:
                os.remove(doc.file_path)
            except Exception:
                pass
        render_folder = os.path.join(settings.RENDER_DIR, doc.id)
        if os.path.exists(render_folder):
            shutil.rmtree(render_folder, ignore_errors=True)

    db.delete(patient)
    db.commit()
    return {"message": f"Patient profile '{patient.full_name}' and all linked documents deleted."}
