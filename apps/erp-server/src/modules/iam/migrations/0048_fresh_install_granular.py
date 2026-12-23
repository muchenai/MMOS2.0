"""Fresh installs start in GRANULAR (LEGACY permission-mode retirement, step 1C).

Only a database with nothing to convert is switched: no user, no Django group
permission, no role binding and no permission scope. That is exactly a database that
has just run the full migration graph. Every existing database is left untouched: the
production and LAN databases are already GRANULAR, and any other LEGACY database must
still be converted explicitly with ``permission_cutover``. The reverse is a no-op,
because a fresh database has no LEGACY grants to return to.
"""

from django.db import migrations


def fresh_install_granular(apps, schema_editor):
    alias = schema_editor.connection.alias
    row = (
        apps.get_model("iam", "BusinessPermissionCutover").objects.using(alias).filter(pk=1).first()
    )
    if row is None or row.mode != "LEGACY":
        return
    sources = (
        apps.get_model("iam", "User").objects.using(alias),
        apps.get_model("auth", "Group").permissions.through.objects.using(alias),
        apps.get_model("iam", "AuthorizationBinding").objects.using(alias),
        apps.get_model("iam", "PermissionScope").objects.using(alias),
    )
    if any(queryset.exists() for queryset in sources):
        return
    row.mode = "GRANULAR"
    row.mapping = {"origin": "fresh_install"}
    row.save(update_fields=["mode", "mapping"])


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("iam", "0047_cligrant_high_risk_confirmed_at"),
    ]

    operations = [migrations.RunPython(fresh_install_granular, migrations.RunPython.noop)]
