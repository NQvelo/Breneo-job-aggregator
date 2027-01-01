"""Filter in SQL, stream lean scoring rows and materialize only the winning cards."""

from __future__ import annotations

from heapq import nlargest
from itertools import islice

from django.db import connections
from django.db.models import BooleanField, Q
from django.db.models.expressions import RawSQL

from .job_search import apply_search
from .location_resolver import georgia_country_jobs_q
from .match_score import SENIORITY_RANK, score_job
from .applied_jobs import active_applied_job_ids
from .models import Job, scorable_skills_q, visible_jobs_q

_SCORE_FIELDS = (
    "id", "posted_at", "title", "role_category", "role_family", "skills_required",
    "seniority", "min_years_experience", "industry_tags", "languages_required",
    "work_mode", "salary_max", "salary_currency", "salary_period",
)

_CARD_FIELDS = (
    "id",
    "title",
    "location",
    "posted_at",
    "skills_required",
    "seniority",
    "min_years_experience",
    "industry_tags",
    "languages_required",
    "is_active",
    "salary", "salary_min", "salary_max", "salary_currency", "salary_period",
    "role_family", "role_category",
    "work_mode",
    "workplace_type",
    "raw",
    "company__name",
    "company__logo",
    "company__logo_upload",
    "company__employer_created",
)


def seniority_window(user_seniority: str) -> list[str] | None:
    """Levels within one step of the user. None when the user level is unknown."""
    if user_seniority not in SENIORITY_RANK:
        return None
    index = SENIORITY_RANK[user_seniority]
    return [
        level
        for level, rank in SENIORITY_RANK.items()
        if abs(rank - index) <= 1
    ]


def _apply_skill_overlap(qs, skills: list[str]):
    """Require overlap only for full-weight skill lists."""
    unscored = ~scorable_skills_q()
    vendor = connections[qs.db].vendor
    if vendor == "postgresql":
        shared = Q()
        for skill in skills:
            shared |= Q(skills_required__contains=[skill])
        return qs.filter(unscored | shared)
    table = Job._meta.db_table
    placeholders = ", ".join(["%s"] * len(skills))
    sql = (
        f"EXISTS (SELECT 1 FROM json_each({table}.skills_required) "
        f"WHERE json_each.value IN ({placeholders}))"
    )
    return qs.annotate(
        _shared_skill=RawSQL(sql, list(skills), output_field=BooleanField())
    ).filter(unscored | Q(_shared_skill=True))


def _exclude_applied(qs, user_id: str | None):
    applied = active_applied_job_ids(user_id)
    return qs.exclude(id__in=applied) if applied else qs


def candidate_jobs(
    scope: str,
    user_seniority: str,
    user_skills: list[str],
    user_id: str | None = None,
):
    if scope == "georgia":
        qs = Job.objects.filter(georgia_country_jobs_q())
    elif scope == "worldwide":
        qs = Job.objects.exclude(georgia_country_jobs_q())
    else:
        raise ValueError("scope must be georgia or worldwide")
    qs = _exclude_applied(qs.filter(visible_jobs_q()), user_id)
    # Profile seniority and skills affect scoring; do not lose eligible roles before scoring.
    return qs.order_by()


def _apply_match_window(qs, user_seniority: str, user_skills: list[str]):
    window = seniority_window(user_seniority)
    if window is not None:
        qs = qs.filter(
            Q(seniority__in=window)
            | Q(seniority__isnull=True)
            | Q(seniority="")
            | Q(seniority="unknown")
        )
    if user_skills:
        qs = _apply_skill_overlap(qs, user_skills)
    return qs


def search_candidate_jobs(
    user_seniority: str,
    user_skills: list[str],
    filters: dict,
    user_id: str | None = None,
):
    base = _exclude_applied(Job.objects.filter(visible_jobs_q()), user_id)
    # Manual search uses only explicit filters; matching affects rank, not visibility.
    ordered, _ = apply_search(base, filters)
    return ordered.order_by() if filters["sort"] == "relevance" else ordered


def rank_key(job, score):
    posted = job.posted_at.timestamp() if job.posted_at else float("-inf")
    return score.match_percent, score.affinity, posted, job.id


def ranked_scores(qs, snapshot, limit, *, search_sort=None, keep_ids=()):
    """Preserve explicit search ordering. Relevance considers every eligible row."""
    retained = {}
    related = []
    retained_related = {}

    def scored():
        for job in qs.values_list(*_SCORE_FIELDS, named=True).iterator(chunk_size=500):
            score = score_job(job, snapshot)
            if search_sort is None and not score.recommendable:
                continue
            # Zero-scored vacancies remain legitimate manual search results.
            if search_sort is None and score.related:
                related.append((rank_key(job, score), score))
                if job.id in keep_ids:
                    retained_related[job.id] = score
                continue
            if job.id in keep_ids:
                retained[job.id] = score
            yield rank_key(job, score), score

    if search_sort in (None, "relevance"):
        rows = nlargest(limit, scored(), key=lambda row: row[0])
        if not rows and related:
            rows = nlargest(limit, related, key=lambda row: row[0])
            retained = retained_related
    else:
        rows = islice(scored(), limit)
    return {key[-1]: score for key, score in rows} | retained


def match_cards(queryset):
    return queryset.select_related("company").only(*_CARD_FIELDS)
