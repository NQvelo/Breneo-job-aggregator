"""Use the same classifier on job saves and in the two-pass offline backfill."""
from .industry_catalog import ALIASES, canonical
from .industry_rules import shareable
from .industry_taxonomy import determine_industry_tags

TRUSTED = {"source", "manual", "company_map", "company_name", "description"}
DERIVED = {"company_history", "title_fallback", "description_hint", "business_name",
           "business_text", "specialist_title", *TRUSTED} - {"manual"}


def direct(job):
    # Preserve pre-existing and employer-entered tags, including custom sectors.
    if job.industry_tags and job.industry_tags.strip() and job.industry_source not in DERIVED:
        # Old imports have no provenance. A single client-specific vacancy must
        # not establish the sector of every other job at the same employer.
        source = "manual" if job.platform == "employer" or job.industry_source == "manual" else "legacy"
        return job.industry_tags, source
    raw = job.raw if isinstance(job.raw, dict) else {}
    company = job.company if job.company_id else None
    details = company.additional_details if company and isinstance(company.additional_details, dict) else {}
    # Category can be a profession or an arbitrary numeric ID. Only use known sectors.
    source = next((v for v in (raw.get("industry"), raw.get("sector"), details.get("industry"),
                               details.get("sector"))
                   if isinstance(v, str) and all(canonical(tag) in ALIASES.values() for tag in v.split(","))), None)
    tags, method = determine_industry_tags(company.name if company else "", job.title or "",
                                           source, job.description or "")
    return (tags, method) if tags else ("", None)


def consensus(values):
    """Ignore empty rows and never inherit a conflicting or ambiguous classification."""
    options = {canonical(tags) for tags, source in values if tags and source in TRUSTED}
    if len(options) == 1:
        tag = options.pop()
        if tag in ALIASES.values():
            return tag
    return None


def classify_job(job):
    tags, method = direct(job)
    if not tags and job.company_id and shareable(job.company.name):
        from .models import Job
        history = Job.objects.filter(company_id=job.company_id, industry_source__in=TRUSTED).exclude(
            pk=job.pk
        ).order_by().values_list("industry_tags", "industry_source").distinct()
        tag = consensus(history)
        if tag:
            return tag, "company_history"
    return tags, method
