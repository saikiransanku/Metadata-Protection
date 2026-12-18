from django.conf import settings
from django.db import models


class Profile(models.Model):
    class Role(models.TextChoices):
        STATE_OFFICER = "state_officer", "State Officer (Cloud Layer - Policy & Margins)"
        DISTRICT_OFFICER = "district_officer", "District Officer (Fog Layer - Multi-Department)"
        PUBLIC = "public", "Public (Edge Layer - Citizen)"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="governance_profile"
    )
    role = models.CharField(
        max_length=24, choices=Role.choices, default=Role.PUBLIC
    )
    organization = models.CharField(max_length=160, blank=True)
    approved = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username} · {self.get_role_display()}"


def get_registered_users_for_role(role=None):
    from django.contrib.auth import get_user_model
    User = get_user_model()
    qs = Profile.objects.filter(approved=True).select_related("user").order_by("user__first_name", "user__email")
    if role:
        qs = qs.filter(role=role)
    users = []
    for p in qs:
        name = p.user.get_full_name() or p.user.username
        role_label = p.get_role_display()
        org_part = f" · {p.organization}" if p.organization else ""
        users.append({
            "id": str(p.user.pk),
            "username": p.user.username,
            "name": name,
            "email": p.user.email,
            "role": p.role,
            "role_label": role_label,
            "organization": p.organization,
            "display": f"{name} ({p.user.email}{org_part})",
        })
    return users


def get_user_info(user_id):
    from django.contrib.auth import get_user_model
    User = get_user_model()
    try:
        user = User.objects.select_related("governance_profile").get(pk=user_id)
        profile = getattr(user, "governance_profile", None)
        name = user.get_full_name() or user.username
        role = profile.role if profile else "unknown"
        role_label = profile.get_role_display() if profile else role
        return {
            "id": str(user.pk),
            "username": user.username,
            "name": name,
            "email": user.email,
            "role": role,
            "role_label": role_label,
            "organization": profile.organization if profile else "",
            "display": f"{name} ({user.email})",
        }
    except Exception:
        return None
