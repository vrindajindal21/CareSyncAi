from typing import Optional, List, Dict, Any
from datetime import date, datetime
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.models import (
    User, PatientProfile, MedicalDocument, CareTimelineTask, ExtractedEntity, VerificationStatus
)
from app.services.auth_service import get_current_user, check_patient_access

router = APIRouter(prefix="/assistant", tags=["AI Care Assistant"])

class ChatMessage(BaseModel):
    patient_id: str
    message: str

class ChatResponse(BaseModel):
    reply: str
    suggested_actions: List[str] = []
    context_items: List[Dict[str, Any]] = []

@router.post("/chat", response_model=ChatResponse)
def chat_with_care_assistant(
    chat_in: ChatMessage,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    CareSync AI Personal Assistant:
    Answers patient & caregiver questions grounded in their actual uploaded medical documents,
    verified timeline tasks, medications, upcoming lab tests, and appointment schedules.
    """
    patient = check_patient_access(chat_in.patient_id, current_user, db, required_permission="VIEW_ONLY")
    query = chat_in.message.strip().lower()

    # Fetch patient's active tasks and documents
    tasks = db.query(CareTimelineTask).filter(CareTimelineTask.patient_id == patient.id).all()
    docs = db.query(MedicalDocument).filter(MedicalDocument.patient_id == patient.id).all()

    meds = [t for t in tasks if t.task_type == "MEDICATION"]
    labs = [t for t in tasks if t.task_type == "LAB_ORDER"]
    appts = [t for t in tasks if t.task_type == "APPOINTMENT"]

    # 1. Medication queries
    if any(k in query for k in ["medicine", "medication", "pill", "tablet", "dose", "drug", "pantocid", "metformin", "wysolone", "lasix"]):
        if not meds:
            return ChatResponse(
                reply=f"I checked {patient.full_name}'s records, but no medications have been uploaded yet. Please upload a discharge summary or prescription slip to see your medication schedule.",
                suggested_actions=["Upload Document", "Add Manual Task"]
            )
        
        lines = [f"Here is {patient.full_name}'s current medication schedule based on the medical records:"]
        for m in meds:
            details = []
            if m.dosage: details.append(f"Dose: {m.dosage}")
            if m.frequency: details.append(f"Timing: {m.frequency}")
            if m.duration: details.append(f"Duration: {m.duration}")
            status_text = "✓ Approved" if m.verification_status == "APPROVED" else "⚠️ Needs Review"
            lines.append(f"• **{m.title}** ({status_text}): {', '.join(details) if details else 'Follow doctor instructions'}")
        
        lines.append("\n💡 *CareSync Reminder:* Always take medications exactly as instructed on your doctor's slip.")
        return ChatResponse(
            reply="\n".join(lines),
            suggested_actions=["Mark Today's Meds Taken", "View Source Prescriptions"]
        )

    # 2. Appointment queries
    elif any(k in query for k in ["appointment", "visit", "doctor", "clinic", "checkup", "opd", "when to go", "dr"]):
        if not appts:
            return ChatResponse(
                reply=f"There are currently no scheduled doctor appointments recorded for {patient.full_name}.",
                suggested_actions=["Upload Hospital Summary"]
            )
        lines = [f"Here are the upcoming doctor visits for {patient.full_name}:"]
        for a in appts:
            date_info = a.due_date.strftime("%d %B %Y") if a.due_date else (a.relative_date_string or "Date Pending Anchor")
            time_info = a.due_time.strftime("%I:%M %p") if a.due_time else ""
            conflict = f" (⚠️ {a.conflict_flag})" if a.conflict_flag else ""
            lines.append(f"• **{a.title}** on **{date_info}** {time_info}{conflict}")
        return ChatResponse(
            reply="\n".join(lines),
            suggested_actions=["Export to Calendar (.ics)", "View Appointment Details"]
        )

    # 3. Lab tests queries
    elif any(k in query for k in ["test", "lab", "blood", "creatinine", "sugar", "fbs", "investigation"]):
        if not labs:
            return ChatResponse(
                reply=f"No laboratory diagnostic tests are currently listed for {patient.full_name}.",
                suggested_actions=["Upload Diagnostic Report"]
            )
        lines = [f"Here are the laboratory and diagnostic investigations for {patient.full_name}:"]
        for l in labs:
            date_info = l.due_date.strftime("%d %B %Y") if l.due_date else (l.relative_date_string or "Date to be confirmed")
            lines.append(f"• **{l.title}** — Scheduled: **{date_info}**")
        lines.append("\n⚠️ *Note:* For fasting tests, avoid food for 10–12 hours prior to sample collection.")
        return ChatResponse(
            reply="\n".join(lines),
            suggested_actions=["Set Test Reminder", "Inspect Source Document"]
        )

    # 4. Report Summary in Plain Language
    elif any(k in query for k in ["report", "summary", "diagnos", "condition", "what happened", "explain", "discharge"]):
        diag = patient.primary_diagnosis or "Medical condition specified in discharge notes"
        doc_names = ", ".join([d.original_filename for d in docs]) if docs else "No documents uploaded"
        return ChatResponse(
            reply=(
                f"### 📋 Plain-Language Summary for {patient.full_name}\n\n"
                f"**Primary Diagnosis:** {diag}\n\n"
                f"**Uploaded Records:** {doc_names}\n\n"
                f"**What you need to know:**\n"
                f"1. You have **{len(meds)} active medications** to take regularly.\n"
                f"2. You have **{len(labs)} lab follow-up tests** (such as kidney or blood sugar checks).\n"
                f"3. You have **{len(appts)} clinic follow-ups** scheduled with your doctors.\n\n"
                f"💡 *CareSync Advice:* Keep your physical papers in order and mark each pill as taken in the timeline!"
            ),
            suggested_actions=["View Full Timeline", "Check Medications"]
        )

    # 5. Default conversational helper
    else:
        return ChatResponse(
            reply=(
                f"Hello! I am your **CareSync AI Health Assistant** for **{patient.full_name}**.\n\n"
                f"I can help you with:\n"
                f"• 💊 **Medications:** Ask *\"What pills do I need to take?\"*\n"
                f"• 🩺 **Appointments:** Ask *\"When is my next doctor visit?\"*\n"
                f"• 🧪 **Lab Tests:** Ask *\"What tests are due?\"*\n"
                f"• 📋 **Report Explanation:** Ask *\"Explain my discharge summary\"*\n"
                f"• 🔔 **Reminders:** Ask *\"Set my reminder for tomorrow\"*"
            ),
            suggested_actions=["What pills do I take?", "When is my doctor visit?", "Explain my reports"]
        )

@router.get("/report-summary/{patient_id}")
def get_patient_report_summary(
    patient_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Returns an aggregated, structured intelligence summary of all patient documents,
    diagnoses, and care milestones.
    """
    patient = check_patient_access(patient_id, current_user, db, required_permission="VIEW_ONLY")
    docs = db.query(MedicalDocument).filter(MedicalDocument.patient_id == patient.id).all()
    tasks = db.query(CareTimelineTask).filter(CareTimelineTask.patient_id == patient.id).all()

    meds = [t for t in tasks if t.task_type == "MEDICATION"]
    labs = [t for t in tasks if t.task_type == "LAB_ORDER"]
    appts = [t for t in tasks if t.task_type == "APPOINTMENT"]
    unverified = [t for t in tasks if t.verification_status in ["UNVERIFIED", "FLAGGED_AMBIGUOUS"]]

    return {
        "patient_name": patient.full_name,
        "date_of_birth": patient.date_of_birth,
        "primary_diagnosis": patient.primary_diagnosis or "See uploaded records",
        "emergency_contact": patient.emergency_contact_phone,
        "total_documents": len(docs),
        "total_tasks": len(tasks),
        "active_medications_count": len(meds),
        "pending_tests_count": len(labs),
        "upcoming_appointments_count": len(appts),
        "unverified_drafts_count": len(unverified),
        "documents": [
            {
                "id": d.id,
                "filename": d.original_filename,
                "type": d.document_type,
                "status": d.processing_status,
                "date": d.document_date or d.created_at.date()
            } for d in docs
        ]
    }
