from fpdf import FPDF

from ..catalog import DISTRICT_DEPARTMENTS, SCORE_DIMENSIONS


def _safe_text(val, limit=None):
    text = str(val if val is not None else "-")
    replacements = {
        "\u2014": "-",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "*",
        "\u20b9": "INR ",
        "\u2192": "->",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    text = text.encode("latin-1", "replace").decode("latin-1")
    if limit and len(text) > limit:
        text = text[: limit - 3] + "..."
    return text


def _page_header(pdf, title, page_num, total_pages=5):
    pdf.set_fill_color(30, 41, 59)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(155, 9, _safe_text(f"  {title}"), fill=True)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 9, _safe_text(f"Page {page_num} of {total_pages}  "), align="R", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(15, 23, 42)
    pdf.ln(3)


def _section_title(pdf, text):
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_fill_color(241, 245, 249)
    pdf.set_text_color(30, 41, 59)
    pdf.cell(0, 7, _safe_text(f" {text}"), fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)


def _kv_row(pdf, key, val, key_w=58):
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(key_w, 6, _safe_text(key, 34), border=1)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 6, _safe_text(val, 85), border=1, new_x="LMARGIN", new_y="NEXT")


def _para(pdf, h, text):
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, h, text, new_x="LMARGIN", new_y="NEXT")


def generate_xai_summary_pdf(application, report, dept_verifications):
    dossier = application.get("citizen_dossier") or {}
    scores = report.get("department_scores") or {}
    explanations = report.get("department_explanations") or {}
    revision = report.get("revision", 1)

    pdf = FPDF()
    pdf.set_auto_page_break(auto=False)

    # ================= PAGE 1: COVER, IDENTITY & DEPARTMENT APPROVALS =================
    pdf.add_page()
    _page_header(pdf, "EDGE-USER OVERALL XAI VERIFICATION & DEPARTMENT DOSSIER REPORT", 1, 5)

    citizen_label = dossier.get("full_name", application.get("applicant_name", "-"))
    ref_id = application.get("application_id", "-")
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, _safe_text(f"Edge User Dossier: {citizen_label} ({ref_id})"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    _para(pdf, 5, _safe_text(
        f"Scope: Overall Multi-Department Verification (All 6 Fog Departments) | "
        f"Report Revision: #{revision} | Generated: {str(report.get('generated_at', ''))[:19]} | XAI Engine: {report.get('engine_used', 'openrouter/free')}"
    ))
    pdf.ln(3)

    _section_title(pdf, "1.1 Citizen Identity & KYC Verification Profile")
    _kv_row(pdf, "Applicant Full Name", dossier.get("full_name", application.get("applicant_name", "-")))
    _kv_row(pdf, "Aadhaar Card Number", dossier.get("aadhaar_number", "-"))
    _kv_row(pdf, "PAN Card Number", dossier.get("pan_number", "-"))
    _kv_row(pdf, "Age / Gender / Phone", f"{dossier.get('age', '-')} yrs / {dossier.get('gender', '-')} / {dossier.get('phone', '-')}")
    _kv_row(pdf, "Address (Village/Mandal/Dist)", f"{dossier.get('village_address', '-')}, {dossier.get('mandal', '-')}, {dossier.get('district', '-')}")
    _kv_row(pdf, "Cryptographic Security", "Trivium Stream Cipher based PQC | Pinata IPFS | Blockchain Audit")
    pdf.ln(4)

    _section_title(pdf, "1.2 District Multi-Department Approval & Rejection Matrix")
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_fill_color(226, 232, 240)
    pdf.cell(55, 7, "Department", border=1, fill=True)
    pdf.cell(28, 7, "Fog Status", border=1, fill=True)
    pdf.cell(0, 7, "Verification Scope & Officer Remarks / Rejection Reason", border=1, fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 8)
    rejected_entries = []
    for dept in DISTRICT_DEPARTMENTS:
        d_info = dept_verifications.get(dept["key"], {})
        st = d_info.get("status", "Pending Fog Approval")
        notes = d_info.get("notes") or dept["scope"]
        if st == "Rejected":
            rejected_entries.append((dept["name"], d_info.get("notes") or "Rejected by District Officer during Fog review."))
        pdf.cell(55, 6.5, _safe_text(dept["name"], 32), border=1)
        pdf.cell(28, 6.5, _safe_text(st, 16), border=1)
        pdf.cell(0, 6.5, _safe_text(notes, 64), border=1, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    _section_title(pdf, "1.3 Executive Assessment & Department Rejection Summary")
    pdf.set_font("Helvetica", "", 9)
    if rejected_entries:
        pdf.set_fill_color(254, 226, 226)
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(0, 6, _safe_text(f"REJECTED DEPARTMENTS ({len(rejected_entries)}):"), fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8.5)
        for d_name, r_reason in rejected_entries:
            _para(pdf, 4.8, _safe_text(f"* {d_name} REJECTED - Why Rejected: {r_reason}", 240))
        pdf.ln(2)
    _para(pdf, 5.2, _safe_text(
        f"Overall Average Department Score: {report.get('average_score', 0)} / 100. "
        f"Overall XAI Readiness: {report.get('standalone_xai_decision', 'Pending')} "
        f"({report.get('standalone_xai_confidence', 80)}% confidence). "
        f"Summary: {report.get('overall_xai_summary', '')}",
        650,
    ))

    # ================= PAGE 2: REVENUE, TRANSPORT & ELECTION ANALYSIS =================
    pdf.add_page()
    _page_header(pdf, "DETAILED ANALYSIS: REVENUE, TRANSPORT (RTO) & CIVIC PARTICIPATION", 2)

    _section_title(pdf, "2.1 Revenue Department: Land Passbook & Income Analysis")
    _kv_row(pdf, "Land Passbook Number", dossier.get("land_passbook_no", "None"))
    _kv_row(pdf, "Survey Number & Extent", f"Survey: {dossier.get('survey_number', '-')} | {dossier.get('land_extent_acres', 0)} Acres")
    _kv_row(pdf, "Land Classification", dossier.get("land_type", "-"))
    _kv_row(pdf, "Annual Household Income", f"INR {dossier.get('annual_income_inr', 0)} ({dossier.get('income_source', '-')})")
    _kv_row(pdf, "Ration / BPL Status", dossier.get("bpl_card_status", "-"))
    _kv_row(pdf, "Revenue & Land Scores", f"Income Score: {scores.get('revenue_income_score', 0)}/100 | Land Score: {scores.get('land_asset_score', 0)}/100")
    pdf.set_font("Helvetica", "", 8.5)
    pdf.ln(2)
    _para(pdf, 5, _safe_text(
        f"XAI Revenue Analysis: {explanations.get('revenue_income_score', '')} "
        f"Asset Attribution: {explanations.get('land_asset_score', '')}",
        550,
    ))
    pdf.ln(4)

    _section_title(pdf, "2.2 Transport (RTO) Department: Vehicle Ownership Analysis")
    _kv_row(pdf, "Vehicles Owned Count", dossier.get("vehicle_count", 0))
    _kv_row(pdf, "Vehicle Type & Model", f"{dossier.get('vehicle_type', 'None')} / {dossier.get('vehicle_model', '-')}")
    _kv_row(pdf, "Registration Number(s)", dossier.get("vehicle_registration_no", "-"))
    _kv_row(pdf, "Estimated Vehicle Value", f"INR {dossier.get('vehicle_estimated_value_inr', 0)}")
    _kv_row(pdf, "Vehicle Ownership Score", f"{scores.get('vehicle_score', 0)} / 100")
    pdf.set_font("Helvetica", "", 8.5)
    pdf.ln(2)
    _para(pdf, 5, _safe_text(f"XAI Transport Analysis: {explanations.get('vehicle_score', '')}", 420))
    pdf.ln(4)

    _section_title(pdf, "2.3 Election & Civic Department: Voter ID & Election Participation")
    _kv_row(pdf, "Voter ID (EPIC) Number", dossier.get("voter_id_number", "-"))
    _kv_row(pdf, "Constituency", dossier.get("constituency", "-"))
    _kv_row(pdf, "Elections Voted Count", f"{dossier.get('elections_voted_count', 0)} (Last Voted: {dossier.get('last_election_year', '-')})")
    _kv_row(pdf, "Participation Notes", dossier.get("voting_participation_notes", "-"))
    _kv_row(pdf, "Civic & Voter Score", f"{scores.get('civic_voter_score', 0)} / 100")
    pdf.set_font("Helvetica", "", 8.5)
    pdf.ln(2)
    _para(pdf, 5, _safe_text(f"XAI Civic Analysis: {explanations.get('civic_voter_score', '')}", 420))

    # ================= PAGE 3: EDUCATION, FAMILY & MEDICAL ANALYSIS =================
    pdf.add_page()
    _page_header(pdf, "DETAILED ANALYSIS: EDUCATION, EMPLOYMENT, FAMILY & MEDICAL RECORDS", 3)

    _section_title(pdf, "3.1 Education & Employment Department Analysis")
    _kv_row(pdf, "Highest Qualification", dossier.get("highest_qualification", "-"))
    _kv_row(pdf, "Institution & Year", f"{dossier.get('institution_name', '-')} ({dossier.get('graduation_year', '-')})")
    _kv_row(pdf, "Academic Percentage / Score", f"{dossier.get('education_percentage', 0)} %")
    _kv_row(pdf, "Employment / Job Status", f"{dossier.get('job_status', '-')} - {dossier.get('employer_or_occupation', '-')}")
    _kv_row(pdf, "Monthly Salary / Earnings", f"INR {dossier.get('monthly_salary_inr', 0)}")
    _kv_row(pdf, "Education & Job Scores", f"Education: {scores.get('education_score', 0)}/100 | Job: {scores.get('employment_job_score', 0)}/100")
    pdf.set_font("Helvetica", "", 8.5)
    pdf.ln(2)
    _para(pdf, 5, _safe_text(
        f"XAI Education & Job Analysis: {explanations.get('education_score', '')} {explanations.get('employment_job_score', '')}",
        500,
    ))
    pdf.ln(4)

    _section_title(pdf, "3.2 Family & Social Welfare Department Analysis")
    _kv_row(pdf, "Family Size & Dependents", f"{dossier.get('family_size', 1)} Members | {dossier.get('dependents_count', 0)} Dependents")
    _kv_row(pdf, "Family Members Details", dossier.get("family_members_details", "-"))
    _kv_row(pdf, "Family Circle Details", dossier.get("family_circle_details", "-"))
    _kv_row(pdf, "Family & Circle Score", f"{scores.get('family_circle_score', 0)} / 100")
    pdf.ln(4)

    _section_title(pdf, "3.3 Health & Medical Department: Severity & Expenditure Analysis")
    _kv_row(pdf, "Blood Group", dossier.get("blood_group", "-"))
    _kv_row(pdf, "Medical Conditions", dossier.get("medical_conditions", "None"))
    _kv_row(pdf, "Medical Expert Certified", "YES - Certified by Medical Expert" if dossier.get("medical_expert_certified") else "No")
    _kv_row(pdf, "Annual Medical Expenditure", f"INR {dossier.get('annual_medical_expenditure_inr', 0)}")
    _kv_row(pdf, "Hospital / Expert Reference", dossier.get("hospital_clinic_details", "-"))
    _kv_row(pdf, "Medical Severity Score", f"{scores.get('medical_need_score', 0)} / 100")
    pdf.set_font("Helvetica", "", 8.5)
    pdf.ln(2)
    try:
        inc = max(1.0, float(dossier.get("annual_income_inr") or 1))
        med = float(dossier.get("annual_medical_expenditure_inr") or 0)
        ratio = round((med / inc) * 100, 1)
    except Exception:
        ratio = 0.0
    _para(pdf, 5, _safe_text(
        f"Medical Burden Ratio: Annual medical spending represents {ratio}% of declared annual income. "
        f"XAI Health Assessment: {explanations.get('medical_need_score', '')}",
        460,
    ))

    # ================= PAGE 4: XAI SCORING, VISUAL BARS & STANDALONE XAI VERDICT =================
    pdf.add_page()
    _page_header(pdf, "OPENROUTER XAI QUANTITATIVE SCORING & STANDALONE DECISION", 4)

    _section_title(pdf, "4.1 Multi-Department Relevance Scores & Visual Profile")
    for key, label, _ in SCORE_DIMENSIONS:
        val = int(scores.get(key, 0))
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.cell(68, 7, _safe_text(label, 38))
        # Draw bar background & fill
        x, y = pdf.get_x(), pdf.get_y() + 1.5
        pdf.set_fill_color(226, 232, 240)
        pdf.rect(x, y, 80, 4, "F")
        pdf.set_fill_color(16, 185, 129) if val >= 50 else pdf.set_fill_color(59, 130, 246)
        pdf.rect(x, y, max(1, (val / 100.0) * 80), 4, "F")
        pdf.set_xy(x + 84, y - 1.5)
        pdf.cell(0, 7, f"{val} / 100", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_fill_color(224, 231, 255)
    pdf.cell(0, 8, _safe_text(f"  OVERALL AVERAGE SCORE: {report.get('average_score', 0)} / 100"), fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)

    _section_title(pdf, "4.2 Standalone XAI Decision (Independent of State Officer Margins)")
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7, _safe_text(
        f"Standalone XAI Verdict: {report.get('standalone_xai_decision', 'Pending')} "
        f"(Confidence: {report.get('standalone_xai_confidence', 80)}%)"
    ), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    _para(pdf, 5, _safe_text(report.get("standalone_xai_rationale", ""), 650))
    pdf.ln(4)

    _section_title(pdf, "4.3 Consistency Flags & Detailed Feature Attributions")
    flags = report.get("anomalies_or_flags") or []
    pdf.set_font("Helvetica", "", 8.5)
    _para(pdf, 5, _safe_text("Flags: " + (", ".join(flags) if flags else "No consistency anomalies detected."), 300))
    pdf.ln(2)
    for key, label, _ in SCORE_DIMENSIONS[:4]:
        _para(pdf, 4.5, _safe_text(f"* {label}: {explanations.get(key, '')}", 210))

    # ================= PAGE 5: EDIT HISTORY, POLICY READINESS & BLOCKCHAIN AUDIT =================
    pdf.add_page()
    _page_header(pdf, "TWO-TIER EDIT HISTORY, POLICY READINESS & BLOCKCHAIN TRACEABILITY", 5)

    _section_title(pdf, "5.1 Remaining Department Feature Attributions")
    pdf.set_font("Helvetica", "", 8.5)
    for key, label, _ in SCORE_DIMENSIONS[4:]:
        _para(pdf, 4.8, _safe_text(f"* {label}: {explanations.get(key, '')}", 220))
    pdf.ln(3)

    _section_title(pdf, "5.2 Two-Tier Edge Edit Request Audit (Fog + Cloud Approved)")
    edits = application.get("update_requests") or []
    pdf.set_font("Helvetica", "", 8.5)
    if edits:
        for idx, upd in enumerate(edits[-5:], start=1):
            _para(pdf, 4.8, _safe_text(
                f"Edit #{idx} [{upd.get('status', 'Recorded')}] ({str(upd.get('submitted_at', ''))[:19]}): {upd.get('reason', '')}",
                220,
            ))
    else:
        pdf.cell(0, 6, "No post-report edit requests recorded for this revision.", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    _section_title(pdf, "5.3 Cross-Tier Traceability Timeline (Edge -> Fog -> Cloud)")
    pdf.set_font("Helvetica", "", 8)
    for item in (application.get("history") or [])[-8:]:
        _para(pdf, 4.5, _safe_text(
            f"[{str(item.get('timestamp', ''))[:19]}] {item.get('action')} ({item.get('actor')}): {item.get('notes')}",
            220,
        ))
    pdf.ln(4)

    _section_title(pdf, "5.4 Security, Pinata IPFS & Blockchain Verification Stamp")
    _kv_row(pdf, "Encryption Protocol", "Trivium Stream Cipher based PQC (Authenticated Keystream)")
    _kv_row(pdf, "Verified By (Fog Officer)", str(report.get("verified_by_name", "District Officer")))
    _kv_row(pdf, "Cloud Delivery Status", "Delivered to Public (Edge) and State Officer (Cloud)")
    _kv_row(pdf, "Audit Integrity", "Encrypted PDF pinned to Pinata IPFS; digest anchored on GovernanceAudit")

    return bytes(pdf.output())


def generate_department_pdf_report(profile, dept_key, dept_entry, dept_xai):
    """Generates a strictly 3-page Edge-User Department-Specific XAI Report PDF (Approved or Rejected)."""
    dept_meta = next((d for d in DISTRICT_DEPARTMENTS if d["key"] == dept_key), {"name": dept_key, "scope": ""})
    fields = dept_entry.get("data") or dept_entry.get("fields") or {}
    status = dept_entry.get("status") or dept_xai.get("status") or "Pending Fog Approval"
    officer_notes = dept_entry.get("notes") or ""
    revision = dept_entry.get("report_revision", 1)
    citizen_uid = profile.get("user_id") or profile.get("citizen_user_id") or "-"

    pdf = FPDF()
    pdf.set_auto_page_break(auto=False)

    # ================= PAGE 1 OF 3: DEPARTMENT PROFILE & SUBMITTED DATA =================
    pdf.add_page()
    _page_header(pdf, f"DEPARTMENT VERIFICATION REPORT: {dept_meta['name'].upper()}", 1, 3)

    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, _safe_text(f"{dept_meta['name']} - Edge User Report (Rev #{revision})"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    _para(pdf, 5, _safe_text(
        f"Citizen: {profile.get('full_name', '-')} (User #{citizen_uid}) | "
        f"Fog Verification Status: {status} | Reviewed By: {dept_entry.get('reviewed_by', 'District Officer')} | "
        f"XAI Engine: {dept_xai.get('engine_used', 'openrouter/free')}"
    ))
    pdf.ln(3)

    _section_title(pdf, "1.1 Edge Citizen Identity & Department Verification Status")
    _kv_row(pdf, "Edge User Full Name", profile.get("full_name", "-"))
    _kv_row(pdf, "Aadhaar / PAN", f"{fields.get('aadhaar_number', profile.get('aadhaar_number', '-'))} / {fields.get('pan_number', profile.get('pan_number', '-'))}")
    _kv_row(pdf, "Department Scope", dept_meta.get("scope", "-"))
    _kv_row(pdf, "Fog Decision Status", status)
    _kv_row(pdf, "Reviewed At", str(dept_entry.get("reviewed_at") or "-")[:19])
    _kv_row(pdf, "Department Score", f"{dept_xai.get('department_score', 0)} / 100")
    pdf.ln(3)

    if status == "Rejected":
        pdf.set_fill_color(254, 226, 226)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 7, " WHY THIS DEPARTMENT WAS REJECTED (DISTRICT OFFICER & XAI FINDINGS)", fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9)
        reason_text = officer_notes or dept_xai.get("decision_reason", "Rejected by District Officer during Fog review.")
        _para(pdf, 5, _safe_text(f"Officer Rejection Reason: {reason_text}", 420))
        _para(pdf, 5, _safe_text(f"XAI Diagnostic Finding: {dept_xai.get('decision_reason', '')}", 420))
        pdf.ln(2)

    _section_title(pdf, "1.2 Submitted Department Metadata Fields")
    if fields:
        for f_key, f_val in list(fields.items())[:14]:
            label = str(f_key).replace("_", " ").title()
            _kv_row(pdf, label, f_val if f_val != "" else "-")
    else:
        _kv_row(pdf, "Submitted Fields", "No field records captured for this department.")

    # ================= PAGE 2 OF 3: DETAILED XAI ANALYSIS & QUANTITATIVE SCORE =================
    pdf.add_page()
    _page_header(pdf, f"XAI DEPARTMENT ANALYSIS: {dept_meta['name'].upper()}", 2, 3)

    _section_title(pdf, "2.1 Quantitative Department Relevance Score")
    score_val = int(dept_xai.get("department_score", 0))
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(72, 7, _safe_text(dept_meta["name"], 38))
    x, y = pdf.get_x(), pdf.get_y() + 1.5
    pdf.set_fill_color(226, 232, 240)
    pdf.rect(x, y, 80, 4.5, "F")
    pdf.set_fill_color(220, 38, 38) if status == "Rejected" else pdf.set_fill_color(16, 185, 129)
    pdf.rect(x, y, max(1, (score_val / 100.0) * 80), 4.5, "F")
    pdf.set_xy(x + 84, y - 1.5)
    pdf.cell(0, 7, f"{score_val} / 100 ({status})", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)

    _section_title(pdf, "2.2 Detailed OpenRouter XAI Department Evaluation")
    pdf.set_font("Helvetica", "", 9.5)
    _para(pdf, 5.5, _safe_text(dept_xai.get("detailed_analysis", ""), 1400))
    pdf.ln(4)

    _section_title(pdf, "2.3 District Officer Verification Remarks")
    pdf.set_font("Helvetica", "", 9)
    _para(pdf, 5.2, _safe_text(
        officer_notes or f"Reviewed under {dept_meta['name']} protocols with status: {status}.",
        700,
    ))

    # ================= PAGE 3 OF 3: DECISION JUSTIFICATION, REMEDIATION & PQC AUDIT =================
    pdf.add_page()
    _page_header(pdf, "DECISION RATIONALE, REMEDIATION & BLOCKCHAIN PROOF", 3, 3)

    _section_title(pdf, "3.1 Explicit Approval / Rejection Justification")
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 7, _safe_text(f"Final Department Status: {status}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9.5)
    _para(pdf, 5.5, _safe_text(dept_xai.get("decision_reason", ""), 950))
    pdf.ln(4)

    _section_title(pdf, "3.2 Required Remediation & Next Steps")
    pdf.set_font("Helvetica", "", 9)
    _para(pdf, 5.2, _safe_text(dept_xai.get("remediation_steps", ""), 700))
    pdf.ln(3)
    if status == "Approved":
        _para(pdf, 5, _safe_text(
            "Eligibility Outcome: This department is APPROVED by the Fog District Officer. Linked loan/scheme/fund applications "
            "governed by this department are now unlocked for Edge submission. Post-verification edits require both Fog & Cloud approval.",
            450,
        ))
    else:
        _para(pdf, 5, _safe_text(
            "Eligibility Outcome: Because this department is REJECTED / NOT APPROVED, linked loan and scheme applications requiring "
            "this department remain blocked until an Edge Edit Request is approved by both Fog & Cloud or Fog re-verifies the department.",
            450,
        ))
    pdf.ln(4)

    _section_title(pdf, "3.3 Security, Pinata IPFS & Blockchain Verification Stamp")
    _kv_row(pdf, "Encryption Protocol", "Trivium Stream Cipher based PQC (Authenticated Keystream)")
    _kv_row(pdf, "Verified By (Fog)", str(dept_entry.get("reviewed_by") or "District Officer"))
    _kv_row(pdf, "IPFS & Audit Trail", "Encrypted 3-page PDF pinned to Pinata IPFS; logged on Fog Ledger")

    return bytes(pdf.output())


def generate_loan_decision_pdf(application, margins, cloud_eval, decision, notes=""):
    """Generates a 3-page Loan Approved XAI Report or Loan Rejected XAI Report PDF."""
    is_approved = str(decision).strip().lower() in ("approve", "approved")
    banner_title = "LOAN APPROVED XAI REPORT" if is_approved else "LOAN REJECTED XAI REPORT"
    decision_label = "Approved by State Officer (Cloud)" if is_approved else "Rejected by State Officer (Cloud)"
    report = application.get("latest_report") or {}
    scores = report.get("department_scores") or {}
    dossier = application.get("citizen_dossier") or {}
    revision = (application.get("loan_decision_report") or {}).get("revision", 1)

    pdf = FPDF()
    pdf.set_auto_page_break(auto=False)

    # ================= PAGE 1 OF 3: LOAN DECISION BANNER & EXECUTIVE VERDICT =================
    pdf.add_page()
    _page_header(pdf, banner_title, 1, 3)

    if is_approved:
        pdf.set_fill_color(220, 252, 231)
    else:
        pdf.set_fill_color(254, 226, 226)
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, _safe_text(f"  {banner_title} - {application.get('application_id')}"), fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    _section_title(pdf, "1.1 Loan Application & Applicant Identity")
    _kv_row(pdf, "Application ID", application.get("application_id", "-"))
    _kv_row(pdf, "Applicant (Edge User)", f"{dossier.get('full_name', application.get('applicant_name', '-'))}")
    _kv_row(pdf, "Aadhaar / PAN", f"{dossier.get('aadhaar_number', '-')} / {dossier.get('pan_number', '-')}")
    _kv_row(pdf, "Loan / Scheme Category", application.get("application_category", "-"))
    _kv_row(pdf, "Scheme / Purpose", application.get("scheme_or_purpose", "-"))
    _kv_row(pdf, "Requested Amount", f"INR {application.get('requested_amount_inr', 0)}")
    _kv_row(pdf, "Cloud Final Verdict", decision_label)
    _kv_row(pdf, "Report Revision", f"#{revision}")
    pdf.ln(3)

    _section_title(pdf, "1.2 Decision Summary, Test-Case Class & XAI Alignment")
    cls_info = cloud_eval.get("classified_test_case") or application.get("xai_classification") or {}
    _kv_row(pdf, "Overall Avg Dept Score", f"{report.get('average_score', 0)} / 100")
    _kv_row(pdf, "XAI Classified Test Case", f"{cls_info.get('case_id', '-')} - {cls_info.get('class_label', '-')}")
    _kv_row(pdf, "Standalone XAI Verdict", f"{cloud_eval.get('standalone_xai_decision', report.get('standalone_xai_decision', '-'))}")
    _kv_row(pdf, "Cloud Margin Verdict", f"{cloud_eval.get('margin_band_verdict', cloud_eval.get('cloud_recommended_decision', '-'))}")
    _kv_row(pdf, "State Officer Notes", notes or application.get("state_officer_notes") or "Ratified via Cloud decision workflow.")
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 9)
    _para(pdf, 5.2, _safe_text(
        f"Standalone XAI Rationale: {cloud_eval.get('standalone_xai_rationale', report.get('standalone_xai_rationale', ''))}",
        650,
    ))

    # ================= PAGE 2 OF 3: MARGIN BAND EVALUATION & DIMENSION ANALYSIS =================
    pdf.add_page()
    _page_header(pdf, f"{banner_title} - MARGIN & XAI ANALYSIS", 2, 3)

    _section_title(pdf, "2.1 Department Scores vs State Officer Margin Thresholds")
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_fill_color(226, 232, 240)
    pdf.cell(62, 6.5, "Dimension", border=1, fill=True)
    pdf.cell(20, 6.5, "Score", border=1, fill=True)
    pdf.cell(32, 6.5, "Approve Range", border=1, fill=True)
    pdf.cell(32, 6.5, "Pending Range", border=1, fill=True)
    pdf.cell(0, 6.5, "Band Match", border=1, fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 8)
    for key, label, _ in SCORE_DIMENSIONS:
        s_val = int(scores.get(key, 0))
        m_cfg = margins.get(key, {}) if isinstance(margins, dict) else {}
        ap_min = m_cfg.get("approve_min", m_cfg.get("min", 0))
        ap_max = m_cfg.get("approve_max", m_cfg.get("max", 100))
        pe_min = m_cfg.get("pending_min", 0)
        pe_max = m_cfg.get("pending_max", 0)
        if ap_min <= s_val <= ap_max:
            band = "Approve Band"
        elif pe_min <= s_val <= pe_max:
            band = "Pending Band"
        else:
            band = "Reject Band"
        pdf.cell(62, 6, _safe_text(label, 34), border=1)
        pdf.cell(20, 6, f"{s_val}/100", border=1)
        pdf.cell(32, 6, f"{ap_min}-{ap_max}", border=1)
        pdf.cell(32, 6, f"{pe_min}-{pe_max}", border=1)
        pdf.cell(0, 6, band, border=1, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    _section_title(pdf, "2.2 Policy Exceptions & Rule Triggers")
    pdf.set_font("Helvetica", "", 8.5)
    reasons = cloud_eval.get("reasons") or ["Evaluated against active State Officer policy thresholds."]
    for r in reasons[:6]:
        _para(pdf, 4.8, _safe_text(f"* {r}", 230))
    if cloud_eval.get("special_cases"):
        pdf.ln(2)
        for sc in cloud_eval["special_cases"][:3]:
            _para(pdf, 4.8, _safe_text(f"* Special Override: {sc}", 230))

    # ================= PAGE 3 OF 3: FINAL OUTCOME & BLOCKCHAIN PROOF =================
    pdf.add_page()
    _page_header(pdf, f"{banner_title} - RATIFICATION & CRYPTO PROOF", 3, 3)

    _section_title(pdf, "3.1 Final Loan Decision Explanation")
    pdf.set_font("Helvetica", "", 9.5)
    if is_approved:
        _para(pdf, 5.5, _safe_text(
            f"This Loan / Scheme application ({application.get('application_id')}) has been formally APPROVED at Cloud Layer "
            f"for INR {application.get('requested_amount_inr', 0)}. All Fog department prerequisites were verified, and Cloud "
            f"ratification has recorded the approval digest on Pinata IPFS and the governance blockchain.",
            850,
        ))
    else:
        _para(pdf, 5.5, _safe_text(
            f"This Loan / Scheme application ({application.get('application_id')}) has been formally REJECTED at Cloud Layer. "
            f"Reason: {notes or application.get('state_officer_notes') or 'Did not satisfy State Officer approval margins / XAI policy criteria.'} "
            f"The applicant may inspect their 3-page department reports or submit a dual-approved Edge Edit Request if records changed.",
            850,
        ))
    pdf.ln(4)

    _section_title(pdf, "3.2 Security Protocols & Pinata IPFS Audit Stamp")
    _kv_row(pdf, "Encryption Protocol", "Trivium Stream Cipher based PQC (Authenticated Keystream)")
    _kv_row(pdf, "Pinata IPFS & Ledger", "Loan XAI Decision PDF encrypted, pinned to Pinata IPFS, and audited")
    _kv_row(pdf, "Ratifying Authority", "State Officer (Cloud Governance Layer)")

    return bytes(pdf.output())
