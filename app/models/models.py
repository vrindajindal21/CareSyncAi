import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Column, String, Text, DateTime, Date, Time, Boolean, Float, Integer, ForeignKey, Enum as SQLEnum
)
from sqlalchemy.orm import relationship
import enum
from app.database import Base

def generate_uuid():
    return str(uuid.uuid4())

def utc_now():
    return datetime.now(timezone.utc)

class UserRole(str, enum.Enum):
    PATIENT = "PATIENT"
    CAREGIVER = "CAREGIVER"
    CLINICIAN = "CLINICIAN"
    ADMIN = "ADMIN"

class PermissionLevel(str, enum.Enum):
    VIEW_ONLY = "VIEW_ONLY"
    EDIT_APPROVE = "EDIT_APPROVE"

class RelationshipStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    REVOKED = "REVOKED"

class DocumentType(str, enum.Enum):
    DISCHARGE_SUMMARY = "DISCHARGE_SUMMARY"
    PRESCRIPTION = "PRESCRIPTION"
    LAB_REPORT = "LAB_REPORT"
    OTHER = "OTHER"

class ProcessingStatus(str, enum.Enum):
    UPLOADED = "UPLOADED"
    PROCESSING = "PROCESSING"
    PARSED = "PARSED"
    FAILED = "FAILED"

class EntityCategory(str, enum.Enum):
    MEDICATION = "MEDICATION"
    APPOINTMENT = "APPOINTMENT"
    LAB_TEST = "LAB_TEST"
    INSTRUCTION = "INSTRUCTION"

class TaskType(str, enum.Enum):
    MEDICATION = "MEDICATION"
    APPOINTMENT = "APPOINTMENT"
    LAB_ORDER = "LAB_ORDER"
    PROCEDURE = "PROCEDURE"
    GENERAL = "GENERAL"

class VerificationStatus(str, enum.Enum):
    UNVERIFIED = "UNVERIFIED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    FLAGGED_AMBIGUOUS = "FLAGGED_AMBIGUOUS"
    COMPLETED = "COMPLETED"

class AuditAction(str, enum.Enum):
    CREATED = "CREATED"
    VERIFIED = "VERIFIED"
    EDITED = "EDITED"
    COMPLETED = "COMPLETED"
    REOPENED = "REOPENED"
    REJECTED = "REJECTED"

class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(150), nullable=False)
    role = Column(String(20), default=UserRole.CAREGIVER.value, nullable=False)
    created_at = Column(DateTime, default=utc_now)

    # Relationships
    patient_profile = relationship("PatientProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    caregiver_links = relationship("CaregiverRelationship", foreign_keys="CaregiverRelationship.caregiver_user_id", back_populates="caregiver")
    uploaded_documents = relationship("MedicalDocument", back_populates="uploaded_by")
    audit_logs = relationship("TaskAudit", back_populates="performed_by")

class PatientProfile(Base):
    __tablename__ = "patient_profiles"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=True)
    full_name = Column(String(150), nullable=False)
    date_of_birth = Column(Date, nullable=True)
    primary_diagnosis = Column(String(255), nullable=True)
    emergency_contact_phone = Column(String(25), nullable=True)
    created_at = Column(DateTime, default=utc_now)

    # Relationships
    user = relationship("User", back_populates="patient_profile")
    caregivers = relationship("CaregiverRelationship", foreign_keys="CaregiverRelationship.patient_id", back_populates="patient", cascade="all, delete-orphan")
    documents = relationship("MedicalDocument", back_populates="patient", cascade="all, delete-orphan")
    tasks = relationship("CareTimelineTask", back_populates="patient", cascade="all, delete-orphan")

class CaregiverRelationship(Base):
    __tablename__ = "caregiver_relationships"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    patient_id = Column(String(36), ForeignKey("patient_profiles.id", ondelete="CASCADE"), nullable=False)
    caregiver_user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    permission_level = Column(String(20), default=PermissionLevel.EDIT_APPROVE.value, nullable=False)
    status = Column(String(20), default=RelationshipStatus.ACTIVE.value, nullable=False)
    created_at = Column(DateTime, default=utc_now)

    patient = relationship("PatientProfile", back_populates="caregivers")
    caregiver = relationship("User", back_populates="caregiver_links")

class MedicalDocument(Base):
    __tablename__ = "medical_documents"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    patient_id = Column(String(36), ForeignKey("patient_profiles.id", ondelete="CASCADE"), nullable=False)
    uploaded_by_user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    original_filename = Column(String(255), nullable=False)
    file_path = Column(String(512), nullable=False)
    mime_type = Column(String(64), nullable=False)
    document_type = Column(String(32), default=DocumentType.DISCHARGE_SUMMARY.value, nullable=False)
    document_date = Column(Date, nullable=True)
    processing_status = Column(String(20), default=ProcessingStatus.UPLOADED.value, nullable=False)
    page_count = Column(Integer, default=1)
    extracted_text_preview = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now)

    patient = relationship("PatientProfile", back_populates="documents")
    uploaded_by = relationship("User", back_populates="uploaded_documents")
    extracted_entities = relationship("ExtractedEntity", back_populates="document", cascade="all, delete-orphan")

class ExtractedEntity(Base):
    __tablename__ = "extracted_entities"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    document_id = Column(String(36), ForeignKey("medical_documents.id", ondelete="CASCADE"), nullable=False)
    entity_category = Column(String(20), nullable=False)
    raw_text = Column(Text, nullable=False)
    extracted_data_json = Column(Text, nullable=False)  # JSON-encoded string for cross-database compatibility
    confidence_score = Column(Float, default=1.0)
    is_ambiguous = Column(Boolean, default=False)
    ambiguity_reason = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=utc_now)

    document = relationship("MedicalDocument", back_populates="extracted_entities")
    source_reference = relationship("SourceReference", back_populates="extracted_entity", uselist=False, cascade="all, delete-orphan")
    timeline_task = relationship("CareTimelineTask", back_populates="extracted_entity", uselist=False)

class SourceReference(Base):
    __tablename__ = "source_references"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    extracted_entity_id = Column(String(36), ForeignKey("extracted_entities.id", ondelete="CASCADE"), unique=True, nullable=False)
    page_number = Column(Integer, default=1, nullable=False)
    bounding_box = Column(Text, nullable=True)  # JSON-encoded {x0, y0, x1, y1}
    verbatim_source_text = Column(Text, nullable=False)

    extracted_entity = relationship("ExtractedEntity", back_populates="source_reference")

class CareTimelineTask(Base):
    __tablename__ = "care_timeline_tasks"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    patient_id = Column(String(36), ForeignKey("patient_profiles.id", ondelete="CASCADE"), nullable=False)
    extracted_entity_id = Column(String(36), ForeignKey("extracted_entities.id", ondelete="SET NULL"), nullable=True)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    task_type = Column(String(20), default=TaskType.GENERAL.value, nullable=False)
    due_date = Column(Date, nullable=True)
    due_time = Column(Time, nullable=True)
    is_relative_date = Column(Boolean, default=False)
    relative_date_string = Column(String(100), nullable=True)
    verification_status = Column(String(20), default=VerificationStatus.UNVERIFIED.value, nullable=False)
    conflict_flag = Column(String(255), nullable=True)
    dosage = Column(String(100), nullable=True)
    frequency = Column(String(100), nullable=True)
    duration = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=utc_now)

    patient = relationship("PatientProfile", back_populates="tasks")
    extracted_entity = relationship("ExtractedEntity", back_populates="timeline_task")
    audits = relationship("TaskAudit", back_populates="task", cascade="all, delete-orphan")
    reminders = relationship("ReminderSchedule", back_populates="task", cascade="all, delete-orphan")

class TaskAudit(Base):
    __tablename__ = "task_audits"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    task_id = Column(String(36), ForeignKey("care_timeline_tasks.id", ondelete="CASCADE"), nullable=False)
    action = Column(String(20), nullable=False)
    performed_by_user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    notes = Column(Text, nullable=True)
    timestamp = Column(DateTime, default=utc_now)

    task = relationship("CareTimelineTask", back_populates="audits")
    performed_by = relationship("User", back_populates="audit_logs")

class ReminderSchedule(Base):
    __tablename__ = "reminder_schedules"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    task_id = Column(String(36), ForeignKey("care_timeline_tasks.id", ondelete="CASCADE"), nullable=False)
    remind_at = Column(DateTime, nullable=False)
    is_sent = Column(Boolean, default=False)
    channel = Column(String(20), default="IN_APP")
    status = Column(String(20), default="SCHEDULED")  # SCHEDULED, TRIGGERED, DISMISSED
    created_at = Column(DateTime, default=utc_now)

    task = relationship("CareTimelineTask", back_populates="reminders")
