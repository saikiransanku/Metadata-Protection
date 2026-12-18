import io
import json
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory, TestCase, override_settings
from pypdf import PdfReader

from governance import repository
from governance.catalog import DISTRICT_DEPARTMENTS, ROLE_LABELS, XAI_TEST_CASES
from governance.models import Profile
from governance.services.operations import (
    batch_process_applications,
    get_citizen_eligibility,
    ratify_state_officer_decision,
    review_citizen_department,
    review_edit_request_cloud,
    review_edit_request_fog,
    submit_department_details,
    submit_edge_edit_request,
    submit_public_application,
    verify_district_and_generate_report,
)
from governance.services.xai import evaluate_margins_and_cloud_xai
from django.http import Http404
from governance.views import (
    application_detail,
    apply_service,
    benchmark_run,
    benchmarks,
    citizen_department_submit,
    citizen_dossier,
    cloud_batch_process,
    cloud_delete_application,
    cloud_export_csv,
    cloud_manage_user,
    dashboard,
    download_citizen_report_pdf,
    download_department_report_pdf,
    download_report_pdf,
    files,
    fog_department_reviews,
    fog_manage_user,
    fog_users,
    state_margins,
    team,
    transactions,
    visible_transaction_records,
)

User = get_user_model()


def _add_messages(request):
    setattr(request, "session", "session")
    setattr(request, "_messages", FallbackStorage(request))
    return request


def _sample_dept_payloads(annual_income=45000, medical_certified=False, medical_spend=3000, medical_cond="None"):
    return {
        "revenue": {
            "full_name": "Ananya Rao",
            "aadhaar_number": "4512-9801-3342",
            "pan_number": "ABCPA1234K",
            "age": 21,
            "gender": "Female",
            "phone": "9876543210",
            "district": "Rangareddy",
            "mandal": "Chevella",
            "village_address": "Aloor Gram Panchayat",
            "land_passbook_no": "PB-RR-9012",
            "survey_number": "114/A",
            "land_extent_acres": 0.5,
            "land_type": "Agricultural Dry",
            "annual_income_inr": annual_income,
            "income_source": "Agriculture",
            "bpl_card_status": "BPL / White Ration Card",
        },
        "education": {
            "highest_qualification": "B.Tech Pursuing",
            "institution_name": "State Engineering College",
            "graduation_year": 2027,
            "education_percentage": 88.5,
            "job_status": "Student",
            "employer_or_occupation": "Student",
            "monthly_salary_inr": 0,
        },
        "transport": {
            "vehicle_count": 1,
            "vehicle_type": "Two-Wheeler",
            "vehicle_registration_no": "TS07AB1234",
            "vehicle_model": "Hero Splendor",
            "vehicle_estimated_value_inr": 55000,
        },
        "family_welfare": {
            "family_size": 4,
            "dependents_count": 3,
            "family_members_details": "Father, Mother, Younger Brother",
            "family_circle_details": "Maternal Uncle support network",
        },
        "medical": {
            "blood_group": "O+",
            "medical_conditions": medical_cond,
            "medical_expert_certified": medical_certified,
            "annual_medical_expenditure_inr": medical_spend,
            "hospital_clinic_details": "PHC Chevella",
        },
        "election": {
            "voter_id_number": "TSV1928374",
            "constituency": "Chevella",
            "elections_voted_count": 2,
            "last_election_year": 2024,
            "voting_participation_notes": "Voted in Assembly and Parliament elections",
        },
    }


class ComprehensiveGovernanceTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.override = override_settings(GOVERNANCE_DATA_DIR=self.temp_dir.name)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.addCleanup(self.temp_dir.cleanup)
        self.factory = RequestFactory()

        self.public_user = User.objects.create_user(
            username="citizen@public.in",
            email="citizen@public.in",
            password="PublicPass123!",
            first_name="Ananya",
            last_name="Rao",
        )
        Profile.objects.create(user=self.public_user, role="public", organization="Citizen", approved=True)

        self.district_user = User.objects.create_user(
            username="officer@district.gov.in",
            email="officer@district.gov.in",
            password="DistrictPass123!",
            first_name="District",
            last_name="Officer",
        )
        Profile.objects.create(user=self.district_user, role="district_officer", organization="District Collectorate", approved=True)

        self.state_user = User.objects.create_user(
            username="state@state.gov.in",
            email="state@state.gov.in",
            password="StatePass123!",
            first_name="State",
            last_name="Officer",
        )
        Profile.objects.create(user=self.state_user, role="state_officer", organization="State Secretariat", approved=True)

    def test_1_and_2_per_department_submission_and_fog_loan_eligibility_gating(self):
        depts = _sample_dept_payloads(medical_certified=True, medical_spend=180000, medical_cond="Severe cardiac surgery")
        # Citizen submits ONLY Medical details
        submit_department_details(self.public_user, "medical", depts["medical"])
        elig = get_citizen_eligibility(self.public_user.pk)
        self.assertEqual(elig["dept_statuses"]["medical"]["status"], "Pending Fog Approval")
        # Not yet eligible for Medical Loan before Fog approval!
        self.assertNotIn("Medical Loan", elig["eligible_categories"])
        with self.assertRaises(ValueError):
            submit_public_application(
                self.public_user,
                None,
                {"application_category": "Medical Loan", "scheme_or_purpose": "Cardiac Surgery Loan", "requested_amount_inr": 100000},
            )

        # District Officer (Fog) approves Medical Department -> Medical Loan becomes eligible, Vehicle Loan still locked!
        review_citizen_department(self.district_user, self.public_user.pk, "medical", "Approve", "Hospital records verified")
        elig = get_citizen_eligibility(self.public_user.pk)
        self.assertIn("Medical Loan", elig["eligible_categories"])
        self.assertNotIn("Vehicle Loan", elig["eligible_categories"])

        # Now Medical Loan submission succeeds!
        app = submit_public_application(
            self.public_user,
            None,
            {"application_category": "Medical Loan", "scheme_or_purpose": "Cardiac Surgery Loan", "requested_amount_inr": 100000},
            target_district_officer_id=self.district_user.pk,
        )
        self.assertEqual(app["application_category"], "Medical Loan")

    @patch("governance.services.xai.requests.post")
    def test_3_4_5_7_five_page_pdf_standalone_xai_ranges_and_two_tier_edits(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline deterministic XAI")

        depts = _sample_dept_payloads(annual_income=42000)
        for d_key, d_data in depts.items():
            submit_department_details(self.public_user, d_key, d_data)
            review_citizen_department(self.district_user, self.public_user.pk, d_key, "Approve", "Verified")

        app = submit_public_application(
            self.public_user,
            None,
            {
                "application_category": "Education Loan / Free Education Scheme",
                "scheme_or_purpose": "Free Education Engineering Scholarship",
                "requested_amount_inr": 75000,
            },
            target_district_officer_id=self.district_user.pk,
        )
        app_id = app["application_id"]

        dept_verifications = {
            d["key"]: {"name": d["name"], "status": "Approved", "notes": f"{d['name']} verified."}
            for d in DISTRICT_DEPARTMENTS
        }
        updated_app = verify_district_and_generate_report(self.district_user, app_id, dept_verifications)
        rep1 = updated_app["latest_report"]

        # Fog evaluation forwards scoring to Cloud, while Citizen Overall PDF is strictly 5 pages
        # and Loan Decision PDF is NOT available until State Officer approves or rejects the loan.
        req_blocked = self.factory.get(f"/applications/{app_id}/report/1/")
        req_blocked.user = self.public_user
        _add_messages(req_blocked)
        with self.assertRaises(Http404):
            download_report_pdf(req_blocked, app_id, 1)

        cp_profile = repository.get_citizen_profile(self.public_user.pk)
        cit_rev = cp_profile["latest_report"]["revision"]
        req_cit = self.factory.get(f"/citizen/{self.public_user.pk}/report/{cit_rev}/")
        req_cit.user = self.public_user
        _add_messages(req_cit)
        resp = download_citizen_report_pdf(req_cit, str(self.public_user.pk), cit_rev)
        self.assertEqual(resp.status_code, 200)
        pdf_bytes = b"".join(resp.streaming_content)
        reader = PdfReader(io.BytesIO(pdf_bytes))
        self.assertEqual(len(reader.pages), 5)

        # Verify Standalone XAI decision exists irrespective of State ranges
        self.assertIn(rep1["standalone_xai_decision"], ("Approve", "Pending", "Reject"))
        margins = repository.get_state_margins()
        # Even if State Officer sets impossible Approve range (99-100), Standalone XAI stays Approve!
        margins["education_approve_min"] = 99
        margins["education_pending_min"] = 95
        margins["education_pending_max"] = 98
        margins["education_reject_min"] = 0
        margins["education_reject_max"] = 94
        margins["enable_low_income_rule"] = False
        cloud_eval = evaluate_margins_and_cloud_xai(updated_app, rep1, margins)
        self.assertEqual(cloud_eval["standalone_xai_decision"], "Approve")
        self.assertEqual(cloud_eval["margin_based_decision"], "Reject")

        # Requirement 7: Two-Tier Edit Request must be approved by BOTH Fog and Cloud
        edit_req = submit_edge_edit_request(
            self.public_user,
            app_id,
            "education",
            {"education_percentage": 94.0},
            "Updated semester score to 94%",
        )
        self.assertEqual(edit_req["status"], "Pending Fog Edit Approval")
        # Cloud cannot approve before Fog
        with self.assertRaises(ValueError):
            review_edit_request_cloud(self.state_user, edit_req["edit_id"], "Approve", "Premature")

        fog_edit = review_edit_request_fog(self.district_user, edit_req["edit_id"], "Approve", "Marksheet verified")
        self.assertEqual(fog_edit["status"], "Pending Cloud Edit Approval")

        cloud_edit = review_edit_request_cloud(self.state_user, edit_req["edit_id"], "Approve", "Cloud approved edit")
        self.assertEqual(cloud_edit["status"], "Approved by Fog & Cloud")
        self.assertEqual(repository.get_application(app_id)["citizen_dossier"]["education_percentage"], 94.0)

        # Regenerate Fog evaluation Rev #2 and verify Cloud follows XAI decision -> Loan Approved XAI Report PDF + Blockchain anchor
        verify_district_and_generate_report(self.district_user, app_id, dept_verifications)
        ratified = ratify_state_officer_decision(
            self.state_user, app_id, decision="Pending", notes="Following XAI verdict", follow_xai=True
        )
        self.assertTrue(ratified["followed_xai"])
        self.assertEqual(ratified["status"], "Approved by State Officer")
        self.assertTrue(ratified["chain_tx_hash"].startswith("0x"))
        self.assertIsNotNone(ratified.get("loan_decision_report"))
        self.assertEqual(ratified["loan_decision_report"]["kind"], "loan_approved")

        req_loan = self.factory.get(f"/applications/{app_id}/report/1/")
        req_loan.user = self.public_user
        _add_messages(req_loan)
        resp_loan = download_report_pdf(req_loan, app_id, 1)
        self.assertEqual(resp_loan.status_code, 200)
        loan_reader = PdfReader(io.BytesIO(b"".join(resp_loan.streaming_content)))
        self.assertEqual(len(loan_reader.pages), 3)
        loan_text = "\n".join((p.extract_text() or "") for p in loan_reader.pages)
        self.assertIn("LOAN APPROVED XAI REPORT", loan_text)

    @patch("governance.services.xai.requests.post")
    def test_6_cloud_search_batch_loans_and_csv_export(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline")

        depts = _sample_dept_payloads(annual_income=280000, medical_certified=True, medical_spend=200000, medical_cond="Severe surgery")
        for d_key, d_data in depts.items():
            submit_department_details(self.public_user, d_key, d_data)
            review_citizen_department(self.district_user, self.public_user.pk, d_key, "Approve", "Verified")

        app1 = submit_public_application(self.public_user, None, {"application_category": "Bank Loan", "scheme_or_purpose": "Crop Loan", "requested_amount_inr": 50000})
        app2 = submit_public_application(self.public_user, None, {"application_category": "Medical Loan", "scheme_or_purpose": "Heart Surgery Loan", "requested_amount_inr": 150000})

        dept_verifications = {d["key"]: {"name": d["name"], "status": "Approved", "notes": "OK"} for d in DISTRICT_DEPARTMENTS}
        verify_district_and_generate_report(self.district_user, app1["application_id"], dept_verifications)
        verify_district_and_generate_report(self.district_user, app2["application_id"], dept_verifications)

        # Search by category
        found = repository.search_applications(query="Heart", category="Medical Loan")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["application_id"], app2["application_id"])

        # Batch process multiple loans
        processed, skipped = batch_process_applications(
            self.state_user, [app1["application_id"], app2["application_id"]], "Approve", "Batch loan approval"
        )
        self.assertEqual(len(processed), 2)
        self.assertEqual(len(skipped), 0)

        # CSV export
        req = self.factory.get("/state/export/?category=Medical+Loan")
        req.user = self.state_user
        _add_messages(req)
        csv_resp = cloud_export_csv(req)
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn(app2["application_id"], csv_resp.content.decode("utf-8"))

    def test_8_and_9_role_approvals_and_removals(self):
        # 8. Cloud approves & removes Fog user
        fog_u = User.objects.create_user(username="newfog@gov.in", email="newfog@gov.in", password="Password123!")
        fog_p = Profile.objects.create(user=fog_u, role="district_officer", approved=False)

        req = self.factory.post(f"/team/{fog_p.pk}/approve/")
        req.user = self.state_user
        _add_messages(req)
        cloud_manage_user(req, fog_p.pk, "approve")
        fog_p.refresh_from_db()
        self.assertTrue(fog_p.approved)

        req = self.factory.post(f"/team/{fog_p.pk}/remove/")
        req.user = self.state_user
        _add_messages(req)
        cloud_manage_user(req, fog_p.pk, "remove")
        self.assertFalse(Profile.objects.filter(pk=fog_p.pk).exists())

        # 9. Fog approves & removes Edge user
        edge_u = User.objects.create_user(username="newedge@public.in", email="newedge@public.in", password="Password123!")
        edge_p = Profile.objects.create(user=edge_u, role="public", approved=False)

        req = self.factory.post(f"/fog/users/{edge_p.pk}/approve/")
        req.user = self.district_user
        _add_messages(req)
        fog_manage_user(req, edge_p.pk, "approve")
        edge_p.refresh_from_db()
        self.assertTrue(edge_p.approved)

        req = self.factory.post(f"/fog/users/{edge_p.pk}/remove/")
        req.user = self.district_user
        _add_messages(req)
        fog_manage_user(req, edge_p.pk, "remove")
        self.assertFalse(Profile.objects.filter(pk=edge_p.pk).exists())

    def test_10_all_pages_and_benchmark_preserved(self):
        self.assertEqual(set(ROLE_LABELS.keys()), {"public", "district_officer", "state_officer"})
        for u in (self.public_user, self.district_user, self.state_user):
            for view_fn, path in [(dashboard, "/"), (files, "/files/")]:
                req = self.factory.get(path)
                req.user = u
                _add_messages(req)
                self.assertEqual(view_fn(req).status_code, 200)

        # Edge must NOT access /transactions/ (403); Fog & Cloud can (200)
        req_edge_tx = self.factory.get("/transactions/")
        req_edge_tx.user = self.public_user
        _add_messages(req_edge_tx)
        self.assertEqual(transactions(req_edge_tx).status_code, 403)
        for u in (self.district_user, self.state_user):
            req = self.factory.get("/transactions/")
            req.user = u
            _add_messages(req)
            self.assertEqual(transactions(req).status_code, 200)

        # Public pages
        for view_fn, path in [(citizen_dossier, "/citizen/dossier/"), (apply_service, "/citizen/apply/")]:
            req = self.factory.get(path)
            req.user = self.public_user
            _add_messages(req)
            self.assertEqual(view_fn(req).status_code, 200)
        req = self.factory.get("/citizen/dossier/medical/")
        req.user = self.public_user
        _add_messages(req)
        self.assertEqual(citizen_department_submit(req, "medical").status_code, 200)

        # Fog pages
        for view_fn, path in [(fog_department_reviews, "/fog/departments/"), (fog_users, "/fog/users/")]:
            req = self.factory.get(path)
            req.user = self.district_user
            _add_messages(req)
            self.assertEqual(view_fn(req).status_code, 200)

        # Cloud pages & benchmark
        for view_fn, path in [(state_margins, "/state/margins/"), (benchmarks, "/benchmarks/"), (benchmark_run, "/benchmarks/run/"), (team, "/team/")]:
            req = self.factory.get(path)
            req.user = self.state_user
            _add_messages(req)
            self.assertEqual(view_fn(req).status_code, 200)

        req = self.factory.post("/benchmarks/run/", data={"benchmark_input": "ChaCha20 vs Trivium PQC payload", "notes": "Preserved"})
        req.user = self.state_user
        _add_messages(req)
        self.assertEqual(benchmark_run(req).status_code, 200)
        self.assertEqual(len(repository.all_benchmarks()), 1)

    @patch("governance.services.xai.requests.post")
    def test_11_pinata_transaction_scoping_and_fog_approved_pdf_only(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline")

        depts = _sample_dept_payloads(annual_income=42000)
        for d_key, d_data in depts.items():
            submit_department_details(self.public_user, d_key, d_data)
            review_citizen_department(self.district_user, self.public_user.pk, d_key, "Approve", "Verified")

        app = submit_public_application(
            self.public_user,
            None,
            {"application_category": "Bank Loan", "scheme_or_purpose": "Agri Loan", "requested_amount_inr": 50000},
        )
        app_id = app["application_id"]

        # 1. Pinata Transaction visibility rules:
        # Edge sees ZERO transactions
        self.assertEqual(visible_transaction_records(self.public_user), [])
        # Fog sees ALL Edge ('public') transactions
        fog_txs = visible_transaction_records(self.district_user)
        self.assertGreater(len(fog_txs), 0)
        self.assertTrue(all(r["role"] == "public" for r in fog_txs))
        # Cloud sees ALL Fog ('district_officer') transactions
        cloud_txs = visible_transaction_records(self.state_user)
        self.assertGreater(len(cloud_txs), 0)
        self.assertTrue(all(r["role"] == "district_officer" for r in cloud_txs))

        # 2. Loan PDF NOT generated when held by Fog or before Cloud decides
        dept_flagged = {d["key"]: {"name": d["name"], "status": "Approved", "notes": "OK"} for d in DISTRICT_DEPARTMENTS}
        dept_flagged["medical"]["status"] = "Flagged"
        held = verify_district_and_generate_report(self.district_user, app_id, dept_flagged)
        self.assertFalse(held["report_visible"])
        self.assertIsNone(held["latest_report"])
        req_dl = self.factory.get(f"/applications/{app_id}/report/1/")
        req_dl.user = self.public_user
        _add_messages(req_dl)
        with self.assertRaises(Http404):
            download_report_pdf(req_dl, app_id, 1)

        # Even after Fog forwards evaluation to Cloud, no premature Loan PDF is generated yet
        dept_ok = {d["key"]: {"name": d["name"], "status": "Approved", "notes": "OK"} for d in DISTRICT_DEPARTMENTS}
        forwarded = verify_district_and_generate_report(self.district_user, app_id, dept_ok)
        self.assertTrue(forwarded["fog_approved"])
        self.assertFalse(forwarded["report_visible"])
        with self.assertRaises(Http404):
            download_report_pdf(req_dl, app_id, 1)

        # Once Cloud Rejects the loan -> Loan Rejected XAI Report IS generated & downloadable
        rejected_loan = ratify_state_officer_decision(
            self.state_user, app_id, decision="Reject", notes="Collateral insufficient for loan.", follow_xai=False
        )
        self.assertTrue(rejected_loan["report_visible"])
        self.assertEqual(rejected_loan["loan_decision_report"]["kind"], "loan_rejected")
        resp_rej = download_report_pdf(req_dl, app_id, 1)
        self.assertEqual(resp_rej.status_code, 200)
        rej_text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(b"".join(resp_rej.streaming_content))).pages)
        self.assertIn("LOAN REJECTED XAI REPORT", rej_text)

    @patch("governance.services.xai.requests.post")
    def test_12_department_3page_and_overall_5page_pdfs_with_rejection_reason(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline")

        depts = _sample_dept_payloads(annual_income=42000)
        for d_key, d_data in depts.items():
            submit_department_details(self.public_user, d_key, d_data)

        # Approve Revenue department -> generates 3-page Revenue PDF & updates 5-page Overall PDF
        cp_rev = review_citizen_department(self.district_user, self.public_user.pk, "revenue", "Approve", "Passbook OK")
        self.assertTrue(cp_rev["report_visible"])
        rev_rep = cp_rev["departments"]["revenue"]["latest_report"]
        self.assertIsNotNone(rev_rep)

        req_dept_ok = self.factory.get(f"/citizen/{self.public_user.pk}/dept/revenue/report/{rev_rep['revision']}/")
        req_dept_ok.user = self.public_user
        _add_messages(req_dept_ok)
        resp_dept_ok = download_department_report_pdf(req_dept_ok, str(self.public_user.pk), "revenue", rev_rep["revision"])
        self.assertEqual(resp_dept_ok.status_code, 200)
        rev_reader = PdfReader(io.BytesIO(b"".join(resp_dept_ok.streaming_content)))
        self.assertEqual(len(rev_reader.pages), 3)

        # Reject Medical department with explicit reason -> 3-page Medical PDF + 5-page Overall PDF both explain WHY
        rejection_reason = "Hospital invoice date mismatch with medical claim records"
        cp_rej = review_citizen_department(self.district_user, self.public_user.pk, "medical", "Reject", rejection_reason)
        med_rep = cp_rej["departments"]["medical"]["latest_report"]
        self.assertIsNotNone(med_rep)

        req_dept_rej = self.factory.get(f"/citizen/{self.public_user.pk}/dept/medical/report/{med_rep['revision']}/")
        req_dept_rej.user = self.public_user
        _add_messages(req_dept_rej)
        resp_dept_rej = download_department_report_pdf(req_dept_rej, str(self.public_user.pk), "medical", med_rep["revision"])
        self.assertEqual(resp_dept_rej.status_code, 200)
        med_reader = PdfReader(io.BytesIO(b"".join(resp_dept_rej.streaming_content)))
        self.assertEqual(len(med_reader.pages), 3)
        med_text = "\n".join((p.extract_text() or "") for p in med_reader.pages)
        self.assertIn("WHY THIS DEPARTMENT WAS REJECTED", med_text)
        self.assertIn(rejection_reason, med_text)

        # Overall Edge-User PDF is strictly 5 pages and explains why Medical was rejected
        overall_rev = cp_rej["latest_report"]["revision"]
        req_cit_dl = self.factory.get(f"/citizen/{self.public_user.pk}/report/{overall_rev}/")
        req_cit_dl.user = self.public_user
        _add_messages(req_cit_dl)
        dl_resp = download_citizen_report_pdf(req_cit_dl, str(self.public_user.pk), overall_rev)
        self.assertEqual(dl_resp.status_code, 200)
        cit_reader = PdfReader(io.BytesIO(b"".join(dl_resp.streaming_content)))
        self.assertEqual(len(cit_reader.pages), 5)
        cit_text = "\n".join((p.extract_text() or "") for p in cit_reader.pages)
        self.assertIn("REJECTED DEPARTMENTS", cit_text)
        self.assertIn(rejection_reason, cit_text)

        # Check /files/ lists 3-Page Dept PDFs and 5-Page Overall PDF cleanly
        req_files = self.factory.get("/files/")
        req_files.user = self.public_user
        _add_messages(req_files)
        resp_files = files(req_files)
        self.assertEqual(resp_files.status_code, 200)
        files_html = resp_files.content.decode("utf-8")
        self.assertIn("Download Overall PDF", files_html)
        self.assertIn("Download Department PDF", files_html)

    @patch("governance.services.xai.requests.post")
    def test_13_edge_edit_request_uses_department_specific_fields_only(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline")

        depts = _sample_dept_payloads()
        for d_key, d_data in depts.items():
            submit_department_details(self.public_user, d_key, d_data)
            review_citizen_department(self.district_user, self.public_user.pk, d_key, "Approve", "OK")

        app = submit_public_application(
            self.public_user,
            None,
            {"application_category": "Medical Loan", "scheme_or_purpose": "Hospitalization", "requested_amount_inr": 90000},
        )
        app_id = app["application_id"]

        # GET shows per-department editable field groups
        req_get = self.factory.get(f"/applications/{app_id}/")
        req_get.user = self.public_user
        _add_messages(req_get)
        resp_get = application_detail(req_get, app_id)
        html = resp_get.content.decode("utf-8")
        for d in DISTRICT_DEPARTMENTS:
            self.assertIn(f'data-dept-key="{d["key"]}"', html)

        # POST editing Health & Medical Department only captures medical fields
        req_post = self.factory.post(
            f"/applications/{app_id}/",
            data={
                "action": "submit_update",
                "department_key": "medical",
                "reason": "Updated medical expert diagnosis and expenditure",
                "edit_medical-blood_group": "O+",
                "edit_medical-medical_conditions": "Severe cardiac valve replacement",
                "edit_medical-medical_expert_certified": "on",
                "edit_medical-annual_medical_expenditure_inr": "250000",
                "edit_medical-hospital_clinic_details": "NIMS Cardiology",
            },
        )
        req_post.user = self.public_user
        _add_messages(req_post)
        resp_post = application_detail(req_post, app_id)
        self.assertEqual(resp_post.status_code, 302)

        edits = repository.edit_requests_for_application(app_id)
        self.assertEqual(len(edits), 1)
        self.assertEqual(edits[0]["department_key"], "medical")
        self.assertIn("medical_conditions", edits[0]["updated_fields"])
        self.assertNotIn("annual_income_inr", edits[0]["updated_fields"])
        self.assertNotIn("vehicle_count", edits[0]["updated_fields"])

    @patch("governance.services.xai.requests.post")
    def test_14_cloud_delete_removes_from_fog_and_notifies_edge_user(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline")

        depts = _sample_dept_payloads()
        for d_key, d_data in depts.items():
            submit_department_details(self.public_user, d_key, d_data)
            review_citizen_department(self.district_user, self.public_user.pk, d_key, "Approve", "OK")

        app = submit_public_application(
            self.public_user,
            None,
            {"application_category": "Bank Loan", "scheme_or_purpose": "Business Loan", "requested_amount_inr": 60000},
            target_district_officer_id=self.district_user.pk,
        )
        app_id = app["application_id"]
        submit_edge_edit_request(self.public_user, app_id, "revenue", {"annual_income_inr": 52000}, "Update income")
        self.assertEqual(len(repository.edit_requests_for_fog()), 1)

        # Cloud deletes the application
        req_del = self.factory.post(f"/applications/{app_id}/delete/", data={"delete_reason": "Duplicate submission"})
        req_del.user = self.state_user
        _add_messages(req_del)
        resp_del = cloud_delete_application(req_del, app_id)
        self.assertEqual(resp_del.status_code, 302)

        # 1. Removed completely from Fog queues and Cloud active queues
        self.assertFalse(any(a["application_id"] == app_id for a in repository.applications_for_district_officer(self.district_user.pk)))
        self.assertFalse(any(a["application_id"] == app_id for a in repository.all_applications()))
        self.assertEqual(len(repository.edit_requests_for_fog()), 0)

        # Fog officer cannot access deleted application detail (Http404)
        req_fog = self.factory.get(f"/applications/{app_id}/")
        req_fog.user = self.district_user
        _add_messages(req_fog)
        with self.assertRaises(Http404):
            application_detail(req_fog, app_id)

        # 2. Reflected clearly at the respective Edge user dashboard and notice view
        req_edge = self.factory.get("/")
        req_edge.user = self.public_user
        _add_messages(req_edge)
        edge_html = dashboard(req_edge).content.decode("utf-8")
        self.assertIn("Deleted by Cloud", edge_html)
        self.assertIn("The application has been deleted by Cloud", edge_html)

        req_notice = self.factory.get(f"/applications/{app_id}/")
        req_notice.user = self.public_user
        _add_messages(req_notice)
        notice_html = application_detail(req_notice, app_id).content.decode("utf-8")
        self.assertIn("The application has been deleted by Cloud", notice_html)

        # 3. Also test batch delete from Cloud
        app2 = submit_public_application(
            self.public_user,
            None,
            {"application_category": "Gold Loan", "scheme_or_purpose": "Batch Delete Test", "requested_amount_inr": 35000},
        )
        req_bdel = self.factory.post(
            "/state/batch/",
            data={"batch_type": "applications", "batch_action": "Delete", "app_ids": [app2["application_id"]], "batch_notes": "Cleanup"},
        )
        req_bdel.user = self.state_user
        _add_messages(req_bdel)
        cloud_batch_process(req_bdel)
        self.assertTrue(repository.get_application(app2["application_id"])["deleted_by_cloud"])

    @patch("governance.services.xai.requests.post")
    def test_15_email_isolation_prevents_stale_pk_collision(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline")

        # User 1 submits revenue data and an application
        depts = _sample_dept_payloads()
        for d_key, d_data in depts.items():
            submit_department_details(self.public_user, d_key, d_data)
            review_citizen_department(self.district_user, self.public_user.pk, d_key, "Approve", "OK")
        submit_public_application(
            self.public_user,
            None,
            {"application_category": "Bank Loan", "scheme_or_purpose": "Old User Loan", "requested_amount_inr": 25000},
        )

        # Simulate SQLite reset/replacement where a new user edge1@gmail.com reuses the same pk!
        old_pk = self.public_user.pk
        Profile.objects.filter(user=self.public_user).delete()
        User.objects.filter(pk=old_pk).delete()
        new_edge = User.objects.create_user(
            id=old_pk,
            username="edge1@gmail.com",
            email="edge1@gmail.com",
            password="pw",
            first_name="Edge1",
        )
        Profile.objects.create(user=new_edge, role="public", organization="Test", approved=True)

        # New user must see ZERO departments approved, ZERO applications, and ZERO files from old user!
        elig = get_citizen_eligibility(new_edge.pk, email="edge1@gmail.com")
        self.assertEqual(elig["approved_count"], 0)
        self.assertEqual(repository.applications_for_public(new_edge.pk, email="edge1@gmail.com"), [])

        req_dash = self.factory.get("/")
        req_dash.user = new_edge
        _add_messages(req_dash)
        dash_html = dashboard(req_dash).content.decode("utf-8")
        self.assertNotIn("Old User Loan", dash_html)

        req_files = self.factory.get("/files/")
        req_files.user = new_edge
        _add_messages(req_files)
        files_html = files(req_files).content.decode("utf-8")
        self.assertNotIn("Download Overall PDF", files_html)

        # New user submits their own revenue details -> isolated profile created cleanly
        saved_cp = submit_department_details(new_edge, "revenue", _sample_dept_payloads()["revenue"])
        self.assertEqual(saved_cp["applicant_email"], "edge1@gmail.com")
        self.assertEqual(get_citizen_eligibility(new_edge.pk, email="edge1@gmail.com")["approved_count"], 0)
        rev_cp = review_citizen_department(self.district_user, saved_cp["user_id"], "revenue", "Approve", "Verified Edge1")
        self.assertTrue(rev_cp["report_visible"])
        req_dl = self.factory.get(f"/citizen/{saved_cp['user_id']}/dept/revenue/report/1/")
        req_dl.user = new_edge
        _add_messages(req_dl)
        self.assertEqual(download_department_report_pdf(req_dl, saved_cp["user_id"], "revenue", 1).status_code, 200)

    @patch("governance.services.xai.requests.post")
    def test_16_files_user_selector_for_fog_and_cloud(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline")

        # User 1 submits & Fog approves revenue
        rev_data_1 = dict(_sample_dept_payloads()["revenue"], full_name="Citizen Alpha")
        submit_department_details(self.public_user, "revenue", rev_data_1)
        review_citizen_department(self.district_user, self.public_user.pk, "revenue", "Approve", "Alpha OK")

        # User 2 submits & Fog approves medical
        user2 = User.objects.create_user(
            username="citizen_beta@example.com",
            email="citizen_beta@example.com",
            password="pw",
            first_name="Citizen Beta",
        )
        Profile.objects.create(user=user2, role="public", organization="Hyd", approved=True)
        rev_data_2 = dict(_sample_dept_payloads()["revenue"], full_name="Citizen Beta")
        submit_department_details(user2, "revenue", rev_data_2)
        review_citizen_department(self.district_user, user2.pk, "revenue", "Approve", "Beta OK")

        for officer in (self.district_user, self.state_user):
            # Step 1: Without ?citizen_id=, Fog & Cloud see User Selector directory, NOT mixed PDF download cards
            req_dir = self.factory.get("/files/")
            req_dir.user = officer
            _add_messages(req_dir)
            dir_html = files(req_dir).content.decode("utf-8")
            self.assertIn("Select an Edge User to View Their XAI PDF Reports", dir_html)
            self.assertIn("Citizen Alpha", dir_html)
            self.assertIn("Citizen Beta", dir_html)
            self.assertNotIn("Download Overall PDF", dir_html)

            # Step 2: Clicking User 1 (?citizen_id=...) shows ONLY Citizen Alpha's reports
            req_u1 = self.factory.get(f"/files/?citizen_id={self.public_user.pk}")
            req_u1.user = officer
            _add_messages(req_u1)
            u1_html = files(req_u1).content.decode("utf-8")
            self.assertIn("XAI Reports for Citizen Alpha", u1_html)
            self.assertIn("Download Overall PDF", u1_html)
            self.assertIn("Download Department PDF", u1_html)
            self.assertNotIn("Citizen Beta", u1_html)

    @patch("governance.services.xai.requests.post")
    def test_17_fog_departments_user_selector_pending_accepted_search(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline")

        # Citizen 1 has Pending revenue dept; Citizen 2 has Approved revenue dept
        submit_department_details(self.public_user, "revenue", dict(_sample_dept_payloads()["revenue"], full_name="Pending Alice"))
        user2 = User.objects.create_user(username="bob@example.com", email="bob@example.com", password="pw", first_name="Accepted Bob")
        Profile.objects.create(user=user2, role="public", organization="Hyd", approved=True)
        submit_department_details(user2, "revenue", dict(_sample_dept_payloads()["revenue"], full_name="Accepted Bob"))
        review_citizen_department(self.district_user, user2.pk, "revenue", "Approve", "Bob Verified")

        # Default User Selector shows individual users first (Pending Alice before Accepted Bob), NOT all depts dumped together
        req_users = self.factory.get("/fog/departments/")
        req_users.user = self.district_user
        _add_messages(req_users)
        users_html = fog_department_reviews(req_users).content.decode("utf-8")
        self.assertIn("Select Individual Edge User (Pending Requests Shown First)", users_html)
        self.assertLess(users_html.index("Pending Alice"), users_html.index("Accepted Bob"))

        # Selecting Pending Alice (?citizen_id=...) shows ONLY Alice's requests
        req_sel = self.factory.get(f"/fog/departments/?citizen_id={self.public_user.pk}")
        req_sel.user = self.district_user
        _add_messages(req_sel)
        sel_html = fog_department_reviews(req_sel).content.decode("utf-8")
        self.assertIn("Pending Alice", sel_html)
        self.assertNotIn("Accepted Bob", sel_html)

        # All Pending Requests tab shows Pending Alice, NOT Accepted Bob
        req_pen = self.factory.get("/fog/departments/?tab=pending")
        req_pen.user = self.district_user
        _add_messages(req_pen)
        pen_html = fog_department_reviews(req_pen).content.decode("utf-8")
        self.assertIn("Pending Alice", pen_html)
        self.assertNotIn("Accepted Bob", pen_html)

        # All Accepted Requests tab shows Accepted Bob, NOT Pending Alice
        req_acc = self.factory.get("/fog/departments/?tab=approved")
        req_acc.user = self.district_user
        _add_messages(req_acc)
        acc_html = fog_department_reviews(req_acc).content.decode("utf-8")
        self.assertIn("Accepted Bob", acc_html)
        self.assertNotIn("Pending Alice", acc_html)

        # Search query filters cleanly
        req_search = self.factory.get("/fog/departments/?tab=users&q=Bob")
        req_search.user = self.district_user
        _add_messages(req_search)
        search_html = fog_department_reviews(req_search).content.decode("utf-8")
        self.assertIn("Accepted Bob", search_html)
        self.assertNotIn("Pending Alice", search_html)

    @patch("governance.services.xai.requests.post")
    def test_18_state_margins_24_xai_test_cases_and_loan_classification(self, mock_post):
        mock_post.side_effect = RuntimeError("Offline")

        # 1. At least 20 XAI default test cases (24 configured)
        self.assertGreaterEqual(len(XAI_TEST_CASES), 20)
        self.assertEqual(len(XAI_TEST_CASES), 24)

        # 2. Cloud /state/margins/ renders all 24 test cases and Auto-Configure with XAI Knowledge works
        req_get = self.factory.get("/state/margins/")
        req_get.user = self.state_user
        _add_messages(req_get)
        html = state_margins(req_get).content.decode("utf-8")
        self.assertIn("TC-01", html)
        self.assertIn("TC-24", html)

        req_auto = self.factory.post("/state/margins/", data={"action": "apply_xai_defaults", "case_id": "TC-01"})
        req_auto.user = self.state_user
        _add_messages(req_auto)
        resp_auto = state_margins(req_auto)
        self.assertEqual(resp_auto.status_code, 302)
        self.assertEqual(repository.get_state_margins()["education_approve_min"], 70)

        # 3. High education + low income Edge user applies for Education Loan -> classified TC-01 & XAI verified
        depts = _sample_dept_payloads(annual_income=18000)
        depts["education"]["education_percentage"] = 92.0
        for d_key, d_data in depts.items():
            submit_department_details(self.public_user, d_key, d_data)
            review_citizen_department(self.district_user, self.public_user.pk, d_key, "Approve", "OK")

        app = submit_public_application(
            self.public_user,
            None,
            {"application_category": "Education Loan / Free Education Scheme", "scheme_or_purpose": "Merit Engineering Aid", "requested_amount_inr": 60000},
        )
        cls_info = app.get("xai_classification")
        self.assertIsNotNone(cls_info)
        self.assertEqual(cls_info["case_id"], "TC-01")
        self.assertTrue(cls_info["xai_verified"])
        self.assertEqual(cls_info["expected_xai_decision"], "Approve")

        dept_verifications = {d["key"]: {"name": d["name"], "status": "Approved", "notes": "OK"} for d in DISTRICT_DEPARTMENTS}
        updated_app = verify_district_and_generate_report(self.district_user, app["application_id"], dept_verifications)
        self.assertEqual(updated_app["cloud_evaluation"]["classified_test_case"]["case_id"], "TC-01")

        # Cloud sees classified test case & class inside application_detail
        req_det = self.factory.get(f"/applications/{app['application_id']}/")
        req_det.user = self.state_user
        _add_messages(req_det)
        det_html = application_detail(req_det, app["application_id"]).content.decode("utf-8")
        self.assertIn("TC-01", det_html)
        self.assertIn("Class A1", det_html)
