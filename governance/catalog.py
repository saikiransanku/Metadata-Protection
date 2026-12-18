ROLE_LABELS = {
    "public": "Public (Edge Layer - Citizen)",
    "district_officer": "District Officer (Fog Layer - Multi-Department)",
    "state_officer": "State Officer (Cloud Layer - Policy & Margins)",
}

APPLICATION_CATEGORIES = [
    "Medical Loan",
    "Vehicle Loan",
    "Education Loan / Free Education Scheme",
    "Bank Loan",
    "Gold Loan",
    "Family Welfare / Housing Scheme",
    "Government Funds / Grants",
    "Government Contracts / Tenders",
    "Other Service",
]

# Maps each Loan / Scheme / Fund / Contract to the Fog department(s) that MUST approve first
LOAN_ELIGIBILITY_RULES = {
    "Medical Loan": {
        "required_departments": ["medical"],
        "description": "Requires Health & Medical Department approval of your medical records.",
    },
    "Vehicle Loan": {
        "required_departments": ["transport"],
        "description": "Requires Transport (RTO) Department approval of your vehicle details.",
    },
    "Education Loan / Free Education Scheme": {
        "required_departments": ["education"],
        "description": "Requires Education & Employment Department approval of your education & job details.",
    },
    "Bank Loan": {
        "required_departments": ["revenue"],
        "description": "Requires Revenue Department approval of your land passbook & income details.",
    },
    "Gold Loan": {
        "required_departments": ["revenue"],
        "description": "Requires Revenue Department approval of your identity, income & asset details.",
    },
    "Family Welfare / Housing Scheme": {
        "required_departments": ["family_welfare"],
        "description": "Requires Family & Social Welfare Department approval of your family & circle details.",
    },
    "Government Funds / Grants": {
        "required_departments": ["revenue", "family_welfare"],
        "description": "Requires Revenue and Family & Social Welfare Department approvals.",
    },
    "Government Contracts / Tenders": {
        "required_departments": ["revenue", "election"],
        "description": "Requires Revenue and Election & Civic Department approvals.",
    },
    "Other Service": {
        "required_departments": ["revenue"],
        "description": "Requires Revenue Department approval of core identity & income details.",
    },
}

DISTRICT_DEPARTMENTS = [
    {
        "key": "revenue",
        "name": "Revenue Department",
        "scope": "Verifies Aadhaar, PAN, Age, Location, Land Passbook details, Survey No., Income details, and BPL status.",
        "unlocks": "Bank Loan, Gold Loan, Government Funds / Grants, Government Contracts / Tenders",
        "fields": [
            "full_name", "aadhaar_number", "pan_number", "age", "gender", "phone",
            "district", "mandal", "village_address", "land_passbook_no", "survey_number",
            "land_extent_acres", "land_type", "annual_income_inr", "income_source", "bpl_card_status",
        ],
    },
    {
        "key": "education",
        "name": "Education & Employment Department",
        "scope": "Verifies Education qualifications, institution records, academic marks, and Job / Occupation details.",
        "unlocks": "Education Loan / Free Education Scheme",
        "fields": [
            "highest_qualification", "institution_name", "graduation_year",
            "education_percentage", "job_status", "employer_or_occupation", "monthly_salary_inr",
        ],
    },
    {
        "key": "transport",
        "name": "Transport (RTO) Department",
        "scope": "Verifies Vehicle registrations, vehicle models, count, and valuation details.",
        "unlocks": "Vehicle Loan",
        "fields": [
            "vehicle_count", "vehicle_type", "vehicle_registration_no",
            "vehicle_model", "vehicle_estimated_value_inr",
        ],
    },
    {
        "key": "family_welfare",
        "name": "Family & Social Welfare Department",
        "scope": "Verifies Family Members details, dependents count, and Family Circle support network.",
        "unlocks": "Family Welfare / Housing Scheme, Government Funds / Grants",
        "fields": [
            "family_size", "dependents_count", "family_members_details", "family_circle_details",
        ],
    },
    {
        "key": "medical",
        "name": "Health & Medical Department",
        "scope": "Verifies Medical details, severe health conditions, medical expert certification, and medical spending.",
        "unlocks": "Medical Loan",
        "fields": [
            "blood_group", "medical_conditions", "medical_expert_certified",
            "annual_medical_expenditure_inr", "hospital_clinic_details",
        ],
    },
    {
        "key": "election",
        "name": "Election & Civic Department",
        "scope": "Verifies Voter ID (EPIC) details and Voting Participation in elections.",
        "unlocks": "Government Contracts / Tenders",
        "fields": [
            "voter_id_number", "constituency", "elections_voted_count",
            "last_election_year", "voting_participation_notes",
        ],
    },
]

DEPT_BY_KEY = {d["key"]: d for d in DISTRICT_DEPARTMENTS}

SCORE_DIMENSIONS = [
    ("revenue_income_score", "Revenue & Income Score", "0-100 (0-10 = Low Income, 30-50 = Moderate Income, 51+ = Higher Income)"),
    ("land_asset_score", "Land Passbook & Asset Score", "0-100 relevance and verified land holding index"),
    ("vehicle_score", "Vehicle Ownership Score", "0-100 verified RTO vehicle footprint index"),
    ("education_score", "Education Score", "0-100 academic verification & qualification relevance"),
    ("employment_job_score", "Employment & Job Score", "0-100 occupational stability & verification score"),
    ("family_circle_score", "Family & Social Circle Score", "0-100 dependency & household support score"),
    ("medical_need_score", "Medical Severity & Expense Score", "0-100 (higher score = severe medical issue / higher expert-verified spending)"),
    ("civic_voter_score", "Voter ID & Election Participation Score", "0-100 electoral verification & voting participation score"),
]

# Each dimension + average_score has Approve, Pending, and Reject score ranges configured by State Officer
MARGIN_PREFIXES = [
    ("revenue_income", "Revenue & Income Score", (0, 100), (0, 0), (0, 0)),
    ("land_asset", "Land Passbook & Asset Score", (40, 100), (20, 39), (0, 19)),
    ("vehicle", "Vehicle Ownership Score", (30, 100), (15, 29), (0, 14)),
    ("education", "Education Score", (60, 100), (35, 59), (0, 34)),
    ("employment_job", "Employment & Job Score", (50, 100), (25, 49), (0, 24)),
    ("family_circle", "Family & Social Circle Score", (50, 100), (25, 49), (0, 24)),
    ("medical_need", "Medical Severity Score", (50, 100), (25, 49), (0, 24)),
    ("civic_voter", "Voter & Election Score", (50, 100), (25, 49), (0, 24)),
    ("average_score", "Overall Average Score", (55, 100), (35, 54), (0, 34)),
]


# 24 Default XAI-Calibrated Test Case Profiles (Margins Set Automatically with XAI Knowledge)
XAI_TEST_CASES = [
    {
        "case_id": "TC-01",
        "title": "High Education + Low Income (Merit Scholarship / Free Education)",
        "class_label": "Class A1: Merit High-Education / Low-Income",
        "loan_types": ["Education Loan / Free Education Scheme", "Government Funds / Grants"],
        "expected_decision": "Approve",
        "criteria_summary": "Education Score 75-100 with Low Income Score 0-20 -> Auto-Approve for Free Education / Scholarship.",
        "targets": {"education_score": (75, 100), "revenue_income_score": (0, 20)},
        "recommended_ranges": {"education": ((70, 100), (45, 69), (0, 44)), "revenue_income": ((0, 20), (21, 45), (46, 100))},
    },
    {
        "case_id": "TC-02",
        "title": "Moderate Income + Severe Medical Issue (Expert Certified)",
        "class_label": "Class A2: Moderate-Income / Severe Medical Exception",
        "loan_types": ["Medical Loan", "Government Funds / Grants", "Other Service"],
        "expected_decision": "Approve",
        "criteria_summary": "Income Score 25-55 paired with Medical Severity 60-100 (or Certified) -> Priority Approve.",
        "targets": {"revenue_income_score": (25, 55), "medical_need_score": (60, 100)},
        "recommended_ranges": {"revenue_income": ((25, 55), (56, 75), (76, 100)), "medical_need": ((60, 100), (35, 59), (0, 34))},
    },
    {
        "case_id": "TC-03",
        "title": "Verified Agricultural Land + Stable Rural Income (Farm Credit)",
        "class_label": "Class A3: Land-Backed Agricultural Borrower",
        "loan_types": ["Bank Loan", "Government Funds / Grants"],
        "expected_decision": "Approve",
        "criteria_summary": "Land Score 60-100 and Revenue Income Score 40-100 -> Low collateral risk Bank/Crop Loan.",
        "targets": {"land_asset_score": (60, 100), "revenue_income_score": (40, 100)},
        "recommended_ranges": {"land_asset": ((60, 100), (35, 59), (0, 34)), "revenue_income": ((40, 100), (20, 39), (0, 19))},
    },
    {
        "case_id": "TC-04",
        "title": "High Asset Collateral + Steady Employment (Secured Gold Loan)",
        "class_label": "Class A4: High-Collateral Secured Borrower",
        "loan_types": ["Gold Loan", "Bank Loan"],
        "expected_decision": "Approve",
        "criteria_summary": "Land/Asset Score 55-100 and Employment Score 50-100 -> Approved for Secured Gold / Bank Loan.",
        "targets": {"land_asset_score": (55, 100), "employment_job_score": (50, 100)},
        "recommended_ranges": {"land_asset": ((55, 100), (30, 54), (0, 29)), "employment_job": ((50, 100), (25, 49), (0, 24))},
    },
    {
        "case_id": "TC-05",
        "title": "Verified RTO Vehicle + Regular Salary (Commercial Transport Loan)",
        "class_label": "Class A5: RTO-Verified Mobility Earner",
        "loan_types": ["Vehicle Loan", "Bank Loan"],
        "expected_decision": "Approve",
        "criteria_summary": "Vehicle Score 55-100 and Employment Score 50-100 -> Reliable repayment profile for Vehicle Loan.",
        "targets": {"vehicle_score": (55, 100), "employment_job_score": (50, 100)},
        "recommended_ranges": {"vehicle": ((55, 100), (30, 54), (0, 29)), "employment_job": ((50, 100), (25, 49), (0, 24))},
    },
    {
        "case_id": "TC-06",
        "title": "High Civic Credibility + Asset/Income Verified (Govt Contractor)",
        "class_label": "Class A6: Civic-Compliant Government Contractor",
        "loan_types": ["Government Contracts / Tenders", "Bank Loan"],
        "expected_decision": "Approve",
        "criteria_summary": "Civic Voter Score 65-100, Income 55-100, Asset 50-100 -> Cleared for Public Tenders.",
        "targets": {"civic_voter_score": (65, 100), "revenue_income_score": (55, 100), "land_asset_score": (50, 100)},
        "recommended_ranges": {"civic_voter": ((65, 100), (40, 64), (0, 39)), "revenue_income": ((55, 100), (35, 54), (0, 34))},
    },
    {
        "case_id": "TC-07",
        "title": "BPL Household + High Dependents Count (Housing / Family Welfare)",
        "class_label": "Class A7: Vulnerable Family / BPL Welfare",
        "loan_types": ["Family Welfare / Housing Scheme", "Government Funds / Grants"],
        "expected_decision": "Approve",
        "criteria_summary": "Family Circle Score 60-100 with Low Income 0-25 -> Eligible for Housing & Family Welfare Aid.",
        "targets": {"family_circle_score": (60, 100), "revenue_income_score": (0, 25)},
        "recommended_ranges": {"family_circle": ((60, 100), (35, 59), (0, 34)), "revenue_income": ((0, 25), (26, 45), (46, 100))},
    },
    {
        "case_id": "TC-08",
        "title": "High Income + High Land Asset Requesting Free Welfare / Grant",
        "class_label": "Class R1: Affluent Applicant in Welfare Scheme",
        "loan_types": ["Family Welfare / Housing Scheme", "Government Funds / Grants", "Education Loan / Free Education Scheme"],
        "expected_decision": "Reject",
        "criteria_summary": "Income 75-100 and Land 70-100 exceeds BPL/subsidy limits -> Reject free-subsidy claim (offer commercial loan).",
        "targets": {"revenue_income_score": (75, 100), "land_asset_score": (70, 100)},
        "recommended_ranges": {"revenue_income": ((0, 45), (46, 74), (75, 100)), "land_asset": ((0, 45), (46, 69), (70, 100))},
    },
    {
        "case_id": "TC-09",
        "title": "Unemployed + Zero Collateral Seeking Large Commercial Bank Loan",
        "class_label": "Class R2: Unsecured High-Default Credit Risk",
        "loan_types": ["Bank Loan", "Gold Loan"],
        "expected_decision": "Reject",
        "criteria_summary": "Employment 0-24, Land 0-24, Income 0-24 -> High risk for unsecured commercial credit.",
        "targets": {"employment_job_score": (0, 24), "land_asset_score": (0, 24), "revenue_income_score": (0, 24)},
        "recommended_ranges": {"employment_job": ((50, 100), (25, 49), (0, 24)), "land_asset": ((40, 100), (25, 39), (0, 24))},
    },
    {
        "case_id": "TC-10",
        "title": "Moderate Academic Score + Unverified Employment (Provisional Study)",
        "class_label": "Class P1: Borderline Academic Verification",
        "loan_types": ["Education Loan / Free Education Scheme"],
        "expected_decision": "Pending",
        "criteria_summary": "Education Score 35-59 with Employment 25-49 -> Hold Pending for additional academic transcripts.",
        "targets": {"education_score": (35, 59), "employment_job_score": (25, 49)},
        "recommended_ranges": {"education": ((60, 100), (35, 59), (0, 34)), "employment_job": ((50, 100), (25, 49), (0, 24))},
    },
    {
        "case_id": "TC-11",
        "title": "High Academic Merit + Unemployed Student + Family Support",
        "class_label": "Class A8: Student Merit + Co-Signer Support",
        "loan_types": ["Education Loan / Free Education Scheme"],
        "expected_decision": "Approve",
        "criteria_summary": "Education 70-100 with Family Circle 50-100 despite low current job score 0-35 -> Approve Higher Study.",
        "targets": {"education_score": (70, 100), "family_circle_score": (50, 100), "employment_job_score": (0, 35)},
        "recommended_ranges": {"education": ((70, 100), (45, 69), (0, 44)), "family_circle": ((50, 100), (25, 49), (0, 24))},
    },
    {
        "case_id": "TC-12",
        "title": "First-Time Commuter + Moderate Salaried Income (2-Wheeler Loan)",
        "class_label": "Class A9: Entry Mobility + Salaried Income",
        "loan_types": ["Vehicle Loan"],
        "expected_decision": "Approve",
        "criteria_summary": "Vehicle Score 30-64 with Employment 45-100 and Income 30-65 -> Approve Entry Vehicle Finance.",
        "targets": {"vehicle_score": (30, 64), "employment_job_score": (45, 100), "revenue_income_score": (30, 65)},
        "recommended_ranges": {"vehicle": ((30, 100), (15, 29), (0, 14)), "employment_job": ((45, 100), (25, 44), (0, 24))},
    },
    {
        "case_id": "TC-13",
        "title": "Elevated Medical Claim Without Expert Hospital Certification",
        "class_label": "Class P2: Uncertified Medical Documentation",
        "loan_types": ["Medical Loan"],
        "expected_decision": "Pending",
        "criteria_summary": "Medical Score 25-58 without expert confirmation -> Pending secondary Medical Board audit.",
        "targets": {"medical_need_score": (25, 58), "revenue_income_score": (20, 60)},
        "recommended_ranges": {"medical_need": ((59, 100), (25, 58), (0, 24))},
    },
    {
        "case_id": "TC-14",
        "title": "Low Voter/Civic Participation Seeking Govt Tender Eligibility",
        "class_label": "Class P3: Low Civic Score Tender Review",
        "loan_types": ["Government Contracts / Tenders"],
        "expected_decision": "Pending",
        "criteria_summary": "Civic Voter Score 0-39 with Revenue 40-100 -> Pending EPIC & electoral compliance check.",
        "targets": {"civic_voter_score": (0, 39), "revenue_income_score": (40, 100)},
        "recommended_ranges": {"civic_voter": ((55, 100), (25, 54), (0, 24))},
    },
    {
        "case_id": "TC-15",
        "title": "Marginal Landholder + High Family Dependents (Rural Micro-Credit)",
        "class_label": "Class A10: Marginal Farmer Household",
        "loan_types": ["Bank Loan", "Government Funds / Grants", "Family Welfare / Housing Scheme"],
        "expected_decision": "Approve",
        "criteria_summary": "Land 25-59, Family Circle 60-100, Income 10-39 -> Priority Rural Micro-Finance Approval.",
        "targets": {"land_asset_score": (25, 59), "family_circle_score": (60, 100), "revenue_income_score": (10, 39)},
        "recommended_ranges": {"family_circle": ((60, 100), (35, 59), (0, 34)), "land_asset": ((25, 100), (15, 24), (0, 14))},
    },
    {
        "case_id": "TC-16",
        "title": "Moderate Collateral + Moderate Income (Partial Gold Loan Margin)",
        "class_label": "Class P4: Partial Collateral Gold Review",
        "loan_types": ["Gold Loan"],
        "expected_decision": "Pending",
        "criteria_summary": "Land/Asset 25-49 and Income 30-54 -> Pending Gold assay & LTV confirmation.",
        "targets": {"land_asset_score": (25, 49), "revenue_income_score": (30, 54)},
        "recommended_ranges": {"land_asset": ((50, 100), (25, 49), (0, 24))},
    },
    {
        "case_id": "TC-17",
        "title": "Low-Income Senior / Chronic Illness (Critical Health Priority)",
        "class_label": "Class A11: Critical Chronic Medical Need",
        "loan_types": ["Medical Loan", "Government Funds / Grants"],
        "expected_decision": "Approve",
        "criteria_summary": "Medical Score 75-100 and Low Income 0-30 -> Immediate humanitarian medical grant/loan approval.",
        "targets": {"medical_need_score": (75, 100), "revenue_income_score": (0, 30)},
        "recommended_ranges": {"medical_need": ((65, 100), (35, 64), (0, 34)), "revenue_income": ((0, 35), (36, 65), (66, 100))},
    },
    {
        "case_id": "TC-18",
        "title": "Salaried Urban Earner + Strong Composite Dossier (Fast-Track)",
        "class_label": "Class A12: Prime Salaried Borrower",
        "loan_types": ["Bank Loan", "Vehicle Loan", "Gold Loan", "Other Service"],
        "expected_decision": "Approve",
        "criteria_summary": "Income 60-100, Employment 65-100, Average Score 65-100 -> Prime low-risk instant approval.",
        "targets": {"revenue_income_score": (60, 100), "employment_job_score": (65, 100)},
        "recommended_ranges": {"revenue_income": ((55, 100), (30, 54), (0, 29)), "average_score": ((60, 100), (40, 59), (0, 39))},
    },
    {
        "case_id": "TC-19",
        "title": "Severely Deficient Overall Metadata Score (Multi-Dept Low Score)",
        "class_label": "Class R3: Incomplete / Low-Integrity Dossier",
        "loan_types": ["Bank Loan", "Gold Loan", "Vehicle Loan", "Government Contracts / Tenders", "Other Service"],
        "expected_decision": "Reject",
        "criteria_summary": "Income 0-24, Education 0-34, Asset 0-24 -> Reject until verified documentation is updated.",
        "targets": {"revenue_income_score": (0, 24), "education_score": (0, 34), "land_asset_score": (0, 24)},
        "recommended_ranges": {"average_score": ((55, 100), (35, 54), (0, 34))},
    },
    {
        "case_id": "TC-20",
        "title": "High-Value Fleet Owner Requesting Free Housing / Welfare Aid",
        "class_label": "Class R4: High-Asset Welfare Ineligibility",
        "loan_types": ["Family Welfare / Housing Scheme", "Government Funds / Grants"],
        "expected_decision": "Reject",
        "criteria_summary": "Vehicle Score 70-100 and Income 55-100 disqualifies free BPL housing/grant assistance.",
        "targets": {"vehicle_score": (70, 100), "revenue_income_score": (55, 100)},
        "recommended_ranges": {"vehicle": ((0, 40), (41, 69), (70, 100)), "revenue_income": ((0, 35), (36, 54), (55, 100))},
    },
    {
        "case_id": "TC-21",
        "title": "Active Voter + Family Welfare Household + Low Income",
        "class_label": "Class A13: Civic-Active Welfare Household",
        "loan_types": ["Family Welfare / Housing Scheme", "Government Funds / Grants"],
        "expected_decision": "Approve",
        "criteria_summary": "Civic Voter 60-100, Family Circle 60-100, Income 0-35 -> Approved for Family Welfare benefits.",
        "targets": {"civic_voter_score": (60, 100), "family_circle_score": (60, 100), "revenue_income_score": (0, 35)},
        "recommended_ranges": {"civic_voter": ((55, 100), (30, 54), (0, 29)), "family_circle": ((55, 100), (30, 54), (0, 29))},
    },
    {
        "case_id": "TC-22",
        "title": "Recent Graduate + Entry Employment Seeking Skill / Micro Loan",
        "class_label": "Class P5: Early-Career Graduate Borrower",
        "loan_types": ["Bank Loan", "Education Loan / Free Education Scheme", "Other Service"],
        "expected_decision": "Pending",
        "criteria_summary": "Education 50-75, Employment 30-54, Income 20-45 -> Pending employment stability confirmation.",
        "targets": {"education_score": (50, 75), "employment_job_score": (30, 54), "revenue_income_score": (20, 45)},
        "recommended_ranges": {"employment_job": ((55, 100), (30, 54), (0, 29))},
    },
    {
        "case_id": "TC-23",
        "title": "Established Asset Holder + Active Civic + Steady Job (Infrastructure)",
        "class_label": "Class A14: Verified Infrastructure Bidder",
        "loan_types": ["Government Contracts / Tenders", "Bank Loan", "Gold Loan"],
        "expected_decision": "Approve",
        "criteria_summary": "Land Asset 65-100, Civic 55-100, Employment 50-100 -> Approved for Infrastructure Contracts.",
        "targets": {"land_asset_score": (65, 100), "civic_voter_score": (55, 100), "employment_job_score": (50, 100)},
        "recommended_ranges": {"land_asset": ((60, 100), (35, 59), (0, 34)), "civic_voter": ((55, 100), (30, 54), (0, 29))},
    },
    {
        "case_id": "TC-24",
        "title": "Distressed Rural Farmer (Moderate Land + Acute Low Liquid Income)",
        "class_label": "Class A15: Seasonal Relief & Farm Grant",
        "loan_types": ["Government Funds / Grants", "Bank Loan", "Family Welfare / Housing Scheme"],
        "expected_decision": "Approve",
        "criteria_summary": "Land Asset 40-80 with Low Liquid Income 0-25 and Family 50-100 -> Approved for Relief Grant.",
        "targets": {"land_asset_score": (40, 80), "revenue_income_score": (0, 25), "family_circle_score": (50, 100)},
        "recommended_ranges": {"revenue_income": ((0, 30), (31, 55), (56, 100)), "land_asset": ((35, 100), (15, 34), (0, 14))},
    },
]


def _build_default_margins():
    cfg = {
        "policy_name": "XAI Knowledge Auto-Calibrated Approve / Pending / Reject Ranges (24 Test Cases)",
        "low_income_max": 10,
        "moderate_income_min": 30,
        "moderate_income_max": 50,
        "severe_medical_min": 60,
        "enable_low_income_rule": True,
        "enable_moderate_income_medical_rule": True,
        "notes": (
            "State Officer defines Approve, Pending, and Reject ranges for each department calibrated across 24 XAI Test Cases. "
            "Rule 1: High Education + Low Income (0-10) for Free Education / Schemes -> Approve. "
            "Rule 2: Moderate Income (30-50) + Expert-Certified Severe Medical (Medical >= 60) -> Approve."
        ),
        "xai_test_cases": [
            {
                "case_id": tc["case_id"],
                "title": tc["title"],
                "class_label": tc["class_label"],
                "loan_types": tc["loan_types"],
                "expected_decision": tc["expected_decision"],
                "criteria_summary": tc["criteria_summary"],
            }
            for tc in XAI_TEST_CASES
        ],
    }
    for prefix, _, app_rng, pen_rng, rej_rng in MARGIN_PREFIXES:
        cfg[f"{prefix}_approve_min"], cfg[f"{prefix}_approve_max"] = app_rng
        cfg[f"{prefix}_pending_min"], cfg[f"{prefix}_pending_max"] = pen_rng
        cfg[f"{prefix}_reject_min"], cfg[f"{prefix}_reject_max"] = rej_rng
    return cfg


DEFAULT_STATE_MARGINS = _build_default_margins()
