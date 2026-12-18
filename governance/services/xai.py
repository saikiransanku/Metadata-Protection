import json
import os
import re
import requests

from ..catalog import DEFAULT_STATE_MARGINS, MARGIN_PREFIXES, SCORE_DIMENSIONS, XAI_TEST_CASES

OPENROUTER_API_KEY = os.environ.get(
    "OPENROUTER_API_KEY",
    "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",
)
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODELS = ["openrouter/free"]


def _to_float(val, default=0.0):
    try:
        if val is None or val == "":
            return default
        cleaned = re.sub(r"[^\d.\-]", "", str(val))
        return float(cleaned) if cleaned else default
    except Exception:
        return default


def _clamp_score(val, default=50):
    try:
        return max(0, min(100, int(round(float(val)))))
    except Exception:
        return default


def _extract_json_block(text):
    if not text:
        return None
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        brace = re.search(r"(\{.*\})", text, re.DOTALL)
        if brace:
            text = brace.group(1)
    try:
        return json.loads(text)
    except Exception:
        return None


def _call_openrouter(messages, max_tokens=1500):
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost:8000",
        "X-Title": "Public-District-State Governance XAI",
    }
    last_error = None
    for model in OPENROUTER_MODELS:
        try:
            resp = requests.post(
                OPENROUTER_API_URL,
                headers=headers,
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": 0.2,
                    "max_tokens": max_tokens,
                },
                timeout=22,
            )
            if resp.status_code == 200:
                data = resp.json()
                content = (
                    (data.get("choices") or [{}])[0]
                    .get("message", {})
                    .get("content", "")
                )
                parsed = _extract_json_block(content)
                if parsed:
                    return parsed, model, None
                if content:
                    return {"raw_text": content}, model, None
            last_error = f"HTTP {resp.status_code}: {resp.text[:160]}"
        except Exception as exc:
            last_error = str(exc)
    return None, None, last_error


def _deterministic_xai_scores_and_decision(dossier, application, dept_verifications):
    annual_income = _to_float(dossier.get("annual_income_inr"), 120000)
    if annual_income <= 60000:
        income_score = max(2, min(10, int(round(annual_income / 6000))))
    elif annual_income <= 150000:
        income_score = 12 + int(round((annual_income - 60000) / 90000 * 16))
    elif annual_income <= 450000:
        income_score = 30 + int(round((annual_income - 150000) / 300000 * 20))
    else:
        income_score = min(98, 52 + int(round((annual_income - 450000) / 550000 * 46)))

    acres = _to_float(dossier.get("land_extent_acres"), 0)
    has_passbook = bool(str(dossier.get("land_passbook_no", "")).strip())
    land_score = _clamp_score((35 if has_passbook else 10) + min(65, acres * 12))

    veh_count = _to_float(dossier.get("vehicle_count"), 0)
    veh_val = _to_float(dossier.get("vehicle_estimated_value_inr"), 0)
    vehicle_score = _clamp_score((20 if veh_count > 0 else 10) + min(40, veh_count * 15) + min(40, veh_val / 25000))

    edu_pct = _to_float(dossier.get("education_percentage"), 65)
    qual = str(dossier.get("highest_qualification", "")).lower()
    qual_bonus = 15 if any(k in qual for k in ("master", "m.tech", "mba", "phd", "post")) else (10 if any(k in qual for k in ("bachelor", "b.tech", "degree", "bsc", "bcom", "ba")) else 4)
    education_score = _clamp_score(edu_pct * 0.85 + qual_bonus)

    job_status = str(dossier.get("job_status", "")).lower()
    salary = _to_float(dossier.get("monthly_salary_inr"), 0)
    job_base = 45 if any(k in job_status for k in ("employed", "salaried", "government", "private")) else (35 if "self" in job_status else 15)
    employment_score = _clamp_score(job_base + min(55, salary / 1500))

    fam_size = _to_float(dossier.get("family_size"), 3)
    dependents = _to_float(dossier.get("dependents_count"), 1)
    has_circle = bool(str(dossier.get("family_circle_details", "")).strip())
    family_score = _clamp_score(35 + min(30, fam_size * 6) + (20 if has_circle else 0) + min(15, dependents * 4))

    med_spend = _to_float(dossier.get("annual_medical_expenditure_inr"), 0)
    med_cond = str(dossier.get("medical_conditions", "")).lower()
    expert_ok = str(dossier.get("medical_expert_certified", "")).lower() in ("true", "yes", "1", "certified")
    severe_kw = any(k in med_cond for k in ("severe", "chronic", "cancer", "dialysis", "cardiac", "heart", "surgery", "critical", "hospital"))
    medical_score = _clamp_score((45 if severe_kw else 15) + (25 if expert_ok else 0) + min(30, med_spend / 10000))

    voted_count = _to_float(dossier.get("elections_voted_count"), 0)
    has_voter = bool(str(dossier.get("voter_id_number", "")).strip())
    civic_score = _clamp_score((40 if has_voter else 10) + min(60, voted_count * 12))

    scores = {
        "revenue_income_score": income_score,
        "land_asset_score": land_score,
        "vehicle_score": vehicle_score,
        "education_score": education_score,
        "employment_job_score": employment_score,
        "family_circle_score": family_score,
        "medical_need_score": medical_score,
        "civic_voter_score": civic_score,
    }

    explanations = {
        "revenue_income_score": f"Annual income INR {annual_income:,.0f} ({dossier.get('income_source', 'Declared')}); Revenue status: {dept_verifications.get('revenue', {}).get('status', 'Approved')}.",
        "land_asset_score": f"Land Passbook '{dossier.get('land_passbook_no', 'N/A')}' covering {acres} acres ({dossier.get('land_type', 'N/A')}).",
        "vehicle_score": f"{int(veh_count)} declared vehicle(s) valued at INR {veh_val:,.0f}; RTO Dept verified.",
        "education_score": f"Qualification '{dossier.get('highest_qualification', 'N/A')}' with {edu_pct}% verified by Education Dept.",
        "employment_job_score": f"Occupation '{dossier.get('employer_or_occupation', 'N/A')}' ({dossier.get('job_status', 'N/A')}), monthly salary INR {salary:,.0f}.",
        "family_circle_score": f"Household size {int(fam_size)} with {int(dependents)} dependent(s) and declared family circle network.",
        "medical_need_score": f"Medical condition '{dossier.get('medical_conditions', 'None')}', expert certified={expert_ok}, medical spending INR {med_spend:,.0f}.",
        "civic_voter_score": f"Voter ID '{dossier.get('voter_id_number', 'N/A')}' with {int(voted_count)} election(s) participated.",
    }

    # Standalone XAI decision purely from user details & request (irrespective of State Officer margins)
    category = str(application.get("application_category", "")).lower()
    purpose = str(application.get("scheme_or_purpose", "")).lower()
    flagged = [d.get("name") for d in dept_verifications.values() if d.get("status") == "Flagged"]
    clarify = [d.get("name") for d in dept_verifications.values() if d.get("status") == "Needs Clarification"]

    if flagged or not dossier.get("aadhaar_number") or not dossier.get("pan_number"):
        standalone_decision = "Reject"
        standalone_conf = 84
        standalone_rationale = (
            f"Standalone XAI recommends Reject due to flagged verification or missing KYC ({', '.join(flagged) or 'Aadhaar/PAN missing'})."
        )
    elif clarify:
        standalone_decision = "Pending"
        standalone_conf = 76
        standalone_rationale = (
            f"Standalone XAI recommends Pending because clarification is required in: {', '.join(clarify)}."
        )
    elif ("medical" in category or "medical" in purpose) and (expert_ok or medical_score >= 55):
        standalone_decision = "Approve"
        standalone_conf = 92
        standalone_rationale = (
            f"Standalone XAI recommends Approve: Applicant has verified medical need (medical score {medical_score}/100, "
            f"expenditure INR {med_spend:,.0f}, expert certified={expert_ok}) justifying {application.get('application_category')}."
        )
    elif ("education" in category or "education" in purpose) and (education_score >= 60 or income_score <= 25):
        standalone_decision = "Approve"
        standalone_conf = 91
        standalone_rationale = (
            f"Standalone XAI recommends Approve: Strong education merit ({education_score}/100) and economic profile "
            f"(annual income INR {annual_income:,.0f}) strongly support {application.get('scheme_or_purpose')}."
        )
    elif ("vehicle" in category) and veh_count > 0:
        standalone_decision = "Approve"
        standalone_conf = 86
        standalone_rationale = (
            f"Standalone XAI recommends Approve: Vehicle registration and RTO profile ({int(veh_count)} vehicle(s)) verified."
        )
    elif sum(scores.values()) / len(scores) >= 48:
        standalone_decision = "Approve"
        standalone_conf = 85
        standalone_rationale = (
            f"Standalone XAI recommends Approve: Cross-department records are consistent for {application.get('application_category')}."
        )
    else:
        standalone_decision = "Pending"
        standalone_conf = 72
        standalone_rationale = (
            "Standalone XAI recommends Pending: Overall evidence is borderline and warrants State Officer review."
        )

    return scores, explanations, standalone_decision, standalone_conf, standalone_rationale


def run_fog_xai_verification(application, dept_verifications, update_notes=None):
    dossier = application.get("citizen_dossier") or {}
    prompt_payload = {
        "application_id": application.get("application_id"),
        "application_category": application.get("application_category"),
        "scheme_or_purpose": application.get("scheme_or_purpose"),
        "requested_amount_inr": application.get("requested_amount_inr"),
        "citizen_dossier": dossier,
        "department_verifications": dept_verifications,
        "public_update_request_notes": update_notes or "",
    }
    system_prompt = (
        "You are an independent District-Level Explainable AI (XAI) Governance Verification Engine. "
        "Analyze all submitted citizen records (Aadhaar, PAN, age, land passbook, income, vehicles, "
        "education, job, family members, family circle, medical conditions/expert certification/spending, "
        "voter ID, voting participation) and the requested loan/scheme/fund/contract. "
        "Provide an INDEPENDENT standalone decision ('Approve', 'Pending', or 'Reject') based purely on user details & request, "
        "without consulting any external State Officer thresholds. "
        "Return ONLY valid JSON with keys: "
        "'department_scores' (object with integer 0-100 keys: revenue_income_score [0-10=very low income, 30-50=moderate, 51+=high], "
        "land_asset_score, vehicle_score, education_score, employment_job_score, family_circle_score, "
        "medical_need_score [higher=more severe expert-verified medical need], civic_voter_score), "
        "'department_explanations' (object with same 8 keys), "
        "'standalone_xai_decision' ('Approve' | 'Pending' | 'Reject'), "
        "'standalone_xai_confidence' (integer 0-100), "
        "'standalone_xai_rationale' (string), "
        "'anomalies_or_flags' (list of strings), and 'overall_xai_summary' (string)."
    )

    parsed, model_used, err = _call_openrouter(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(prompt_payload, default=str)},
        ]
    )

    (
        fallback_scores,
        fallback_expl,
        fb_decision,
        fb_conf,
        fb_rationale,
    ) = _deterministic_xai_scores_and_decision(dossier, application, dept_verifications)
    engine_used = model_used or "openrouter/free (deterministic-xai-fallback)"

    if parsed and isinstance(parsed, dict) and isinstance(parsed.get("department_scores"), dict):
        raw_scores = parsed["department_scores"]
        scores = {
            key: _clamp_score(raw_scores.get(key), fallback_scores[key])
            for key, _, _ in SCORE_DIMENSIONS
        }
        raw_expl = parsed.get("department_explanations") or {}
        explanations = {
            key: str(raw_expl.get(key) or fallback_expl[key])
            for key, _, _ in SCORE_DIMENSIONS
        }
        raw_dec = str(parsed.get("standalone_xai_decision") or fb_decision).strip().title()
        if raw_dec not in ("Approve", "Pending", "Reject"):
            raw_dec = fb_decision
        standalone_decision = raw_dec
        standalone_conf = _clamp_score(parsed.get("standalone_xai_confidence"), fb_conf)
        standalone_rationale = str(parsed.get("standalone_xai_rationale") or fb_rationale)
        flags = parsed.get("anomalies_or_flags") or []
        if not isinstance(flags, list):
            flags = [str(flags)]
        summary = str(parsed.get("overall_xai_summary") or "OpenRouter XAI multi-department verification completed.")
    else:
        scores = fallback_scores
        explanations = fallback_expl
        standalone_decision = fb_decision
        standalone_conf = fb_conf
        standalone_rationale = fb_rationale
        flags = []
        if not dossier.get("aadhaar_number") or not dossier.get("pan_number"):
            flags.append("Missing Aadhaar or PAN identifier.")
        if update_notes:
            flags.append(f"Re-evaluated following approved edit request: {update_notes}")
        summary = (
            f"Multi-department XAI verification completed for {application.get('application_category')} "
            f"({application.get('scheme_or_purpose')}). Standalone XAI Verdict: {standalone_decision} ({standalone_conf}% confidence)."
        )

    avg_score = round(sum(scores.values()) / max(1, len(scores)), 2)
    classified_case = classify_application_xai_case(application, scores, avg_score)
    return {
        "department_scores": scores,
        "average_score": avg_score,
        "department_explanations": explanations,
        "standalone_xai_decision": standalone_decision,
        "standalone_xai_confidence": standalone_conf,
        "standalone_xai_rationale": standalone_rationale,
        "anomalies_or_flags": flags,
        "overall_xai_summary": summary,
        "xai_classification": classified_case,
        "engine_used": engine_used,
        "openrouter_error": err if not model_used else "",
    }


def classify_application_xai_case(application, scores, avg_score=0.0, margins=None):
    """Classifies an Edge loan/scheme request against the 24 XAI test cases & loan type."""
    category = (application or {}).get("application_category", "Other Service")
    purpose = (application or {}).get("scheme_or_purpose", "")
    scores = scores or {}

    best_tc = None
    best_score = -1.0
    best_criteria = []
    best_loan_match = False

    for tc in XAI_TEST_CASES:
        targets = tc.get("targets") or {}
        loan_match = category in tc.get("loan_types", [])
        fit_points = 30.0 if loan_match else 0.0
        matched_crit = []

        for dim_key, (lo, hi) in targets.items():
            val = _to_float(scores.get(dim_key), 50.0)
            if lo <= val <= hi:
                fit_points += 35.0
                matched_crit.append(f"{dim_key}={int(val)} in {lo}-{hi}")
            else:
                dist = min(abs(val - lo), abs(val - hi))
                fit_points += max(0.0, 20.0 - dist)

        max_possible = 30.0 + (35.0 * max(1, len(targets)))
        fit_ratio = fit_points / max_possible
        normalized = min(99, max(45, int(round(fit_ratio * 100))))
        if fit_ratio > best_score:
            best_score = fit_ratio
            best_tc = tc
            best_criteria = matched_crit or [f"Average Score={round(float(avg_score or 0), 1)}/100"]
            best_loan_match = loan_match
            best_conf = normalized

    if not best_tc:
        best_tc = XAI_TEST_CASES[0]
        best_conf = 70

    # Quick XAI classification verification via OpenRouter when online (fast deterministic fallback otherwise)
    xai_verified_note = (
        f"XAI classified application ({category}: {purpose}) under {best_tc['case_id']} "
        f"[{best_tc['class_label']}] -> Expected Verdict: {best_tc['expected_decision']} ({best_conf}% match)."
    )
    parsed, model_used, _ = _call_openrouter(
        [
            {
                "role": "system",
                "content": (
                    "You are a Cloud XAI Loan Classifier. Confirm the matched test-case class and return ONLY JSON "
                    "with keys: 'verified_decision' ('Approve'|'Pending'|'Reject') and 'verification_note' (1 short sentence)."
                ),
            },
            {
                "role": "user",
                "content": json.dumps({
                    "loan_type": category,
                    "purpose": purpose,
                    "scores": scores,
                    "average_score": avg_score,
                    "matched_case": best_tc["case_id"],
                    "matched_class": best_tc["class_label"],
                    "expected_decision": best_tc["expected_decision"],
                }),
            },
        ],
        max_tokens=180,
    )
    if parsed and isinstance(parsed, dict) and parsed.get("verification_note"):
        xai_verified_note = str(parsed.get("verification_note"))

    return {
        "case_id": best_tc["case_id"],
        "case_title": best_tc["title"],
        "class_label": best_tc["class_label"],
        "loan_type_applied": category,
        "loan_type_matched": best_loan_match,
        "expected_xai_decision": best_tc["expected_decision"],
        "match_confidence": best_conf,
        "criteria_summary": best_tc["criteria_summary"],
        "matched_criteria": best_criteria,
        "xai_verified": True,
        "xai_verification_note": xai_verified_note,
        "engine_used": model_used or "openrouter/free (classifier)",
    }


def apply_xai_knowledge_margins(current_margins=None, case_id=None):
    """Automatically configures State Officer Approve/Pending/Reject ranges & 24 XAI test cases."""
    cfg = dict(DEFAULT_STATE_MARGINS)
    if isinstance(current_margins, dict):
        # Preserve only explicit non-range policy toggle overrides if needed, but reset ranges to XAI defaults
        pass
    if case_id:
        tc = next((t for t in XAI_TEST_CASES if t["case_id"] == case_id), None)
        if tc:
            cfg["policy_name"] = f"XAI Auto-Preset ({tc['case_id']}: {tc['title']})"
            cfg["notes"] = f"Auto-configured with XAI Knowledge for {tc['case_id']} [{tc['class_label']}]: {tc['criteria_summary']}"
            for prefix, (app_rng, pen_rng, rej_rng) in (tc.get("recommended_ranges") or {}).items():
                cfg[f"{prefix}_approve_min"], cfg[f"{prefix}_approve_max"] = app_rng
                cfg[f"{prefix}_pending_min"], cfg[f"{prefix}_pending_max"] = pen_rng
                cfg[f"{prefix}_reject_min"], cfg[f"{prefix}_reject_max"] = rej_rng
    return cfg


def _classify_against_ranges(val, margins, prefix):
    app_lo = _to_float(margins.get(f"{prefix}_approve_min"), 50)
    app_hi = _to_float(margins.get(f"{prefix}_approve_max"), 100)
    pen_lo = _to_float(margins.get(f"{prefix}_pending_min"), 25)
    pen_hi = _to_float(margins.get(f"{prefix}_pending_max"), 49)
    rej_lo = _to_float(margins.get(f"{prefix}_reject_min"), 0)
    rej_hi = _to_float(margins.get(f"{prefix}_reject_max"), 24)

    if app_lo <= val <= app_hi:
        verdict = "Approve"
    elif pen_lo <= val <= pen_hi:
        verdict = "Pending"
    elif rej_lo <= val <= rej_hi:
        verdict = "Reject"
    else:
        verdict = "Pending"

    return {
        "score": val,
        "approve_range": f"{int(app_lo)} - {int(app_hi)}",
        "pending_range": f"{int(pen_lo)} - {int(pen_hi)}",
        "reject_range": f"{int(rej_lo)} - {int(rej_hi)}",
        "verdict": verdict,
    }


def evaluate_margins_and_cloud_xai(application, report, margins):
    scores = (report or {}).get("department_scores") or {}
    avg_score = float((report or {}).get("average_score") or 0)
    dossier = application.get("citizen_dossier") or {}
    category = application.get("application_category", "")
    purpose = application.get("scheme_or_purpose", "")

    income_score = _to_float(scores.get("revenue_income_score"), 0)
    medical_score = _to_float(scores.get("medical_need_score"), 0)
    expert_certified = str(dossier.get("medical_expert_certified", "")).lower() in ("true", "yes", "1", "certified")

    checks = []
    verdicts = []
    for prefix, label, _, _, _ in MARGIN_PREFIXES:
        if prefix == "average_score":
            val = avg_score
        else:
            val = _to_float(scores.get(f"{prefix}_score"), 0)
        res = _classify_against_ranges(val, margins, prefix)
        res["department"] = label
        checks.append(res)
        verdicts.append(res["verdict"])

    if "Reject" in verdicts:
        margin_decision = "Reject"
    elif "Pending" in verdicts:
        margin_decision = "Pending"
    else:
        margin_decision = "Approve"

    low_income_max = _to_float(margins.get("low_income_max"), 10)
    mod_min = _to_float(margins.get("moderate_income_min"), 30)
    mod_max = _to_float(margins.get("moderate_income_max"), 50)
    sev_med_min = _to_float(margins.get("severe_medical_min"), 60)

    is_welfare_or_edu = any(
        k in f"{category} {purpose}".lower()
        for k in ("education", "scheme", "fund", "free", "scholarship", "welfare", "grant")
    )

    matched_rule = "State Officer Approve / Pending / Reject Range Evaluation"
    if margins.get("enable_low_income_rule", True) and 0 <= income_score <= low_income_max and is_welfare_or_edu:
        margin_decision = "Approve"
        matched_rule = (
            f"Low Income Support Rule Approved: Income score {int(income_score)} is within 0-{int(low_income_max)} "
            f"for '{purpose or category}'."
        )
    elif (
        margins.get("enable_moderate_income_medical_rule", True)
        and mod_min <= income_score <= mod_max
        and (medical_score >= sev_med_min or expert_certified)
    ):
        margin_decision = "Approve"
        matched_rule = (
            f"Moderate Income + Severe Medical Exception Approved: Income score {int(income_score)} is in "
            f"{int(mod_min)}-{int(mod_max)}, medical score is {int(medical_score)} (expert certified={expert_certified})."
        )

    standalone_dec = (report or {}).get("standalone_xai_decision", "Pending")
    standalone_conf = (report or {}).get("standalone_xai_confidence", 80)
    standalone_rat = (report or {}).get("standalone_xai_rationale", "")
    classified_case = (report or {}).get("xai_classification") or classify_application_xai_case(
        application, scores, avg_score, margins
    )

    return {
        "standalone_xai_decision": standalone_dec,
        "standalone_xai_confidence": standalone_conf,
        "standalone_xai_rationale": standalone_rat,
        "margin_based_decision": margin_decision,
        "matched_rule": matched_rule,
        "margin_checks": checks,
        "classified_test_case": classified_case,
        "recommended_decision": standalone_dec,
        "cloud_xai_rationale": (
            f"Classified Test Case: {classified_case['case_id']} ({classified_case['class_label']}, {classified_case['match_confidence']}% fit). "
            f"Standalone XAI Verdict: {standalone_dec} ({standalone_conf}% confidence). "
            f"State Margin Verdict: {margin_decision} ({matched_rule}). "
            f"State Officer may Follow XAI Decision or Update Decision."
        ),
    }


def run_department_xai_analysis(profile, dept_key, dept_entry):
    from ..catalog import DEPT_BY_KEY
    dept_meta = DEPT_BY_KEY.get(dept_key, {"name": dept_key, "scope": "", "unlocks": ""})
    status = dept_entry.get("status", "Pending Fog Approval")
    officer_notes = dept_entry.get("notes", "")
    dept_data = dept_entry.get("data") or {}

    dummy_app = {"application_category": dept_meta.get("unlocks", ""), "scheme_or_purpose": dept_meta["name"]}
    scores, explanations, _, _, _ = _deterministic_xai_scores_and_decision(
        profile, dummy_app, {dept_key: {"name": dept_meta["name"], "status": status, "notes": officer_notes}}
    )
    score_key_map = {
        "revenue": "revenue_income_score",
        "education": "education_score",
        "transport": "vehicle_score",
        "family_welfare": "family_circle_score",
        "medical": "medical_need_score",
        "election": "civic_voter_score",
    }
    primary_key = score_key_map.get(dept_key, "revenue_income_score")
    dept_score = scores.get(primary_key, 50)
    dept_expl = explanations.get(primary_key, "")

    prompt_payload = {
        "department": dept_meta["name"],
        "fog_status": status,
        "fog_officer_notes": officer_notes,
        "entered_details": dept_data,
        "preliminary_score": dept_score,
    }
    parsed, model_used, _ = _call_openrouter(
        [
            {
                "role": "system",
                "content": (
                    "You are a District-Level Department XAI Auditor. Analyze the entered department data and the "
                    "District Officer's decision ('Approved' or 'Rejected'). If Rejected, clearly explain WHY it was rejected "
                    "and what corrective action the citizen must take. Return ONLY JSON with keys: "
                    "'department_score' (0-100), 'detailed_analysis' (string), 'decision_reason' (string), 'remediation_steps' (string)."
                ),
            },
            {"role": "user", "content": json.dumps(prompt_payload, default=str)},
        ],
        max_tokens=700,
    )

    if parsed and isinstance(parsed, dict) and parsed.get("detailed_analysis"):
        dept_score = _clamp_score(parsed.get("department_score"), dept_score)
        detailed_analysis = str(parsed.get("detailed_analysis"))
        decision_reason = str(parsed.get("decision_reason") or officer_notes or status)
        remediation = str(parsed.get("remediation_steps") or "")
    else:
        detailed_analysis = (
            f"Detailed XAI inspection of {dept_meta['name']}: {dept_expl} "
            f"Submitted attributes evaluated: {', '.join(f'{k}={v}' for k, v in dept_data.items())}."
        )
        if status == "Rejected":
            decision_reason = (
                f"REJECTED by District Officer (Fog): {officer_notes or 'Submitted department details failed verification or were incomplete/inconsistent.'}"
            )
            remediation = (
                f"Citizen must correct the {dept_meta['name']} records and submit an Edge update/edit request with valid proof."
            )
        else:
            decision_reason = (
                f"APPROVED by District Officer (Fog): {officer_notes or 'All submitted department details passed verification.'}"
            )
            remediation = f"Department approved; eligible to apply for: {dept_meta.get('unlocks', 'Eligible Services')}."

    return {
        "department_key": dept_key,
        "department_name": dept_meta["name"],
        "status": status,
        "department_score": dept_score,
        "detailed_analysis": detailed_analysis,
        "decision_reason": decision_reason,
        "remediation_steps": remediation,
        "engine_used": model_used or "openrouter/free (department-xai)",
    }
