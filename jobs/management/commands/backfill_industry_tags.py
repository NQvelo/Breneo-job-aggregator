from collections import Counter, defaultdict

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from jobs.industry_rules import shareable
from jobs.job_industry import consensus, direct
from jobs.models import Job, visible_jobs_q


class Command(BaseCommand):
    help = "Reclassify job industries offline. Preserve manually entered tags and update only industry fields."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument("--all", action="store_true")
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        if options["limit"] < 1:
            raise CommandError("Expected a positive limit")
        qs = Job.objects.select_related("company").only(
            "industry_tags", "industry_source", "title", "description", "raw",
            "company_id", "company__name", "company__additional_details",
        ).order_by("-fetched_at", "-pk")
        if not options["dry_run"]:
            qs = qs.select_for_update(of=("self",))
        jobs = list(qs if options["all"] else qs[:options["limit"]])
        visible = set(Job.objects.filter(visible_jobs_q()).values_list("pk", flat=True))
        evidence = defaultdict(set)
        if not options["all"]:
            for company_id, tags, source in Job.objects.filter(
                company_id__in={j.company_id for j in jobs}
            ).exclude(pk__in=[j.pk for j in jobs]).values_list("company_id", "industry_tags", "industry_source"):
                evidence[company_id].add((tags, source))
        predictions = {}
        for job in jobs:
            result = direct(job)
            predictions[job.pk] = result
            evidence[job.company_id].add(result)
        shared = {key: consensus(values) for key, values in evidence.items()}
        stats, live, changed = Counter(), Counter(), []
        for job in jobs:
            tags, source = predictions[job.pk]
            if not tags and shared[job.company_id] and job.company_id and shareable(job.company.name):
                tags, source = shared[job.company_id], "company_history"
            stats[source or "unknown"] += 1
            if job.pk in visible:
                live[source or "unknown"] += 1
            if (job.industry_tags or "", job.industry_source) != (tags, source):
                job.industry_tags, job.industry_source = tags, source
                changed.append(job)
        if not options["dry_run"] and changed:
            Job.objects.bulk_update(changed, ["industry_tags", "industry_source"], batch_size=150)
        self.stdout.write(f"dry_run={options['dry_run']} processed={len(jobs)} changed={len(changed)}")
        self.stdout.write(f"all={dict(stats)} visible={dict(live)}")
