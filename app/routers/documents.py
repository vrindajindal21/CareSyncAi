import os
import uuid
from typing import List, Optional
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, BackgroundTasks, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.models import (
    User, MedicalDocument, ExtractedEntity, ProcessingStatus, DocumentType, CareTimelineTask
)
from app.schemas.schemas import DocumentOut, ExtractedEntityOut
from app.services.auth_service import get_current_user, check_patient_access
from app.services.document_parser import DocumentParserService
from app.services.timeline_service import TimelineService

router = APIRouter(prefix="/documents", tags=["Medical Documents"])

@router.post("/upload", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    patient_id: str = Form(...),
    document_type: str = Form("DISCHARGE_SUMMARY"),
    document_date: Optional[date] = Form(None),
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Uploads a medical document (PDF, PNG, JPG), validates file size and format,
    stores securely, and triggers the extraction pipeline.
    """
    check_patient_access(patient_id, current_user, db, required_permission="EDIT_APPROVE")

    file_bytes = await file.read()
    is_valid, error_msg = DocumentParserService.validate_file(file.filename, file_bytes)
    if not is_valid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_msg)

    doc_id = str(uuid.uuid4())
    ext = os.path.splitext(file.filename)[1].lower()
    saved_filename = f"{doc_id}{ext}"
    saved_path = os.path.join(settings.UPLOAD_DIR, saved_filename)

    with open(saved_path, "wb") as f:
        f.write(file_bytes)

    dtype = document_type.upper()
    if dtype not in [d.value for d in DocumentType]:
        dtype = DocumentType.DISCHARGE_SUMMARY.value

    doc = MedicalDocument(
        id=doc_id,
        patient_id=patient_id,
        uploaded_by_user_id=current_user.id,
        original_filename=file.filename,
        file_path=saved_path,
        mime_type=file.content_type or "application/octet-stream",
        document_type=dtype,
        document_date=document_date,
        processing_status=ProcessingStatus.UPLOADED.value
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    # Process extraction synchronously for immediate demo responsiveness or queued
    TimelineService.process_and_extract_document(doc.id, db)
    db.refresh(doc)

    entities_count = db.query(ExtractedEntity).filter(ExtractedEntity.document_id == doc.id).count()
    doc_out = DocumentOut.model_validate(doc)
    doc_out.entities_count = entities_count
    return doc_out

@router.get("/patient/{patient_id}", response_model=List[DocumentOut])
def get_patient_documents(
    patient_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    check_patient_access(patient_id, current_user, db, required_permission="VIEW_ONLY")
    docs = db.query(MedicalDocument).filter(MedicalDocument.patient_id == patient_id).order_by(MedicalDocument.created_at.desc()).all()
    results = []
    for d in docs:
        count = db.query(ExtractedEntity).filter(ExtractedEntity.document_id == d.id).count()
        d_out = DocumentOut.model_validate(d)
        d_out.entities_count = count
        results.append(d_out)
    return results

@router.get("/{document_id}", response_model=DocumentOut)
def get_document_details(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    doc = db.query(MedicalDocument).filter(MedicalDocument.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    check_patient_access(doc.patient_id, current_user, db, required_permission="VIEW_ONLY")
    count = db.query(ExtractedEntity).filter(ExtractedEntity.document_id == doc.id).count()
    d_out = DocumentOut.model_validate(doc)
    d_out.entities_count = count
    return d_out

@router.get("/{document_id}/entities", response_model=List[ExtractedEntityOut])
def get_document_entities(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    doc = db.query(MedicalDocument).filter(MedicalDocument.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    check_patient_access(doc.patient_id, current_user, db, required_permission="VIEW_ONLY")

    entities = db.query(ExtractedEntity).filter(ExtractedEntity.document_id == document_id).all()
    return entities

@router.get("/{document_id}/renders")
def get_document_renders(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    doc = db.query(MedicalDocument).filter(MedicalDocument.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    check_patient_access(doc.patient_id, current_user, db, required_permission="VIEW_ONLY")

    render_folder = os.path.join(settings.RENDER_DIR, document_id)
    if not os.path.exists(render_folder):
        # Trigger render if missing
        DocumentParserService.render_pdf_pages_to_images(doc.file_path, doc.id)

    images = []
    if os.path.exists(render_folder):
        files = sorted(os.listdir(render_folder))
        for f in files:
            if f.endswith(".png"):
                images.append(f"/static/renders/{document_id}/{f}")

    return {"document_id": document_id, "pages": images, "page_count": len(images)}

@router.delete("/{document_id}", status_code=status.HTTP_200_OK)
def delete_document(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    doc = db.query(MedicalDocument).filter(MedicalDocument.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    check_patient_access(doc.patient_id, current_user, db, required_permission="EDIT_APPROVE")

    # Find and delete any unverified draft tasks associated with this document's entities
    entity_ids = [e.id for e in doc.extracted_entities]
    if entity_ids:
        unverified_tasks = db.query(CareTimelineTask).filter(
            CareTimelineTask.extracted_entity_id.in_(entity_ids),
            CareTimelineTask.verification_status.in_(["UNVERIFIED", "FLAGGED_AMBIGUOUS"])
        ).all()
        for ut in unverified_tasks:
            db.delete(ut)

    # Delete physical file
    if os.path.exists(doc.file_path):
        try:
            os.remove(doc.file_path)
        except Exception:
            pass

    # Delete renders
    render_folder = os.path.join(settings.RENDER_DIR, document_id)
    if os.path.exists(render_folder):
        try:
            for f in os.listdir(render_folder):
                os.remove(os.path.join(render_folder, f))
            os.rmdir(render_folder)
        except Exception:
            pass

    db.delete(doc)
    db.commit()
    return {"message": "Document, preview renders, and unverified draft tasks deleted successfully."}
