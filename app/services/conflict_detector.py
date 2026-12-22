from typing import List, Dict, Any, Optional
from datetime import date
from app.models.models import CareTimelineTask, TaskType

class ConflictDetectorService:
    @staticmethod
    def analyze_task_conflicts(tasks: List[CareTimelineTask]) -> List[CareTimelineTask]:
        """
        Analyzes a list of tasks for operational conflicts:
        - Same-day appointment scheduling collisions
        - Duplicate active medications with conflicting instructions
        - Fasting prerequisite timing conflicts
        - Relative dates lacking calendar anchors
        """
        # Map tasks by type and date
        medications_by_name: Dict[str, List[CareTimelineTask]] = {}
        appointments_by_date: Dict[date, List[CareTimelineTask]] = {}

        for task in tasks:
            # Clear previous transient conflict flags
            task.conflict_flag = None

            # Ignore rejected/discarded or completed tasks for active conflict analysis
            if task.verification_status in ("REJECTED", "COMPLETED"):
                continue

            # 1. Check relative date ambiguity
            if task.is_relative_date and not task.due_date:
                task.conflict_flag = f"Unanchored Relative Date: Requires anchor date for '{task.relative_date_string}'"
                continue

            # 2. Check Fasting Lab timing
            if task.task_type == TaskType.LAB_ORDER.value:
                title_lower = (task.title or "").lower()
                desc_lower = (task.description or "").lower()
                if "fasting" in title_lower or "fbs" in title_lower or "fasting" in desc_lower:
                    if task.due_time and task.due_time.hour >= 13:
                        task.conflict_flag = "Prerequisite Conflict: Fasting blood test scheduled after 1:00 PM."

            # Group medications
            if task.task_type == TaskType.MEDICATION.value:
                # Normalize drug name
                clean_name = (task.title or "").split()[0].lower()
                if len(clean_name) > 3:
                    medications_by_name.setdefault(clean_name, []).append(task)

            # Group appointments
            if task.task_type == TaskType.APPOINTMENT.value and task.due_date:
                appointments_by_date.setdefault(task.due_date, []).append(task)

        # 3. Detect duplicate medications with conflicting frequencies/dosages
        for name, med_list in medications_by_name.items():
            if len(med_list) > 1:
                # Check if dosage or frequency differs
                doses = set((m.dosage or "").strip().lower() for m in med_list)
                freqs = set((m.frequency or "").strip().lower() for m in med_list)
                if len(doses) > 1 or len(freqs) > 1:
                    for m in med_list:
                        m.conflict_flag = f"Conflicting Medication Order: Multiple differing instructions found for '{name.capitalize()}'"

        # 4. Detect appointment schedule collisions
        for appt_date, appt_list in appointments_by_date.items():
            if len(appt_list) > 1:
                # If times are identical or both have no time specified
                for i in range(len(appt_list)):
                    for j in range(i + 1, len(appt_list)):
                        a1, a2 = appt_list[i], appt_list[j]
                        if a1.due_time == a2.due_time:
                            msg = f"Scheduling Collision: Multiple appointments on {appt_date} at the same time."
                            a1.conflict_flag = msg
                            a2.conflict_flag = msg

        return tasks
