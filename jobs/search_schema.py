from drf_spectacular.utils import OpenApiParameter as Param

from .job_search import DATES, PERIODS, SORTS


SEARCH_PARAMETERS = [
    Param("query", description="Title and exact skills search. Alias: search."),
    Param("search", description="Alias for query."),
    Param("title_filter", description="Overrides query. Supports quoted phrases, OR and exclusions."),
    Param("title", description="Title fragments, CSV or repeated."),
    Param("company", description="Company names, CSV or repeated."),
    Param("city", description="Exact city names, CSV or repeated. Georgian and Latin spellings supported."),
    Param("country", description="Countries, CSV or repeated."),
    Param("location_country", description="Country names or codes, CSV or repeated."),
    Param("location", description="Legacy partial location, ignored when city is set."),
    Param("skills", description="Exact skills and catalog aliases, CSV or repeated. Encode + as %2B."),
    Param("skills_match", enum=["any", "all"], default="any"),
    Param("work_mode", description="remote, hybrid, onsite or unknown. CSV or repeated. Alias: work_type."),
    Param("role_category", description="Role code or role family, CSV or repeated. Alias: category."),
    Param("seniority", description="intern, junior, mid, senior, lead or unknown. CSV or repeated. Alias: level."),
    Param("has_salary", bool, description="Filter on presence of a numeric salary."),
    Param("salary_min", float, description="Inclusive lower bound for range overlap."),
    Param("salary_max", float, description="Inclusive upper bound for range overlap."),
    Param("salary_currency", description="Three-letter currency code or unknown. No currency conversion."),
    Param("salary_period", enum=list(PERIODS)),
    Param("sort", enum=[*SORTS, "highest_salary", "lowest_salary", "newest", "title", "-title",
                        "-posted_at", "posted_at"], default="relevance",
          description="Salary is sorted within each currency and period. Missing pay is last."),
    Param("date_posted", enum=list(DATES), default="all", description="Rolling windows by posted_at. Month is 30 days."),
    Param("recent", bool, description="Fetched in the last 24 hours."),
    Param("exclude_job_ids", description="IDs to omit, CSV or repeated."),
]
