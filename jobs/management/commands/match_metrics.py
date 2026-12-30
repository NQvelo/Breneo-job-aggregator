import json

from django.core.management.base import BaseCommand

from jobs.match_metrics import metrics


class Command(BaseCommand):
    help = "Observed save/apply rates by rank improvement among visible home cards, seven-day last touch."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=28, choices=range(1, 84))
        parser.add_argument("--include-recent", action="store_true", help="Include incomplete seven-day windows.")

    def handle(self, *args, **options):
        recent = options["include_recent"]
        self.stdout.write(json.dumps(dict(days=options["days"], includes_incomplete=recent,
                                          groups=list(metrics(options["days"], recent)))))
