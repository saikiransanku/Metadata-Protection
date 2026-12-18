import csv
import io
import json

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import get_valid_filename

from . import repository
from .catalog import (
    APPLICATION_CATEGORIES,
    DEPT_BY_KEY,
    DISTRICT_DEPARTMENTS,
    MARGIN_PREFIXES,
    ROLE_LABELS,
    SCORE_DIMENSIONS,
    XAI_TEST_CASES,
)
from .forms import (
    DEPARTMENT_FORM_CLASSES,
    ApplicationSubmitForm,
    BenchmarkForm,
    CloudSearchForm,
    DistrictDepartmentVerifyForm,
    EdgeEditRequestForm,
    SignupForm,
    StateDecisionForm,
    StateMarginsForm,
    make_department_edit_form,
)
from .models import Profile, get_registered_users_for_role
from .services.metrics import run_benchmark
from .services.operations import (
    batch_process_applications,
    batch_process_edit_requests_cloud,
    delete_application_by_cloud,
    ensure_reviewed_department_reports,
    generate_citizen_dossier_pdf_report,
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
from .services.pinata import PinataService
from .services.proposed_protocol import ProposedTrivium
from .services.xai import apply_xai_knowledge_margins, evaluate_margins_and_cloud_xai


def role_for(user):
    if user.is_superuser:
        return "state_officer"
    profile = getattr(user, "governance_profile", None)
    return profile.role if profile else None


def is_approved(user):
    if user.is_superuser:
        return True
    profile = getattr(user, "governance_profile", None)
    return bool(profile and profile.approved)


def approved_required(view):
    @login_required
    def wrapped(request, *args, **kwargs):
        if not is_approved(request.user):
            return render(
                request,
                "governance/pending.html",
                {"pending_role": role_for(request.user)},
                status=403,
            )
        return view(request, *args, **kwargs)

    return wrapped


def role_required(*allowed_roles):
    def decorator(view):
        @approved_required
        def wrapped(request, *args, **kwargs):
            if role_for(request.user) not in allowed_roles:
                return HttpResponseForbidden("This page is not available for your role.")
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


def visible_records(user):
    role = role_for(user)
    records = repository.all_records()
    if role == "state_officer":
        return sorted(records, key=lambda r: r["created_at"], reverse=True)
    return sorted(
        [
            record
            for record in records
            if str(record.get("actor_id")) == str(user.pk)
            or str(user.pk) in [str(u) for u in record.get("allowed_users", [])]
            or role in record.get("allowed_roles", [])
        ],
        key=lambda r: r["created_at"],
        reverse=True,
    )


def visible_transaction_records(user):
    """
    Pinata Transactions visibility rules:
    1. Edge (public): no transactions shown.
    2. Fog (district_officer): all Edge (public) transactions.
    3. Cloud (state_officer): all Fog (district_officer) transactions.
    """
    role = role_for(user)
    records = repository.all_records()
    if role == "district_officer":
        filtered = [r for r in records if r.get("role") == "public"]
    elif role == "state_officer":
        filtered = [r for r in records if r.get("role") == "district_officer"]
    else:
        filtered = []
    return sorted(filtered, key=lambda r: r["created_at"], reverse=True)


def _can_access_record(user, record):
    role = role_for(user)
    u_str = str(user.pk)
    return (
        role == "state_officer"
        or str(record.get("actor_id")) == u_str
        or u_str in [str(uid) for uid in record.get("allowed_users", [])]
        or role in record.get("allowed_roles", [])
    )


def _is_report_ready(app):
    return bool(
        app
        and not app.get("deleted_by_cloud")
        and app.get("loan_decision_report")
        and app["loan_decision_report"].get("record_id")
    )


def _user_email(user):
    return (getattr(user, "email", "") or getattr(user, "username", "") or "").strip().lower()


def _email_matches(stored_email, user_email):
    s = (stored_email or "").strip().lower()
    return (not s) or (not user_email) or (s == user_email)


def _can_access_application(user, app):
    role = role_for(user)
    u_email = _user_email(user)
    if app and app.get("deleted_by_cloud"):
        # Removed from Fog completely; respective Public user sees deletion notice (Fog/Cloud do not see active access)
        if role != "public":
            return False
        app_email = (app.get("applicant_email") or "").strip().lower()
        if app_email:
            return app_email == u_email
        return str(app.get("applicant_id")) == str(user.pk)
    if role in ("state_officer", "district_officer"):
        return True
    app_email = (app.get("applicant_email") or "").strip().lower()
    if app_email and u_email:
        return app_email == u_email
    return str(app.get("applicant_id")) == str(user.pk)


def dashboard(request):
    if not request.user.is_authenticated:
        return redirect("login")
    if not is_approved(request.user):
        return render(request, "governance/pending.html", {"pending_role": role_for(request.user)}, status=403)

    role = role_for(request.user)
    if role not in ROLE_LABELS:
        return HttpResponseForbidden("Your account does not have a valid governance role.")

    u_email = _user_email(request.user)
    tx_records = visible_transaction_records(request.user)
    search_form = None
    if role == "public":
        apps = repository.applications_for_public(request.user.pk, email=u_email)
    elif role == "district_officer":
        apps = repository.applications_for_district_officer(request.user.pk)
    else:
        search_form = CloudSearchForm(request.GET or None)
        if search_form.is_valid():
            cd = search_form.cleaned_data
            apps = repository.search_applications(
                query=cd.get("query", ""),
                category=cd.get("category", ""),
                status=cd.get("status", ""),
                min_score=cd.get("min_score"),
                max_score=cd.get("max_score"),
                has_pending_edit=cd.get("has_pending_edit", False),
            )
        else:
            apps = repository.all_applications()

    pending_district_count = sum(
        1 for a in apps if a.get("status") in ("Pending District Verification", "Edit Approved - Re-Verification Required")
    )
    reports_sent_count = sum(1 for a in apps if _is_report_ready(a))
    if role == "public":
        cp = repository.get_citizen_profile(request.user.pk, email=u_email) or {}
        if cp.get("report_visible") is True and cp.get("latest_report"):
            reports_sent_count = max(reports_sent_count, 1)
    else:
        citizen_pdf_count = sum(
            1 for cp in repository.all_citizen_profiles()
            if cp.get("report_visible") is True and cp.get("latest_report")
        )
        reports_sent_count = max(reports_sent_count, citizen_pdf_count)

    context = {
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
        "applications": apps,
        "total_apps_count": len(apps),
        "pending_district_count": pending_district_count,
        "reports_sent_count": reports_sent_count,
        "confirmed_count": sum(r.get("status") == "Confirmed" for r in tx_records),
        "transactions": tx_records[:6],
        "transaction_scope_label": (
            "All Edge Layer Transactions" if role == "district_officer"
            else ("All Fog Layer Transactions" if role == "state_officer" else "")
        ),
        "departments": DISTRICT_DEPARTMENTS,
        "application_categories": APPLICATION_CATEGORIES,
        "state_margins": repository.get_state_margins(),
        "search_form": search_form,
    }

    if role == "public":
        context["eligibility"] = get_citizen_eligibility(request.user.pk, email=u_email)
        context["deleted_apps"] = [a for a in apps if a.get("deleted_by_cloud")]
        cp = context["eligibility"].get("profile") or {}
        if cp.get("report_visible") is True and cp.get("latest_report"):
            context["citizen_report"] = cp["latest_report"]
            context["citizen_report_uid"] = cp.get("user_id") or request.user.pk
    elif role == "district_officer":
        pending_dept_items = []
        for cp in repository.all_citizen_profiles():
            for d_key, d_entry in (cp.get("departments") or {}).items():
                if d_entry.get("status") == "Pending Fog Approval":
                    pending_dept_items.append({"citizen_id": cp["user_id"], "citizen_name": cp.get("applicant_name", cp["user_id"]), "dept_key": d_key, "entry": d_entry})
        context["pending_dept_count"] = len(pending_dept_items)
        context["pending_fog_edits"] = repository.edit_requests_for_fog()
        context["pending_edge_users"] = Profile.objects.filter(role="public", approved=False).count()
    elif role == "state_officer":
        benchmarks_list = repository.all_benchmarks()
        context["latest_benchmark"] = benchmarks_list[-1] if benchmarks_list else None
        context["pending_cloud_edits"] = repository.edit_requests_for_cloud()
        context["pending_fog_users"] = Profile.objects.filter(role="district_officer", approved=False).count()

    return render(request, "governance/dashboard.html", context)


def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.create_user()
        role = form.cleaned_data["role"]
        # Edge (public) requires Fog approval; Fog (district_officer) requires Cloud approval
        if role == "state_officer":
            auto_approve = not Profile.objects.filter(role="state_officer", approved=True).exists()
        else:
            auto_approve = False

        Profile.objects.create(
            user=user,
            role=role,
            organization=form.cleaned_data["organization"].strip(),
            approved=auto_approve,
        )
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        if auto_approve:
            messages.success(request, f"Your {ROLE_LABELS.get(role, role)} account is active.")
            return redirect("dashboard")
        approver = "District Officer (Fog)" if role == "public" else "State Officer (Cloud)"
        messages.info(request, f"Account created. Awaiting role approval by {approver}.")
        return redirect("dashboard")
    return render(request, "governance/signup.html", {"form": form})


@login_required
def logout_view(request):
    if request.method != "POST":
        return HttpResponseForbidden("Sign out must be submitted as a protected form.")
    logout(request)
    return redirect("login")


# --- Edge Layer: Per-Department Submission & Eligible Loan Applications ---

@role_required("public")
def citizen_dossier(request):
    u_email = _user_email(request.user)
    cp = repository.get_citizen_profile(request.user.pk, email=u_email)
    if cp and cp.get("user_id"):
        ensure_reviewed_department_reports(cp["user_id"])
    eligibility = get_citizen_eligibility(request.user.pk, email=u_email)
    return render(
        request,
        "governance/citizen_dossier.html",
        {
            "eligibility": eligibility,
            "departments": DISTRICT_DEPARTMENTS,
        },
    )


@role_required("public")
def citizen_department_submit(request, dept_key):
    if dept_key not in DEPARTMENT_FORM_CLASSES:
        raise Http404("Department not found.")
    dept_spec = DEPT_BY_KEY[dept_key]
    form_cls = DEPARTMENT_FORM_CLASSES[dept_key]
    profile = repository.get_citizen_profile(request.user.pk, email=_user_email(request.user)) or {}
    dept_entry = (profile.get("departments") or {}).get(dept_key) or {}
    initial = dict(dept_entry.get("data") or {})
    if dept_key == "revenue" and not initial.get("full_name"):
        initial["full_name"] = request.user.get_full_name() or request.user.username

    form = form_cls(request.POST or None, initial=initial if not request.POST else None)
    if request.method == "POST" and form.is_valid():
        submit_department_details(request.user, dept_key, form.cleaned_data)
        messages.success(
            request,
            f"{dept_spec['name']} details encrypted with Trivium PQC and submitted for District Officer (Fog) approval.",
        )
        return redirect("citizen-dossier")

    return render(
        request,
        "governance/department_form.html",
        {
            "dept": dept_spec,
            "dept_entry": dept_entry,
            "form": form,
        },
    )


@role_required("public")
def apply_service(request):
    eligibility = get_citizen_eligibility(request.user.pk, email=_user_email(request.user))
    eligible_cats = eligibility["eligible_categories"]
    district_officers = get_registered_users_for_role("district_officer")

    form = ApplicationSubmitForm(
        request.POST or None,
        district_officers=district_officers,
        eligible_categories=eligible_cats,
    )
    if request.method == "POST" and form.is_valid():
        if not eligible_cats:
            messages.error(request, "No departments are Fog-approved yet. Please submit department details and await District Officer approval.")
            return redirect("citizen-dossier")
        try:
            app = submit_public_application(
                request.user,
                None,
                form.cleaned_data,
                target_district_officer_id=form.cleaned_data.get("target_district_officer_id"),
            )
            messages.success(
                request,
                f"Application {app['application_id']} submitted for {app['application_category']} and queued for OpenRouter XAI 5-page PDF verification.",
            )
            return redirect("application-detail", app_id=app["application_id"])
        except ValueError as exc:
            messages.error(request, str(exc))

    return render(
        request,
        "governance/apply_service.html",
        {
            "form": form,
            "eligibility": eligibility,
            "has_eligible": bool(eligible_cats),
        },
    )


# --- Fog Layer: Department Verification, Edge User Approvals & Fog Edit Approvals ---

@role_required("district_officer")
def fog_department_reviews(request):
    tab = request.GET.get("tab", "users").strip().lower()
    if tab not in ("users", "pending", "approved"):
        tab = "users"
    selected_citizen_id = request.GET.get("citizen_id", "").strip()
    query = request.GET.get("q", "").strip()
    ql = query.lower()

    active_apps = {a["application_id"]: a for a in repository.all_applications(include_deleted=False)}
    all_edits = [e for e in repository.all_edit_requests() if e.get("application_id") in active_apps]
    for e in all_edits:
        app_ref = active_apps.get(e.get("application_id")) or {}
        e["applicant_email"] = app_ref.get("applicant_email", "")
        e["resolved_citizen_id"] = str(app_ref.get("applicant_id") or e.get("applicant_id") or "")

    pending_edits_all = [e for e in all_edits if e.get("status") == "Pending Fog Edit Approval"]
    approved_edits_all = [
        e for e in all_edits
        if e.get("status") in ("Pending Cloud Edit Approval", "Approved by Fog & Cloud")
    ]

    all_submissions = []
    citizen_summaries = []
    for cp in repository.all_citizen_profiles():
        if cp.get("user_id"):
            cp = ensure_reviewed_department_reports(cp["user_id"]) or cp
        depts_map = cp.get("departments") or {}
        if not depts_map:
            continue
        cid = str(cp["user_id"])
        c_email = (cp.get("applicant_email") or "").strip().lower()
        c_name = cp.get("full_name") or cp.get("applicant_name") or cid

        approved_cnt = sum(1 for d in DISTRICT_DEPARTMENTS if (depts_map.get(d["key"]) or {}).get("status") == "Approved")
        rejected_cnt = sum(1 for d in DISTRICT_DEPARTMENTS if (depts_map.get(d["key"]) or {}).get("status") == "Rejected")
        pending_dept_cnt = sum(1 for _, e in depts_map.items() if e.get("status") == "Pending Fog Approval")
        pending_edit_cnt = sum(
            1 for e in pending_edits_all
            if str(e.get("resolved_citizen_id")) == cid or (c_email and c_email == (e.get("applicant_email") or "").strip().lower())
        )
        pending_total = pending_dept_cnt + pending_edit_cnt
        any_reviewed = (approved_cnt + rejected_cnt) > 0
        all_approved = approved_cnt == len(DISTRICT_DEPARTMENTS)

        citizen_summaries.append({
            "citizen_id": cid,
            "citizen_name": c_name,
            "citizen_email": cp.get("applicant_email", ""),
            "district": cp.get("district", "-"),
            "approved_count": approved_cnt,
            "rejected_count": rejected_cnt,
            "pending_dept_count": pending_dept_cnt,
            "pending_edit_count": pending_edit_cnt,
            "pending_total": pending_total,
            "any_reviewed": any_reviewed,
            "total_depts": len(DISTRICT_DEPARTMENTS),
            "all_approved": all_approved,
            "report_visible": bool(cp.get("report_visible") and cp.get("latest_report")),
            "latest_report": cp.get("latest_report") if cp.get("report_visible") else None,
        })
        for d_key, entry in depts_map.items():
            all_submissions.append({
                "citizen_id": cid,
                "citizen_name": c_name,
                "citizen_email": cp.get("applicant_email", ""),
                "district": cp.get("district", "-"),
                "dept_key": d_key,
                "dept_name": entry.get("department_name", d_key),
                "status": entry.get("status", "Pending Fog Approval"),
                "submitted_at": entry.get("submitted_at", ""),
                "data": entry.get("data", {}),
                "notes": entry.get("notes", ""),
                "latest_report": entry.get("latest_report"),
            })

    # Order users with pending requests FIRST!
    citizen_summaries.sort(key=lambda c: (-c["pending_total"], c["citizen_name"].lower()))
    all_submissions.sort(key=lambda x: (0 if x["status"] == "Pending Fog Approval" else 1, x.get("submitted_at", "")))

    def _matches_q_sub(s):
        if not ql:
            return True
        hay = f"{s['citizen_name']} {s['citizen_email']} {s['citizen_id']} {s['district']} {s['dept_name']} {s['status']} {s['notes']}".lower()
        return ql in hay

    def _matches_q_edit(e):
        if not ql:
            return True
        hay = f"{e.get('edit_id')} {e.get('application_id')} {e.get('applicant_name')} {e.get('applicant_email')} {e.get('department_name')} {e.get('reason')} {e.get('status')}".lower()
        return ql in hay

    pending_submissions = [s for s in all_submissions if s["status"] == "Pending Fog Approval" and _matches_q_sub(s)]
    approved_submissions = [s for s in all_submissions if s["status"] == "Approved" and _matches_q_sub(s)]
    pending_edits = [e for e in pending_edits_all if _matches_q_edit(e)]
    approved_edits = [e for e in approved_edits_all if _matches_q_edit(e)]

    filtered_citizens = [
        c for c in citizen_summaries
        if (not ql) or (ql in f"{c['citizen_name']} {c['citizen_email']} {c['citizen_id']} {c['district']}".lower())
    ]

    selected_citizen = None
    if selected_citizen_id:
        selected_citizen = next((c for c in citizen_summaries if c["citizen_id"] == selected_citizen_id), None)
        sel_email = (selected_citizen or {}).get("citizen_email", "").strip().lower()
        submissions = [s for s in all_submissions if s["citizen_id"] == selected_citizen_id and _matches_q_sub(s)]
        citizen_pending_edits = [
            e for e in pending_edits
            if e.get("resolved_citizen_id") == selected_citizen_id or (sel_email and sel_email == (e.get("applicant_email") or "").strip().lower())
        ]
        citizen_approved_edits = [
            e for e in approved_edits
            if e.get("resolved_citizen_id") == selected_citizen_id or (sel_email and sel_email == (e.get("applicant_email") or "").strip().lower())
        ]
    else:
        submissions = pending_submissions if tab == "pending" else (approved_submissions if tab == "approved" else all_submissions)
        citizen_pending_edits = pending_edits
        citizen_approved_edits = approved_edits

    total_pending_count = sum(1 for s in all_submissions if s["status"] == "Pending Fog Approval") + len(pending_edits_all)
    total_approved_count = sum(1 for s in all_submissions if s["status"] == "Approved") + len(approved_edits_all)

    return render(
        request,
        "governance/fog_departments.html",
        {
            "tab": tab,
            "query": query,
            "selected_citizen": selected_citizen,
            "selected_citizen_id": selected_citizen_id,
            "submissions": submissions,
            "citizen_summaries": filtered_citizens,
            "pending_edits": citizen_pending_edits,
            "approved_edits": citizen_approved_edits,
            "total_pending_count": total_pending_count,
            "total_approved_count": total_approved_count,
            "total_users_count": len(citizen_summaries),
        },
    )


@role_required("district_officer")
def fog_review_department(request, citizen_id, dept_key):
    if request.method != "POST":
        return HttpResponseForbidden("Must be submitted as POST.")
    decision = request.POST.get("decision", "Approve")
    notes = request.POST.get("notes", "")
    res = review_citizen_department(request.user, citizen_id, dept_key, decision, notes)
    if not res:
        raise Http404("Department submission not found.")
    dept_name = DEPT_BY_KEY.get(dept_key, {}).get("name", dept_key)
    dept_rep = ((res.get("departments") or {}).get(dept_key) or {}).get("latest_report")
    overall_rep = res.get("latest_report")
    dept_status = ((res.get("departments") or {}).get(dept_key) or {}).get("status", decision)
    if dept_rep and overall_rep:
        messages.success(
            request,
            f"Department '{dept_name}' marked {dept_status}! Department PDF (Rev #{dept_rep['revision']}) & Overall Edge-User PDF (Rev #{overall_rep['revision']}) generated and pinned to Pinata IPFS.",
        )
    else:
        messages.success(request, f"Department '{dept_name}' marked as {dept_status}.")
    next_url = request.POST.get("next_url", "")
    if next_url.startswith("/fog/"):
        return redirect(next_url)
    return redirect("fog-departments")


@role_required("district_officer")
def fog_generate_citizen_pdf(request, citizen_id):
    if request.method != "POST":
        return HttpResponseForbidden("Must be submitted as POST.")
    rep = generate_citizen_dossier_pdf_report(request.user, citizen_id)
    if not rep:
        messages.warning(request, "Cannot generate Edge-User Overall PDF Report until at least one department is reviewed (Approved or Rejected) by Fog.")
    else:
        messages.success(
            request,
            f"Edge-User Overall XAI PDF Report (Rev #{rep['revision']}, Avg: {rep['average_score']}/100) generated, encrypted with Trivium PQC, pinned to Pinata IPFS, and published to Public & Cloud.",
        )
    next_url = request.POST.get("next_url", "")
    if next_url.startswith("/fog/"):
        return redirect(next_url)
    return redirect("fog-departments")


@role_required("district_officer")
def fog_users(request):
    edge_profiles = Profile.objects.filter(role="public").select_related("user").order_by("approved", "created_at")
    return render(request, "governance/fog_users.html", {"profiles": edge_profiles})


@role_required("district_officer")
def fog_manage_user(request, profile_id, action):
    if request.method != "POST":
        return HttpResponseForbidden("Must be submitted as POST.")
    profile = get_object_or_404(Profile, pk=profile_id, role="public")
    if action == "approve":
        profile.approved = True
        profile.save(update_fields=["approved"])
        messages.success(request, f"Edge (Public) user '{profile.user.get_username()}' approved.")
    elif action == "remove":
        username = profile.user.get_username()
        user_obj = profile.user
        profile.delete()
        user_obj.delete()
        messages.warning(request, f"Edge (Public) user '{username}' removed by District Officer.")
    else:
        raise Http404("Invalid action.")
    return redirect("fog-users")


@role_required("district_officer")
def fog_review_edit(request, edit_id):
    if request.method != "POST":
        return HttpResponseForbidden("Must be submitted as POST.")
    decision = request.POST.get("decision", "Approve")
    notes = request.POST.get("notes", "")
    edit = review_edit_request_fog(request.user, edit_id, decision, notes)
    if not edit:
        raise Http404("Edit request not found.")
    messages.success(request, f"Edit Request {edit_id} updated: {edit['status']}.")
    next_url = request.POST.get("next_url", "")
    if next_url.startswith("/fog/"):
        return redirect(next_url)
    return redirect("application-detail", app_id=edit["application_id"])


# --- Cloud Layer: State Margins, Batch Loans, Cloud Edit Approvals & Fog User Management ---

@role_required("state_officer")
def state_margins(request):
    current = repository.get_state_margins()
    if request.method == "POST" and request.POST.get("action") == "apply_xai_defaults":
        case_id = request.POST.get("case_id") or None
        calibrated = apply_xai_knowledge_margins(current, case_id=case_id)
        repository.save_state_margins(calibrated)
        if case_id:
            messages.success(request, f"Approve / Pending / Reject ranges auto-calibrated using XAI Knowledge for {case_id}.")
        else:
            messages.success(request, f"All score ranges and {len(XAI_TEST_CASES)} XAI test case classes automatically set using XAI knowledge.")
        return redirect("state-margins")

    form = StateMarginsForm(request.POST or None, initial=current if not request.POST else None)
    if request.method == "POST" and form.is_valid():
        cfg = dict(form.cleaned_data)
        cfg["xai_test_cases"] = current.get("xai_test_cases") or [
            {
                "case_id": tc["case_id"],
                "title": tc["title"],
                "class_label": tc["class_label"],
                "loan_types": tc["loan_types"],
                "expected_decision": tc["expected_decision"],
                "criteria_summary": tc["criteria_summary"],
            }
            for tc in XAI_TEST_CASES
        ]
        repository.save_state_margins(cfg)
        messages.success(request, "State Officer Approve / Pending / Reject score ranges and policy rules saved.")
        return redirect("state-margins")
    return render(
        request,
        "governance/state_margins.html",
        {
            "form": form,
            "current": current,
            "margin_prefixes": MARGIN_PREFIXES,
            "xai_test_cases": XAI_TEST_CASES,
        },
    )


@role_required("state_officer")
def cloud_review_edit(request, edit_id):
    if request.method != "POST":
        return HttpResponseForbidden("Must be submitted as POST.")
    decision = request.POST.get("decision", "Approve")
    notes = request.POST.get("notes", "")
    try:
        edit = review_edit_request_cloud(request.user, edit_id, decision, notes)
        if not edit:
            raise Http404("Edit request not found.")
        messages.success(request, f"Cloud Edit Review for {edit_id}: {edit['status']}.")
        return redirect("application-detail", app_id=edit["application_id"])
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("dashboard")


@role_required("state_officer")
def cloud_batch_process(request):
    if request.method != "POST":
        return HttpResponseForbidden("Must be submitted as POST.")
    batch_type = request.POST.get("batch_type", "applications")
    notes = request.POST.get("batch_notes", "Batch processed by State Officer")

    if batch_type == "edits":
        edit_ids = request.POST.getlist("edit_ids")
        decision = request.POST.get("edit_decision", "Approve")
        processed, skipped = batch_process_edit_requests_cloud(request.user, edit_ids, decision, notes)
        messages.success(request, f"Batch Edit Processing: {len(processed)} edit(s) processed, {len(skipped)} skipped.")
    else:
        app_ids = request.POST.getlist("app_ids")
        action = request.POST.get("batch_action", "Approve")
        processed, skipped = batch_process_applications(request.user, app_ids, action, notes)
        if str(action).strip().lower() == "delete":
            messages.success(
                request,
                f"Batch Delete (Cloud): {len(processed)} application(s) deleted, removed from Fog, and reflected to the respective Edge user(s).",
            )
        else:
            messages.success(
                request,
                f"Batch Loan/Application Processing ({action}): {len(processed)} ratified & anchored on Blockchain, {len(skipped)} skipped (awaiting XAI PDF report).",
            )
    return redirect("dashboard")


@role_required("state_officer")
def cloud_delete_application(request, app_id):
    if request.method != "POST":
        return HttpResponseForbidden("Must be submitted as POST.")
    reason = request.POST.get("delete_reason", "Deleted by State Officer (Cloud).")
    deleted = delete_application_by_cloud(request.user, app_id, reason)
    if not deleted:
        raise Http404("Application not found.")
    messages.success(
        request,
        f"Application {app_id} has been deleted by Cloud, removed from Fog, and reflected to {deleted.get('applicant_name')}.",
    )
    return redirect("dashboard")


@role_required("state_officer")
def cloud_export_csv(request):
    apps = repository.search_applications(
        query=request.GET.get("query", ""),
        category=request.GET.get("category", ""),
        status=request.GET.get("status", ""),
        min_score=request.GET.get("min_score"),
        max_score=request.GET.get("max_score"),
        has_pending_edit=bool(request.GET.get("has_pending_edit")),
    )
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="state-officer-applications-export.csv"'
    writer = csv.writer(response)
    writer.writerow([
        "Application ID", "Applicant", "Aadhaar", "District", "Category", "Purpose",
        "Requested Amount", "Status", "Avg Score", "Standalone XAI", "State Decision", "Followed XAI", "Blockchain Tx",
    ])
    for a in apps:
        rep = a.get("latest_report") or {}
        d = a.get("citizen_dossier") or {}
        writer.writerow([
            a.get("application_id"), a.get("applicant_name"), d.get("aadhaar_number", ""),
            d.get("district", ""), a.get("application_category"), a.get("scheme_or_purpose"),
            a.get("requested_amount_inr", 0), a.get("status"), rep.get("average_score", ""),
            rep.get("standalone_xai_decision", ""), a.get("cloud_decision", ""),
            a.get("followed_xai", ""), a.get("chain_tx_hash", ""),
        ])
    return response


@role_required("state_officer")
def team(request):
    fog_profiles = Profile.objects.filter(role="district_officer").select_related("user").order_by("approved", "created_at")
    other_profiles = Profile.objects.exclude(role="district_officer").select_related("user").order_by("role", "created_at")
    return render(
        request,
        "governance/team.html",
        {"fog_profiles": fog_profiles, "other_profiles": other_profiles},
    )


@role_required("state_officer")
def cloud_manage_user(request, profile_id, action):
    if request.method != "POST":
        return HttpResponseForbidden("Must be submitted as POST.")
    profile = get_object_or_404(Profile, pk=profile_id)
    if action == "approve":
        profile.approved = True
        profile.save(update_fields=["approved"])
        messages.success(request, f"User '{profile.user.get_username()}' ({profile.get_role_display()}) approved by State Officer.")
    elif action == "remove":
        if profile.user_id == request.user.pk:
            messages.error(request, "You cannot remove your own active State Officer account.")
            return redirect("team")
        username = profile.user.get_username()
        user_obj = profile.user
        profile.delete()
        user_obj.delete()
        messages.warning(request, f"User role '{username}' removed by State Officer.")
    else:
        raise Http404("Invalid action.")
    return redirect("team")


# --- Application Workspace & 5-Page PDF Report ---

@approved_required
def application_detail(request, app_id):
    app = repository.get_application(app_id)
    if not app or not _can_access_application(request.user, app):
        raise Http404("Application not found.")

    role = role_for(request.user)
    dossier = app.get("citizen_dossier") or {}
    is_deleted = bool(app.get("deleted_by_cloud"))
    fog_eval_ready = bool(app and app.get("latest_report") and app.get("fog_approved") and not is_deleted)
    latest_report = app.get("latest_report") if fog_eval_ready else None
    margins = repository.get_state_margins()
    edits = repository.edit_requests_for_application(app_id)

    update_form = None
    dept_edit_forms = []
    selected_edit_dept = request.POST.get("department_key") or DISTRICT_DEPARTMENTS[0]["key"]
    verify_form = None
    decision_form = None
    cloud_preview = app.get("cloud_evaluation")

    if role == "public" and not is_deleted:
        is_edit_post = request.method == "POST" and request.POST.get("action") == "submit_update"
        update_form = EdgeEditRequestForm(
            request.POST if is_edit_post else None,
            initial={"department_key": selected_edit_dept} if not is_edit_post else None,
        )
        selected_dept_form = None
        for d in DISTRICT_DEPARTMENTS:
            dk = d["key"]
            d_initial = {f: dossier.get(f) for f in d["fields"] if f in dossier}
            df = make_department_edit_form(
                dk,
                data=request.POST if (is_edit_post and dk == selected_edit_dept) else None,
                initial=d_initial if not (is_edit_post and dk == selected_edit_dept) else None,
            )
            dept_edit_forms.append({"key": dk, "name": d["name"], "form": df})
            if dk == selected_edit_dept:
                selected_dept_form = df

        if is_edit_post and update_form.is_valid() and selected_dept_form and selected_dept_form.is_valid():
            dept_key = update_form.cleaned_data["department_key"]
            reason = update_form.cleaned_data["reason"]
            changed_fields = {}
            for k, val in selected_dept_form.cleaned_data.items():
                cur_val = dossier.get(k)
                norm_val = float(val) if hasattr(val, "quantize") else val
                if isinstance(norm_val, bool):
                    if norm_val != bool(cur_val):
                        changed_fields[k] = norm_val
                elif norm_val not in (None, "") and str(norm_val) != str(cur_val if cur_val is not None else ""):
                    changed_fields[k] = norm_val
            if not changed_fields:
                changed_fields = {
                    k: (float(v) if hasattr(v, "quantize") else v)
                    for k, v in selected_dept_form.cleaned_data.items()
                    if v not in (None, "")
                }
            edit_req = submit_edge_edit_request(request.user, app_id, dept_key, changed_fields, reason)
            messages.success(
                request,
                f"Edit Request {edit_req['edit_id']} submitted for {DEPT_BY_KEY[dept_key]['name']}. It requires BOTH District Officer (Fog) and State Officer (Cloud) approval.",
            )
            return redirect("application-detail", app_id=app_id)

    elif role == "district_officer":
        cp = repository.get_citizen_profile(app.get("applicant_id"), email=app.get("applicant_email")) or {}
        merged_verifications = {}
        for d in DISTRICT_DEPARTMENTS:
            k = d["key"]
            cp_entry = (cp.get("departments") or {}).get(k) or {}
            app_entry = (app.get("department_verifications") or {}).get(k) or {}
            merged_verifications[k] = {
                "status": app_entry.get("status") or (cp_entry.get("status") if cp_entry.get("status") in ("Approved", "Needs Clarification", "Flagged") else "Approved"),
                "notes": app_entry.get("notes") or cp_entry.get("notes", ""),
            }
        verify_form = DistrictDepartmentVerifyForm(
            request.POST if request.POST.get("action") == "verify_xai" else None,
            existing_verifications=merged_verifications,
        )
        if request.method == "POST" and request.POST.get("action") == "verify_xai" and verify_form.is_valid():
            dept_verifications = {}
            for dept in DISTRICT_DEPARTMENTS:
                k = dept["key"]
                dept_verifications[k] = {
                    "name": dept["name"],
                    "status": verify_form.cleaned_data.get(f"{k}_status", "Approved"),
                    "notes": verify_form.cleaned_data.get(f"{k}_notes", ""),
                }
            updated_app = verify_district_and_generate_report(request.user, app_id, dept_verifications)
            if updated_app.get("fog_approved"):
                rep = updated_app["latest_report"]
                messages.success(
                    request,
                    f"Fog XAI Department Scoring (Avg: {rep['average_score']}/100, Standalone XAI: {rep['standalone_xai_decision']}) forwarded to State Officer (Cloud). Loan XAI Decision PDF will generate once Cloud approves or rejects the loan.",
                )
            else:
                messages.warning(
                    request,
                    "Verification saved, but departments were not all Approved by Fog.",
                )
            return redirect("application-detail", app_id=app_id)

    elif role == "state_officer":
        if latest_report and not cloud_preview:
            cloud_preview = evaluate_margins_and_cloud_xai(app, latest_report, margins)
        decision_form = StateDecisionForm(
            request.POST if request.POST.get("action") == "state_decide" else None
        )
        if request.method == "POST" and request.POST.get("action") == "run_cloud_xai" and latest_report:
            cloud_preview = evaluate_margins_and_cloud_xai(app, latest_report, margins)
            repository.update_application(app_id, {"cloud_evaluation": cloud_preview})
            messages.info(request, f"Margin evaluation refreshed. Standalone XAI={cloud_preview['standalone_xai_decision']}, Margin Verdict={cloud_preview['margin_based_decision']}.")
            return redirect("application-detail", app_id=app_id)
        if request.method == "POST" and request.POST.get("action") == "follow_xai" and latest_report:
            updated_app = ratify_state_officer_decision(
                request.user,
                app_id,
                decision="Approve",
                notes=request.POST.get("follow_notes") or "State Officer followed Standalone XAI decision.",
                follow_xai=True,
            )
            lrep = updated_app.get("loan_decision_report")
            lrep_msg = f" {lrep['title']} generated & pinned!" if lrep else ""
            messages.success(
                request,
                f"Followed Standalone XAI decision -> {updated_app['status']}.{lrep_msg} Anchored on Pinata IPFS & Blockchain ({updated_app['chain_tx_hash'][:14]}...).",
            )
            return redirect("application-detail", app_id=app_id)
        if request.method == "POST" and request.POST.get("action") == "state_decide" and decision_form.is_valid():
            updated_app = ratify_state_officer_decision(
                request.user,
                app_id,
                decision_form.cleaned_data["decision"],
                decision_form.cleaned_data["notes"],
                follow_xai=False,
            )
            lrep = updated_app.get("loan_decision_report")
            lrep_msg = f" {lrep['title']} generated & pinned!" if lrep else ""
            messages.success(
                request,
                f"State Officer updated decision ({updated_app['status']}).{lrep_msg} Pinned to Pinata IPFS & anchored to Blockchain ({updated_app['chain_tx_hash'][:14]}...).",
            )
            return redirect("application-detail", app_id=app_id)

    score_rows = []
    if latest_report:
        scores = latest_report.get("department_scores") or {}
        expls = latest_report.get("department_explanations") or {}
        for key, label, desc in SCORE_DIMENSIONS:
            score_rows.append({
                "key": key,
                "label": label,
                "desc": desc,
                "score": scores.get(key, 0),
                "explanation": expls.get(key, ""),
            })

    citizen_cp = repository.get_citizen_profile(app.get("applicant_id"), email=app.get("applicant_email"))
    return render(
        request,
        "governance/application_detail.html",
        {
            "app": app,
            "dossier": dossier,
            "role": role,
            "departments": DISTRICT_DEPARTMENTS,
            "latest_report": latest_report,
            "loan_decision_report": app.get("loan_decision_report"),
            "citizen_cp": citizen_cp,
            "score_rows": score_rows,
            "margins": margins,
            "cloud_preview": cloud_preview,
            "edits": edits,
            "update_form": update_form,
            "dept_edit_forms": dept_edit_forms,
            "selected_edit_dept": selected_edit_dept,
            "verify_form": verify_form,
            "decision_form": decision_form,
        },
    )


def _decrypt_pdf_record_response(record_id, filename):
    record = repository.get_record(record_id)
    if not record or not record.get("file_cid"):
        raise Http404("Encrypted PDF record not found.")
    ciphertext = PinataService.fetch_file(record["file_cid"])
    metadata = record.get("file_meta") or {}
    plaintext = ProposedTrivium.decrypt_file(
        ciphertext,
        metadata["iv"],
        metadata["mac"],
        metadata.get("key_version", 1),
        kem_ct=metadata.get("kem_ct"),
        kem_sk=metadata.get("kem_sk"),
    )
    return FileResponse(
        io.BytesIO(plaintext),
        as_attachment=True,
        filename=get_valid_filename(filename),
        content_type="application/pdf",
    )


@approved_required
def download_report_pdf(request, app_id, revision):
    app = repository.get_application(app_id)
    if not app or not _can_access_application(request.user, app):
        raise Http404("Application not found.")
    if not _is_report_ready(app):
        raise Http404("Loan XAI Decision PDF report is only available after State Officer Approved or Rejected the loan.")
    loan_reports = list(app.get("loan_decision_reports") or [])
    if not loan_reports and app.get("loan_decision_report"):
        loan_reports = [app["loan_decision_report"]]
    report = next((r for r in loan_reports if int(r.get("revision", 0)) == int(revision)), None)
    if not report or not report.get("record_id"):
        raise Http404("Loan XAI Decision PDF not found.")
    slug = "approved" if report.get("kind") == "loan_approved" else "rejected"
    return _decrypt_pdf_record_response(report["record_id"], f"loan-{slug}-xai-{app_id}-rev{revision}.pdf")


@approved_required
def download_department_report_pdf(request, citizen_id, dept_key, revision):
    role = role_for(request.user)
    if role == "public":
        cp = repository.get_citizen_profile(citizen_id, email=_user_email(request.user))
        if not cp or (str(cp.get("user_id")) != str(citizen_id) and str(request.user.pk) != str(citizen_id)):
            raise Http404("Report not found.")
    else:
        cp = repository.get_citizen_profile(citizen_id)
    dept_entry = ((cp or {}).get("departments") or {}).get(dept_key) or {}
    dept_reports = list(dept_entry.get("reports") or [])
    if not dept_reports and dept_entry.get("latest_report"):
        dept_reports = [dept_entry["latest_report"]]
    report = next((r for r in dept_reports if int(r.get("revision", 0)) == int(revision)), None)
    if not report or not report.get("record_id"):
        raise Http404("Department 3-page PDF report not found.")
    return _decrypt_pdf_record_response(report["record_id"], f"dept-{dept_key}-{citizen_id}-rev{revision}.pdf")


# --- Preserved Security Benchmarks, Pinata IPFS & Blockchain Ledger ---

@role_required("state_officer")
def benchmarks(request):
    runs = list(reversed(repository.all_benchmarks()))
    return render(request, "governance/benchmarks.html", {"runs": runs})


@role_required("state_officer")
def benchmark_run(request):
    form = BenchmarkForm(request.POST or None)
    result = None
    if request.method == "POST" and form.is_valid():
        try:
            result = run_benchmark(
                request.user,
                form.cleaned_data["benchmark_input"],
                form.cleaned_data["notes"],
            )
            if result.get("record", {}).get("status") == "Confirmed":
                messages.success(request, "Benchmark evaluated. Proposed Trivium PQC performance measured and verified.")
        except Exception as exc:
            messages.error(request, str(exc))
    elif not result:
        all_runs = repository.all_benchmarks()
        if all_runs:
            result = all_runs[-1]

    existing_data = None
    proposed_data = None
    enc_diff = dec_diff = mem_diff = thr_diff = cpu_diff = 0

    if result and "results" in result:
        for r in result["results"]:
            if r["algorithm"] == "ChaCha20":
                existing_data = r
            else:
                proposed_data = r
        if not existing_data and len(result["results"]) > 0:
            existing_data = result["results"][0]
        if not proposed_data and len(result["results"]) > 1:
            proposed_data = result["results"][1]
        if existing_data and proposed_data:
            enc_diff = round(max(0, (existing_data["encryption_ms"] - proposed_data["encryption_ms"]) / max(existing_data["encryption_ms"], 1e-6) * 100), 1)
            dec_diff = round(max(0, (existing_data["decryption_ms"] - proposed_data["decryption_ms"]) / max(existing_data["decryption_ms"], 1e-6) * 100), 1)
            mem_diff = round(max(0, (existing_data["memory_kb"] - proposed_data["memory_kb"]) / max(existing_data["memory_kb"], 1e-6) * 100), 1)
            thr_diff = round(max(0, (proposed_data["throughput_mbps"] - existing_data["throughput_mbps"]) / max(existing_data["throughput_mbps"], 1e-6) * 100), 1)
            cpu_diff = round(max(0, (existing_data["cpu_percent"] - proposed_data["cpu_percent"]) / max(existing_data["cpu_percent"], 1e-6) * 100), 1)

    return render(
        request,
        "governance/benchmark.html",
        {
            "form": form,
            "result": result,
            "existing_data": existing_data,
            "proposed_data": proposed_data,
            "enc_diff": enc_diff,
            "dec_diff": dec_diff,
            "mem_diff": mem_diff,
            "thr_diff": thr_diff,
            "cpu_diff": cpu_diff,
        },
    )


@role_required("district_officer", "state_officer")
def transactions(request):
    role = role_for(request.user)
    records = visible_transaction_records(request.user)
    scope_label = (
        "All Edge (Public) Pinata Transactions"
        if role == "district_officer"
        else "All Fog (District Officer) Pinata Transactions"
    )
    return render(
        request,
        "governance/transactions.html",
        {"records": records, "role": role, "scope_label": scope_label},
    )


@role_required("district_officer", "state_officer")
def record_detail(request, record_id):
    record = next(
        (item for item in visible_transaction_records(request.user) if item["record_id"] == record_id),
        None,
    )
    if not record:
        raise Http404("Record not found.")
    try:
        payload = json.loads(ProposedTrivium.decrypt(record["encrypted_payload"]).decode("utf-8"))
    except Exception:
        messages.error(request, "This encrypted record could not be authenticated.")
        payload = None
    return render(
        request,
        "governance/record_detail.html",
        {"record": record, "payload": payload},
    )


@approved_required
def download_citizen_report_pdf(request, citizen_id, revision):
    role = role_for(request.user)
    if role == "public":
        cp = repository.get_citizen_profile(citizen_id, email=_user_email(request.user))
        if not cp or (str(cp.get("user_id")) != str(citizen_id) and str(request.user.pk) != str(citizen_id)):
            raise Http404("Report not found.")
    else:
        cp = repository.get_citizen_profile(citizen_id)
    if not cp or cp.get("report_visible") is not True:
        raise Http404("PDF report is only available after Fog department review and generation.")
    report = next((r for r in (cp.get("reports") or []) if int(r.get("revision", 0)) == int(revision)), None)
    if not report or not report.get("record_id"):
        raise Http404("Report PDF not found.")
    return _decrypt_pdf_record_response(report["record_id"], f"xai-citizen-{citizen_id}-rev{revision}.pdf")


@approved_required
def files(request):
    role = role_for(request.user)
    if role == "public":
        u_email = _user_email(request.user)
        apps = repository.applications_for_public(request.user.pk, email=u_email)
        cps = [repository.get_citizen_profile(request.user.pk, email=u_email)]
    elif role == "district_officer":
        apps = repository.applications_for_district_officer(request.user.pk)
        cps = repository.all_citizen_profiles()
    else:
        apps = repository.all_applications()
        cps = repository.all_citizen_profiles()

    report_items = []
    seen_record_ids = set()
    user_buckets = {}

    def _ensure_bucket(cid, name="", email="", district="-"):
        key = str(cid or email or "unknown")
        if key not in user_buckets:
            user_buckets[key] = {
                "citizen_id": key,
                "display_name": name or email or f"Citizen {key}",
                "email": email or "",
                "district": district or "-",
                "overall_count": 0,
                "dept_count": 0,
                "loan_count": 0,
                "total_reports": 0,
                "items": [],
            }
        else:
            b = user_buckets[key]
            if name and b["display_name"].startswith("Citizen "):
                b["display_name"] = name
            if email and not b["email"]:
                b["email"] = email
            if district and district != "-" and b["district"] == "-":
                b["district"] = district
        return user_buckets[key]

    # 1. Edge-User Overall Verification PDFs + Individual Department PDFs
    ensured_cps = []
    for cp in cps:
        if cp and cp.get("user_id"):
            cp = ensure_reviewed_department_reports(cp["user_id"]) or cp
        if cp:
            ensured_cps.append(cp)

    for cp in ensured_cps:
        cid = str(cp.get("user_id"))
        citizen_name = cp.get("full_name") or cp.get("applicant_name") or cid
        bucket = _ensure_bucket(cid, citizen_name, cp.get("applicant_email", ""), cp.get("district", "-"))

        if cp.get("report_visible") is True and cp.get("latest_report"):
            rep = cp["latest_report"]
            if rep.get("record_id") not in seen_record_ids:
                seen_record_ids.add(rep.get("record_id"))
                depts_map = cp.get("departments") or {}
                rejected_depts = [
                    d["name"] for d in DISTRICT_DEPARTMENTS
                    if (depts_map.get(d["key"]) or {}).get("status") == "Rejected"
                ]
                item = {
                    "kind": "citizen",
                    "badge": "Overall Edge-User Report",
                    "application_id": f"CIT-{cid}",
                    "citizen_id": cid,
                    "title": f"Overall Edge-User Verification Report - {citizen_name}",
                    "subtitle": f"Rejected Depts: {', '.join(rejected_depts)}" if rejected_depts else "All Reviewed Departments Passed / No Rejections",
                    "applicant_name": citizen_name,
                    "revision": rep.get("revision", 1),
                    "average_score": rep.get("average_score"),
                    "standalone_xai_decision": rep.get("standalone_xai_decision"),
                    "generated_at": rep.get("generated_at", ""),
                    "record_id": rep.get("record_id"),
                    "file_cid": rep.get("pdf_cid"),
                }
                report_items.append(item)
                bucket["items"].append(item)
                bucket["overall_count"] += 1

        for d in DISTRICT_DEPARTMENTS:
            d_entry = (cp.get("departments") or {}).get(d["key"]) or {}
            d_rep = d_entry.get("latest_report")
            if d_rep and d_rep.get("record_id") and d_rep.get("record_id") not in seen_record_ids:
                seen_record_ids.add(d_rep.get("record_id"))
                item = {
                    "kind": "department",
                    "badge": f"Department PDF ({d_rep.get('status', 'Reviewed')})",
                    "application_id": f"DEPT-{d['key'].upper()}-{cid}",
                    "citizen_id": cid,
                    "dept_key": d["key"],
                    "title": f"{d['name']} - Detailed XAI Report",
                    "subtitle": d_rep.get("decision_reason", ""),
                    "applicant_name": citizen_name,
                    "revision": d_rep.get("revision", 1),
                    "average_score": d_rep.get("department_score"),
                    "standalone_xai_decision": d_rep.get("status"),
                    "generated_at": d_rep.get("generated_at", ""),
                    "record_id": d_rep.get("record_id"),
                    "file_cid": d_rep.get("pdf_cid"),
                }
                report_items.append(item)
                bucket["items"].append(item)
                bucket["dept_count"] += 1

    # 2. Loan Approved XAI Report / Loan Rejected XAI Report PDFs (Only after Cloud decides!)
    for app in apps:
        if _is_report_ready(app):
            lrep = app["loan_decision_report"]
            if lrep.get("record_id") in seen_record_ids:
                continue
            seen_record_ids.add(lrep.get("record_id"))
            is_approved = lrep.get("kind") == "loan_approved"
            cid = str(app.get("applicant_id"))
            dossier = app.get("citizen_dossier") or {}
            bucket = _ensure_bucket(
                cid,
                dossier.get("full_name") or app.get("applicant_name"),
                app.get("applicant_email", ""),
                dossier.get("district", "-"),
            )
            item = {
                "kind": lrep.get("kind", "application"),
                "badge": lrep.get("title", "Loan XAI Report"),
                "application_id": app["application_id"],
                "citizen_id": cid,
                "title": f"{lrep.get('title')}: {app.get('application_category')} - {app.get('scheme_or_purpose')}",
                "subtitle": f"Cloud Verdict: {'Approved' if is_approved else 'Rejected'} | Standalone XAI: {lrep.get('standalone_xai_decision')}",
                "applicant_name": app.get("applicant_name"),
                "revision": lrep.get("revision", 1),
                "average_score": lrep.get("average_score"),
                "standalone_xai_decision": lrep.get("decision", ""),
                "generated_at": lrep.get("generated_at", ""),
                "record_id": lrep.get("record_id"),
                "file_cid": lrep.get("pdf_cid"),
            }
            report_items.append(item)
            bucket["items"].append(item)
            bucket["loan_count"] += 1

    for b in user_buckets.values():
        b["items"].sort(key=lambda r: r.get("generated_at", ""), reverse=True)
        b["total_reports"] = len(b["items"])

    selected_citizen_id = request.GET.get("citizen_id", "").strip()
    user_query = request.GET.get("q", "").strip()
    citizen_users = [b for b in user_buckets.values() if b["total_reports"] > 0]
    if user_query:
        ql = user_query.lower()
        citizen_users = [
            b for b in citizen_users
            if ql in b["display_name"].lower() or ql in b["email"].lower() or ql in b["citizen_id"].lower() or ql in b["district"].lower()
        ]
    citizen_users.sort(key=lambda b: b["display_name"].lower())

    if role in ("district_officer", "state_officer"):
        if selected_citizen_id:
            selected_user = user_buckets.get(selected_citizen_id)
            visible_items = selected_user["items"] if selected_user else []
            show_user_selector = False
        else:
            selected_user = None
            visible_items = []
            show_user_selector = True
    else:
        selected_user = None
        report_items.sort(key=lambda r: r.get("generated_at", ""), reverse=True)
        visible_items = report_items
        show_user_selector = False

    return render(
        request,
        "governance/files.html",
        {
            "files": visible_items,
            "role": role,
            "show_user_selector": show_user_selector,
            "citizen_users": citizen_users,
            "selected_user": selected_user,
            "user_query": user_query,
        },
    )


@approved_required
def download_file(request, record_id, mode):
    if mode not in ("encrypted", "decrypted"):
        raise Http404("Download mode not found.")
    record = next(
        (item for item in visible_records(request.user) if item["record_id"] == record_id),
        None,
    )
    if not record or not _can_access_record(request.user, record):
        raise Http404("File not found.")
    if not record.get("file_cid"):
        raise Http404("This operation has no file.")
    try:
        ciphertext = PinataService.fetch_file(record["file_cid"])
        if mode == "encrypted":
            return FileResponse(
                io.BytesIO(ciphertext),
                as_attachment=True,
                filename=f"encrypted-{record_id[:12]}.bin",
                content_type="application/octet-stream",
            )
        payload = json.loads(ProposedTrivium.decrypt(record["encrypted_payload"]).decode("utf-8"))
        metadata = record.get("file_meta") or {}
        plaintext = ProposedTrivium.decrypt_file(
            ciphertext,
            metadata["iv"],
            metadata["mac"],
            metadata.get("key_version", 1),
            kem_ct=metadata.get("kem_ct"),
            kem_sk=metadata.get("kem_sk"),
        )
        filename = get_valid_filename(payload.get("original_filename", "decrypted.bin"))
        content_type = "application/pdf" if filename.lower().endswith(".pdf") else "application/octet-stream"
        return FileResponse(
            io.BytesIO(plaintext),
            as_attachment=True,
            filename=filename or "decrypted.bin",
            content_type=content_type,
        )
    except Exception:
        messages.error(request, "The file could not be retrieved or authenticated.")
        return redirect("files")
