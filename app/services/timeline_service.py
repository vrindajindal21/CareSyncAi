import os
import re
from datetime import datetime, date, timedelta, timezone
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session

from app.models.models import (
    MedicalDocument, ExtractedEntity, SourceReference,
    CareTimelineTask, TaskAudit, ReminderSchedule,
    ProcessingStatus, VerificationStatus, AuditAction, TaskType
)
from app.services.document_parser import DocumentParserService
from app.services.entity_extractor import EntityExtractorService
from app.services.conflict_detector import ConflictDetectorService

class TimelineService:
    @staticmethod
    def process_and_extract_document(document_id: str, db: Session) -> bool:
        doc = db.query(MedicalDocument).filter(MedicalDocument.id == document_id).first()
        if not doc:
            return False

        try:
            doc.processing_status = ProcessingStatus.PROCESSING.value
            db.commit()

            # 1. Render pages to PNGs for viewer
            DocumentParserService.render_pdf_pages_to_images(doc.file_path, doc.id)

            # 2. Extract text and blocks
            parse_result = DocumentParserService.extract_text_and_blocks(doc.file_path)
            if not parse_result.get("success"):
                doc.processing_status = ProcessingStatus.FAILED.value
                doc.error_message = parse_result.get("error", "Unknown document processing error")
                db.commit()
                return False

            doc.page_count = parse_result.get("page_count", 1)
            doc.extracted_text_preview = parse_result.get("full_text", "")[:1000]

            # 3. Extract entities
            pages = parse_result.get("pages", [])
            extracted_items = EntityExtractorService.extract_from_pages(pages)

            for item in extracted_items:
                # Create ExtractedEntity
                entity = ExtractedEntity(
                    document_id=doc.id,
                    entity_category=item["entity_category"],
                    raw_text=item["raw_text"],
                    extracted_data_json=item["extracted_data_json"],
                    confidence_score=item["confidence_score"],
                    is_ambiguous=item["is_ambiguous"],
                    ambiguity_reason=item["ambiguity_reason"]
                )
                db.add(entity)
                db.flush()

                # Create SourceReference
                src_ref = item.get("source_reference", {})
                source_record = SourceReference(
                    extracted_entity_id=entity.id,
                    page_number=src_ref.get("page_number", 1),
                    bounding_box=src_ref.get("bounding_box"),
                    verbatim_source_text=src_ref.get("verbatim_source_text", item["raw_text"])
                )
                db.add(source_record)

                # Determine initial verification status
                init_status = VerificationStatus.FLAGGED_AMBIGUOUS.value if item["is_ambiguous"] else VerificationStatus.UNVERIFIED.value

                # Map entity category to TaskType
                cat_to_task = {
                    "MEDICATION": TaskType.MEDICATION.value,
                    "LAB_TEST": TaskType.LAB_ORDER.value,
                    "APPOINTMENT": TaskType.APPOINTMENT.value,
                    "INSTRUCTION": TaskType.GENERAL.value
                }
                mapped_type = cat_to_task.get(item["entity_category"], TaskType.GENERAL.value)

                # Create CareTimelineTask
                task = CareTimelineTask(
                    patient_id=doc.patient_id,
                    extracted_entity_id=entity.id,
                    title=item["title"],
                    description=f"Source: {doc.original_filename} (Page {source_record.page_number})",
                    task_type=mapped_type,
                    due_date=item.get("due_date"),
                    due_time=item.get("due_time"),
                    is_relative_date=item.get("is_relative_date", False),
                    relative_date_string=item.get("relative_date_string"),
                    verification_status=init_status,
                    dosage=item.get("dosage"),
                    frequency=item.get("frequency"),
                    duration=item.get("duration")
                )
                db.add(task)
                db.flush()

                # Log creation audit
                audit = TaskAudit(
                    task_id=task.id,
                    action=AuditAction.CREATED.value,
                    performed_by_user_id=doc.uploaded_by_user_id,
                    notes=f"Auto-extracted from {doc.original_filename}"
                )
                db.add(audit)

                # Create default reminder for items with a due date
                if task.due_date:
                    remind_time = datetime.combine(task.due_date, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=9)
                    reminder = ReminderSchedule(
                        task_id=task.id,
                        remind_at=remind_time,
                        channel="IN_APP",
                        status="SCHEDULED"
                    )
                    db.add(reminder)

            doc.processing_status = ProcessingStatus.PARSED.value
            db.commit()

            # Re-evaluate operational conflicts across all patient tasks
            all_tasks = db.query(CareTimelineTask).filter(CareTimelineTask.patient_id == doc.patient_id).all()
            ConflictDetectorService.analyze_task_conflicts(all_tasks)
            db.commit()

            return True

        except Exception as e:
            db.rollback()
            doc.processing_status = ProcessingStatus.FAILED.value
            doc.error_message = f"Extraction failed: {str(e)}"
            db.commit()
            return False

    @staticmethod
    def resolve_relative_date(task: CareTimelineTask, anchor_date: date, interval_str: Optional[str] = None) -> Optional[date]:
        """
        Calculates absolute due date from anchor date (e.g. Discharge date) and relative interval.
        """
        target_str = interval_str or task.relative_date_string or ""
        target_str = target_str.lower()

        calculated_date = anchor_date

        days_match = re.search(r"(\d+)\s+days?", target_str)
        weeks_match = re.search(r"(\d+)\s+weeks?", target_str)
        months_match = re.search(r"(\d+)\s+months?", target_str)

        if days_match:
            calculated_date += timedelta(days=int(days_match.group(1)))
        elif weeks_match:
            calculated_date += timedelta(weeks=int(weeks_match.group(1)))
        elif months_match:
            calculated_date += timedelta(days=int(months_match.group(1)) * 30)
        elif "next week" in target_str or "one week" in target_str:
            calculated_date += timedelta(weeks=1)
        elif "one month" in target_str:
            calculated_date += timedelta(days=30)
        else:
            # If no clear pattern, default to anchor_date
            calculated_date = anchor_date

        return calculated_date

    @staticmethod
    def generate_icalendar(tasks: List[CareTimelineTask]) -> str:
        """
        Exports approved tasks as standard RFC 5545 iCalendar string.
        """
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//CareSync AI//Care Timeline Calendar//EN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH"
        ]

        def _escape_ical(text: str) -> str:
            if not text:
                return ""
            return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", " ").replace("\r", "")

        for t in tasks:
            if t.due_date and t.verification_status == VerificationStatus.APPROVED.value:
                dt_str = t.due_date.strftime("%Y%m%d")
                summary = _escape_ical(t.title)
                desc = _escape_ical(t.description or "")
                lines.extend([
                    "BEGIN:VEVENT",
                    f"UID:{t.id}@caresync.ai",
                    f"DTSTAMP:{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
                    f"DTSTART;VALUE=DATE:{dt_str}",
                    f"SUMMARY:{summary}",
                    f"DESCRIPTION:{desc}",
                    "STATUS:CONFIRMED",
                    "END:VEVENT"
                ])

        lines.append("END:VCALENDAR")
        return "\r\n".join(lines)
