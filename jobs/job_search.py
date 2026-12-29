"""Common search contract for the public lists and profile-aware search."""
from datetime import timedelta
from decimal import Decimal
from functools import reduce
from operator import and_, or_
import re

from django.db.models import Case, F, Q, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.serializers import DecimalField

from .applied_jobs import parse_exclude_job_ids
from .location_resolver import (
    coalesce_georgia_filter_values, q_for_city, q_for_country_param, q_for_place_param,
)
from .models import SENIORITY_CHOICES, WORK_MODE_CHOICES
from .query_parser import JobQueryParser
from .skill_search import skill_name, skill_q

WINDOWS = {"24h": 1, "3days": 3, "week": 7, "month": 30}
DATES = ("all", *WINDOWS, "today")
SORTS = ("relevance", "date", "salary_desc", "salary_asc", "oldest", "recently_fetched")
SORT_ALIASES = {
    "highest_salary": "salary_desc", "lowest_salary": "salary_asc",
    "-salary": "salary_desc", "salary": "salary_asc",
    "newest": "date", "-posted_at": "date", "posted_at": "oldest",
}
DATE_ALIASES = {
    "last_24_hours": "24h", "24_hours": "24h", "last_3_days": "3days", "3_days": "3days",
    "last_week": "week", "7days": "week", "last_month": "month", "30days": "month",
    "day": "today",
}
PERIODS = ("hour", "day", "week", "month", "year", "unknown")
PERIOD_ALIASES = dict(zip(("hourly", "daily", "weekly", "monthly", "yearly"), PERIODS))


def multi_values(params, key, split_comma=True):
    raw = params.getlist(key) if hasattr(params, "getlist") else params.get(key, [])
    if not isinstance(raw, (list, tuple)):
        raw = [raw]
    return [part.strip() for item in raw if item is not None
            for part in (str(item).split(",") if split_comma else [str(item)]) if part.strip()]


def _validate(key, value, choices):
    if value not in choices:
        raise ValidationError({key: f"Choose one of {', '.join(choices)}."})
    return value


def read_filters(params):
    def one(key, *aliases, default=""):
        for name in (key, *aliases):
            value = params.get(name)
            if value is not None and str(value).strip():
                return str(value).strip()
        return default

    def many(key, *aliases):
        values = [v for name in (key, *aliases) for v in multi_values(params, name)]
        if key != "exclude_job_ids" and len(values) > 50:
            raise ValidationError({key: "Choose at most 50 values."})
        return list(dict.fromkeys(values))

    def flag(key, default=None):
        value = one(key).lower()
        if not value:
            return default
        _validate(key, value, ("true", "false", "1", "0"))
        return value in ("1", "true")

    def amount(key, alias):
        value = one(key, alias)
        if not value:
            return None
        try:
            number = DecimalField(max_digits=14, decimal_places=2, min_value=0).run_validation(value)
        except ValidationError as exc:
            raise ValidationError({key: exc.detail}) from exc
        return str(number)  # stable JSON cache key, coerced to decimal by the ORM

    low, high = amount("salary_min", "min_salary"), amount("salary_max", "max_salary")
    if low and high and Decimal(low) > Decimal(high):
        raise ValidationError({"salary_max": "Must be greater than or equal to salary_min."})
    currency = one("salary_currency", "currency").upper()
    if currency and currency != "UNKNOWN" and not re.fullmatch("[A-Z]{3}", currency):
        raise ValidationError({"salary_currency": "Use a three-letter currency code or unknown."})
    period = one("salary_period", "period").lower()
    if period:
        period = _validate("salary_period", PERIOD_ALIASES.get(period, period), PERIODS)
    has_salary = flag("has_salary")
    if has_salary is False and (low or high or currency or period):
        raise ValidationError({"has_salary": "Cannot combine false with salary constraints."})

    date = one("date_posted", default="all").lower()
    sort = one("sort", default="relevance").lower()
    sort = SORT_ALIASES.get(sort, sort)
    if sort not in SORTS and not all(
        field in {"title", "-title", "posted_at", "-posted_at", "fetched_at", "-fetched_at", "id", "-id"}
        for field in sort.split(",")
    ):
        raise ValidationError({"sort": "Unsupported sort order."})
    modes = [v.lower().replace("-", "").replace(" ", "") for v in many("work_mode", "work_type", "workplace_type")]
    levels = [{"middle": "mid", "entry": "junior", "internship": "intern"}.get(v.lower(), v.lower())
              for v in many("seniority", "level")]
    for mode in modes:
        _validate("work_mode", mode, dict(WORK_MODE_CHOICES))
    for level in levels:
        _validate("seniority", level, dict(SENIORITY_CHOICES))
    query, title_filter = one("query", "search"), one("title_filter")
    if any(len(text.split()) > 40 or len(text) > 1000 for text in (query, title_filter)):
        raise ValidationError({"query": "Use up to 40 words and 1000 characters."})
    return {
        "query": query, "title_filter": title_filter, "title": many("title"),
        "city": coalesce_georgia_filter_values(many("city")), "location": one("location"),
        "country": coalesce_georgia_filter_values(many("country")),
        "location_country": coalesce_georgia_filter_values(many("location_country")),
        "work_mode": modes, "seniority": levels, "company": many("company"),
        "role_category": many("role_category", "category", "role_family"),
        "skills": list(dict.fromkeys(skill_name(v) for v in many("skills", "skill"))),
        "skills_match": _validate("skills_match", one("skills_match", "skills_mode", default="any").lower(), ("any", "all")),
        "salary_min": low, "salary_max": high, "has_salary": has_salary,
        "salary_currency": currency, "salary_period": period,
        "date_posted": _validate("date_posted", DATE_ALIASES.get(date, date), DATES),
        "sort": sort, "recent": flag("recent", False),
        "exclude_job_ids": parse_exclude_job_ids(many("exclude_job_ids")),
    }


def _work_mode(mode):
    missing = Q(work_mode__in=["unknown", ""]) | Q(work_mode__isnull=True)
    fallback = Q(workplace_type__iexact=mode)
    if mode == "onsite":
        fallback |= Q(workplace_type__iexact="on-site") | Q(workplace_type__iexact="on site")
    if mode == "unknown":
        return missing & ~Q(workplace_type__iregex=r"^(remote|hybrid|on[ -]?site)$")
    return Q(work_mode__iexact=mode) | (missing & fallback)


def _salary(qs, filters):
    known = Q(salary_min__isnull=False) | Q(salary_max__isnull=False)
    if filters["has_salary"] is not None:
        qs = qs.filter(known if filters["has_salary"] else ~known)
    for key in ("salary_period", "salary_currency"):
        value = filters[key]
        if value:
            condition = {key + "__isnull": True} if value.lower() == "unknown" else {key: value}
            qs = qs.filter(known, **condition)
    qs = qs.alias(pay_low=Coalesce("salary_min", "salary_max"), pay_high=Coalesce("salary_max", "salary_min"))
    if filters["salary_min"]:
        qs = qs.filter(pay_high__gte=filters["salary_min"])
    if filters["salary_max"]:
        qs = qs.filter(pay_low__lte=filters["salary_max"])
    return qs


def apply_search(qs, filters):
    """Filter and order before pagination. Never extend the caller's visibility scope."""
    f = filters
    parsed = JobQueryParser().parse(f["title_filter"] or f["query"])
    qs = qs.filter(parsed.django_q_filters)
    for field, predicate in (
        ("title", lambda s: Q(title__icontains=s)),
        ("company", lambda s: Q(company__name__icontains=s)),
        ("country", q_for_country_param), ("location_country", q_for_country_param),
        ("city", q_for_city), ("work_mode", _work_mode),
        ("role_category", lambda s: Q(role_category__iexact=s) | Q(role_family__iexact=s)),
        ("seniority", lambda s: (Q(seniority__isnull=True) | Q(seniority__in=["", "unknown"]))
         if s == "unknown" else Q(seniority__iexact=s)),
    ):
        if f[field]:
            qs = qs.filter(reduce(or_, map(predicate, f[field])))
    if not f["city"] and f["location"]:
        qs = qs.filter(q_for_place_param(f["location"]) or Q(location__icontains=f["location"]))
    skills = [skill_q(name) for name in f["skills"]]
    if skills:
        qs = qs.filter(reduce(and_ if f["skills_match"] == "all" else or_, skills))
    now = timezone.now()
    date = f["date_posted"]
    if date != "all":
        start = (now.replace(hour=0, minute=0, second=0, microsecond=0) if date == "today"
                 else now - timedelta(days=WINDOWS[date]))
        qs = qs.filter(posted_at__range=(start, now))
    if f["recent"]:
        qs = qs.filter(fetched_at__gte=now - timedelta(days=1))
    if f["exclude_job_ids"]:
        qs = qs.exclude(pk__in=f["exclude_job_ids"])
    qs = _salary(qs, f)

    sort = f["sort"]
    order = []
    if sort == "relevance":
        terms = [*parsed.keywords, *parsed.exact_phrases, *f["title"]]
        terms.extend(term for group in parsed.or_groups for term in group)
        if terms:
            phrase = (f["title_filter"] or f["query"]).strip('"')
            exact = reduce(or_, (Q(title__iexact=t) for t in [phrase, *f["title"]] if t))
            order.append(Case(When(exact, then=1), default=0).desc())
            order.append(sum(Case(When(title__icontains=t, then=1), default=0) for t in set(terms)).desc())
        if len(skills) > 1 and f["skills_match"] == "any":
            order.append(sum(Case(When(skill, then=1), default=0) for skill in skills).desc())
        if skills:
            required = [skill_q(name, required_only=True) for name in f["skills"]]
            order.append(sum(Case(When(skill, then=1), default=0) for skill in required).desc())
    elif sort in ("salary_desc", "salary_asc"):
        # Compare like units only. Unknown amounts sort after every priced job.
        order = [
            Case(When(salary_min=None, salary_max=None, then=1), default=0),
            F("salary_currency").asc(nulls_last=True), F("salary_period").asc(nulls_last=True),
            F("pay_high").desc(nulls_last=True) if sort == "salary_desc" else F("pay_low").asc(nulls_last=True),
        ]
    elif sort == "oldest":
        order = [F("posted_at").asc(nulls_last=True), "fetched_at", "pk"]
    elif sort == "recently_fetched":
        order = ["-fetched_at"]
    elif sort != "date":
        order = sort.split(",")
    return qs.order_by(*order, F("posted_at").desc(nulls_last=True), "-fetched_at", "-pk"), parsed.title_filter
