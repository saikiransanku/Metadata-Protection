import hashlib
import json
import uuid
from datetime import datetime, timezone

from .. import repository
from ..catalog import DEPT_BY_KEY, DISTRICT_DEPARTMENTS, LOAN_ELIGIBILITY_RULES
from .blockchain import submit_proof
from .pdf_report import generate_department_pdf_report, generate_loan_decision_pdf, generate_xai_summary_pdf
from .pinata import PinataService
from .proposed_protocol import ProposedTrivium
from .xai import (
    _deterministic_xai_scores_and_decision,
    classify_application_xai_case,
    evaluate_margins_and_cloud_xai,
    run_department_xai_analysis,
    run_fog_xai_verification,
)


def create_operation_record(user, role, operation, payload, file_info=None):
    timestamp = datetime.now(timezone.utc).isoformat()
    record_id = uuid.uuid4().hex
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    envelope = ProposedTrivium.encrypt(canonical)

    pin_content = {
        "schema": "governance-event-v2",
        "payload_digest": digest,
        "encrypted_payload": envelope,
        "file_cid": (file_info or {}).get("file_cid", ""),
        "encryption_algorithm": ProposedTrivium.algorithm,
    }

    record = {
        "record_id": record_id,
        "created_at": timestamp,
        "actor_id": str(user.pk),
        "actor_name": user.get_full_name() or user.get_username(),
        "role": role,
        "operation": operation,
        "payload_digest": digest,
        "encrypted_payload": envelope,
        "security_protocol": ProposedTrivium.algorithm,
        "file_cid": (file_info or {}).get("file_cid", ""),
        "file_meta": (file_info or {}).get("file_meta", {}),
        "allowed_roles": (file_info or {}).get("allowed_roles", [role, "state_officer"]),
        "allowed_users": (file_info or {}).get("allowed_users", [str(user.pk)]),
        "status": "Confirmed",
        "pinata_cid": "",
        "pin_size": 0,
        "pinata_timestamp": "",
        "gateway_url": "",
        "pinata_error": "",
        "chain_status": "confirmed",
        "chain_message": "Proof recorded on-chain.",
        "chain_tx_hash": "",
        "block_number": None,
        "contract_address": "",
    }

    try:
        receipt = PinataService().pin_json(pin_content, f"governance-{operation}-{record_id[:10]}")
        record.update(
            {
                "status": "Confirmed",
                "pinata_cid": receipt["cid"],
                "pin_size": receipt["pin_size"],
                "pinata_timestamp": receipt["timestamp"],
                "gateway_url": receipt.get("gateway_url", f"https://gateway.pinata.cloud/ipfs/{receipt['cid']}"),
            }
        )
        chain = submit_proof(digest, role, operation, receipt["cid"])
        record["chain_status"] = chain["status"]
        record["chain_message"] = chain.get("message", "Proof verified on-chain.")
        record["chain_tx_hash"] = chain.get("tx_hash", "")
        record["block_number"] = chain.get("block_number")
        record["contract_address"] = chain.get("contract_address", "")
    except Exception as exc:
        record["status"] = "Failed"
        record["pinata_error"] = str(exc)

    repository.insert_record(record)
    return record


# --- Requirement 1 & 2: Per-Department Edge Submission & Fog Approval Gating ---

def submit_department_details(user, dept_key, dept_data):
    if dept_key not in DEPT_BY_KEY:
        raise ValueError(f"Unknown department: {dept_key}")

    timestamp = datetime.now(timezone.utc).isoformat()
    actor_name = user.get_full_name() or user.get_username()
    user_email = (getattr(user, "email", "") or user.get_username() or "").strip().lower()
    profile = dict(repository.get_citizen_profile(user.pk, email=user_email) or {"user_id": str(user.pk)})
    departments = dict(profile.get("departments") or {})

    clean_data = {
        k: (float(v) if hasattr(v, "quantize") else v)
        for k, v in dept_data.items()
    }
    canonical = json.dumps({"dept": dept_key, "data": clean_data}, sort_keys=True, default=str).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    envelope = ProposedTrivium.encrypt(canonical)

    departments[dept_key] = {
        "department_key": dept_key,
        "department_name": DEPT_BY_KEY[dept_key]["name"],
        "data": clean_data,
        "status": "Pending Fog Approval",
        "submitted_at": timestamp,
        "reviewed_by": None,
        "reviewed_at": None,
        "notes": "",
        "payload_digest": digest,
        "encrypted_payload": envelope,
    }

    profile.update(clean_data)
    profile["applicant_name"] = profile.get("full_name") or actor_name
    profile["applicant_email"] = user_email
    profile["departments"] = departments
    profile["report_visible"] = False
    profile["fog_approved"] = False
    profile["updated_at"] = timestamp
    saved = repository.upsert_citizen_profile(user.pk, profile, email=user_email)
    create_operation_record(
        user,
        "public",
        f"edge-dept-{dept_key}",
        {"department": DEPT_BY_KEY[dept_key]["name"], "citizen_id": str(saved.get("user_id", user.pk)), "data": clean_data},
        file_info={"allowed_roles": ["district_officer"]},
    )
    return saved


def review_citizen_department(officer_user, citizen_user_id, dept_key, decision, notes=""):
    profile = repository.get_citizen_profile(citizen_user_id)
    if not profile:
        return None
    departments = dict(profile.get("departments") or {})
    if dept_key not in departments:
        return None

    timestamp = datetime.now(timezone.utc).isoformat()
    officer_name = officer_user.get_full_name() or officer_user.get_username()
    dec_lower = decision.lower()
    new_status = "Approved" if "approve" in dec_lower else "Rejected"

    dept_entry = dict(departments[dept_key])
    dept_entry.update({
        "status": new_status,
        "reviewed_by": officer_name,
        "reviewed_by_id": str(officer_user.pk),
        "reviewed_at": timestamp,
        "notes": notes,
    })
    departments[dept_key] = dept_entry
    profile["departments"] = departments
    profile["updated_at"] = timestamp
    saved = repository.upsert_citizen_profile(citizen_user_id, profile)
    create_operation_record(
        officer_user,
        "district_officer",
        f"fog-dept-{new_status.lower()}-{dept_key}",
        {"citizen_id": str(citizen_user_id), "department": DEPT_BY_KEY[dept_key]["name"], "status": new_status, "notes": notes},
        file_info={"allowed_roles": ["state_officer"]},
    )

    # Immediately generate/update 3-page Department-Specific PDF Report (Approved or Rejected!)
    generate_department_pdf_report_record(officer_user, citizen_user_id, dept_key)

    # Refresh profile after generating department PDF report
    profile = repository.get_citizen_profile(citizen_user_id)
    departments = dict(profile.get("departments") or {})

    # Sync department verification status into any existing applications of this citizen
    for app in repository.applications_for_public(citizen_user_id, email=profile.get("applicant_email")):
        d_ver = dict(app.get("department_verifications") or {})
        d_ver[dept_key] = {
            "name": DEPT_BY_KEY[dept_key]["name"],
            "status": new_status,
            "notes": notes,
        }
        app_updates = {"department_verifications": d_ver, "updated_at": timestamp}
        if new_status != "Approved":
            app_updates["fog_approved"] = False
        repository.update_application(app["application_id"], app_updates)

    # Generate/update the 5-page Overall Edge-User PDF whenever ANY department has been reviewed (including Rejected!)
    any_reviewed = any(
        (departments.get(d["key"]) or {}).get("status") in ("Approved", "Rejected")
        for d in DISTRICT_DEPARTMENTS
    )
    if any_reviewed:
        generate_citizen_dossier_pdf_report(officer_user, citizen_user_id)

    return repository.get_citizen_profile(citizen_user_id)


def generate_department_pdf_report_record(officer_user, citizen_user_id, dept_key):
    """Generates, encrypts (Trivium PQC), and pins a 3-page Department Detailed PDF Report for an Edge user."""
    profile = repository.get_citizen_profile(citizen_user_id)
    if not profile:
        return None
    departments = dict(profile.get("departments") or {})
    if dept_key not in departments:
        return None

    timestamp = datetime.now(timezone.utc).isoformat()
    actor_name = officer_user.get_full_name() or officer_user.get_username()
    dept_entry = dict(departments[dept_key])
    dept_reports = list(dept_entry.get("reports") or [])
    revision = len(dept_reports) + 1
    dept_entry["report_revision"] = revision

    dept_xai = run_department_xai_analysis(profile, dept_key, dept_entry)
    pdf_bytes = generate_department_pdf_report(profile, dept_key, dept_entry, dept_xai)
    encrypted_pdf = ProposedTrivium.encrypt_file(pdf_bytes)
    pdf_filename = f"dept-{dept_key}-citizen-{citizen_user_id}-rev{revision}.pdf"
    pdf_receipt = PinataService().pin_file(encrypted_pdf["ciphertext"], f"encrypted-{pdf_filename}.bin")

    dept_name = DEPT_BY_KEY.get(dept_key, {}).get("name", dept_key)
    status = dept_entry.get("status", "Pending Fog Approval")
    record = create_operation_record(
        officer_user,
        "district_officer",
        f"fog-dept-pdf-{dept_key}",
        {
            "operation_title": f"3-Page Dept PDF ({dept_name} - {status} - Rev #{revision})",
            "citizen_id": str(citizen_user_id),
            "applicant_name": profile.get("applicant_name") or profile.get("full_name") or str(citizen_user_id),
            "department_key": dept_key,
            "department_name": dept_name,
            "department_status": status,
            "department_score": dept_xai["department_score"],
            "decision_reason": dept_xai["decision_reason"],
            "original_filename": pdf_filename,
            "file_cid": pdf_receipt["cid"],
        },
        file_info={
            "file_cid": pdf_receipt["cid"],
            "file_meta": {
                "iv": encrypted_pdf["iv"],
                "mac": encrypted_pdf["mac"],
                "kem_ct": encrypted_pdf.get("kem_ct"),
                "kem_sk": encrypted_pdf.get("kem_sk"),
                "algorithm": encrypted_pdf["algorithm"],
                "key_version": encrypted_pdf["key_version"],
            },
            "allowed_roles": ["public", "district_officer", "state_officer"],
            "allowed_users": [str(citizen_user_id), str(officer_user.pk)],
        },
    )

    dept_report_meta = {
        "report_id": f"DPT-{uuid.uuid4().hex[:8].upper()}",
        "revision": revision,
        "citizen_id": str(citizen_user_id),
        "department_key": dept_key,
        "department_name": dept_name,
        "status": status,
        "department_score": dept_xai["department_score"],
        "decision_reason": dept_xai["decision_reason"],
        "remediation_steps": dept_xai["remediation_steps"],
        "engine_used": dept_xai["engine_used"],
        "generated_at": timestamp,
        "verified_by_name": actor_name,
        "pdf_cid": pdf_receipt["cid"],
        "pdf_gateway_url": pdf_receipt["gateway_url"],
        "pdf_size_bytes": len(pdf_bytes),
        "record_id": record["record_id"],
        "pinata_cid": record["pinata_cid"],
        "chain_tx_hash": record["chain_tx_hash"],
    }
    dept_reports.append(dept_report_meta)
    dept_entry["latest_report"] = dept_report_meta
    dept_entry["reports"] = dept_reports
    dept_entry["xai_analysis"] = dept_xai
    departments[dept_key] = dept_entry
    repository.upsert_citizen_profile(citizen_user_id, {
        "departments": departments,
        "updated_at": timestamp,
    })
    return dept_report_meta


def ensure_reviewed_department_reports(citizen_user_id):
    """Backfills individual department PDF reports if a citizen has Approved/Rejected depts without latest_report."""
    from django.contrib.auth import get_user_model
    from ..models import Profile

    profile = repository.get_citizen_profile(citizen_user_id)
    if not profile:
        return profile
    departments = profile.get("departments") or {}
    missing_keys = [
        d["key"]
        for d in DISTRICT_DEPARTMENTS
        if (departments.get(d["key"]) or {}).get("status") in ("Approved", "Rejected")
        and not (departments.get(d["key"]) or {}).get("latest_report")
    ]
    if not missing_keys:
        return profile

    User = get_user_model()
    officer = None
    for k in missing_keys:
        rid = (departments.get(k) or {}).get("reviewed_by_id")
        if rid:
            officer = User.objects.filter(pk=rid).first()
            if officer:
                break
    if not officer:
        fog_p = Profile.objects.filter(role="district_officer", approved=True).select_related("user").first()
        officer = fog_p.user if fog_p else User.objects.filter(is_active=True).first()
    if not officer:
        return profile

    for k in missing_keys:
        generate_department_pdf_report_record(officer, citizen_user_id, k)
    return repository.get_citizen_profile(citizen_user_id)


def generate_citizen_dossier_pdf_report(officer_user, citizen_user_id):
    profile = repository.get_citizen_profile(citizen_user_id)
    if not profile:
        return None
    departments = profile.get("departments") or {}
    any_reviewed = any(
        (departments.get(d["key"]) or {}).get("status") in ("Approved", "Rejected")
        for d in DISTRICT_DEPARTMENTS
    )
    if not any_reviewed:
        repository.upsert_citizen_profile(citizen_user_id, {"report_visible": False, "fog_approved": False})
        return None
    all_six_approved = all(
        (departments.get(d["key"]) or {}).get("status") == "Approved"
        for d in DISTRICT_DEPARTMENTS
    )

    timestamp = datetime.now(timezone.utc).isoformat()
    actor_name = officer_user.get_full_name() or officer_user.get_username()

    # Guarantee every reviewed department (Approved or Rejected) also has an individual department PDF
    for d in DISTRICT_DEPARTMENTS:
        entry = departments.get(d["key"]) or {}
        if entry.get("status") in ("Approved", "Rejected") and not entry.get("latest_report"):
            generate_department_pdf_report_record(officer_user, citizen_user_id, d["key"])
    profile = repository.get_citizen_profile(citizen_user_id)
    departments = profile.get("departments") or {}

    dept_verifications = {}
    for d in DISTRICT_DEPARTMENTS:
        entry = departments.get(d["key"]) or {}
        st = entry.get("status", "Pending Fog Approval")
        default_note = (
            "Verified and Approved by District Officer"
            if st == "Approved"
            else ("Rejected by District Officer during Fog verification" if st == "Rejected" else "Awaiting Fog Department review")
        )
        dept_verifications[d["key"]] = {
            "name": d["name"],
            "status": st,
            "notes": entry.get("notes", "") or default_note,
        }

    # Build an Edge-User Overall Verification Dossier context (NOT loan-specific)
    citizen_apps = repository.applications_for_public(citizen_user_id, email=profile.get("applicant_email"))
    primary_app = citizen_apps[0] if citizen_apps else None
    app_context = {
        "application_id": f"CIT-{str(citizen_user_id)}",
        "application_category": "Edge-User Overall Verification (All 6 Departments)",
        "scheme_or_purpose": "Citizen Multi-Department Dossier Verification & Rejection Audit",
        "requested_amount_inr": 0,
        "applicant_id": str(citizen_user_id),
        "applicant_name": profile.get("applicant_name") or profile.get("full_name") or str(citizen_user_id),
        "citizen_dossier": profile,
        "update_requests": primary_app.get("update_requests", []) if primary_app else [],
        "history": primary_app.get("history", []) if primary_app else [
            {
                "timestamp": timestamp,
                "actor": f"{actor_name} (District Officer - Fog)",
                "action": "All 6 Departments Approved",
                "notes": "Full Fog department verification completed; 5-Page XAI PDF Report generated.",
            }
        ],
    }

    xai_result = run_fog_xai_verification(app_context, dept_verifications)
    reports = list(profile.get("reports") or [])
    revision = len(reports) + 1

    report_data = {
        "report_id": f"RPT-{uuid.uuid4().hex[:8].upper()}",
        "revision": revision,
        "citizen_id": str(citizen_user_id),
        "applicant_name": app_context["applicant_name"],
        "generated_at": timestamp,
        "verified_by_id": str(officer_user.pk),
        "verified_by_name": actor_name,
        "department_scores": xai_result["department_scores"],
        "average_score": xai_result["average_score"],
        "department_explanations": xai_result["department_explanations"],
        "standalone_xai_decision": xai_result["standalone_xai_decision"],
        "standalone_xai_confidence": xai_result["standalone_xai_confidence"],
        "standalone_xai_rationale": xai_result["standalone_xai_rationale"],
        "anomalies_or_flags": xai_result["anomalies_or_flags"],
        "overall_xai_summary": xai_result["overall_xai_summary"],
        "engine_used": xai_result["engine_used"],
    }

    pdf_bytes = generate_xai_summary_pdf(app_context, report_data, dept_verifications)
    encrypted_pdf = ProposedTrivium.encrypt_file(pdf_bytes)
    pdf_filename = f"xai-citizen-{citizen_user_id}-rev{revision}.pdf"
    pdf_receipt = PinataService().pin_file(encrypted_pdf["ciphertext"], f"encrypted-{pdf_filename}.bin")

    report_data["pdf_cid"] = pdf_receipt["cid"]
    report_data["pdf_gateway_url"] = pdf_receipt["gateway_url"]
    report_data["pdf_size_bytes"] = len(pdf_bytes)

    record = create_operation_record(
        officer_user,
        "district_officer",
        "district-xai-report",
        {
            "operation_title": f"Fog Full-Approval XAI 5-Page PDF Report (Rev #{revision})",
            "citizen_id": str(citizen_user_id),
            "applicant_name": app_context["applicant_name"],
            "original_filename": pdf_filename,
            "department_scores": report_data["department_scores"],
            "average_score": report_data["average_score"],
            "standalone_xai_decision": report_data["standalone_xai_decision"],
            "file_cid": pdf_receipt["cid"],
        },
        file_info={
            "file_cid": pdf_receipt["cid"],
            "file_meta": {
                "iv": encrypted_pdf["iv"],
                "mac": encrypted_pdf["mac"],
                "kem_ct": encrypted_pdf.get("kem_ct"),
                "kem_sk": encrypted_pdf.get("kem_sk"),
                "algorithm": encrypted_pdf["algorithm"],
                "key_version": encrypted_pdf["key_version"],
            },
            "allowed_roles": ["public", "district_officer", "state_officer"],
            "allowed_users": [str(citizen_user_id), str(officer_user.pk)],
        },
    )
    report_data["record_id"] = record["record_id"]
    report_data["pinata_cid"] = record["pinata_cid"]
    report_data["chain_tx_hash"] = record["chain_tx_hash"]
    reports.append(report_data)

    repository.upsert_citizen_profile(citizen_user_id, {
        "latest_report": report_data,
        "reports": reports,
        "report_visible": True,
        "fog_approved": all_six_approved,
        "updated_at": timestamp,
    })

    # Sync department scores & XAI evaluation onto existing pending applications so Cloud can process them,
    # WITHOUT treating the Edge-User overall report as a loan-specific decision PDF.
    for app in citizen_apps:
        if app.get("status") in ("Pending District Verification", "Edit Approved - Re-Verification Required", "Report Sent to Public & Cloud"):
            margins = repository.get_state_margins()
            cloud_eval = evaluate_margins_and_cloud_xai(app, report_data, margins)
            history = list(app.get("history") or [])
            history.append({
                "timestamp": timestamp,
                "actor": f"{actor_name} (District Officer - Fog)",
                "action": f"Edge-User Overall XAI Dossier Rev #{revision} Updated",
                "notes": f"Average Score: {report_data['average_score']}/100. Overall Edge-User PDF updated; loan forwarded for Cloud decision.",
            })
            new_app_status = "Report Sent to Public & Cloud" if all_six_approved else app.get("status")
            repository.update_application(app["application_id"], {
                "updated_at": timestamp,
                "verified_by_id": str(officer_user.pk),
                "verified_by_name": actor_name,
                "department_verifications": dept_verifications,
                "latest_report": report_data,
                "citizen_overall_report_cid": report_data.get("pdf_cid", ""),
                "fog_approved": all_six_approved,
                "cloud_evaluation": cloud_eval,
                "status": new_app_status,
                "stage": "Cloud (Ready for State Officer Loan Decision)" if all_six_approved else app.get("stage"),
                "history": history,
            })

    return report_data


def get_citizen_eligibility(user_id, email=None):
    profile = repository.get_citizen_profile(user_id, email=email) or {}
    departments = profile.get("departments") or {}

    dept_statuses = {}
    approved_depts = set()
    for dept in DISTRICT_DEPARTMENTS:
        k = dept["key"]
        entry = departments.get(k)
        status = entry.get("status", "Not Submitted") if entry else "Not Submitted"
        if status == "Approved":
            approved_depts.add(k)
        dept_statuses[k] = {
            "key": k,
            "name": dept["name"],
            "unlocks": dept["unlocks"],
            "status": status,
            "submitted": bool(entry),
            "notes": entry.get("notes", "") if entry else "",
            "submitted_at": entry.get("submitted_at", "") if entry else "",
            "reviewed_by": entry.get("reviewed_by", "") if entry else "",
            "data": entry.get("data", {}) if entry else {},
            "latest_report": entry.get("latest_report") if entry else None,
        }

    category_eligibility = []
    eligible_categories = []
    for cat, rule in LOAN_ELIGIBILITY_RULES.items():
        reqs = rule["required_departments"]
        missing = [DEPT_BY_KEY[d]["name"] for d in reqs if d not in approved_depts]
        is_eligible = len(missing) == 0
        if is_eligible:
            eligible_categories.append(cat)
        category_eligibility.append({
            "category": cat,
            "eligible": is_eligible,
            "required_departments": [DEPT_BY_KEY[d]["name"] for d in reqs],
            "missing_departments": missing,
            "description": rule["description"],
        })

    return {
        "profile": profile,
        "dept_statuses": dept_statuses,
        "approved_count": len(approved_depts),
        "total_departments": len(DISTRICT_DEPARTMENTS),
        "eligible_categories": eligible_categories,
        "category_eligibility": category_eligibility,
    }


def submit_public_application(user, dossier_or_none, app_data, target_district_officer_id=None):
    from ..models import get_user_info

    user_email = (getattr(user, "email", "") or user.get_username() or "").strip().lower()
    eligibility = get_citizen_eligibility(user.pk, email=user_email)
    category = app_data["application_category"]
    if category not in eligibility["eligible_categories"] and dossier_or_none is None:
        rule = LOAN_ELIGIBILITY_RULES.get(category, {})
        req_names = [DEPT_BY_KEY[d]["name"] for d in rule.get("required_departments", [])]
        raise ValueError(
            f"Not eligible for '{category}' yet. Fog layer approval required for: {', '.join(req_names)}."
        )

    profile = repository.get_citizen_profile(user.pk, email=user_email)
    if dossier_or_none is not None:
        # Used when an explicit full dossier snapshot is supplied (e.g. seeding/tests)
        dossier_clean = dict(dossier_or_none)
        if not profile:
            departments = {}
            for dept in DISTRICT_DEPARTMENTS:
                departments[dept["key"]] = {
                    "department_key": dept["key"],
                    "department_name": dept["name"],
                    "data": {f: dossier_clean.get(f) for f in dept["fields"] if f in dossier_clean},
                    "status": "Approved",
                    "submitted_at": datetime.now(timezone.utc).isoformat(),
                    "reviewed_by": "District Officer",
                    "notes": "Verified",
                }
            dossier_clean["departments"] = departments
            dossier_clean["applicant_email"] = dossier_clean.get("applicant_email") or user_email
            profile = repository.upsert_citizen_profile(user.pk, dossier_clean, email=user_email)
    else:
        if category not in eligibility["eligible_categories"]:
            rule = LOAN_ELIGIBILITY_RULES.get(category, {})
            req_names = [DEPT_BY_KEY[d]["name"] for d in rule.get("required_departments", [])]
            raise ValueError(
                f"Not eligible for '{category}'. Fog layer approval required for: {', '.join(req_names)}."
            )
        dossier_clean = dict(profile or {})

    citizen_uid = str((profile or {}).get("user_id") or user.pk)
    timestamp = datetime.now(timezone.utc).isoformat()
    app_id = f"APP-{uuid.uuid4().hex[:8].upper()}"
    actor_name = user.get_full_name() or user.get_username()
    officer_info = get_user_info(target_district_officer_id) if target_district_officer_id else None

    payload = {
        "application_id": app_id,
        "applicant_id": citizen_uid,
        "applicant_name": actor_name,
        "application_category": category,
        "scheme_or_purpose": app_data["scheme_or_purpose"],
        "requested_amount_inr": app_data.get("requested_amount_inr") or 0,
        "supporting_notes": app_data.get("supporting_notes", ""),
        "citizen_dossier": dossier_clean,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    envelope = ProposedTrivium.encrypt(canonical)

    existing_rep = (profile or {}).get("latest_report") or {}
    if existing_rep.get("department_scores"):
        init_scores = existing_rep["department_scores"]
        init_avg = existing_rep.get("average_score") or round(sum(init_scores.values()) / max(1, len(init_scores)), 2)
    else:
        init_scores, _, _, _, _ = _deterministic_xai_scores_and_decision(dossier_clean, payload, {})
        init_avg = round(sum(init_scores.values()) / max(1, len(init_scores)), 2)

    margins = repository.get_state_margins()
    xai_cls = classify_application_xai_case(payload, init_scores, init_avg, margins)

    application = {
        "application_id": app_id,
        "created_at": timestamp,
        "updated_at": timestamp,
        "applicant_id": citizen_uid,
        "applicant_name": actor_name,
        "applicant_email": user_email,
        "application_category": category,
        "scheme_or_purpose": app_data["scheme_or_purpose"],
        "requested_amount_inr": app_data.get("requested_amount_inr") or 0,
        "supporting_notes": app_data.get("supporting_notes", ""),
        "citizen_dossier": dossier_clean,
        "target_district_officer_id": str(target_district_officer_id) if target_district_officer_id else None,
        "target_district_officer_name": officer_info["name"] if officer_info else "District Officer",
        "payload_digest": digest,
        "encrypted_payload": envelope,
        "security_protocol": ProposedTrivium.algorithm,
        "status": "Pending District Verification",
        "stage": f"Edge (Classified: {xai_cls['case_id']} - {xai_cls['expected_xai_decision']})",
        "department_verifications": {},
        "latest_report": None,
        "xai_classification": xai_cls,
        "reports": [],
        "report_visible": False,
        "fog_approved": False,
        "update_requests": [],
        "cloud_evaluation": None,
        "cloud_decision": None,
        "followed_xai": False,
        "cloud_notes": "",
        "cloud_actor_name": None,
        "pinata_cid": "",
        "chain_tx_hash": "",
        "block_number": None,
        "chain_status": "Queued at Fog Tier",
        "history": [
            {
                "timestamp": timestamp,
                "actor": f"{actor_name} (Public - Edge)",
                "action": f"Application Submitted & XAI Classified ({xai_cls['case_id']})",
                "notes": (
                    f"Applied for {category}: {app_data['scheme_or_purpose']}. "
                    f"XAI Classified under {xai_cls['case_id']} [{xai_cls['class_label']}] ({xai_cls['match_confidence']}% fit). "
                    f"Encrypted via Trivium PQC."
                ),
            }
        ],
    }
    repository.insert_application(application)
    create_operation_record(
        user,
        "public",
        "edge-loan-application",
        {
            "application_id": app_id,
            "application_category": category,
            "scheme_or_purpose": app_data["scheme_or_purpose"],
            "requested_amount_inr": app_data.get("requested_amount_inr") or 0,
        },
        file_info={"allowed_roles": ["district_officer"]},
    )
    return application


# --- Requirement 7: Two-Tier Edge Edit Request (Must be approved by BOTH Fog & Cloud) ---

def submit_edge_edit_request(user, app_id, dept_key, updated_fields, reason):
    app = repository.get_application(app_id)
    if not app:
        return None
    timestamp = datetime.now(timezone.utc).isoformat()
    actor_name = user.get_full_name() or user.get_username()
    edit_id = f"EDIT-{uuid.uuid4().hex[:6].upper()}"

    clean_fields = {
        k: (float(v) if hasattr(v, "quantize") else v)
        for k, v in updated_fields.items()
        if v not in (None, "")
    }
    edit_entry = {
        "edit_id": edit_id,
        "application_id": app_id,
        "applicant_id": str(user.pk),
        "applicant_name": actor_name,
        "department_key": dept_key,
        "department_name": DEPT_BY_KEY.get(dept_key, {}).get("name", dept_key),
        "submitted_at": timestamp,
        "updated_at": timestamp,
        "reason": reason,
        "updated_fields": clean_fields,
        "status": "Pending Fog Edit Approval",
        "fog_reviewer": None,
        "fog_reviewed_at": None,
        "fog_notes": "",
        "cloud_reviewer": None,
        "cloud_reviewed_at": None,
        "cloud_notes": "",
    }
    repository.insert_edit_request(edit_entry)

    update_requests = list(app.get("update_requests") or [])
    update_requests.append(edit_entry)
    history = list(app.get("history") or [])
    history.append({
        "timestamp": timestamp,
        "actor": f"{actor_name} (Public - Edge)",
        "action": f"Edit Request {edit_id} Submitted",
        "notes": f"Department: {edit_entry['department_name']}. Reason: {reason}. Awaiting Fog & Cloud approval.",
    })
    repository.update_application(app_id, {
        "updated_at": timestamp,
        "update_requests": update_requests,
        "history": history,
    })
    create_operation_record(
        user,
        "public",
        "edge-edit-request",
        {"edit_id": edit_id, "application_id": app_id, "department": edit_entry["department_name"], "reason": reason},
        file_info={"allowed_roles": ["district_officer"]},
    )
    return edit_entry


def review_edit_request_fog(officer_user, edit_id, decision, notes=""):
    edit = repository.get_edit_request(edit_id)
    if not edit:
        return None
    timestamp = datetime.now(timezone.utc).isoformat()
    officer_name = officer_user.get_full_name() or officer_user.get_username()
    approved = "approve" in decision.lower()

    new_status = "Pending Cloud Edit Approval" if approved else "Rejected by Fog"
    updates = {
        "status": new_status,
        "updated_at": timestamp,
        "fog_reviewer": officer_name,
        "fog_reviewed_at": timestamp,
        "fog_notes": notes,
    }
    repository.update_edit_request(edit_id, updates)
    edit.update(updates)
    create_operation_record(
        officer_user,
        "district_officer",
        "fog-edit-review",
        {"edit_id": edit_id, "application_id": edit["application_id"], "status": new_status, "notes": notes},
        file_info={"allowed_roles": ["state_officer"]},
    )

    app = repository.get_application(edit["application_id"])
    if app:
        reqs = [updates | e if e.get("edit_id") == edit_id else e for e in (app.get("update_requests") or [])]
        for idx, item in enumerate(reqs):
            if item.get("edit_id") == edit_id:
                reqs[idx] = edit
        history = list(app.get("history") or [])
        history.append({
            "timestamp": timestamp,
            "actor": f"{officer_name} (District Officer - Fog)",
            "action": f"Edit {edit_id}: {'Fog Approved -> Sent to Cloud' if approved else 'Rejected by Fog'}",
            "notes": notes or ("Forwarded to State Officer for Cloud edit approval." if approved else "Rejected at Fog layer."),
        })
        repository.update_application(app["application_id"], {
            "updated_at": timestamp,
            "update_requests": reqs,
            "history": history,
        })
    return edit


def review_edit_request_cloud(state_user, edit_id, decision, notes=""):
    edit = repository.get_edit_request(edit_id)
    if not edit:
        return None
    timestamp = datetime.now(timezone.utc).isoformat()
    state_name = state_user.get_full_name() or state_user.get_username()
    approved = "approve" in decision.lower()

    if approved and edit.get("status") != "Pending Cloud Edit Approval":
        # Enforce Fog approval before Cloud approval
        if edit.get("status") == "Pending Fog Edit Approval":
            raise ValueError("Edit request must be approved by Fog (District Officer) before Cloud approval.")

    new_status = "Approved by Fog & Cloud" if approved else "Rejected by Cloud"
    updates = {
        "status": new_status,
        "updated_at": timestamp,
        "cloud_reviewer": state_name,
        "cloud_reviewed_at": timestamp,
        "cloud_notes": notes,
    }
    repository.update_edit_request(edit_id, updates)
    edit.update(updates)

    app = repository.get_application(edit["application_id"])
    if app:
        reqs = list(app.get("update_requests") or [])
        for idx, item in enumerate(reqs):
            if item.get("edit_id") == edit_id:
                reqs[idx] = edit

        app_updates = {
            "updated_at": timestamp,
            "update_requests": reqs,
        }
        history = list(app.get("history") or [])

        if approved:
            # Apply edited fields to citizen profile & application dossier
            dossier = dict(app.get("citizen_dossier") or {})
            dossier.update(edit.get("updated_fields") or {})
            dossier["updated_at"] = timestamp
            app_updates["citizen_dossier"] = dossier
            app_updates["status"] = "Edit Approved - Re-Verification Required"
            app_updates["stage"] = "Cloud & Fog Approved Edit (Ready for Updated PDF)"
            app_updates["report_visible"] = False
            app_updates["fog_approved"] = False

            profile = dict(repository.get_citizen_profile(app["applicant_id"], email=app.get("applicant_email")) or {})
            profile.update(edit.get("updated_fields") or {})
            depts = dict(profile.get("departments") or {})
            d_key = edit.get("department_key")
            if d_key and d_key in depts:
                d_entry = dict(depts[d_key])
                d_data = dict(d_entry.get("data") or {})
                d_data.update(edit.get("updated_fields") or {})
                d_entry["data"] = d_data
                depts[d_key] = d_entry
                profile["departments"] = depts
            repository.upsert_citizen_profile(app["applicant_id"], profile, email=app.get("applicant_email"))

            # Anchor two-tier edit approval on Pinata & Blockchain
            create_operation_record(
                state_user,
                "state_officer",
                "two-tier-edit-approval",
                {"edit_id": edit_id, "application_id": app["application_id"], "updated_fields": edit.get("updated_fields")},
                file_info={"allowed_roles": ["public", "district_officer", "state_officer"]},
            )

        history.append({
            "timestamp": timestamp,
            "actor": f"{state_name} (State Officer - Cloud)",
            "action": f"Edit {edit_id}: {new_status}",
            "notes": notes or ("Committed edited fields after Fog & Cloud approval." if approved else "Edit rejected by Cloud."),
        })
        app_updates["history"] = history
        repository.update_application(app["application_id"], app_updates)
    return edit


# --- Fog Layer: OpenRouter XAI Verification & 5-Page PDF Report ---

def verify_district_and_generate_report(user, app_id, dept_verifications):
    app = repository.get_application(app_id)
    if not app:
        return None

    timestamp = datetime.now(timezone.utc).isoformat()
    actor_name = user.get_full_name() or user.get_username()

    all_approved = all(v.get("status") == "Approved" for v in dept_verifications.values())
    if not all_approved:
        history = list(app.get("history") or [])
        history.append({
            "timestamp": timestamp,
            "actor": f"{actor_name} (District Officer - Fog)",
            "action": "Fog Verification Held (Not All Departments Approved)",
            "notes": "PDF report is not generated or released until all departments are marked Approved by Fog.",
        })
        updates = {
            "updated_at": timestamp,
            "verified_by_id": str(user.pk),
            "verified_by_name": actor_name,
            "department_verifications": dept_verifications,
            "report_visible": False,
            "fog_approved": False,
            "status": "Pending District Verification",
            "stage": "Fog (Awaiting All-Department Approval for PDF Report)",
            "history": history,
        }
        repository.update_application(app_id, updates)
        app.update(updates)
        return app

    approved_edits = [
        e for e in (app.get("update_requests") or [])
        if e.get("status") == "Approved by Fog & Cloud"
    ]
    latest_update_notes = approved_edits[-1]["reason"] if approved_edits else None

    xai_result = run_fog_xai_verification(app, dept_verifications, update_notes=latest_update_notes)
    reports = list(app.get("reports") or [])
    revision = len(reports) + 1

    report_data = {
        "report_id": f"RPT-{uuid.uuid4().hex[:8].upper()}",
        "revision": revision,
        "generated_at": timestamp,
        "verified_by_id": str(user.pk),
        "verified_by_name": actor_name,
        "department_scores": xai_result["department_scores"],
        "average_score": xai_result["average_score"],
        "department_explanations": xai_result["department_explanations"],
        "standalone_xai_decision": xai_result["standalone_xai_decision"],
        "standalone_xai_confidence": xai_result["standalone_xai_confidence"],
        "standalone_xai_rationale": xai_result["standalone_xai_rationale"],
        "anomalies_or_flags": xai_result["anomalies_or_flags"],
        "overall_xai_summary": xai_result["overall_xai_summary"],
        "xai_classification": xai_result.get("xai_classification"),
        "engine_used": xai_result["engine_used"],
        "openrouter_error": xai_result.get("openrouter_error", ""),
        "pdf_cid": "",
    }

    op_payload = {
        "operation_title": f"Fog Multi-Department XAI Scoring Forwarded to Cloud ({app_id})",
        "application_id": app_id,
        "applicant_name": app.get("applicant_name"),
        "department_scores": report_data["department_scores"],
        "average_score": report_data["average_score"],
        "standalone_xai_decision": report_data["standalone_xai_decision"],
        "engine_used": report_data["engine_used"],
    }
    record = create_operation_record(
        user,
        "district_officer",
        "district-xai-evaluation",
        op_payload,
        file_info={
            "allowed_roles": ["public", "district_officer", "state_officer"],
            "allowed_users": [str(app.get("applicant_id")), str(user.pk)],
        },
    )

    report_data["record_id"] = record["record_id"]
    report_data["pinata_cid"] = record["pinata_cid"]
    report_data["chain_tx_hash"] = record["chain_tx_hash"]
    reports.append(report_data)

    margins = repository.get_state_margins()
    cloud_preview = evaluate_margins_and_cloud_xai(app, report_data, margins)

    # Refresh Edge-User overall dossier PDF if citizen profile exists
    cp_owner = repository.get_citizen_profile(app.get("applicant_id"), email=app.get("applicant_email"))
    if cp_owner:
        generate_citizen_dossier_pdf_report(user, cp_owner.get("user_id") or app.get("applicant_id"))

    history = list(app.get("history") or [])
    history.append({
        "timestamp": timestamp,
        "actor": f"{actor_name} (District Officer - Fog)",
        "action": f"Fog XAI Evaluation Completed -> Forwarded to Cloud (Rev #{revision})",
        "notes": (
            f"Avg Score: {report_data['average_score']}/100. Standalone XAI: {report_data['standalone_xai_decision']}. "
            f"Loan XAI Decision PDF will generate upon State Officer Approve/Reject decision."
        ),
    })

    updates = {
        "updated_at": timestamp,
        "verified_by_id": str(user.pk),
        "verified_by_name": actor_name,
        "department_verifications": dept_verifications,
        "latest_report": report_data,
        "xai_classification": xai_result.get("xai_classification") or cloud_preview.get("classified_test_case"),
        "reports": reports,
        "report_visible": bool(app.get("loan_decision_report")),
        "fog_approved": True,
        "cloud_evaluation": cloud_preview,
        "status": "Report Sent to Public & Cloud",
        "stage": "Fog (XAI Evaluation Forwarded to State Officer for Loan Decision)",
        "history": history,
    }
    repository.update_application(app_id, updates)
    app.update(updates)
    return app


# --- Cloud Layer: State Officer Decision (Follow XAI or Update) + Batch Processing ---

def ratify_state_officer_decision(user, app_id, decision, notes, follow_xai=False):
    app = repository.get_application(app_id)
    if not app or not app.get("latest_report"):
        return None

    timestamp = datetime.now(timezone.utc).isoformat()
    actor_name = user.get_full_name() or user.get_username()
    margins = repository.get_state_margins()
    cloud_eval = evaluate_margins_and_cloud_xai(app, app["latest_report"], margins)

    if follow_xai:
        decision = cloud_eval["standalone_xai_decision"]

    dec_lower = decision.lower()
    if "approve" in dec_lower:
        new_status = "Approved by State Officer"
        new_stage = "Cloud (Approved & Anchored on Blockchain)"
        normalized_dec = "Approve"
    elif "pending" in dec_lower or "return" in dec_lower:
        new_status = "Pending at State Officer"
        new_stage = "Cloud (Marked Pending Review)"
        normalized_dec = "Pending"
    else:
        new_status = "Rejected by State Officer"
        new_stage = "Cloud (Rejected & Anchored on Blockchain)"
        normalized_dec = "Reject"

    followed_xai_flag = follow_xai or (normalized_dec == cloud_eval["standalone_xai_decision"])

    # Generate Loan Approved XAI Report or Loan Rejected XAI Report PDF when finalized (Approve/Reject)
    loan_decision_report = app.get("loan_decision_report")
    loan_decision_reports = list(app.get("loan_decision_reports") or [])
    loan_pdf_cid = ""
    if normalized_dec in ("Approve", "Reject"):
        loan_rev = len(loan_decision_reports) + 1
        is_approve_dec = normalized_dec == "Approve"
        kind_slug = "loan_approved" if is_approve_dec else "loan_rejected"
        report_title = "Loan Approved XAI Report" if is_approve_dec else "Loan Rejected XAI Report"
        op_name = "loan-approved-xai-report" if is_approve_dec else "loan-rejected-xai-report"
        pdf_slug = "approved" if is_approve_dec else "rejected"
        temp_app = dict(app)
        temp_app["state_officer_notes"] = notes
        temp_app["loan_decision_report"] = {"revision": loan_rev}

        loan_pdf_bytes = generate_loan_decision_pdf(temp_app, margins, cloud_eval, normalized_dec, notes)
        enc_loan_pdf = ProposedTrivium.encrypt_file(loan_pdf_bytes)
        loan_pdf_filename = f"loan-{pdf_slug}-xai-{app_id}-rev{loan_rev}.pdf"
        loan_pdf_receipt = PinataService().pin_file(enc_loan_pdf["ciphertext"], f"encrypted-{loan_pdf_filename}.bin")
        loan_pdf_cid = loan_pdf_receipt["cid"]

        loan_pdf_record = create_operation_record(
            user,
            "state_officer",
            op_name,
            {
                "operation_title": f"{report_title} ({app_id} - Rev #{loan_rev})",
                "application_id": app_id,
                "applicant_name": app.get("applicant_name"),
                "application_category": app.get("application_category"),
                "loan_decision": normalized_dec,
                "original_filename": loan_pdf_filename,
                "average_score": app["latest_report"].get("average_score"),
                "standalone_xai_decision": cloud_eval["standalone_xai_decision"],
                "file_cid": loan_pdf_cid,
            },
            file_info={
                "file_cid": loan_pdf_cid,
                "file_meta": {
                    "iv": enc_loan_pdf["iv"],
                    "mac": enc_loan_pdf["mac"],
                    "kem_ct": enc_loan_pdf.get("kem_ct"),
                    "kem_sk": enc_loan_pdf.get("kem_sk"),
                    "algorithm": enc_loan_pdf["algorithm"],
                    "key_version": enc_loan_pdf["key_version"],
                },
                "allowed_roles": ["public", "district_officer", "state_officer"],
                "allowed_users": [str(app.get("applicant_id")), str(app.get("verified_by_id") or ""), str(user.pk)],
            },
        )
        loan_decision_report = {
            "report_id": f"LN-{uuid.uuid4().hex[:8].upper()}",
            "revision": loan_rev,
            "kind": kind_slug,
            "title": report_title,
            "decision": normalized_dec,
            "application_id": app_id,
            "generated_at": timestamp,
            "ratified_by_name": actor_name,
            "average_score": app["latest_report"].get("average_score"),
            "standalone_xai_decision": cloud_eval["standalone_xai_decision"],
            "notes": notes,
            "pdf_cid": loan_pdf_cid,
            "pdf_gateway_url": loan_pdf_receipt["gateway_url"],
            "pdf_size_bytes": len(loan_pdf_bytes),
            "record_id": loan_pdf_record["record_id"],
            "pinata_cid": loan_pdf_record["pinata_cid"],
            "chain_tx_hash": loan_pdf_record["chain_tx_hash"],
        }
        loan_decision_reports.append(loan_decision_report)

    audit_payload = {
        "application_id": app_id,
        "applicant": {"id": app.get("applicant_id"), "name": app.get("applicant_name")},
        "application_category": app.get("application_category"),
        "scheme_or_purpose": app.get("scheme_or_purpose"),
        "district_report_revision": app["latest_report"].get("revision"),
        "district_report_pdf_cid": app["latest_report"].get("pdf_cid"),
        "loan_decision_pdf_cid": loan_pdf_cid,
        "department_scores": app["latest_report"].get("department_scores"),
        "average_score": app["latest_report"].get("average_score"),
        "standalone_xai_decision": cloud_eval["standalone_xai_decision"],
        "state_margins_applied": margins,
        "cloud_xai_evaluation": cloud_eval,
        "state_officer_decision": normalized_dec,
        "followed_xai": followed_xai_flag,
        "state_officer_notes": notes,
        "ratified_by": actor_name,
        "ratified_at": timestamp,
    }

    record = create_operation_record(
        user,
        "state_officer",
        "state-margin-decision",
        audit_payload,
        file_info={
            "file_cid": loan_pdf_cid or app["latest_report"].get("pdf_cid", ""),
            "allowed_roles": ["public", "district_officer", "state_officer"],
            "allowed_users": [str(app.get("applicant_id")), str(app.get("verified_by_id") or ""), str(user.pk)],
        },
    )

    history = list(app.get("history") or [])
    history.append({
        "timestamp": timestamp,
        "actor": f"{actor_name} (State Officer - Cloud)",
        "action": f"{new_status} ({'Followed XAI' if followed_xai_flag else 'Updated by State Officer'})",
        "notes": (
            f"Standalone XAI={cloud_eval['standalone_xai_decision']}; State Margin={cloud_eval['margin_based_decision']}. "
            + (f"Generated {loan_decision_report['title']}. " if loan_decision_report and normalized_dec in ("Approve", "Reject") else "")
            + f"Notes: {notes}"
        ),
    })

    updates = {
        "updated_at": timestamp,
        "status": new_status,
        "stage": new_stage,
        "cloud_evaluation": cloud_eval,
        "cloud_decision": normalized_dec,
        "followed_xai": followed_xai_flag,
        "cloud_notes": notes,
        "cloud_actor_name": actor_name,
        "loan_decision_report": loan_decision_report,
        "loan_decision_reports": loan_decision_reports,
        "report_visible": bool(loan_decision_report),
        "pinata_cid": record.get("pinata_cid", ""),
        "chain_tx_hash": record.get("chain_tx_hash", ""),
        "block_number": record.get("block_number"),
        "chain_status": record.get("chain_status", "confirmed"),
        "decision_record_id": record.get("record_id", ""),
        "history": history,
    }
    repository.update_application(app_id, updates)
    app.update(updates)
    return app


def batch_process_applications(user, app_ids, action, notes="Batch processed by State Officer"):
    if str(action).strip().lower() == "delete":
        return batch_delete_applications_cloud(user, app_ids, notes)
    processed = []
    skipped = []
    follow_xai = action == "follow_xai"
    for app_id in app_ids:
        app = repository.get_application(app_id)
        if not app or not app.get("latest_report"):
            skipped.append(app_id)
            continue
        res = ratify_state_officer_decision(
            user,
            app_id,
            decision=action,
            notes=notes,
            follow_xai=follow_xai,
        )
        if res:
            processed.append(res)
        else:
            skipped.append(app_id)
    return processed, skipped


def delete_application_by_cloud(user, app_id, reason="Deleted by State Officer (Cloud)"):
    """Deletes an application at Cloud: removes it from Fog/Cloud active queues and reflects deletion to the Edge user."""
    app = repository.get_application(app_id)
    if not app:
        return None

    timestamp = datetime.now(timezone.utc).isoformat()
    actor_name = user.get_full_name() or user.get_username()
    clean_reason = (reason or "").strip() or "Deleted by State Officer (Cloud)."

    # Cancel any open edit requests for this application so they are removed from Fog & Cloud queues
    for edit in repository.edit_requests_for_application(app_id):
        if "Pending" in str(edit.get("status", "")):
            repository.update_edit_request(edit["edit_id"], {
                "status": "Cancelled (Deleted by Cloud)",
                "updated_at": timestamp,
                "cloud_reviewer": actor_name,
                "cloud_reviewed_at": timestamp,
                "cloud_notes": clean_reason,
            })

    record = create_operation_record(
        user,
        "state_officer",
        "cloud-delete-application",
        {
            "operation_title": f"Cloud Deleted Application {app_id}",
            "application_id": app_id,
            "applicant_id": str(app.get("applicant_id")),
            "applicant_name": app.get("applicant_name"),
            "application_category": app.get("application_category"),
            "delete_reason": clean_reason,
            "deleted_by": actor_name,
            "deleted_at": timestamp,
        },
        file_info={
            "allowed_roles": ["public", "state_officer"],
            "allowed_users": [str(app.get("applicant_id")), str(user.pk)],
        },
    )

    history = list(app.get("history") or [])
    history.append({
        "timestamp": timestamp,
        "actor": f"{actor_name} (State Officer - Cloud)",
        "action": "Deleted by Cloud",
        "notes": f"The application has been deleted by Cloud. Removed from Fog layer. Reason: {clean_reason}",
    })

    updates = {
        "updated_at": timestamp,
        "deleted_by_cloud": True,
        "deleted_at": timestamp,
        "deleted_by_id": str(user.pk),
        "deleted_by_name": actor_name,
        "delete_reason": clean_reason,
        "status": "Deleted by Cloud",
        "stage": "Cloud (The application has been deleted by Cloud)",
        "fog_approved": False,
        "report_visible": False,
        "delete_record_id": record.get("record_id", ""),
        "delete_chain_tx_hash": record.get("chain_tx_hash", ""),
        "history": history,
    }
    repository.update_application(app_id, updates)
    app.update(updates)
    return app


def batch_delete_applications_cloud(user, app_ids, reason="Batch deleted by State Officer (Cloud)"):
    deleted = []
    skipped = []
    for app_id in app_ids:
        res = delete_application_by_cloud(user, app_id, reason)
        if res:
            deleted.append(res)
        else:
            skipped.append(app_id)
    return deleted, skipped


def batch_process_edit_requests_cloud(user, edit_ids, decision, notes="Batch edit decision by State Officer"):
    processed = []
    skipped = []
    for eid in edit_ids:
        try:
            res = review_edit_request_cloud(user, eid, decision, notes)
            if res:
                processed.append(res)
            else:
                skipped.append(eid)
        except Exception:
            skipped.append(eid)
    return processed, skipped
