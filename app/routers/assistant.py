import re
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

def _format_status(status_val: str) -> str:
    if status_val == "COMPLETED":
        return "✓ Completed"
    if status_val == "APPROVED":
        return "✓ Approved"
    if status_val == "FLAGGED_AMBIGUOUS":
        return "⚠️ Needs Clarification"
    if status_val == "UNVERIFIED":
        return "⚠️ Unverified"
    return status_val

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

    # Fetch patient's active (non-rejected) tasks and documents
    tasks = db.query(CareTimelineTask).filter(
        CareTimelineTask.patient_id == patient.id,
        CareTimelineTask.verification_status != VerificationStatus.REJECTED.value
    ).all()
    docs = db.query(MedicalDocument).filter(MedicalDocument.patient_id == patient.id).all()

    meds = [t for t in tasks if t.task_type == "MEDICATION"]
    labs = [t for t in tasks if t.task_type == "LAB_ORDER"]
    appts = [t for t in tasks if t.task_type == "APPOINTMENT"]
    general = [t for t in tasks if t.task_type in ("GENERAL", "PROCEDURE")]
    pending_review = [t for t in tasks if t.verification_status in ("UNVERIFIED", "FLAGGED_AMBIGUOUS")]
    conflicts = [t for t in tasks if t.conflict_flag]

    # 1. Reminder / Tomorrow / Pending alerts queries
    if any(k in query for k in ["remind", "reminder", "tomorrow", "alert", "notification", "snooze"]):
        due_meds = [m for m in meds if m.verification_status != "COMPLETED"]
        upcoming = [t for t in (appts + labs) if t.due_date or t.is_relative_date]
        lines = [f"### 🔔 Reminders for {patient.full_name}\n"]
        if due_meds:
            lines.append("**Pending Medications:**")
            for m in due_meds:
                freq = m.frequency or "Follow doctor instructions"
                lines.append(f"• **{m.title}** ({_format_status(m.verification_status)}) — {freq}")
        else:
            lines.append("• All medications are currently marked complete!")
        if upcoming:
            lines.append("\n**Upcoming Tests & Appointments:**")
            for t in upcoming[:6]:
                when = t.due_date.strftime("%d %B %Y") if t.due_date else (t.relative_date_string or "Date pending anchor")
                tinfo = f" at {t.due_time.strftime('%I:%M %p')}" if t.due_time else ""
                lines.append(f"• **{t.title}** — **{when}**{tinfo}")
        lines.append("\n💡 Use the **Morning / Afternoon / Evening / Bedtime** strip or **Take Pill Now** ticker on the Timeline to track daily doses.")
        return ChatResponse(
            reply="\n".join(lines),
            suggested_actions=["What pills do I take?", "When is my doctor visit?", "Open Timeline"]
        )

    # 2. Conflicts / Unverified / Needs review queries
    if any(k in query for k in ["conflict", "collision", "warning", "flag", "unverified", "pending", "needs review", "ambiguous", "clarif"]):
        if not pending_review and not conflicts:
            return ChatResponse(
                reply=f"Great news! All **{len(tasks)}** active tasks for {patient.full_name} are verified with no detected scheduling conflicts.",
                suggested_actions=["Explain my reports", "What pills do I take?"]
            )
        lines = [f"### ⚠️ Items Needing Attention for {patient.full_name}\n"]
        if pending_review:
            lines.append(f"**{len(pending_review)} task(s) awaiting human verification:**")
            for t in pending_review:
                lines.append(f"• **{t.title}** ({_format_status(t.verification_status)})")
        if conflicts:
            lines.append(f"\n**{len(conflicts)} alert(s) / conflict(s):**")
            for t in conflicts:
                lines.append(f"• **{t.title}** — {t.conflict_flag}")
        return ChatResponse(
            reply="\n".join(lines),
            suggested_actions=["Open Timeline", "What pills do I take?", "When is my doctor visit?"]
        )

    # 3. Diet / Care Instructions / Emergency queries
    if any(k in query for k in ["diet", "salt", "sodium", "food", "instruction", "care", "emergency", "warning sign", "exercise", "weight", "blood pressure"]):
        if not general:
            return ChatResponse(
                reply=f"No separate care or dietary instructions are currently recorded for {patient.full_name}.",
                suggested_actions=["Explain my reports", "Open Timeline"]
            )
        lines = [f"### 📌 Care & Dietary Instructions for {patient.full_name}\n"]
        for g in general:
            lines.append(f"• **{g.title}** ({_format_status(g.verification_status)})")
        return ChatResponse(
            reply="\n".join(lines),
            suggested_actions=["What pills do I take?", "When is my doctor visit?", "Open Timeline"]
        )

    # 4. Medication queries (broadened keywords including "med", "meds", "taken", "schedule", "today")
    if any(k in query for k in ["medicine", "medication", "meds", "pill", "tablet", "dose", "dosage", "drug", "prescription", "rx", "pantocid", "metformin", "wysolone", "lasix", "taken"]) or re.search(r"\bmed\b", query):
        if not meds:
            return ChatResponse(
                reply=f"I checked {patient.full_name}'s records, but no medications have been uploaded yet. Please upload a discharge summary or prescription slip to see your medication schedule.",
                suggested_actions=["Upload Document", "Open Timeline"]
            )
        
        lines = [f"Here is {patient.full_name}'s current medication schedule based on the medical records:"]
        for m in meds:
            details = []
            if m.dosage: details.append(f"Dose: {m.dosage}")
            if m.frequency: details.append(f"Timing: {m.frequency}")
            if m.duration: details.append(f"Duration: {m.duration}")
            status_text = _format_status(m.verification_status)
            lines.append(f"• **{m.title}** ({status_text}): {', '.join(details) if details else 'Follow doctor instructions'}")
        
        lines.append("\n💡 *CareSync Reminder:* Always take medications exactly as instructed on your doctor's slip.")
        return ChatResponse(
            reply="\n".join(lines),
            suggested_actions=["Mark Today's Meds Taken", "Open Timeline", "Set Reminders"]
        )

    # 5. Appointment queries
    if any(k in query for k in ["appointment", "visit", "doctor", "clinic", "checkup", "opd", "when to go", "follow-up", "followup", "cardiology", "dietician", "diabetes clinic"]) or re.search(r"\bdr\.?\b", query):
        if not appts:
            return ChatResponse(
                reply=f"There are currently no scheduled doctor appointments recorded for {patient.full_name}.",
                suggested_actions=["Upload Document", "Open Timeline"]
            )
        lines = [f"Here are the upcoming doctor visits for {patient.full_name}:"]
        for a in appts:
            date_info = a.due_date.strftime("%d %B %Y") if a.due_date else (a.relative_date_string or "Date Pending Anchor")
            time_info = a.due_time.strftime("%I:%M %p") if a.due_time else ""
            conflict = f" (⚠️ {a.conflict_flag})" if a.conflict_flag else ""
            status_text = _format_status(a.verification_status)
            lines.append(f"• **{a.title}** ({status_text}) — **{date_info}** {time_info}{conflict}")
        return ChatResponse(
            reply="\n".join(lines),
            suggested_actions=["Export to Calendar (.ics)", "Open Timeline", "Check Conflicts"]
        )

    # 6. Lab tests queries
    if any(k in query for k in ["test", "lab", "blood", "creatinine", "sugar", "fbs", "hba1c", "investigation", "fasting", "urine", "ecg", "scan", "x-ray", "mri", "diagnostic"]):
        if not labs:
            return ChatResponse(
                reply=f"No laboratory diagnostic tests are currently listed for {patient.full_name}.",
                suggested_actions=["Upload Document", "Open Timeline"]
            )
        lines = [f"Here are the laboratory and diagnostic investigations for {patient.full_name}:"]
        for l in labs:
            date_info = l.due_date.strftime("%d %B %Y") if l.due_date else (l.relative_date_string or "Date to be confirmed")
            status_text = _format_status(l.verification_status)
            lines.append(f"• **{l.title}** ({status_text}) — Scheduled: **{date_info}**")
        lines.append("\n⚠️ *Note:* For fasting tests, avoid food for 10–12 hours prior to sample collection.")
        return ChatResponse(
            reply="\n".join(lines),
            suggested_actions=["Set Reminders", "Open Timeline"]
        )

    # 7. Report Summary / Timeline Overview in Plain Language
    if any(k in query for k in ["report", "summary", "diagnos", "condition", "what happened", "explain", "discharge", "timeline", "overview", "schedule", "all task", "today"]):
        diag = patient.primary_diagnosis or "Medical condition specified in discharge notes"
        doc_names = ", ".join([d.original_filename for d in docs]) if docs else "No documents uploaded"
        return ChatResponse(
            reply=(
                f"### 📋 Plain-Language Summary for {patient.full_name}\n\n"
                f"**Primary Diagnosis:** {diag}\n\n"
                f"**Uploaded Records:** {doc_names}\n\n"
                f"**What you need to know:**\n"
                f"1. You have **{len(meds)} active medication(s)** ({sum(1 for m in meds if m.verification_status == 'COMPLETED')} completed today).\n"
                f"2. You have **{len(labs)} lab follow-up test(s)** (such as kidney or blood sugar checks).\n"
                f"3. You have **{len(appts)} clinic follow-up(s)** scheduled with your doctors.\n"
                f"4. You have **{len(pending_review)} item(s)** awaiting review and **{len(conflicts)} alert(s)/conflict(s)**.\n\n"
                f"💡 *CareSync Advice:* Keep your physical papers in order and verify any unconfirmed details directly on the timeline!"
            ),
            suggested_actions=["What pills do I take?", "When is my doctor visit?", "Check Conflicts", "Open Timeline"]
        )

    # 8. Default conversational helper with live patient snapshot
    return ChatResponse(
        reply=(
            f"Hello! I am your **CareSync AI Health Assistant** for **{patient.full_name}**.\n\n"
            f"**Current Snapshot:** {len(meds)} medication(s) · {len(labs)} lab test(s) · {len(appts)} appointment(s) · {len(pending_review)} awaiting review.\n\n"
            f"I can help you with:\n"
            f"• 💊 **Medications:** Ask *\"What pills do I need to take?\"*\n"
            f"• 🩺 **Appointments:** Ask *\"When is my next doctor visit?\"*\n"
            f"• 🧪 **Lab Tests:** Ask *\"What tests are due?\"*\n"
            f"• 📌 **Diet & Care:** Ask *\"What are my dietary instructions?\"*\n"
            f"• ⚠️ **Conflicts & Review:** Ask *\"Are there any conflicts or pending items?\"*\n"
            f"• 📋 **Report Explanation:** Ask *\"Explain my discharge summary\"*\n"
            f"• 🔔 **Reminders:** Ask *\"Set my reminder for tomorrow\"*"
        ),
        suggested_actions=["What pills do I take?", "When is my doctor visit?", "Explain my reports", "Check Conflicts"]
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
    tasks = db.query(CareTimelineTask).filter(
        CareTimelineTask.patient_id == patient.id,
        CareTimelineTask.verification_status != VerificationStatus.REJECTED.value
    ).all()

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
