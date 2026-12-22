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
    CareTimelineTaskOut, TaskCreate, TaskUpdate, TaskVerifyAction,
    TaskCompleteAction, TaskAuditOut, SourceReferenceOut
)
from app.services.auth_service import get_current_user, check_patient_access
from app.services.conflict_detector import ConflictDetectorService
from app.services.timeline_service import TimelineService

router = APIRouter(prefix="/tasks", tags=["Care Timeline & Tasks"])

def _build_task_out(task: CareTimelineTask) -> CareTimelineTaskOut:
    src_ref = None
    if task.extracted_entity and task.extracted_entity.source_reference:
        sr = task.extracted_entity.source_reference
        src_ref = SourceReferenceOut(
            id=sr.id,
            document_id=task.extracted_entity.document_id,
            page_number=sr.page_number,
            bounding_box=sr.bounding_box,
            verbatim_source_text=sr.verbatim_source_text
        )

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

def _recompute_patient_conflicts(patient_id: str, db: Session):
    all_tasks = db.query(CareTimelineTask).filter(CareTimelineTask.patient_id == patient_id).all()
    ConflictDetectorService.analyze_task_conflicts(all_tasks)
    db.commit()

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

    # Re-evaluate operational conflicts across all patient tasks (excluding rejected ones)
    all_patient_tasks = db.query(CareTimelineTask).filter(CareTimelineTask.patient_id == patient_id).all()
    ConflictDetectorService.analyze_task_conflicts(all_patient_tasks)
    db.commit()

    # Python sorting to ensure clean date presentation
    def sort_key(t: CareTimelineTask):
        # 1: Unverified or flagged items first in review mode
        # If due_date is None, put at top or bottom depending on context
        d = t.due_date or date(2099, 12, 31)
        return (d, t.created_at)

    tasks.sort(key=sort_key)

    return [_build_task_out(t) for t in tasks]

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
    return _build_task_out(task)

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
    _recompute_patient_conflicts(task.patient_id, db)
    db.refresh(task)

    return _build_task_out(task)

@router.patch("/{task_id}", response_model=CareTimelineTaskOut)
def update_task(
    task_id: str,
    update_in: TaskUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Allows editing task details at any lifecycle stage (including APPROVED and COMPLETED),
    preserving verification status unless explicitly changed, and recording an immutable audit entry.
    """
    task = db.query(CareTimelineTask).filter(CareTimelineTask.id == task_id).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    check_patient_access(task.patient_id, current_user, db, required_permission="EDIT_APPROVE")

    fields = update_in.model_fields_set
    changes = []

    if "title" in fields:
        new_title = (update_in.title or "").strip()
        if not new_title:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Task title cannot be empty.")
        if new_title != task.title:
            changes.append("title")
            task.title = new_title

    if "description" in fields:
        task.description = update_in.description.strip() if update_in.description else None
        changes.append("description")

    if "task_type" in fields and update_in.task_type:
        ttype = update_in.task_type.upper()
        if ttype not in [t.value for t in TaskType]:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid task type: '{ttype}'")
        if ttype != task.task_type:
            changes.append("type")
            task.task_type = ttype

    if "due_date" in fields:
        task.due_date = update_in.due_date
        if update_in.due_date is not None:
            task.is_relative_date = False
            task.relative_date_string = None
        changes.append("due date")

    if "due_time" in fields:
        task.due_time = update_in.due_time
        changes.append("due time")

    if "dosage" in fields:
        task.dosage = update_in.dosage.strip() if update_in.dosage else None
        changes.append("dosage")

    if "frequency" in fields:
        task.frequency = update_in.frequency.strip() if update_in.frequency else None
        changes.append("frequency")

    if "duration" in fields:
        task.duration = update_in.duration.strip() if update_in.duration else None
        changes.append("duration")

    if "verification_status" in fields and update_in.verification_status:
        vstatus = update_in.verification_status.upper()
        if vstatus not in [v.value for v in VerificationStatus]:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid verification status: '{vstatus}'")
        if vstatus != task.verification_status:
            changes.append(f"status→{vstatus}")
            task.verification_status = vstatus

    db.commit()
    _recompute_patient_conflicts(task.patient_id, db)

    note_suffix = f" {update_in.notes.strip()}" if update_in.notes and update_in.notes.strip() else ""
    summary = ", ".join(changes) if changes else "details"
    audit = TaskAudit(
        task_id=task.id,
        action=AuditAction.EDITED.value,
        performed_by_user_id=current_user.id,
        notes=f"Edited {summary} by {current_user.full_name}.{note_suffix}".strip()
    )
    db.add(audit)
    db.commit()
    db.refresh(task)

    return _build_task_out(task)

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
    fields = action_in.model_fields_set

    if act == "APPROVE":
        task.verification_status = VerificationStatus.APPROVED.value
        if action_in.confirmed_date:
            task.due_date = action_in.confirmed_date
            task.is_relative_date = False
            task.relative_date_string = None
        if "due_time" in fields:
            task.due_time = action_in.due_time
        audit_action = AuditAction.VERIFIED.value
        audit_notes = f"Verified and approved by {current_user.full_name}. {audit_notes}".strip()

    elif act == "REJECT":
        task.verification_status = VerificationStatus.REJECTED.value
        audit_action = AuditAction.REJECTED.value
        audit_notes = f"Rejected by {current_user.full_name}. Reason: {audit_notes}".strip()

    elif act == "EDIT":
        if "title" in fields and action_in.title is not None and action_in.title.strip():
            task.title = action_in.title.strip()
        if "description" in fields:
            task.description = action_in.description.strip() if action_in.description else None
        if "task_type" in fields and action_in.task_type:
            ttype = action_in.task_type.upper()
            if ttype in [t.value for t in TaskType]:
                task.task_type = ttype
        if "confirmed_date" in fields:
            task.due_date = action_in.confirmed_date
            if action_in.confirmed_date is not None:
                task.is_relative_date = False
                task.relative_date_string = None
        if "due_time" in fields:
            task.due_time = action_in.due_time
        if "dosage" in fields:
            task.dosage = action_in.dosage.strip() if action_in.dosage else None
        if "frequency" in fields:
            task.frequency = action_in.frequency.strip() if action_in.frequency else None
        if "duration" in fields:
            task.duration = action_in.duration.strip() if action_in.duration else None
        task.verification_status = VerificationStatus.APPROVED.value
        audit_action = AuditAction.EDITED.value
        audit_notes = f"Edited and approved by {current_user.full_name}. {audit_notes}".strip()

    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unsupported verification action: '{act}'")

    db.commit()
    _recompute_patient_conflicts(task.patient_id, db)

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

    return _build_task_out(task)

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

    return _build_task_out(task)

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
