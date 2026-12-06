from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("jobs", "0043_job_application_statuses"),
    ]

    operations = [
        migrations.AlterField(
            model_name="jobapplication",
            name="applied_at",
            field=models.DateTimeField(
                blank=True,
                help_text="When the user applied; null while the job is only saved",
                null=True,
            ),
        ),
    ]
