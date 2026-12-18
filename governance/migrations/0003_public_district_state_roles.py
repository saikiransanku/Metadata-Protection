from django.db import migrations, models


ROLE_MIGRATION_MAP = {
    "central_government": "state_officer",
    "administrator": "state_officer",
    "state_government": "district_officer",
    "dgo": "district_officer",
    "district_collector": "public",
    "tdo": "public",
}


def forwards_migrate_roles(apps, schema_editor):
    Profile = apps.get_model("governance", "Profile")
    for old_role, new_role in ROLE_MIGRATION_MAP.items():
        Profile.objects.filter(role=old_role).update(role=new_role)


def backwards_migrate_roles(apps, schema_editor):
    reverse_map = {
        "state_officer": "central_government",
        "district_officer": "state_government",
        "public": "district_collector",
    }
    Profile = apps.get_model("governance", "Profile")
    for new_role, old_role in reverse_map.items():
        Profile.objects.filter(role=new_role).update(role=old_role)


class Migration(migrations.Migration):

    dependencies = [
        ("governance", "0002_update_governance_roles"),
    ]

    operations = [
        migrations.AlterField(
            model_name="profile",
            name="role",
            field=models.CharField(
                choices=[
                    ("state_officer", "State Officer (Cloud Layer - Policy & Margins)"),
                    ("district_officer", "District Officer (Fog Layer - Multi-Department)"),
                    ("public", "Public (Edge Layer - Citizen)"),
                ],
                default="public",
                max_length=24,
            ),
        ),
        migrations.RunPython(forwards_migrate_roles, backwards_migrate_roles),
    ]
