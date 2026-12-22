from typing import List, Optional
from datetime import datetime, date, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.models import (
    User, CareTimelineTask, TaskAudit, SourceReference,
    VerificationStatus, AuditAction, TaskType
)
from app.schemas.schemas import (
    CareTimelineTaskOut, TaskCreate, TaskVerifyAction,
    TaskCompleteAction, TaskAuditOut
)
from app.services.auth_service import get_current_user, check_patient_access
from app.services.conflict_detector import ConflictDetectorService
from app.services.timeline_service import TimelineService

router = APIRouter(prefix="/tasks", tags=["Care Timeline & Tasks"])

@router.get("/patient/{patient_id}", response_model=List[CareTimelineTaskOut])
def get_patient_timeline(
    patient_id: str,
    status_filter: Optional[str] = Query("ALL", description="UNVERIFIED, APPROVED, FLAGGED_AMBIGUOUS, COMPLETED, ALL"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Returns the sorted chronological care timeline for a patient.
    Evaluates operational conflicts and links source references.
    """
    check_patient_access(patient_id, current_user, db, required_permission="VIEW_ONLY")

    query = db.query(CareTimelineTask).filter(CareTimelineTask.patient_id == patient_id)

    filter_upper = (status_filter or "ALL").upper()
    if filter_upper == "ALL":
        query = query.filter(CareTimelineTask.verification_status != VerificationStatus.REJECTED.value)
    elif filter_upper == "UNVERIFIED":
        query = query.filter(
            CareTimelineTask.verification_status.in_([
                VerificationStatus.UNVERIFIED.value,
                VerificationStatus.FLAGGED_AMBIGUOUS.value
            ])
        )
    elif filter_upper in [v.value for v in VerificationStatus]:
        query = query.filter(CareTimelineTask.verification_status == filter_upper)

    # Sort: unanchored relative dates first, then by due_date ascending, then created_at
    tasks = query.all()

    # Re-evaluate operational conflicts
    ConflictDetectorService.analyze_task_conflicts(tasks)
    db.commit()

    # Python sorting to ensure clean date presentation
    def sort_key(t: CareTimelineTask):
        # 1: Unverified or flagged items first in review mode
        # If due_date is None, put at top or bottom depending on context
        d = t.due_date or date(2099, 12, 31)
        return (d, t.created_at)

    tasks.sort(key=sort_key)

    results = []
    for t in tasks:
        # Load source reference if exists
        src_ref = None
        if t.extracted_entity and t.extracted_entity.source_reference:
            src_ref = t.extracted_entity.source_reference

        t_out = CareTimelineTaskOut(
            id=t.id,
            patient_id=t.patient_id,
            extracted_entity_id=t.extracted_entity_id,
            title=t.title,
            description=t.description,
            task_type=t.task_type,
            due_date=t.due_date,
            due_time=t.due_time,
            is_relative_date=t.is_relative_date,
            relative_date_string=t.relative_date_string,
            verification_status=t.verification_status,
            conflict_flag=t.conflict_flag,
            dosage=t.dosage,
            frequency=t.frequency,
            duration=t.duration,
            created_at=t.created_at,
            source_reference=src_ref,
            audits=[
                TaskAuditOut(
                    id=a.id,
                    action=a.action,
                    performed_by_name=a.performed_by.full_name if a.performed_by else "System",
                    notes=a.notes,
                    timestamp=a.timestamp
                ) for a in t.audits
            ],
            reminders=t.reminders
        )
        results.append(t_out)

    return results

@router.get("/{task_id}", response_model=CareTimelineTaskOut)
def get_task_details(
    task_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    task = db.query(CareTimelineTask).filter(CareTimelineTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    check_patient_access(task.patient_id, current_user, db, required_permission="VIEW_ONLY")

    src_ref = None
    if task.extracted_entity and task.extracted_entity.source_reference:
        src_ref = task.extracted_entity.source_reference

    return CareTimelineTaskOut(
        id=task.id,
        patient_id=task.patient_id,
        extracted_entity_id=task.extracted_entity_id,
        title=task.title,
        description=task.description,
        task_type=task.task_type,
        due_date=task.due_date,
        due_time=task.due_time,
        is_relative_date=task.is_relative_date,
        relative_date_string=task.relative_date_string,
        verification_status=task.verification_status,
        conflict_flag=task.conflict_flag,
        dosage=task.dosage,
        frequency=task.frequency,
        duration=task.duration,
        created_at=task.created_at,
        source_reference=src_ref,
        audits=[
            TaskAuditOut(
                id=a.id,
                action=a.action,
                performed_by_name=a.performed_by.full_name if a.performed_by else "System",
                notes=a.notes,
                timestamp=a.timestamp
            ) for a in task.audits
        ],
        reminders=task.reminders
    )

@router.post("", response_model=CareTimelineTaskOut, status_code=status.HTTP_201_CREATED)
def create_manual_task(
    task_in: TaskCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    check_patient_access(task_in.patient_id, current_user, db, required_permission="EDIT_APPROVE")

    ttype = task_in.task_type.upper()
    if ttype not in [t.value for t in TaskType]:
        ttype = TaskType.GENERAL.value

    task = CareTimelineTask(
        patient_id=task_in.patient_id,
        title=task_in.title,
        description=task_in.description,
        task_type=ttype,
        due_date=task_in.due_date,
        due_time=task_in.due_time,
        dosage=task_in.dosage,
        frequency=task_in.frequency,
        duration=task_in.duration,
        verification_status=VerificationStatus.APPROVED.value  # Manually created tasks are user-verified by definition
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    audit = TaskAudit(
        task_id=task.id,
        action=AuditAction.CREATED.value,
        performed_by_user_id=current_user.id,
        notes="Manually created by user"
    )
    db.add(audit)
    db.commit()

    return task

@router.patch("/{task_id}/verify", response_model=CareTimelineTaskOut)
def verify_task(
    task_id: str,
    action_in: TaskVerifyAction,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Core human verification gate:
    - APPROVE: Marks task as APPROVED and active on the care timeline
    - REJECT: Archives task as REJECTED
    - EDIT: Modifies task parameters and records an audit log
    """
    task = db.query(CareTimelineTask).filter(CareTimelineTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    check_patient_access(task.patient_id, current_user, db, required_permission="EDIT_APPROVE")

    act = action_in.action.upper()
    audit_notes = action_in.clarification_notes or ""

    if act == "APPROVE":
        task.verification_status = VerificationStatus.APPROVED.value
        if action_in.confirmed_date:
            task.due_date = action_in.confirmed_date
            task.is_relative_date = False
        audit_action = AuditAction.VERIFIED.value
        audit_notes = f"Verified and approved by {current_user.full_name}. {audit_notes}".strip()

    elif act == "REJECT":
        task.verification_status = VerificationStatus.REJECTED.value
        audit_action = AuditAction.REJECTED.value
        audit_notes = f"Rejected by {current_user.full_name}. Reason: {audit_notes}".strip()

    elif act == "EDIT":
        if action_in.title:
            task.title = action_in.title
        if action_in.confirmed_date:
            task.due_date = action_in.confirmed_date
            task.is_relative_date = False
        if action_in.dosage:
            task.dosage = action_in.dosage
        if action_in.frequency:
            task.frequency = action_in.frequency
        if action_in.duration:
            task.duration = action_in.duration
        task.verification_status = VerificationStatus.APPROVED.value
        audit_action = AuditAction.EDITED.value
        audit_notes = f"Edited and approved by {current_user.full_name}. {audit_notes}".strip()

    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported verification action: '{act}'")

    db.commit()

    # Record immutable audit log
    audit = TaskAudit(
        task_id=task.id,
        action=audit_action,
        performed_by_user_id=current_user.id,
        notes=audit_notes
    )
    db.add(audit)
    db.commit()
    db.refresh(task)

    src_ref = None
    if task.extracted_entity and task.extracted_entity.source_reference:
        src_ref = task.extracted_entity.source_reference

    return CareTimelineTaskOut(
        id=task.id,
        patient_id=task.patient_id,
        extracted_entity_id=task.extracted_entity_id,
        title=task.title,
        description=task.description,
        task_type=task.task_type,
        due_date=task.due_date,
        due_time=task.due_time,
        is_relative_date=task.is_relative_date,
        relative_date_string=task.relative_date_string,
        verification_status=task.verification_status,
        conflict_flag=task.conflict_flag,
        dosage=task.dosage,
        frequency=task.frequency,
        duration=task.duration,
        created_at=task.created_at,
        source_reference=src_ref,
        audits=[
            TaskAuditOut(
                id=a.id,
                action=a.action,
                performed_by_name=a.performed_by.full_name if a.performed_by else "System",
                notes=a.notes,
                timestamp=a.timestamp
            ) for a in task.audits
        ],
        reminders=task.reminders
    )

@router.post("/{task_id}/complete", response_model=CareTimelineTaskOut)
def record_task_completion(
    task_id: str,
    complete_in: TaskCompleteAction,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    task = db.query(CareTimelineTask).filter(CareTimelineTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    check_patient_access(task.patient_id, current_user, db, required_permission="EDIT_APPROVE")

    if complete_in.completed:
        task.verification_status = VerificationStatus.COMPLETED.value
        action_name = AuditAction.COMPLETED.value
    else:
        # Reopen or skip
        task.verification_status = VerificationStatus.APPROVED.value
        action_name = AuditAction.REOPENED.value

    db.commit()

    audit = TaskAudit(
        task_id=task.id,
        action=action_name,
        performed_by_user_id=current_user.id,
        notes=complete_in.notes or f"Marked {action_name.lower()} by {current_user.full_name}"
    )
    db.add(audit)
    db.commit()
    db.refresh(task)

    src_ref = None
    if task.extracted_entity and task.extracted_entity.source_reference:
        src_ref = task.extracted_entity.source_reference

    return CareTimelineTaskOut(
        id=task.id,
        patient_id=task.patient_id,
        extracted_entity_id=task.extracted_entity_id,
        title=task.title,
        description=task.description,
        task_type=task.task_type,
        due_date=task.due_date,
        due_time=task.due_time,
        is_relative_date=task.is_relative_date,
        relative_date_string=task.relative_date_string,
        verification_status=task.verification_status,
        conflict_flag=task.conflict_flag,
        dosage=task.dosage,
        frequency=task.frequency,
        duration=task.duration,
        created_at=task.created_at,
        source_reference=src_ref,
        audits=[
            TaskAuditOut(
                id=a.id,
                action=a.action,
                performed_by_name=a.performed_by.full_name if a.performed_by else "System",
                notes=a.notes,
                timestamp=a.timestamp
            ) for a in task.audits
        ],
        reminders=task.reminders
    )

@router.get("/patient/{patient_id}/export.ics")
def export_timeline_icalendar(
    patient_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    check_patient_access(patient_id, current_user, db, required_permission="VIEW_ONLY")
    approved_tasks = db.query(CareTimelineTask).filter(
        CareTimelineTask.patient_id == patient_id,
        CareTimelineTask.verification_status == VerificationStatus.APPROVED.value
    ).all()

    ics_content = TimelineService.generate_icalendar(approved_tasks)
    return Response(
        content=ics_content,
        media_type="text/calendar",
        headers={"Content-Disposition": f"attachment; filename=caresync_timeline_{patient_id[:8]}.ics"}
    )
