from django.db import migrations, models


def mark_tech_roles(apps, schema_editor):
    from jobs.tech_roles import is_tech_role

    jobs = apps.get_model("jobs", "Job").objects.using(schema_editor.connection.alias)
    batch = []
    rows = jobs.order_by("pk").values_list("pk", "title", "description")
    for pk, title, description in rows.iterator(chunk_size=250):
        if is_tech_role(title, description):
            batch.append(pk)
        if len(batch) >= 250:
            jobs.filter(pk__in=batch).update(is_tech_role=True)
            batch.clear()
    if batch:
        jobs.filter(pk__in=batch).update(is_tech_role=True)


class Migration(migrations.Migration):
    dependencies = [("jobs", "0050_industry_source")]
    operations = [
        migrations.AddField(
            model_name="job",
            name="is_tech_role",
            field=models.BooleanField(default=False, db_default=False, editable=False),
        ),
        migrations.RunPython(mark_tech_roles, migrations.RunPython.noop),
    ]
