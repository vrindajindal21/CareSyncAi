from typing import List
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.models import User, ReminderSchedule, CareTimelineTask
from app.schemas.schemas import ReminderOut
from app.services.auth_service import get_current_user, check_patient_access

router = APIRouter(prefix="/reminders", tags=["Reminders"])

@router.get("/patient/{patient_id}", response_model=List[ReminderOut])
def get_patient_reminders(
    patient_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    check_patient_access(patient_id, current_user, db, required_permission="VIEW_ONLY")
    reminders = db.query(ReminderSchedule).join(CareTimelineTask).filter(
        CareTimelineTask.patient_id == patient_id
    ).order_by(ReminderSchedule.remind_at.asc()).all()
    return reminders

@router.post("/{reminder_id}/dismiss", response_model=ReminderOut)
def dismiss_reminder(
    reminder_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    rem = db.query(ReminderSchedule).filter(ReminderSchedule.id == reminder_id).first()
    if not rem:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")

    task = db.query(CareTimelineTask).filter(CareTimelineTask.id == rem.task_id).first()
    if task:
        check_patient_access(task.patient_id, current_user, db, required_permission="EDIT_APPROVE")

    rem.status = "DISMISSED"
    db.commit()
    db.refresh(rem)
    return rem
