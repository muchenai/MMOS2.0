from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("annotation", "0065_project_role_assignments")]
    operations = [
        migrations.RemoveField(model_name="project", name="pa"),
        migrations.RemoveField(model_name="project", name="qa_lead"),
    ]
