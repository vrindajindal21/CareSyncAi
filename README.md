# CareSync AI — AI-Powered Personalized Care Timeline & Health Task Orchestrator

**MCA Capstone Project** | AI Fundamentals & Python Programming  
**Team:** Team Rocket, MCA E, Batch 2026–2028, KIET University.

---

## 1. Overview & Problem Addressed

Post-hospitalization patients and family caregivers are overwhelmed by fragmented medical documents: physical discharge summaries, handwritten doctor slips, diagnostic laboratory reports, and verbal outpatient instructions. Non-clinical caregivers struggle to know **what** needs to be done, **when**, and in **what order**.

**CareSync AI** is a safety-first, decision-support prototype that ingests medical documents, extracts actionable healthcare events (medications, appointments, laboratory tests, and instructions) with **100% source traceability**, detects operational scheduling conflicts, flags ambiguous instructions, and requires **human verification** before items become approved on an interactive chronological care timeline.

---

## 2. Core Implemented Features

1. **Authentication & Role-Based Access Control (RBAC):**
   - Supports `PATIENT`, `CAREGIVER`, and `CLINICIAN` roles.
   - Granular caregiver relationship delegation (`VIEW_ONLY` vs. `EDIT_APPROVE`).
   - Cross-patient boundary security preventing unauthorized access.
2. **Medical Document Ingestion & Page Rendering:**
   - Ingestion of PDF, PNG, JPG records (up to 10 MB limit).
   - High-resolution page rendering to PNGs for instant side-by-side split-screen viewing.
3. **Traceable Clinical Entity Extraction:**
   - Extracts Medications, Lab Orders, Appointments, and General Care Instructions.
   - **Zero-Guessing Safety Rule:** Missing dosages or frequencies are stored as `None`/`null` and flagged `FLAGGED_AMBIGUOUS`. The system never fabricates clinical details.
   - **100% Source Traceability:** Every task persistently binds to document ID, page number, line coordinates, and verbatim source snippet.
4. **Ambiguity & Conflict Engine:**
   - Unanchored relative dates (e.g., *"Repeat in 2 weeks"*) are placed in a dedicated queue with an interactive date calculator modal.
   - Same-day appointment scheduling collisions (e.g., two clinics at the same hour) are automatically flagged with warning banners.
5. **Side-by-Side Verification Hub (Screen S-04):**
   - Split-screen workspace: Draft task cards on left; interactive rendered document canvas with active yellow highlight box on right.
   - Human verification actions: `Approve`, `Edit`, `Reject`.
6. **Chronological Care Timeline & Adherence History:**
   - Visual distinction: `UNVERIFIED` (Amber), `APPROVED` (Green), `FLAGGED` (Red), `COMPLETED` (Gray).
   - Interactive checkbox marking tasks as completed or skipped with timestamped audit trail.
7. **iCalendar (.ics) RFC 5545 Export:**
   - Export approved care timeline tasks into Apple Calendar, Google Calendar, or Outlook.

---

## 3. Technology Stack

- **Backend:** Python 3.11+ / 3.12, FastAPI, SQLAlchemy ORM, Pydantic v2
- **Document Processing & OCR:** PyMuPDF (`fitz`), Pillow, Tesseract OCR (`pytesseract`), ReportLab
- **Database:** SQLite (with WAL mode & enforced Foreign Key constraints) / PostgreSQL ready
- **Frontend:** Responsive Healthcare SPA (Vanilla JS + Modern Accessible CSS, WCAG 2.1 AA compliant)
- **Zero Paid Cloud Dependencies:** Runs completely locally without third-party API keys or paid services.

---

## 4. Installation & Quick Start

### Prerequisites
- Python 3.11 or 3.12
- Pip and virtualenv (optional)

### Setup Instructions

1. **Clone or navigate to the project directory:**
   ```powershell
   cd "e:\team robot ai mse\project"
   ```

2. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```

3. **Generate synthetic test discharge summary PDF:**
   ```powershell
   python demo_data/generate_samples.py
   ```

4. **Run the Automated Verification Test Suite:**
   ```powershell
   python run_tests.py
   ```
   *(Or using pytest: `pytest -v`)*

5. **Start the CareSync AI Application Server:**
   ```powershell
   python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

6. **Open in Browser:**
   Navigate to: [http://127.0.0.1:8000](http://127.0.0.1:8000)

---

## 5. Step-by-Step Live Demonstration Walkthrough

1. **Access Application:**
   - Open [http://127.0.0.1:8000](http://127.0.0.1:8000).
   - Sign in using prefilled demo credentials:
     - **Email:** `caregiver.rajesh@example.com`
     - **Password:** `password123`
     - Click **Sign In to CareSync AI**.

2. **Upload Medical Document:**
   - Click **+ Upload Document** in the top navigation bar.
   - Drag and drop or browse to select the synthetic sample PDF at:  
     `demo_data/sample_discharge_summary.pdf`.
   - Check the authorization confirmation checkbox and click **Upload & Extract Health Tasks**.

3. **Inspect Side-by-Side Review Hub:**
   - Notice the split-screen view:
     - **Left Pane:** Extracted draft tasks.
     - **Right Pane:** The rendered discharge summary.
   - Notice **Tab Wysolone**: Marked `NEEDS CLARIFICATION` with dosage set to `null` (demonstrating the Zero-Guessing rule).
   - Notice **Serum Creatinine Test**: Flagged `PENDING DATE ANCHOR` for *"Repeat in 2 weeks"*.
   - Click **Set Anchor Date** on the Serum Creatinine card. Select Discharge Date (`2026-10-25`), interval `14 days`, and confirm calculation (`2026-11-08`).

4. **Verify Operational Conflicts:**
   - Return to the **Timeline**.
   - Notice the red alert banner on the appointments for `10-Nov-2026`:
     *"Scheduling Collision: Multiple appointments on 2026-11-10 at the same time."* (Diabetes Clinic and Dietician OPD).

5. **Approve Tasks & Mark Adherence:**
   - Click **✓ Approve Task** on verified items. The badge turns green (`APPROVED`).
   - Click the completion checkbox to record taking medication. Notice the audit log timestamp.

6. **Export Timeline to Calendar:**
   - Click **📅 Export .ICS** in the top navigation bar to download the standard iCalendar file.

---

## 6. Healthcare Safety Guardrails & Compliance Notes

- **Non-Diagnostic Policy:** CareSync AI does not diagnose, triage, or modify treatments.
- **Source Traceability:** Every task generated must have an unalterable link to the verbatim source text and page number.
- **Zero Hallucination of Dosages:** Ambiguous dosages are never filled in by heuristics or language models without human sign-off.
- **Verification Gate:** Unverified tasks cannot be synced or treated as approved until a human reviewer confirms them.

---

## 7. Known Limitations & Future Roadmap

- **Cursive Handwriting:** The current release focuses on digital-native PDFs and machine-printed medical records. Unconstrained cursive handwriting OCR is an explicit research limitation.
- **Direct EHR Integration:** FHIR / HL7 interoperability is scheduled for post-capstone evaluation.
- **Mobile Native Wrapper:** Currently delivered as a responsive PWA; native iOS/Android builds are deferred.
