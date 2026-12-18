def workspace_context(request):
    role = None
    display_role = None
    approved = False
    if request.user.is_authenticated:
        if request.user.is_superuser:
            role = "state_officer"
            display_role = "State Officer (Cloud Layer - Policy & Margins)"
            approved = True
        else:
            profile = getattr(request.user, "governance_profile", None)
            if profile:
                role = profile.role
                display_role = profile.get_role_display()
                approved = profile.approved
    return {
        "workspace_role": role,
        "workspace_role_label": display_role,
        "workspace_approved": approved,
    }
