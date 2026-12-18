from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("accounts/login/", auth_views.LoginView.as_view(template_name="governance/login.html"), name="login"),
    path("accounts/signup/", views.signup, name="signup"),
    path("accounts/logout/", views.logout_view, name="logout"),

    # Edge Layer (Public)
    path("citizen/dossier/", views.citizen_dossier, name="citizen-dossier"),
    path("citizen/dossier/<str:dept_key>/", views.citizen_department_submit, name="citizen-department-submit"),
    path("citizen/apply/", views.apply_service, name="apply-service"),

    # Fog Layer (District Officer)
    path("fog/departments/", views.fog_department_reviews, name="fog-departments"),
    path("fog/departments/<str:citizen_id>/<str:dept_key>/", views.fog_review_department, name="fog-review-department"),
    path("fog/citizen/<str:citizen_id>/generate-pdf/", views.fog_generate_citizen_pdf, name="fog-generate-citizen-pdf"),
    path("fog/users/", views.fog_users, name="fog-users"),
    path("fog/users/<int:profile_id>/<str:action>/", views.fog_manage_user, name="fog-manage-user"),
    path("edits/<str:edit_id>/fog/", views.fog_review_edit, name="fog-review-edit"),

    # Cloud Layer (State Officer)
    path("state/margins/", views.state_margins, name="state-margins"),
    path("state/batch/", views.cloud_batch_process, name="cloud-batch"),
    path("state/export/", views.cloud_export_csv, name="cloud-export-csv"),
    path("edits/<str:edit_id>/cloud/", views.cloud_review_edit, name="cloud-review-edit"),
    path("team/", views.team, name="team"),
    path("team/<int:profile_id>/<str:action>/", views.cloud_manage_user, name="cloud-manage-user"),

    # Applications & PDF Reports (Loan Approved/Rejected XAI + Citizen Overall + 3-Page Dept PDFs)
    path("applications/<str:app_id>/", views.application_detail, name="application-detail"),
    path("applications/<str:app_id>/delete/", views.cloud_delete_application, name="cloud-delete-application"),
    path("applications/<str:app_id>/report/<int:revision>/", views.download_report_pdf, name="download-report-pdf"),
    path("citizen/<str:citizen_id>/report/<int:revision>/", views.download_citizen_report_pdf, name="download-citizen-report-pdf"),
    path("citizen/<str:citizen_id>/dept/<str:dept_key>/report/<int:revision>/", views.download_department_report_pdf, name="download-department-report-pdf"),

    # Preserved Security Benchmarks, Pinata IPFS & Blockchain
    path("benchmarks/", views.benchmarks, name="benchmarks"),
    path("benchmarks/run/", views.benchmark_run, name="benchmark-run"),
    path("transactions/", views.transactions, name="transactions"),
    path("records/<str:record_id>/", views.record_detail, name="record-detail"),
    path("files/", views.files, name="files"),
    path("files/<str:record_id>/<str:mode>/", views.download_file, name="download-file"),
]
