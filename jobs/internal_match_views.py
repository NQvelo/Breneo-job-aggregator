"""
Internal match API for breneo-api. Shared secret header, never the browser.

POST /internal/job-matches
POST /internal/job-matches/one
POST /internal/job-matches/search
POST /internal/job-matches/view
"""

from __future__ import annotations

import hmac

from django.conf import settings
from django.core.signing import BadSignature
from .match_metrics import attach_impressions, record_impressions
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .match_behavior import personalize, record_view
from .match_candidates import match_cards, ranked_scores, search_candidate_jobs
from .job_search import read_filters
from .match_score import SnapshotError, parse_snapshot, score_job, parse_industry_tags
from .models import Job, visible_jobs_q
from .user_match_store import matches_for_request

_NO_STORE = {"Cache-Control": "no-store"}


class HasInternalKey(BasePermission):
    """X-Internal-Key must match INTERNAL_API_KEY. Server to server only."""

    def has_permission(self, request, view):
        expected = (getattr(settings, "INTERNAL_API_KEY", "") or "").strip()
        provided = (request.headers.get("X-Internal-Key") or "").strip()
        if not expected or not provided or not hmac.compare_digest(provided, expected):
            raise NotAuthenticated("Not authorized.")
        return True


def _snapshot_and_body(data):
    if not isinstance(data, dict):
        raise SnapshotError("JSON object required")
    snapshot_payload = data.get("snapshot") if isinstance(data.get("snapshot"), dict) else data
    return parse_snapshot(snapshot_payload), data, snapshot_payload


def _scope(data, snapshot_payload) -> str:
    scope = data.get("scope", snapshot_payload.get("scope"))
    if scope not in ("georgia", "worldwide"):
        raise SnapshotError('scope must be "georgia" or "worldwide"')
    return scope


def _limit(data, snapshot_payload) -> int:
    if "limit" in data:
        raw = data.get("limit")
    elif "limit" in snapshot_payload and snapshot_payload is not data:
        raw = snapshot_payload.get("limit")
    else:
        raise SnapshotError("limit is required")
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise SnapshotError("limit must be a positive integer")
    return raw


def _job_id(data, snapshot_payload):
    if "jobId" in data:
        raw = data.get("jobId")
    elif "job_id" in data:
        raw = data.get("job_id")
    elif snapshot_payload is not data and "jobId" in snapshot_payload:
        raw = snapshot_payload.get("jobId")
    elif snapshot_payload is not data and "job_id" in snapshot_payload:
        raw = snapshot_payload.get("job_id")
    else:
        raise SnapshotError("jobId is required")
    if isinstance(raw, bool):
        raise SnapshotError("jobId must be an integer")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    raise SnapshotError("jobId must be an integer")


_WORK_MODE_VALUES = {"remote", "hybrid", "on-site", "onsite", "on site", "unknown"}
_EMPLOYMENT_KEYS = (
    "employment_type_note",
    "employment_type",
    "job_employment_type",
    "job_type",
    "commitment",
    "type",
)


def _employment_type(job) -> str | None:
    raw = job.raw if isinstance(job.raw, dict) else {}
    submitted = raw.get("employer_submitted")
    sources = [submitted, raw] if isinstance(submitted, dict) else [raw]
    for source in sources:
        for key in _EMPLOYMENT_KEYS:
            value = source.get(key)
            if not isinstance(value, str):
                continue
            text = value.strip()
            if text and text.lower() not in _WORK_MODE_VALUES:
                return text
    return None


def job_match_payload(job, score, request=None) -> dict:
    from .logo_url import resolved_company_logo_url

    posted = job.posted_at
    logo = resolved_company_logo_url(job.company, request)
    raw = job.raw if isinstance(job.raw, dict) else {}
    return {
        **({"source_name": raw["source"], "source_url": raw["source_url"]}
           if raw.get("source_url") and raw.get("source") else {}),
        "id": job.id,
        "title": job.title,
        "company": job.company.name,
        "company_logo": logo or None,
        "location": job.location,
        "posted_at": posted.isoformat() if posted else None,
        "salary": job.salary or None,
        "salary_min": job.salary_min,
        "salary_max": job.salary_max,
        "salary_currency": job.salary_currency,
        "salary_period": job.salary_period,
        "role_family": job.role_family,
        "role_category": job.role_category,
        "seniority": job.seniority,

        "employment_type": _employment_type(job),
        "work_mode": job.work_mode or None,
        "workplace_type": job.workplace_type or None,
        "match_percent": score.match_percent,
        "base_match_percent": score.base_match_percent,
        "behavior_bonus": score.behavior_bonus,
        "recommendation_kind": "related" if score.related else "direct",
        "profession_percent": score.profession_percent,
        "skills_percent": score.skills_percent,
        "experience_percent": score.experience_percent,
        "industry_percent": score.industry_percent,
        "industry_tags": parse_industry_tags(job.industry_tags),
    }


class InternalMatchView(APIView):
    """Shared-secret JSON API. Not part of the public schema."""

    authentication_classes = []
    permission_classes = [HasInternalKey]

    def get_authenticate_header(self, request):
        return "InternalKey"


@method_decorator(never_cache, name="dispatch")
class JobMatchesView(InternalMatchView):
    """Stored matches for one user snapshot and scope. New jobs are appended once a day."""

    @extend_schema(exclude=True)
    def post(self, request):
        try:
            snapshot, body, snapshot_payload = _snapshot_and_body(request.data)
            scope = _scope(body, snapshot_payload)
            limit = _limit(body, snapshot_payload)
        except SnapshotError as exc:
            return Response({"error": str(exc)}, status=400, headers=_NO_STORE)

        payload = matches_for_request(snapshot, scope, limit, request)
        if body.get("includeImpressions") is True:
            attach_impressions(snapshot.user_id, payload)
        return Response(payload, headers=_NO_STORE)


@method_decorator(never_cache, name="dispatch")
class JobMatchOneView(InternalMatchView):
    """Fresh score for one job. Not cached. Same integer as the list."""

    @extend_schema(exclude=True)
    def post(self, request):
        try:
            snapshot, body, snapshot_payload = _snapshot_and_body(request.data)
            job_id = _job_id(body, snapshot_payload)
        except SnapshotError as exc:
            return Response({"error": str(exc)}, status=400, headers=_NO_STORE)
        try:
            job = match_cards(Job.objects.filter(visible_jobs_q())).get(pk=job_id)
        except Job.DoesNotExist:
            return Response({"error": "Job not found."}, status=404, headers=_NO_STORE)
        return Response(job_match_payload(job, score_job(job, personalize(snapshot)), request), headers=_NO_STORE)


def _search_filters(body: dict) -> dict:
    # Profile skills/seniority affect scoring, not explicit job filters.
    params = {k: v for k, v in body.items() if k not in ("skills", "seniority")}
    aliases = {
        "titles": "title", "cities": "city", "locationCountry": "location_country",
        "workMode": "work_mode", "workType": "work_type", "roleCategory": "role_category",
        "jobSeniority": "seniority", "job_seniority": "seniority",
        "companyNames": "company", "company_names": "company", "datePosted": "date_posted",
        "jobSkills": "skills", "job_skills": "skills", "skillsMatch": "skills_match",
        "salaryMin": "salary_min", "salaryMax": "salary_max", "hasSalary": "has_salary",
        "salaryCurrency": "salary_currency", "salaryPeriod": "salary_period",
    }
    for alias, key in aliases.items():
        if alias in body:
            params.setdefault(key, body[alias])
    return read_filters(params)


@method_decorator(never_cache, name="dispatch")
class JobMatchSearchView(InternalMatchView):
    """Keep jobs without a skill score even when no other component yields points."""

    @extend_schema(exclude=True)
    def post(self, request):
        try:
            snapshot, body, snapshot_payload = _snapshot_and_body(request.data)
            limit = _limit(body, snapshot_payload)
        except SnapshotError as exc:
            return Response({"error": str(exc)}, status=400, headers=_NO_STORE)
        if limit > 300:
            return Response({"error": "limit must be at most 300."}, status=400, headers=_NO_STORE)

        filters = _search_filters(body if body is snapshot_payload else {**snapshot_payload, **body})
        candidates = search_candidate_jobs(
            snapshot.seniority, snapshot.skills, filters, snapshot.user_id
        )
        scores = ranked_scores(candidates, personalize(snapshot), limit, search_sort=filters["sort"])
        jobs = match_cards(candidates.filter(pk__in=scores)).in_bulk()
        payload = [
            job_match_payload(jobs[pk], score, request)
            for pk, score in scores.items() if pk in jobs
        ]
        return Response(payload, headers=_NO_STORE)


@method_decorator(never_cache, name="dispatch")
class RecordJobView(InternalMatchView):
    """Explicit candidate visit. Fetching a score or card never records a view."""

    @extend_schema(exclude=True)
    def post(self, request):
        data = request.data
        user_id = data.get("userId") if isinstance(data, dict) else None
        if not isinstance(user_id, str) or not 0 < len(user_id.strip()) <= 255:
            return Response({"error": "Invalid userId."}, status=400, headers=_NO_STORE)
        job_id = data.get("jobId")
        if type(job_id) is not int or not 0 < job_id < 2**63:
            return Response({"error": "Invalid jobId."}, status=400, headers=_NO_STORE)
        if not Job.objects.filter(visible_jobs_q(), pk=job_id).exists():
            return Response({"error": "Job not found."}, status=404, headers=_NO_STORE)
        return Response({"recorded": record_view(user_id.strip(), job_id)}, headers=_NO_STORE)


class MatchImpressionsView(InternalMatchView):
    @extend_schema(exclude=True)
    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        uid = data.get("userId")
        try:
            if not isinstance(uid, str) or not uid.strip() or len(uid) > 255:
                raise ValueError
            record_impressions(uid, data.get("tokens"))
        except (ValueError, BadSignature):
            return Response({"error": "Invalid impression."}, status=400, headers=_NO_STORE)
        return Response({"accepted": True}, headers=_NO_STORE)
