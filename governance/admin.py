from django.contrib import admin

from .models import Profile


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "organization", "approved", "created_at")
    list_filter = ("role", "approved")
    search_fields = ("user__username", "user__email", "organization")
    actions = ("approve_selected",)

    @admin.action(description="Approve selected access requests")
    def approve_selected(self, request, queryset):
        queryset.update(approved=True)
