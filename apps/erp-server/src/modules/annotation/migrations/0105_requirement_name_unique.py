"""Keep historical records and disambiguate names before enforcing uniqueness."""

from django.db import migrations, models
from django.db.models.functions import Lower, NullIf

WHITESPACE = (
    " \t\n\r\v\f\x1c\x1d\x1e\x1f\x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004"
    "\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
)


def name_key(expression):
    return NullIf(
        Lower(models.Func(expression, models.Value(WHITESPACE), function="BTRIM")), models.Value("")
    )


def disambiguate_names(apps, schema_editor):
    requirement = apps.get_model("annotation", "ProjectRequirement")
    rows = requirement.objects.using(schema_editor.connection.alias)
    named = rows.annotate(normalized_name=name_key("name"))
    duplicates = list(
        named.exclude(normalized_name=None)
        .values("normalized_name")
        .annotate(total=models.Count("pk"))
        .filter(total__gt=1)
    )
    for group in duplicates:
        records = list(named.filter(normalized_name=group["normalized_name"]).order_by("pk"))
        for record in records[1:]:
            base = record.name.strip(WHITESPACE)
            identifier = record.requirement_code or f"ID-{record.pk}"
            suffix = f"（{identifier}）"
            candidate = base[: 200 - len(suffix)] + suffix
            attempt = 0
            while (
                named.exclude(pk=record.pk)
                .filter(normalized_name=name_key(models.Value(candidate)))
                .exists()
            ):
                attempt += 1
                suffix = f"（{identifier}-{record.pk}-{attempt}）"
                candidate = base[: 200 - len(suffix)] + suffix
            rows.filter(pk=record.pk).update(name=candidate, version=models.F("version") + 1)


class Migration(migrations.Migration):
    # Commit data updates before creating the expression index (deferred FK triggers).
    atomic = False

    dependencies = [("annotation", "0104_merge_20261104_1106")]
    operations = [
        migrations.RunPython(disambiguate_names, migrations.RunPython.noop, atomic=True),
        migrations.AddConstraint(
            model_name="projectrequirement",
            constraint=models.UniqueConstraint(
                name_key("name"), name="requirement_name_normalized_uq"
            ),
        ),
    ]
