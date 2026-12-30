"""Per-candidate content preferences from implicit feedback. No provider or training job."""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from hashlib import sha256
import json

from django.db.models import Case, F, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from .match_roles import resolve_role
from .match_score import parse_industry_tags
from .models import JOB_DEADLINE_TZ, Job, JobApplication, JobDetailView, MatchImpression
from .skill_variants import required_skills

WINDOW_DAYS = 90
HALF_LIFE_DAYS = 30
SAMPLE_LIMIT = 100
VIEW, SAVE, APPLY = 1, 3, 6
# Three units of prior evidence shrink small samples towards zero.
PRIOR = 3
_FEATURE_WEIGHTS = {"specialty": 3, "family": 1, "mode": 2, "industry": 2, "skill": 2}


def georgia_date(when=None):
    return (when or timezone.now()).astimezone(JOB_DEADLINE_TZ).date()


def record_view(user_id, job_id):
    today = georgia_date()
    row, created = JobDetailView.objects.get_or_create(
        user_id=user_id, job_id=job_id, defaults={"viewed_on": today},
    )
    if created:
        return True
    return bool(JobDetailView.objects.filter(pk=row.pk, viewed_on__lt=today).update(viewed_on=today))


def purge_expired_views():
    MatchImpression.objects.filter(day__lte=georgia_date() - timedelta(days=WINDOW_DAYS)).delete()
    JobDetailView.objects.filter(viewed_on__lte=georgia_date() - timedelta(days=WINDOW_DAYS)).delete()


def _features(job):
    role = resolve_role(job.title, job.role_category, job.role_family)
    if role.family:
        yield "family", role.family
    if role.specialty:
        yield "specialty", role.specialty
    if job.work_mode in {"remote", "hybrid", "onsite"}:
        yield "mode", job.work_mode
    tags = job.industry_tags
    if isinstance(tags, list):
        tags = ",".join(t for t in tags if isinstance(t, str))
    for tag in parse_industry_tags(tags):
        yield "industry", tag
    for skill in required_skills(job.skills_required):
        yield "skill", skill


@dataclass
class Preferences:
    version: str
    total: float
    counts: Counter
    sources: dict

    def affinity(self, job):
        # A job never endorses itself. Use other jobs to predict interest in this one.
        own_weight, own_features = self.sources.get(job.id, (0, ()))
        denominator = PRIOR + self.total - own_weight
        sums = Counter()
        sizes = Counter()
        for feature in _features(job):
            kind, _ = feature
            sizes[kind] += 1
            sums[kind] += self.counts[feature] - (own_weight if feature in own_features else 0)
        # Average within each feature group so long skill lists cannot dominate.
        points = sum(_FEATURE_WEIGHTS[k] * sums[k] / n for k, n in sizes.items())
        return max(0, round(points / denominator, 4))


def load_preferences(user_id):
    """Bounded queries once per match request or daily refresh, never per candidate job."""
    today = georgia_date()
    start = today - timedelta(days=WINDOW_DAYS - 1)
    views = JobDetailView.objects.filter(user_id=user_id, viewed_on__gte=start).order_by(
        "-viewed_on", "-pk"
    ).values_list("job_id", "viewed_on")[:SAMPLE_LIMIT]
    events = {pk: (VIEW, day) for pk, day in views}

    # Current state is authoritative, including old applications and external confirmations.
    # Transitions to interview/done do not count as new candidate actions.
    actions = JobApplication.objects.filter(
        external_user_id=user_id, withdrawn_at__isnull=True,
    ).annotate(action_at=Case(
        When(status=JobApplication.Status.SAVED, then=F("updated_at")),
        default=Coalesce("applied_at", "created_at"),
    )).filter(action_at__gte=datetime.combine(start, time.min, tzinfo=JOB_DEADLINE_TZ)).order_by(
        "-action_at", "-pk"
    ).values_list("job_id", "status", "action_at")[:SAMPLE_LIMIT]
    for pk, status, when in actions:
        events[pk] = (SAVE if status == JobApplication.Status.SAVED else APPLY, georgia_date(when))

    if not events:
        return None
    rows = Job.objects.filter(pk__in=events).order_by("pk").values_list(
        "id", "title", "role_category", "role_family", "work_mode", "industry_tags", "skills_required",
        named=True,
    )
    counts = Counter()
    sources = {}
    version = sha256()
    total = 0.0
    for job in rows:
        strength, day = events[job.id]
        age = max(0, (today - day).days)
        weight = strength * 0.5 ** (age / HALF_LIFE_DAYS)
        features = tuple(_features(job))
        if not features:
            continue
        sources[job.id] = (weight, features)
        total += weight
        for feature in features:
            counts[feature] += weight
        version.update(json.dumps([job.id, strength, age, features]).encode())
    return Preferences(version.hexdigest(), total, counts, sources) if sources else None


def personalize(snapshot):
    # Never accept learned weights or feedback from a client-supplied profile.
    return replace(snapshot, preferences=load_preferences(snapshot.user_id))
