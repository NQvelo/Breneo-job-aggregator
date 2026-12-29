"""
Indexed candidate read for per-user job matching.

The database returns at most 300 active jobs. Scoring happens in memory on
that page only. skills_required is GIN-indexed on PostgreSQL; seniority is
btree-indexed. This module never iterates the jobs table.
"""

from __future__ import annotations

from django.db import connections
from django.db.models import BooleanField, F, Q
from django.db.models.expressions import RawSQL

from .job_search import apply_search
from .location_resolver import georgia_country_jobs_q
from .match_score import SENIORITY_RANK
from .applied_jobs import active_applied_job_ids
from .models import Job, scorable_skills_q, visible_jobs_q

CANDIDATE_CAP = 300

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
    """Require overlap only when a job has enough requirements for a skill score."""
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
    """
    Active jobs in scope, capped at 300, newest posted first.

    Seniority: within one level of the user, or null. Skipped when the user
    seniority is unknown. Skill overlap is required only for scorable jobs when the user has skills.
    Jobs the user has already applied to are omitted.
    """
    if scope == "georgia":
        qs = Job.objects.filter(georgia_country_jobs_q())
    elif scope == "worldwide":
        qs = Job.objects.exclude(georgia_country_jobs_q())
    else:
        raise ValueError("scope must be georgia or worldwide")
    qs = _exclude_applied(qs.filter(visible_jobs_q()), user_id)
    qs = _apply_match_window(qs, user_seniority, user_skills)
    return (
        qs.select_related("company")
        .only(*_CARD_FIELDS)
        .order_by(F("posted_at").desc(nulls_last=True), "-id")[:CANDIDATE_CAP]
    )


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
    """
    Active jobs in both scopes that match the search filters and the user's
    skill and seniority window. Each scope is capped at 300, then scored by the caller.
    Jobs the user has already applied to are omitted.
    """
    base = _exclude_applied(Job.objects.filter(visible_jobs_q()), user_id)
    base = _apply_match_window(base, user_seniority, user_skills)
    ordered, _ = apply_search(base, filters)
    georgia = georgia_country_jobs_q()
    local = ordered.filter(georgia).values("pk")[:CANDIDATE_CAP]
    international = ordered.exclude(georgia).values("pk")[:CANDIDATE_CAP]
    return (ordered.filter(Q(pk__in=local) | Q(pk__in=international))
            .select_related("company").only(*_CARD_FIELDS))
