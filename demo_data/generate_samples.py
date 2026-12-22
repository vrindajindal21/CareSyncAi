import os
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

def create_sample_discharge_pdf(output_path: str):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    doc = SimpleDocTemplate(
        output_path,
        pagesize=letter,
        rightMargin=40,
        leftMargin=40,
        topMargin=40,
        bottomMargin=40
    )

    styles = getSampleStyleSheet()
    
    # Custom styles
    header_style = ParagraphStyle(
        'HospitalHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=18,
        leading=22,
        textColor=colors.HexColor('#0D5C75'),
        alignment=1
    )
    subhead_style = ParagraphStyle(
        'HospitalSubhead',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10,
        leading=14,
        textColor=colors.HexColor('#475569'),
        alignment=1
    )
    section_heading = ParagraphStyle(
        'SectionHead',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=12,
        leading=16,
        textColor=colors.HexColor('#0D5C75'),
        spaceBefore=10,
        spaceAfter=4
    )
    body_style = ParagraphStyle(
        'Body',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10,
        leading=14,
        textColor=colors.HexColor('#0F172A')
    )
    bold_body = ParagraphStyle(
        'BoldBody',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=10,
        leading=14,
        textColor=colors.HexColor('#0F172A')
    )

    story = []

    # Hospital Header
    story.append(Paragraph("APEX MEMORIAL SUPER SPECIALTY HOSPITAL", header_style))
    story.append(Paragraph("Department of Internal Medicine & Cardiology | New Delhi, India", subhead_style))
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=2, color=colors.HexColor('#0D5C75'), spaceAfter=12))

    # Patient Details Table
    patient_data = [
        [
            Paragraph("<b>Patient Name:</b> Satish Kumar Sharma", body_style),
            Paragraph("<b>Age / Sex:</b> 68 Yrs / Male", body_style),
            Paragraph("<b>IPD No:</b> APX-892014", body_style)
        ],
        [
            Paragraph("<b>Admission Date:</b> 20-Oct-2026", body_style),
            Paragraph("<b>Discharge Date:</b> 25-Oct-2026", body_style),
            Paragraph("<b>Consultant:</b> Dr. P. K. Mehta (Cardiology)", body_style)
        ]
    ]
    t = Table(patient_data, colWidths=[200, 150, 180])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,-1), colors.HexColor('#F8FAFC')),
        ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor('#E2E8F0')),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
    ]))
    story.append(t)
    story.append(Spacer(1, 12))

    # Discharge Diagnosis
    story.append(Paragraph("DISCHARGE DIAGNOSIS & CLINICAL SUMMARY", section_heading))
    story.append(Paragraph(
        "Patient presented with acute dyspnea, bilateral lower limb edema, and elevated fasting blood glucose. "
        "Diagnosed with Acute Decompensated Heart Failure (NYHA Class III, resolved with IV diuretics) "
        "and Type 2 Diabetes Mellitus with mild baseline renal insufficiency. Discharged in stable condition.",
        body_style
    ))
    story.append(Spacer(1, 10))

    # Discharge Medications
    story.append(Paragraph("MEDICATIONS PRESCRIBED ON DISCHARGE", section_heading))
    meds = [
        "1. Tab Pantocid 40mg - 1 tablet OD before breakfast x 14 days.",
        "2. Tab Metformin 500mg - 1 tablet BD after meals x 30 days.",
        "3. Tab Wysolone - Taper as advised by physician.",  # Notice: Intentionally ambiguous!
        "4. Tab Lasix 20mg - 1 tablet OD in morning."
    ]
    for m in meds:
        story.append(Paragraph(m, body_style))
        story.append(Spacer(1, 3))

    story.append(Spacer(1, 10))

    # Diagnostic Follow-up Orders
    story.append(Paragraph("INVESTIGATIONS & LABORATORY FOLLOW-UP", section_heading))
    labs = [
        "• Repeat Serum Creatinine & Electrolytes in 2 weeks.", # Relative unanchored date!
        "• Fasting Blood Sugar (FBS) every Monday morning.",
        "• Repeat HbA1c test after 3 months."
    ]
    for l in labs:
        story.append(Paragraph(l, body_style))
        story.append(Spacer(1, 3))

    story.append(Spacer(1, 10))

    # Scheduled Clinic Appointments
    story.append(Paragraph("FOLLOW-UP CLINIC APPOINTMENTS", section_heading))
    appts = [
        "1. Follow-up in Cardiology OPD after 2 weeks with Dr. P. K. Mehta.", # Relative unanchored follow-up
        "2. Review in Diabetes Clinic on 10-Nov-2026 at 10:00 AM.",          # Scheduled date
        "3. Consult Dietician OPD on 10-Nov-2026 at 10:00 AM."               # Collision with #2!
    ]
    for a in appts:
        story.append(Paragraph(a, body_style))
        story.append(Spacer(1, 3))

    story.append(Spacer(1, 10))

    # General Instructions
    story.append(Paragraph("GENERAL CARE & DIETARY INSTRUCTIONS", section_heading))
    story.append(Paragraph(
        "• Strict low-sodium diabetic diet (Salt restriction < 2g/day).<br/>"
        "• Daily blood pressure and body weight charting.<br/>"
        "• Report immediately to emergency if sudden breathlessness or chest discomfort recurs.",
        body_style
    ))

    story.append(Spacer(1, 20))
    story.append(Paragraph("Authorized Signatory: ________________________ (Dr. P. K. Mehta, MD DM)", bold_body))

    doc.build(story)
    print(f"Sample discharge PDF successfully created at: {output_path}")

if __name__ == "__main__":
    out_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample_discharge_summary.pdf")
    create_sample_discharge_pdf(out_file)
