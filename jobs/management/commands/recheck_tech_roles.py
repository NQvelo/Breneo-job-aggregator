from collections import Counter

from django.core.management.base import BaseCommand
from django.db import transaction

from jobs.models import Job
from jobs.tech_roles import is_tech_role


class Command(BaseCommand):
    help = "Reapply the current tech catalog rules without changing job status or application history."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Write changes. Default is a preview.")

    @transaction.atomic
    def handle(self, *args, **options):
        rows = Job.objects.order_by("pk")
        if options["apply"]:
            rows = rows.select_for_update()
        changed = []
        counts = Counter()
        for job in rows.only("title", "description", "is_tech_role").iterator(chunk_size=250):
            eligible = is_tech_role(job.title, job.description)
            if job.is_tech_role != eligible:
                job.is_tech_role = eligible
                changed.append(job)
                counts["admit" if eligible else "exclude"] += 1
        if options["apply"] and changed:
            Job.objects.bulk_update(changed, ["is_tech_role"], batch_size=250)
        self.stdout.write(f"apply={options['apply']} admit={counts['admit']} exclude={counts['exclude']}")
