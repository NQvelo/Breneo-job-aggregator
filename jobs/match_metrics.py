"""Home impressions and seven-day, last-visible-card attribution. No profile data in tokens."""

from datetime import timedelta

from django.core import signing
from django.db import transaction
from django.db.models import Count, F, Q
from django.utils import timezone

from .match_behavior import georgia_date
from .models import JobApplication, MatchImpression

WINDOW = timedelta(days=7)


def attach_impressions(user_id, rows):
    """Compare the same returned cards ordered with and without personalization."""
    ordered = sorted(rows, key=lambda row: (
        row["base_match_percent"], row["posted_at"] or "", row["id"],
    ), reverse=True)
    positions = {row["id"]: i for i, row in enumerate(ordered, 1)}
    for i, row in enumerate(rows, 1):
        row["impression_token"] = signing.dumps(
            [row["id"], positions[row["id"]], i, row["recommendation_kind"] == "related"],
            salt=f"match-card-v1:{user_id}",
        )


def record_impressions(user_id, tokens):
    if not isinstance(tokens, list) or not 1 <= len(tokens) <= 30:
        raise ValueError
    cards = {}
    for token in tokens:
        if not isinstance(token, str) or len(token) > 512:
            raise ValueError
        job_id, base, rank, related = signing.loads(token, salt=f"match-card-v1:{user_id}", max_age=3600)
        cards[job_id] = (base, rank, related)
    seen = dict(JobApplication.objects.filter(
        external_user_id=user_id, job_id__in=cards, withdrawn_at__isnull=True,
    ).values_list("job_id", "status"))
    now = timezone.now()
    MatchImpression.objects.bulk_create([
        MatchImpression(user_id=user_id, job_id=pk, shown_at=now, day=georgia_date(now),
                        base_position=base, position=rank, related=related, already_saved=pk in seen)
        for pk, (base, rank, related) in cards.items()
        if pk not in seen or seen[pk] == JobApplication.Status.SAVED
    ], ignore_conflicts=True)


def attribute_action(sender, instance, raw, **kwargs):
    if raw or instance.withdrawn_at is not None:
        return
    saved = instance.status == JobApplication.Status.SAVED
    when = instance.updated_at if saved else instance.applied_at
    if not when:
        return
    user, job = instance.external_user_id, instance.job_id

    def credit():
        recent = MatchImpression.objects.filter(
            user_id=user, job_id=job, shown_at__gte=when - WINDOW, shown_at__lte=when,
        ).order_by("-shown_at")
        last = recent.values_list("pk", flat=True).first()
        if last:
            row = MatchImpression.objects.filter(pk=last)
            if saved:
                row.filter(already_saved=False, saved_at=None).update(saved_at=when)
            else:
                row.filter(applied_at=None).update(applied_at=when)

    # Optional analytics must never roll back an application.
    transaction.on_commit(credit, robust=True)


def metrics(days, include_recent=False):
    end = timezone.now()
    if not include_recent:
        end -= WINDOW
    rows = MatchImpression.objects.filter(shown_at__gte=end - timedelta(days=days), shown_at__lt=end)
    for related in (False, True):
        for promoted in (False, True):
            group = rows.filter(related=related)
            condition = Q(position__lt=F("base_position"))
            group = group.filter(condition if promoted else ~condition)
            counts = group.aggregate(impressions=Count("pk"), users=Count("user_id", distinct=True),
                                     can_save=Count("pk", filter=Q(already_saved=False)),
                                     saves=Count("saved_at"), applies=Count("applied_at"))
            for key, denominator in (("saves", "can_save"), ("applies", "impressions")):
                n = counts[denominator]
                counts[key + "_pct"] = round(100 * counts[key] / n, 2) if n else None
            yield dict(related=related, promoted=promoted, **counts)
