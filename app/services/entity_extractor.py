import re
from datetime import datetime, date, timedelta
from typing import List, Dict, Any, Optional, Tuple
import json

class EntityExtractorService:
    # Common medical dosage forms
    FORM_PATTERNS = r"(?:Tab|Tablet|Cap|Capsule|Inj|Injection|Syp|Syrup|Oint|Ointment|Drops)\b\.?"
    
    # Common frequencies
    FREQ_PATTERNS = [
        (r"\bOD\b|\bonce daily\b|\b1 time daily\b", "Once Daily (OD)"),
        (r"\bBD\b|\bBID\b|\btwice daily\b|\b2 times daily\b", "Twice Daily (BD)"),
        (r"\bTDS\b|\bTID\b|\bthrice daily\b|\b3 times daily\b", "Thrice Daily (TDS)"),
        (r"\bQID\b|\b4 times daily\b", "Four Times Daily (QID)"),
        (r"\bSOS\b|\bas needed\b|\bPRN\b", "As Needed (SOS)"),
        (r"\bHS\b|\bat bedtime\b|\bat night\b", "At Bedtime (HS)")
    ]

    # Common timing instructions
    TIMING_PATTERNS = [
        (r"\bbefore (?:meals?|breakfast|food)\b|\bac\b", "Before Meals"),
        (r"\bafter (?:meals?|breakfast|lunch|dinner|food)\b|\bpc\b", "After Meals"),
        (r"\bwith (?:meals?|food)\b", "With Meals")
    ]

    # Relative date patterns
    RELATIVE_DATE_PATTERNS = [
        (r"(?:after|in|within)\s+(\d+)\s+days?", "days"),
        (r"(?:after|in|within)\s+(\d+)\s+weeks?", "weeks"),
        (r"(?:after|in|within)\s+(\d+)\s+months?", "months"),
        (r"(?:after|in)\s+(a|one)\s+week", "weeks_1"),
        (r"(?:after|in)\s+(a|one)\s+month", "months_1"),
        (r"(?:next\s+week)", "weeks_1")
    ]

    # Date parsing patterns
    DATE_REGEXES = [
        r"(\d{4}-\d{2}-\d{2})",                       # 2026-11-10
        r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",           # 10/11/2026 or 10-11-2026
        r"(\d{1,2}[\s\-]+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s\-,]+\d{2,4})" # 10-Nov-2026 or 10 Nov 2026
    ]

    @classmethod
    def extract_from_pages(cls, pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        extracted_entities = []

        for page in pages:
            page_num = page.get("page_number", 1)
            blocks = page.get("blocks", [])

            for block in blocks:
                text = block.get("text", "")
                bbox = block.get("bbox")
                lines = [l.strip() for l in text.split("\n") if l.strip()]

                for line in lines:
                    entity = cls._classify_and_extract_line(line, page_num, bbox)
                    if entity:
                        extracted_entities.append(entity)

        return extracted_entities

    @classmethod
    def _classify_and_extract_line(cls, line: str, page_num: int, bbox: Optional[List[float]]) -> Optional[Dict[str, Any]]:
        line_clean = line.strip()
        if len(line_clean) < 4:
            return None

        # Ignore common non-clinical header/footer text, narrative history paragraphs, and signature lines
        if re.search(r"^(?:Page \d+|Hospital Name|Patient Name|Reg No|Phone|Date:?$|Authorized Signatory|Department of|Age\s*/\s*Sex|IPD No|Admission Date|Discharge Date|Consultant:|Patient presented with|Diagnosed with|Discharged in)", line_clean, re.I):
            return None

        # Ignore ALL-CAPS section headings (e.g., "INVESTIGATIONS & LABORATORY FOLLOW-UP", "FOLLOW-UP CLINIC APPOINTMENTS")
        alpha_chars = re.sub(r"[^A-Za-z]", "", line_clean)
        if len(alpha_chars) >= 6 and alpha_chars.isupper() and not re.search(r"\d", line_clean):
            return None

        # 1. Explicit Medication (dosage form keyword like Tab/Cap/Inj/Syp/Oint)
        med_match = re.search(r"(?:Tab|Tablet|Cap|Capsule|Inj|Injection|Syp|Syrup|Oint|Ointment|Drops)\b\.?\s+([A-Za-z0-9\-\+ ]+)", line_clean, re.I)
        if med_match:
            return cls._parse_medication(line_clean, page_num, bbox)

        # 2. Check for Emergency / Dietary / General Care Instructions BEFORE bare strength or generic "report" matching
        # (prevents "Salt restriction < 2g/day" from becoming medication "Strict low 2g", and "Report immediately to emergency" from becoming LAB_ORDER)
        if re.search(
            r"\b(?:emergency|report immediately|seek immediate|sudden breathlessness|chest discomfort|red flag|diet|diabetic diet|sodium|salt restriction|weight charting|blood pressure and body weight|wound|dressing|suture|rest|exercise|physiotherapy|avoid|take plenty of fluids)\b",
            line_clean, re.I
        ):
            return cls._parse_instruction(line_clean, page_num, bbox)

        # 3. Bare strength medication fallback (only if not diet/lab/vitals)
        strength_match = re.search(r"\b(\d+(?:\.\d+)?\s*(?:mg|gm|g|ml|mcg|iu|units?|%))\b", line_clean, re.I)
        if strength_match and not re.search(r"\b(?:HbA1c|weight|height|BP|blood pressure|pulse|creatinine|salt|sodium|diet|sugar|glucose|fasting)\b", line_clean, re.I):
            return cls._parse_medication(line_clean, page_num, bbox)

        # 4. Check for Lab Tests / Diagnostics (require specific lab phrasing for "report")
        lab_match = re.search(
            r"\b(?:Repeat|Review with|Test|Lab|Laboratory|Investigation|Lab Report|Blood Report|Diagnostic Report|Profile|Check|RFT|LFT|CBC|KFT|HbA1c|Creatinine|Electrolytes|ECG|ECHO|USG|Ultrasound|X-ray|MRI|CT Scan|Urine Routine|Lipid Profile|Blood Sugar|FBS|PPBS)\b",
            line_clean, re.I
        )
        if lab_match:
            return cls._parse_lab_test(line_clean, page_num, bbox)

        # 5. Check for Appointments / Follow-ups
        appt_match = re.search(
            r"\b(?:Follow[\s\-]?up|Review|Visit|Consult|OPD|Clinic|Appointment|Come for checkup|See Dr\.?)\b",
            line_clean, re.I
        )
        if appt_match:
            return cls._parse_appointment(line_clean, page_num, bbox)

        # 6. Remaining General Care Instructions (e.g., fasting note)
        if re.search(r"\b(?:Fasting)\b", line_clean, re.I):
            return cls._parse_instruction(line_clean, page_num, bbox)

        return None

    @classmethod
    def _parse_medication(cls, line: str, page_num: int, bbox: Optional[List[float]]) -> Dict[str, Any]:
        # Extract title / drug name
        # Clean leading numbers or bullets
        clean_text = re.sub(r"^[\d\.\-\*\•\)\(]+\s*", "", line)

        # Extract strength/dose
        strength_match = re.search(r"\b(\d+(?:\.\d+)?\s*(?:mg|gm|g|ml|mcg|iu|units?|%))\b", clean_text, re.I)
        dosage = strength_match.group(1) if strength_match else None

        # Extract frequency
        frequency = None
        for pattern, freq_label in cls.FREQ_PATTERNS:
            if re.search(pattern, clean_text, re.I):
                frequency = freq_label
                break

        # Check for timing notes (before meals, after meals)
        timing = None
        for pattern, time_label in cls.TIMING_PATTERNS:
            if re.search(pattern, clean_text, re.I):
                timing = time_label
                break

        if timing and frequency:
            frequency = f"{frequency} ({timing})"
        elif timing and not frequency:
            frequency = timing

        # Extract duration
        duration_match = re.search(r"(?:x|for)\s+(\d+\s+(?:days?|weeks?|months?))", clean_text, re.I)
        duration = duration_match.group(1) if duration_match else None

        # Guess-free safety rule:
        is_ambiguous = False
        ambiguity_reasons = []

        if not dosage:
            is_ambiguous = True
            ambiguity_reasons.append("Dosage/strength not explicitly specified in text")
        if not frequency:
            is_ambiguous = True
            ambiguity_reasons.append("Frequency (e.g., OD/BD) not specified in text")

        # Drug name extraction
        drug_name_match = re.search(r"^([A-Za-z0-9\-\.\s]+?)(?:\d+\s*(?:mg|gm|ml)|(?:\s*-\s*)|(?:\bOD\b|\bBD\b|\bTDS\b)|$)", clean_text, re.I)
        drug_name = drug_name_match.group(1).strip() if drug_name_match else clean_text[:40].strip()
        if not drug_name:
            drug_name = clean_text[:40].strip()

        title = f"{drug_name} {dosage or ''}".strip()

        data_json = {
            "drug_name": drug_name,
            "dosage": dosage,
            "frequency": frequency,
            "duration": duration,
            "instructions": clean_text
        }

        return {
            "entity_category": "MEDICATION",
            "title": title,
            "raw_text": line,
            "extracted_data_json": json.dumps(data_json),
            "confidence_score": 0.95 if (dosage and frequency) else 0.70,
            "is_ambiguous": is_ambiguous,
            "ambiguity_reason": "; ".join(ambiguity_reasons) if ambiguity_reasons else None,
            "source_reference": {
                "page_number": page_num,
                "bounding_box": json.dumps(bbox) if bbox else None,
                "verbatim_source_text": line
            },
            "dosage": dosage,
            "frequency": frequency,
            "duration": duration,
            "due_date": None,
            "is_relative_date": False,
            "relative_date_string": None
        }

    @classmethod
    def _clean_title(cls, text: str, max_len: int = 120) -> str:
        t = text.strip()
        if len(t) <= max_len:
            return t
        cut = t[:max_len].rsplit(" ", 1)[0]
        return (cut if len(cut) >= 40 else t[:max_len]).rstrip(".,;:") + "…"

    @classmethod
    def _parse_lab_test(cls, line: str, page_num: int, bbox: Optional[List[float]]) -> Dict[str, Any]:
        clean_text = re.sub(r"^[\d\.\-\*\•\)\(]+\s*", "", line)
        title = cls._clean_title(clean_text)

        # Date checking
        due_date, is_rel, rel_str = cls._extract_temporal_info(clean_text)

        is_ambiguous = False
        ambiguity_reasons = []
        if is_rel:
            is_ambiguous = True
            ambiguity_reasons.append(f"Contains relative timeframe '{rel_str}' without anchor date")
        elif not due_date:
            is_ambiguous = True
            ambiguity_reasons.append("No specific scheduled date specified")

        data_json = {
            "test_name": title,
            "raw_line": clean_text,
            "is_relative_date": is_rel,
            "relative_string": rel_str
        }

        return {
            "entity_category": "LAB_TEST",
            "title": title,
            "raw_text": line,
            "extracted_data_json": json.dumps(data_json),
            "confidence_score": 0.90 if due_date else 0.75,
            "is_ambiguous": is_ambiguous,
            "ambiguity_reason": "; ".join(ambiguity_reasons) if ambiguity_reasons else None,
            "source_reference": {
                "page_number": page_num,
                "bounding_box": json.dumps(bbox) if bbox else None,
                "verbatim_source_text": line
            },
            "dosage": None,
            "frequency": None,
            "duration": None,
            "due_date": due_date,
            "is_relative_date": is_rel,
            "relative_date_string": rel_str
        }

    @classmethod
    def _parse_appointment(cls, line: str, page_num: int, bbox: Optional[List[float]]) -> Dict[str, Any]:
        clean_text = re.sub(r"^[\d\.\-\*\•\)\(]+\s*", "", line)
        title = cls._clean_title(clean_text)

        due_date, is_rel, rel_str = cls._extract_temporal_info(clean_text)

        due_time = cls._extract_time(clean_text)

        is_ambiguous = False
        ambiguity_reasons = []
        if is_rel:
            is_ambiguous = True
            ambiguity_reasons.append(f"Relative follow-up interval '{rel_str}' requires anchor date")
        elif not due_date:
            is_ambiguous = True
            ambiguity_reasons.append("No specific calendar date stated")

        data_json = {
            "appointment_detail": title,
            "raw_line": clean_text,
            "is_relative_date": is_rel,
            "relative_string": rel_str,
            "due_time": due_time.strftime("%H:%M") if due_time else None
        }

        return {
            "entity_category": "APPOINTMENT",
            "title": title,
            "raw_text": line,
            "extracted_data_json": json.dumps(data_json),
            "confidence_score": 0.90 if due_date else 0.70,
            "is_ambiguous": is_ambiguous,
            "ambiguity_reason": "; ".join(ambiguity_reasons) if ambiguity_reasons else None,
            "source_reference": {
                "page_number": page_num,
                "bounding_box": json.dumps(bbox) if bbox else None,
                "verbatim_source_text": line
            },
            "dosage": None,
            "frequency": None,
            "duration": None,
            "due_date": due_date,
            "due_time": due_time,
            "is_relative_date": is_rel,
            "relative_date_string": rel_str
        }

    @classmethod
    def _parse_instruction(cls, line: str, page_num: int, bbox: Optional[List[float]]) -> Dict[str, Any]:
        clean_text = re.sub(r"^[\d\.\-\*\•\)\(]+\s*", "", line)
        title = cls._clean_title(clean_text)

        due_date, is_rel, rel_str = cls._extract_temporal_info(clean_text)
        due_time = cls._extract_time(clean_text)

        data_json = {
            "instruction": clean_text
        }

        return {
            "entity_category": "INSTRUCTION",
            "title": title,
            "raw_text": line,
            "extracted_data_json": json.dumps(data_json),
            "confidence_score": 0.85,
            "is_ambiguous": False,
            "ambiguity_reason": None,
            "source_reference": {
                "page_number": page_num,
                "bounding_box": json.dumps(bbox) if bbox else None,
                "verbatim_source_text": line
            },
            "dosage": None,
            "frequency": None,
            "duration": None,
            "due_date": due_date,
            "due_time": due_time,
            "is_relative_date": is_rel,
            "relative_date_string": rel_str
        }

    @classmethod
    def _extract_time(cls, text: str):
        # Look for 10:00 AM, 10:00AM, 14:30, etc.
        m = re.search(r"\b(\d{1,2}:\d{2})\s*(AM|PM|am|pm)?\b", text)
        if m:
            time_part = m.group(1)
            ampm_part = m.group(2)
            try:
                if ampm_part:
                    return datetime.strptime(f"{time_part} {ampm_part.upper()}", "%I:%M %p").time()
                else:
                    return datetime.strptime(time_part, "%H:%M").time()
            except Exception:
                pass
        return None

    @classmethod
    def _extract_temporal_info(cls, text: str) -> Tuple[Optional[date], bool, Optional[str]]:
        """
        Extracts absolute date if present, or relative date interval if present.
        Returns: (parsed_date, is_relative, relative_string)
        """
        # 1. Check relative date patterns
        for pattern, unit in cls.RELATIVE_DATE_PATTERNS:
            m = re.search(pattern, text, re.I)
            if m:
                return None, True, m.group(0).strip()

        # 2. Check absolute dates
        for r in cls.DATE_REGEXES:
            m = re.search(r, text, re.I)
            if m:
                date_str = m.group(1).strip()
                parsed = cls._parse_date_string(date_str)
                if parsed:
                    return parsed, False, None

        return None, False, None

    @classmethod
    def _parse_date_string(cls, date_str: str) -> Optional[date]:
        for fmt in (
            "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y",
            "%d/%m/%y", "%d-%m-%y",
            "%d %b %Y", "%d %B %Y",
            "%d-%b-%Y", "%d-%B-%Y", "%d-%b-%y"
        ):
            try:
                return datetime.strptime(date_str, fmt).date()
            except ValueError:
                continue
        return None
