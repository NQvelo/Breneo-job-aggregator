"""Daily per-user recommendations with live eligibility and score checks."""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .match_behavior import georgia_date, personalize, purge_expired_views
from .match_candidates import candidate_jobs, match_cards, rank_key, ranked_scores
from .match_score import MIN_RECOMMENDATION_PERCENT, UserSnapshot, parse_snapshot, score_job
from .skill_variants import MIN_REQUIRED_SKILLS
from .models import UserJobMatch, UserMatchSnapshot

SCORING_VERSION = 7
EMPTY_MATCH_REFRESH_INTERVAL = timedelta(minutes=5)


def snapshot_payload(snapshot: UserSnapshot) -> dict:
    return {
        "scoringVersion": SCORING_VERSION,
        "behaviorVersion": snapshot.preferences.version if snapshot.preferences else None,
        "minimumSkillsForScore": 1,
        "fullWeightSkills": MIN_REQUIRED_SKILLS,
        "minimumMatchPercent": MIN_RECOMMENDATION_PERCENT,
        "userId": snapshot.user_id,
        "profileVersion": snapshot.profile_version,
        "profession": snapshot.profession,
        "preferredWorkModes": snapshot.preferred_work_modes,
        "minimumSalary": snapshot.minimum_salary,
        "preferredSalaryCurrency": snapshot.preferred_currency,
        "preferredSalaryPeriod": snapshot.preferred_period,
        "skills": snapshot.skills,
        "seniority": snapshot.seniority,
        "yearsExperienceTotal": snapshot.years_experience_total,
        "industryYears": snapshot.industry_years,
        "languages": snapshot.languages,
    }


def _candidates(snapshot, scope):
    return candidate_jobs(scope, snapshot.seniority, snapshot.skills, snapshot.user_id)


def _refresh(profile, snapshot, limit):
    """Called with the user/scope locked, including during cron refreshes."""
    now = timezone.now()
    scope = profile.scope
    existing = UserJobMatch.objects.filter(user_id=snapshot.user_id, scope=scope)
    scores = {}
    if snapshot.profession or snapshot.skills:
        candidates = _candidates(snapshot, scope)
        # Preserve earlier recommendations only while they still qualify.
        keep = set(existing.values_list("job_id", flat=True))
        scores = ranked_scores(candidates, snapshot, limit, keep_ids=keep)

    existing.exclude(job_id__in=scores).delete()
    UserJobMatch.objects.bulk_create(
        [UserJobMatch(
            user_id=snapshot.user_id, scope=scope, job_id=job_id,
            match_percent=score.match_percent, profession_percent=score.profession_percent,
            skills_percent=score.skills_percent, experience_percent=score.experience_percent,
            industry_percent=score.industry_percent, first_matched_at=now, last_scored_at=now,
        ) for job_id, score in scores.items()],
        update_conflicts=True, unique_fields=["user_id", "scope", "job"],
        update_fields=["match_percent", "profession_percent", "skills_percent",
                       "experience_percent", "industry_percent", "last_scored_at"],
        batch_size=100,
    )
    profile.snapshot = snapshot_payload(snapshot)
    profile.profile_version = snapshot.profile_version
    profile.match_limit = limit
    profile.last_refreshed_at = now
    profile.save()


def stored_payloads(snapshot: UserSnapshot, scope: str, request=None) -> list[dict]:
    from .internal_match_views import job_match_payload

    stored = UserJobMatch.objects.filter(user_id=snapshot.user_id, scope=scope)
    jobs = _candidates(snapshot, scope).filter(pk__in=stored.values("job_id"))
    ranked = []
    for job in match_cards(jobs):
        # Job edits can affect any component, even without a change in skill count.
        score = score_job(job, snapshot)
        if score.recommendable:
            ranked.append((rank_key(job, score), job_match_payload(job, score, request)))
    direct = [row for row in ranked if row[1]["recommendation_kind"] == "direct"]
    ranked = direct or ranked
    ranked.sort(key=lambda row: row[0], reverse=True)
    return [payload for _, payload in ranked]


def matches_for_request(snapshot: UserSnapshot, scope: str, limit: int, request=None) -> list[dict]:
    with transaction.atomic():
        profile, _ = UserMatchSnapshot.objects.select_for_update().get_or_create(
            user_id=snapshot.user_id, scope=scope,
            defaults={"profile_version": snapshot.profile_version, "snapshot": {}, "match_limit": limit},
        )
        snapshot = personalize(snapshot)
        refreshed = False
        if (profile.snapshot != snapshot_payload(snapshot) or profile.last_refreshed_at is None
                or georgia_date(profile.last_refreshed_at) < georgia_date() or limit > profile.match_limit):
            _refresh(profile, snapshot, limit)
            refreshed = True
        elif profile.match_limit != limit:
            profile.match_limit = limit
            profile.save(update_fields=["match_limit", "updated_at"])
        rows = stored_payloads(snapshot, scope, request)
        # Expired or edited cards can eliminate the last direct hit. Initially
        # empty caches also need a bounded retry when eligible jobs are ingested.
        if not rows and not refreshed:
            has_stored = UserJobMatch.objects.filter(user_id=snapshot.user_id, scope=scope).exists()
            stale_empty = (profile.last_refreshed_at is None or
                           timezone.now() - profile.last_refreshed_at >= EMPTY_MATCH_REFRESH_INTERVAL)
            if has_stored or stale_empty:
                _refresh(profile, snapshot, limit)
                rows = stored_payloads(snapshot, scope, request)
        return rows


def refresh_all_stored_profiles() -> int:
    purge_expired_views()
    count = 0
    for pk in UserMatchSnapshot.objects.values_list("pk", flat=True).iterator():
        with transaction.atomic():
            profile = UserMatchSnapshot.objects.select_for_update().filter(pk=pk).first()
            if profile:
                _refresh(profile, personalize(parse_snapshot(profile.snapshot)), profile.match_limit)
                count += 1
    return count
