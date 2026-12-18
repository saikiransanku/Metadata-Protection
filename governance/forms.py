from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from .catalog import APPLICATION_CATEGORIES, DISTRICT_DEPARTMENTS, MARGIN_PREFIXES, ROLE_LABELS

User = get_user_model()


class SignupForm(forms.Form):
    first_name = forms.CharField(max_length=80, label="First name")
    last_name = forms.CharField(max_length=80, label="Last name")
    email = forms.EmailField()
    organization = forms.CharField(max_length=160, label="District / Department / Organization")
    role = forms.ChoiceField(
        choices=[(role, label) for role, label in ROLE_LABELS.items()],
        help_text="Public users are approved by District Officer (Fog). District Officers are approved by State Officer (Cloud).",
    )
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput, strip=False)
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput, strip=False)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        first = cleaned.get("password1")
        second = cleaned.get("password2")
        email = cleaned.get("email")
        if first and second and first != second:
            self.add_error("password2", "The passwords do not match.")
        if first and email:
            candidate = User(username=email, email=email)
            try:
                validate_password(first, candidate)
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned

    def create_user(self):
        email = self.cleaned_data["email"]
        return User.objects.create_user(
            username=email,
            email=email,
            password=self.cleaned_data["password1"],
            first_name=self.cleaned_data["first_name"].strip(),
            last_name=self.cleaned_data["last_name"].strip(),
        )


# --- Requirement 1: Per-Department Edge Forms ---

class RevenueDeptForm(forms.Form):
    full_name = forms.CharField(max_length=120, label="Full Name (as per Aadhaar)")
    aadhaar_number = forms.CharField(max_length=20, label="Aadhaar Card Number")
    pan_number = forms.CharField(max_length=20, label="PAN Card Number")
    age = forms.IntegerField(min_value=1, max_value=120, label="Age (Years)")
    gender = forms.ChoiceField(choices=[("Female", "Female"), ("Male", "Male"), ("Other", "Other")], label="Gender")
    phone = forms.CharField(max_length=24, label="Mobile Number")
    district = forms.CharField(max_length=80, label="District")
    mandal = forms.CharField(max_length=80, label="Mandal / Taluk")
    village_address = forms.CharField(max_length=240, label="Village / Street Address")
    land_passbook_no = forms.CharField(max_length=60, required=False, label="Land Passbook Number")
    survey_number = forms.CharField(max_length=60, required=False, label="Survey Number")
    land_extent_acres = forms.DecimalField(max_digits=8, decimal_places=2, min_value=0, initial=0, label="Land Extent (Acres)")
    land_type = forms.ChoiceField(
        choices=[("None", "No Land"), ("Agricultural Wet", "Agricultural Wet"), ("Agricultural Dry", "Agricultural Dry"), ("Residential", "Residential"), ("Commercial", "Commercial")],
        label="Land Classification",
    )
    annual_income_inr = forms.IntegerField(min_value=0, label="Annual Household Income (INR)")
    income_source = forms.CharField(max_length=120, label="Primary Income Source")
    bpl_card_status = forms.ChoiceField(
        choices=[("BPL / White Ration Card", "BPL / White Ration Card"), ("APL / Pink Card", "APL / Pink Card"), ("No Ration Card", "No Ration Card")],
        label="Ration / BPL Status",
    )


class EducationDeptForm(forms.Form):
    highest_qualification = forms.CharField(max_length=120, label="Highest Education Qualification")
    institution_name = forms.CharField(max_length=160, label="School / College / University Name")
    graduation_year = forms.IntegerField(min_value=1950, max_value=2035, label="Completion / Current Year")
    education_percentage = forms.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100, label="Academic Percentage / Score (%)")
    job_status = forms.ChoiceField(
        choices=[
            ("Student", "Student"),
            ("Unemployed", "Unemployed"),
            ("Daily Wage / Farmer", "Daily Wage / Farmer"),
            ("Self-Employed / Business", "Self-Employed / Business"),
            ("Private Salaried", "Private Salaried"),
            ("Government Employee", "Government Employee"),
        ],
        label="Employment / Job Status",
    )
    employer_or_occupation = forms.CharField(max_length=160, required=False, label="Employer / Business / Occupation Details")
    monthly_salary_inr = forms.IntegerField(min_value=0, required=False, initial=0, label="Monthly Job Salary / Earnings (INR)")


class TransportDeptForm(forms.Form):
    vehicle_count = forms.IntegerField(min_value=0, initial=0, label="Number of Vehicles Owned")
    vehicle_type = forms.CharField(max_length=120, required=False, label="Vehicle Type(s) (Two-Wheeler / Car / Tractor)")
    vehicle_registration_no = forms.CharField(max_length=120, required=False, label="Vehicle Registration Number(s)")
    vehicle_model = forms.CharField(max_length=120, required=False, label="Vehicle Make & Model")
    vehicle_estimated_value_inr = forms.IntegerField(min_value=0, required=False, initial=0, label="Estimated Vehicle Value (INR)")


class FamilyWelfareDeptForm(forms.Form):
    family_size = forms.IntegerField(min_value=1, max_value=40, label="Total Family Members")
    dependents_count = forms.IntegerField(min_value=0, max_value=30, label="Number of Dependents")
    family_members_details = forms.CharField(
        label="Family Members Details (Names, Relations, Ages, Occupations)",
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    family_circle_details = forms.CharField(
        label="Family Circle Details (Extended Relatives, Guardians, Social Support)",
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class MedicalDeptForm(forms.Form):
    blood_group = forms.ChoiceField(
        choices=[("O+", "O+"), ("O-", "O-"), ("A+", "A+"), ("A-", "A-"), ("B+", "B+"), ("B-", "B-"), ("AB+", "AB+"), ("AB-", "AB-")],
        label="Blood Group",
    )
    medical_conditions = forms.CharField(
        label="Medical Details (Chronic / Severe Illnesses, Ongoing Treatments)",
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    medical_expert_certified = forms.BooleanField(
        required=False,
        label="Severe Medical Issue Certified by Medical Expert / Doctor",
    )
    annual_medical_expenditure_inr = forms.IntegerField(
        min_value=0, initial=0, label="Annual Medical Expenditure (INR)"
    )
    hospital_clinic_details = forms.CharField(
        max_length=200, required=False, label="Hospital / Medical Expert Reference"
    )


class ElectionDeptForm(forms.Form):
    voter_id_number = forms.CharField(max_length=40, label="Voter ID (EPIC) Number")
    constituency = forms.CharField(max_length=120, label="Assembly / Parliamentary Constituency")
    elections_voted_count = forms.IntegerField(min_value=0, initial=0, label="Number of Elections Voted In")
    last_election_year = forms.IntegerField(min_value=1952, max_value=2030, required=False, label="Last Election Voted Year")
    voting_participation_notes = forms.CharField(
        required=False,
        label="Voting Participation & Civic Record Notes",
        widget=forms.Textarea(attrs={"rows": 2}),
    )


DEPARTMENT_FORM_CLASSES = {
    "revenue": RevenueDeptForm,
    "education": EducationDeptForm,
    "transport": TransportDeptForm,
    "family_welfare": FamilyWelfareDeptForm,
    "medical": MedicalDeptForm,
    "election": ElectionDeptForm,
}


class ApplicationSubmitForm(forms.Form):
    application_category = forms.ChoiceField(
        choices=[],
        label="Eligible Loan / Scheme / Fund / Contract Type",
    )
    scheme_or_purpose = forms.CharField(
        max_length=200,
        label="Specific Scheme, Loan, Fund, or Contract Name",
        help_text="Example: Emergency Medical Loan, Free Education Scholarship, Vehicle Loan, Gold Loan",
    )
    requested_amount_inr = forms.IntegerField(min_value=0, required=False, initial=0, label="Requested Amount / Coverage (INR)")
    target_district_officer_id = forms.ChoiceField(
        required=False,
        label="Target District Officer (Fog Layer)",
    )
    supporting_notes = forms.CharField(
        required=False,
        label="Applicant Justification / Additional Details",
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, district_officers=None, eligible_categories=None, **kwargs):
        super().__init__(*args, **kwargs)
        allowed = eligible_categories if eligible_categories is not None else APPLICATION_CATEGORIES
        self.fields["application_category"].choices = [(c, c) for c in allowed]
        choices = [("", "-- Assign Automatically / Any District Officer --")] + [
            (u["id"], u["display"]) for u in (district_officers or [])
        ]
        self.fields["target_district_officer_id"].choices = choices


class EdgeEditRequestForm(forms.Form):
    department_key = forms.ChoiceField(
        choices=[(d["key"], d["name"]) for d in DISTRICT_DEPARTMENTS],
        label="Department to Edit",
    )
    reason = forms.CharField(
        label="Edit Request Reason (Requires Fog & Cloud Approval)",
        widget=forms.Textarea(attrs={"rows": 3}),
    )


def make_department_edit_form(dept_key, data=None, initial=None):
    form_cls = DEPARTMENT_FORM_CLASSES.get(dept_key)
    if not form_cls:
        return None
    form = form_cls(data=data, initial=initial, prefix=f"edit_{dept_key}")
    for field in form.fields.values():
        field.required = False
    return form


class DistrictDepartmentVerifyForm(forms.Form):
    def __init__(self, *args, existing_verifications=None, **kwargs):
        super().__init__(*args, **kwargs)
        existing_verifications = existing_verifications or {}
        for dept in DISTRICT_DEPARTMENTS:
            key = dept["key"]
            cur = existing_verifications.get(key, {})
            self.fields[f"{key}_status"] = forms.ChoiceField(
                label=f"{dept['name']} Status",
                choices=[("Approved", "Approved"), ("Needs Clarification", "Needs Clarification"), ("Flagged", "Flagged")],
                initial=cur.get("status", "Approved"),
            )
            self.fields[f"{key}_notes"] = forms.CharField(
                label=f"{dept['name']} Officer Notes",
                required=False,
                initial=cur.get("notes", ""),
                widget=forms.Textarea(attrs={"rows": 2, "placeholder": dept["scope"]}),
            )


class StateMarginsForm(forms.Form):
    policy_name = forms.CharField(max_length=140, label="Policy Margin Configuration Name")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for prefix, label, _, _, _ in MARGIN_PREFIXES:
            self.fields[f"{prefix}_approve_min"] = forms.IntegerField(min_value=0, max_value=100, label=f"{label} - Approve Min")
            self.fields[f"{prefix}_approve_max"] = forms.IntegerField(min_value=0, max_value=100, label=f"{label} - Approve Max")
            self.fields[f"{prefix}_pending_min"] = forms.IntegerField(min_value=0, max_value=100, label=f"{label} - Pending Min")
            self.fields[f"{prefix}_pending_max"] = forms.IntegerField(min_value=0, max_value=100, label=f"{label} - Pending Max")
            self.fields[f"{prefix}_reject_min"] = forms.IntegerField(min_value=0, max_value=100, label=f"{label} - Reject Min")
            self.fields[f"{prefix}_reject_max"] = forms.IntegerField(min_value=0, max_value=100, label=f"{label} - Reject Max")

        self.fields["enable_low_income_rule"] = forms.BooleanField(
            required=False,
            label="Enable Low Income Support Rule (Income 0-10 for Free Education / Schemes -> Approve)",
        )
        self.fields["low_income_max"] = forms.IntegerField(min_value=0, max_value=100, label="Low Income Upper Margin (Default: 10)")
        self.fields["enable_moderate_income_medical_rule"] = forms.BooleanField(
            required=False,
            label="Enable Moderate Income + Severe Medical Exception Rule (Income 30-50 + Expert Medical -> Approve)",
        )
        self.fields["moderate_income_min"] = forms.IntegerField(min_value=0, max_value=100, label="Moderate Income Min Margin (Default: 30)")
        self.fields["moderate_income_max"] = forms.IntegerField(min_value=0, max_value=100, label="Moderate Income Max Margin (Default: 50)")
        self.fields["severe_medical_min"] = forms.IntegerField(min_value=0, max_value=100, label="Severe Medical Min Score (Default: 60)")
        self.fields["notes"] = forms.CharField(required=False, label="State Policy Margin Notes", widget=forms.Textarea(attrs={"rows": 2}))


class StateDecisionForm(forms.Form):
    decision = forms.ChoiceField(
        choices=[
            ("Approve", "Approve & Anchor to Blockchain"),
            ("Pending", "Mark Pending / Hold for Review"),
            ("Reject", "Reject & Anchor to Blockchain"),
        ],
        label="Update / Override Decision",
    )
    notes = forms.CharField(
        label="State Officer Decision Remarks",
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class CloudSearchForm(forms.Form):
    query = forms.CharField(required=False, label="Search (ID, Name, Aadhaar, PAN, District, Purpose)")
    category = forms.ChoiceField(
        required=False,
        choices=[("", "All Loan / Scheme Types")] + [(c, c) for c in APPLICATION_CATEGORIES],
        label="Loan / Scheme Type",
    )
    status = forms.ChoiceField(
        required=False,
        choices=[
            ("", "All Statuses"),
            ("Pending District Verification", "Pending District Verification"),
            ("Report Sent to Public & Cloud", "Report Sent to Public & Cloud"),
            ("Approved by State Officer", "Approved by State Officer"),
            ("Pending at State Officer", "Pending at State Officer"),
            ("Rejected by State Officer", "Rejected by State Officer"),
            ("Edit Approved", "Edit Approved"),
        ],
        label="Status",
    )
    min_score = forms.IntegerField(required=False, min_value=0, max_value=100, label="Min Avg Score")
    max_score = forms.IntegerField(required=False, min_value=0, max_value=100, label="Max Avg Score")
    has_pending_edit = forms.BooleanField(required=False, label="Has Pending Edit Request")


class BenchmarkForm(forms.Form):
    benchmark_input = forms.CharField(
        label="Benchmark input",
        max_length=65536,
        help_text="Both implementations are measured against this exact text. No sample data is inserted.",
        widget=forms.Textarea(attrs={"rows": 7, "placeholder": "Paste the text you want to benchmark."}),
    )
    notes = forms.CharField(
        label="Run notes",
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
