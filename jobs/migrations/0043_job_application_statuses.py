from django.db import migrations, models


def migrate_application_statuses(apps, schema_editor):
    JobApplication = apps.get_model("jobs", "JobApplication")
    JobApplication.objects.filter(status="reviewed").update(status="in_review")
    JobApplication.objects.filter(status__in=["rejected", "accepted"]).update(status="done")


class Migration(migrations.Migration):

    dependencies = [
        ("jobs", "0042_user_job_matches"),
    ]

    operations = [
        migrations.RunPython(migrate_application_statuses, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="jobapplication",
            name="status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("saved", "Saved"),
                    ("applied", "Applied"),
                    ("in_review", "In review"),
                    ("interview", "Interview"),
                    ("done", "Done"),
                ],
                default="applied",
                max_length=20,
            ),
        ),
    ]
