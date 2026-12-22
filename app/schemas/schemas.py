from datetime import date, time, datetime
from typing import Optional, List, Any, Dict
from pydantic import BaseModel, EmailStr, Field, ConfigDict

# Authentication
class UserRegister(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=6)
    full_name: str
    role: str = "CAREGIVER"  # PATIENT, CAREGIVER, CLINICIAN

class UserLogin(BaseModel):
    email: EmailStr
    password: str

class UserOut(BaseModel):
    id: str
    email: EmailStr
    full_name: str
    role: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class Token(BaseModel):
    access_token: str
    token_type: str
    user: UserOut

# Patient Profiles
class PatientCreate(BaseModel):
    full_name: str
    date_of_birth: Optional[date] = None
    primary_diagnosis: Optional[str] = None
    emergency_contact_phone: Optional[str] = None

class PatientOut(BaseModel):
    id: str
    user_id: Optional[str] = None
    full_name: str
    date_of_birth: Optional[date] = None
    primary_diagnosis: Optional[str] = None
    emergency_contact_phone: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

# Caregiver Relationships
class CaregiverInvite(BaseModel):
    patient_id: str
    caregiver_email: EmailStr
    permission_level: str = "EDIT_APPROVE"  # VIEW_ONLY or EDIT_APPROVE

class CaregiverOut(BaseModel):
    id: str
    patient_id: str
    caregiver_user_id: str
    caregiver_email: Optional[str] = None
    caregiver_name: Optional[str] = None
    permission_level: str
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

# Source Reference & Entities
class SourceReferenceOut(BaseModel):
    id: str
    document_id: Optional[str] = None
    page_number: int
    bounding_box: Optional[str] = None
    verbatim_source_text: str

    model_config = ConfigDict(from_attributes=True)

class ExtractedEntityOut(BaseModel):
    id: str
    document_id: str
    entity_category: str
    raw_text: str
    extracted_data_json: str
    confidence_score: float
    is_ambiguous: bool
    ambiguity_reason: Optional[str] = None
    source_reference: Optional[SourceReferenceOut] = None

    model_config = ConfigDict(from_attributes=True)

# Medical Document
class DocumentOut(BaseModel):
    id: str
    patient_id: str
    original_filename: str
    document_type: str
    document_date: Optional[date] = None
    processing_status: str
    page_count: int
    extracted_text_preview: Optional[str] = None
    error_message: Optional[str] = None
    created_at: datetime
    entities_count: Optional[int] = 0

    model_config = ConfigDict(from_attributes=True)

# Care Timeline Tasks
class TaskCreate(BaseModel):
    patient_id: str
    title: str
    description: Optional[str] = None
    task_type: str = "GENERAL"
    due_date: Optional[date] = None
    due_time: Optional[time] = None
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None

class TaskVerifyAction(BaseModel):
    action: str  # APPROVE, REJECT, EDIT
    title: Optional[str] = None
    description: Optional[str] = None
    task_type: Optional[str] = None
    confirmed_date: Optional[date] = None
    due_time: Optional[time] = None
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None
    clarification_notes: Optional[str] = None

class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    task_type: Optional[str] = None
    due_date: Optional[date] = None
    due_time: Optional[time] = None
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None
    verification_status: Optional[str] = None
    notes: Optional[str] = None

class TaskCompleteAction(BaseModel):
    completed: bool = True
    action_type: str = "COMPLETED"  # COMPLETED or SKIPPED
    notes: Optional[str] = None

class TaskAuditOut(BaseModel):
    id: str
    action: str
    performed_by_name: Optional[str] = None
    notes: Optional[str] = None
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)

class ReminderOut(BaseModel):
    id: str
    task_id: str
    remind_at: datetime
    is_sent: bool
    channel: str
    status: str

    model_config = ConfigDict(from_attributes=True)

class CareTimelineTaskOut(BaseModel):
    id: str
    patient_id: str
    extracted_entity_id: Optional[str] = None
    title: str
    description: Optional[str] = None
    task_type: str
    due_date: Optional[date] = None
    due_time: Optional[time] = None
    is_relative_date: bool
    relative_date_string: Optional[str] = None
    verification_status: str
    conflict_flag: Optional[str] = None
    dosage: Optional[str] = None
    frequency: Optional[str] = None
    duration: Optional[str] = None
    created_at: datetime
    source_reference: Optional[SourceReferenceOut] = None
    audits: Optional[List[TaskAuditOut]] = []
    reminders: Optional[List[ReminderOut]] = []

    model_config = ConfigDict(from_attributes=True)
