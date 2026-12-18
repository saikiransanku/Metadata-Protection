from django.db import migrations, models


ROLE_MIGRATION_MAP = {
    "administrator": "central_government",
    "dgo": "state_government",
    "tdo": "district_collector",
}


def forwards_migrate_roles(apps, schema_editor):
    Profile = apps.get_model("governance", "Profile")
    for old_role, new_role in ROLE_MIGRATION_MAP.items():
        Profile.objects.filter(role=old_role).update(role=new_role)


def backwards_migrate_roles(apps, schema_editor):
    Profile = apps.get_model("governance", "Profile")
    for old_role, new_role in ROLE_MIGRATION_MAP.items():
        Profile.objects.filter(role=new_role).update(role=old_role)


class Migration(migrations.Migration):

    dependencies = [
        ("governance", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="profile",
            name="role",
            field=models.CharField(
                choices=[
                    ("central_government", "Central Government (Cloud - National Level)"),
                    ("state_government", "State Government (Fog - State Level)"),
                    ("district_collector", "District Collector (Edge - District Level)"),
                ],
                default="district_collector",
                max_length=24,
            ),
        ),
        migrations.RunPython(forwards_migrate_roles, backwards_migrate_roles),
    ]
