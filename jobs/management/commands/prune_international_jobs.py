from django.core.management.base import BaseCommand

from jobs.management.commands.fetch_jobs import hide_disallowed_international_jobs


class Command(BaseCommand):
    help = "Hide international imports without verified worldwide eligibility and a direct form."

    def handle(self, *args, **options):
        hidden = hide_disallowed_international_jobs()
        self.stdout.write(self.style.SUCCESS(f"Hid {hidden} international job(s)"))
