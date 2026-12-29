from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.models import Q
from django.utils import timezone
from datetime import timedelta
import json
from jobs.models import Company, Job, deadline_cutoff_ge
from jobs.utils import parse_date, process_job_description, is_valid_benefits_text
from jobs.job_posting_parser import parse_job_posting_for_db
from jobs.job_normalizer import normalize_job_fields
from jobs.skill_variants import has_stored_skills
from jobs.location_resolver import resolve_location
from jobs.matching_normalizer import extract_visa_sponsorship, extract_work_authorization_required
from jobs.industry_taxonomy import determine_industry_tags
from jobs import fetchers
from jobs.remote_worldwide_filter import blocked_source, is_international_listing_allowed
from jobs.worldwide_sources import (
    APPROVED_ATS, FREE_FEEDS, JEH_EMPLOYERS, FormVerifier, fetch_free_feed,
    fetch_jobs_every_hour, reserve_poll,
)
from jobs.role_categories import is_supported_role
from jobs.ai_job_enrichment import ai_enrichment_enabled, ai_jobs_per_day, ai_pending_q
import logging
import os
import re
import sys

logger = logging.getLogger(__name__)
# Configure logging to ensure errors are visible in cron jobs
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
    ]
)

# Generate logo URL from logo.dev
def get_logo_url(company_name: str, size=101) -> str:
    from jobs.fetchers import LOGO_DEV_PUBLIC_KEY
    safe_name = company_name.replace(" ", "")
    return f"https://img.logo.dev/name/{safe_name}?token={LOGO_DEV_PUBLIC_KEY}&size={size}&retina=true"


def hide_disallowed_international_jobs() -> int:
    """
    Re-check every active international job against the location and role filters and hide the ones
    that fail (e.g. "USA - Remote, TX"). Covers rows saved under older rules and sources whose feed
    failed this run, which the per-feed "missing from feed" step does not touch.
    """
    hide_ids = []
    stale = timezone.now() - timedelta(days=STALE_JOB_GRACE_DAYS)
    qs = (
        Job.objects.filter(is_active=True)
        .exclude(platform__in=LOCAL_GE_PLATFORMS)
        .exclude(platform="employer")
        .only("id", "title", "location", "location_country", "description", "workplace_type", "work_mode", "raw", "platform", "apply_url", "deadline", "last_seen_at")
    )
    for job in qs.iterator(chunk_size=500):
        raw = job.raw if isinstance(job.raw, dict) else {}
        check = {
            "platform": job.platform,
            "apply_url": job.apply_url,
            "work_mode": job.work_mode,
            "title": job.title or "",
            "location": job.location or "",
            "location_country": job.location_country or "",
            "description": job.description or "",
            "workplace_type": job.workplace_type,
            "raw": raw,
            "applicant_location_requirements": raw.get("applicantLocationRequirements"),
        }
        if (not is_international_listing_allowed(check) or not is_supported_role(check)
                or not job.last_seen_at or job.last_seen_at < stale
                or (job.deadline and job.deadline <= timezone.now())):
            hide_ids.append(job.id)
    if hide_ids:
        Job.objects.filter(id__in=hide_ids).update(is_active=False)
    return len(hide_ids)


def _stored_detail_ids(platform: str) -> set:
    """External IDs already stored with a description, so the fetcher can skip their detail pages."""
    return set(
        Job.objects.filter(platform=platform, external_job_id__isnull=False)
        .exclude(description__isnull=True)
        .exclude(description="")
        .values_list("external_job_id", flat=True)
    )


# International sources keep only remote jobs open worldwide, in one of the role
# families in jobs/role_categories.py. Georgian boards are local and use their own categories.
COMPANIES = [
    # Georgian boards: categories matching the role families (fetchers.py). Onsite jobs in Georgia
    # are kept. jobs.ge is listed first so an ad cross-posted on several boards keeps the jobs.ge copy.
    {"name": "Jobs.ge", "platform": "jobs.ge", "dynamic_company": True},
    {"name": "HR.ge", "platform": "hr.ge", "dynamic_company": True},
    {"name": "MyJobs.ge", "platform": "myjobs.ge", "dynamic_company": True},
    {"name": "jobs.ss.ge", "platform": "jobs.ss.ge", "dynamic_company": True},
    *({"name": name, "platform": platform, "dynamic_company": True}
      for platform, (name, _) in FREE_FEEDS.items()),
    *({"name": handle, "platform": "jobseveryhour", "handle": handle, "dynamic_company": True}
      for handle in JEH_EMPLOYERS),
]


def authorized_boards():
    # Public ATS access alone does not establish permission to republish a company's jobs.
    try:
        boards = json.loads(os.environ.get("BRENEO_AUTHORIZED_BOARDS") or "[]")
    except ValueError as exc:
        raise CommandError("Invalid BRENEO_AUTHORIZED_BOARDS JSON") from exc
    if not isinstance(boards, list):
        raise CommandError("BRENEO_AUTHORIZED_BOARDS must be a JSON array")
    for board in boards:
        if (not isinstance(board, dict) or board.get("platform") not in APPROVED_ATS
                or not re.fullmatch(r"[a-zA-Z0-9_-]+", board.get("handle") or "")
                or not board.get("name") or blocked_source(board)):
            raise CommandError("Invalid authorized employer board")
        yield {k: board[k] for k in ("name", "platform", "handle")}


# Local Georgian boards: their category IDs already scope the roles and jobs are mostly onsite in
# Georgia, so they skip the worldwide-remote and English title filters applied to international sources.
LOCAL_GE_PLATFORMS = frozenset({"jobs.ge", "hr.ge", "myjobs.ge", "jobs.ss.ge"})


# Georgian IT categories also carry procurement tenders ("ტენდერი ... შესყიდვაზე"), which aren't jobs.
_LOCAL_NON_JOB_TITLE = re.compile(r"ტენდერ|tender", re.I)


def _local_job_key(job_dict: dict) -> tuple:
    norm = lambda s: re.sub(r"\W+", " ", (s or "").lower()).strip()
    return norm(job_dict.get("title")), norm(job_dict.get("company"))

def _compute_industry_tags(job_obj, raw_job_dict, created, logger_instance):
    """Set job_obj.industry_tags from company + title (+ source). Does not save. If derived empty and existing set, keep existing."""
    should_compute = (
        created
        or not (job_obj.industry_tags or "")
        or job_obj.title != raw_job_dict.get("title")
        or job_obj.description != raw_job_dict.get("description")
    )
    if not should_compute:
        return
    try:
        source_industry = None
        if isinstance(job_obj.raw, dict):
            source_industry = (
                job_obj.raw.get("industry")
                or job_obj.raw.get("category")
                or job_obj.raw.get("sector")
            )
        if not source_industry and job_obj.company and getattr(job_obj.company, "additional_details", None):
            if isinstance(job_obj.company.additional_details, dict):
                source_industry = (
                    job_obj.company.additional_details.get("industry")
                    or job_obj.company.additional_details.get("sector")
                )
        tags_str, _source = determine_industry_tags(
            company_name=job_obj.company.name if job_obj.company else "",
            job_title=job_obj.title or "",
            source_industry=source_industry,
        )
        # If derived non-empty: overwrite. If derived empty and existing set: keep existing.
        if tags_str:
            job_obj.industry_tags = tags_str
        elif not (job_obj.industry_tags or "").strip():
            job_obj.industry_tags = ""
    except Exception as e:
        logger_instance.warning("Industry determination failed for %s: %s", job_obj.title, e)


# Map platform to fetcher function
PLATFORM_TO_FETCHER = {
    "greenhouse": fetchers.fetch_greenhouse,
    "lever": fetchers.fetch_lever,
    "jobseveryhour": fetch_jobs_every_hour,
    **{platform: fetch_free_feed for platform in FREE_FEEDS},
    "jobs.ge": fetchers.fetch_jobs_ge_listings,
    "hr.ge": fetchers.fetch_hr_ge,
    "myjobs.ge": fetchers.fetch_myjobs_ge,
    "jobs.ss.ge": fetchers.fetch_jobs_ss_ge,
    "ashby": fetchers.fetch_ashby,
}

# Fetched jobs missing from their feed for this long are deleted. Employer jobs are never touched.
STALE_JOB_GRACE_DAYS = 7

class Command(BaseCommand):
    help = "Fetch jobs from configured companies and store/update in DB"

    def add_arguments(self, parser):
        parser.add_argument("--international-only", action="store_true",
                            help="Skip Georgian imports and their stale-job cleanup.")
        parser.add_argument(
            "--max-jobs",
            type=int,
            default=None,
            metavar="N",
            help="Stop after saving/updating N jobs (useful for capped imports). Default: no limit.",
        )
        parser.add_argument(
            "--purge-jobs",
            action="store_true",
            help="Delete all jobs before fetching (companies are kept).",
        )
        parser.add_argument(
            "--no-ai-limit",
            action="store_true",
            help=(
                "Add every new job. Default adds at most AI_JOBS_PER_DAY new jobs minus the jobs still "
                "waiting for an AI summary, so enrich_jobs_ai can summarize all of them."
            ),
        )

    def handle(self, *args, **options):
        max_jobs = options.get("max_jobs")
        purge_jobs = options.get("purge_jobs")
        international_only = options.get("international_only")
        if international_only and purge_jobs:
            raise CommandError("Cannot combine --international-only with --purge-jobs")
        approved = list(authorized_boards())
        verifier = FormVerifier()
        try:
            # Verify database connection
            from django.db import connection
            connection.ensure_connection()
            
            self.stdout.write(self.style.SUCCESS("Starting job fetch..."))
            if max_jobs is not None:
                self.stdout.write(f"  (max {max_jobs} job(s))")
            if purge_jobs:
                deleted, _ = Job.objects.all().delete()
                self.stdout.write(
                    self.style.WARNING(f"  Purged all jobs ({deleted} row(s) removed including related objects).")
                )
                logger.info("Purged all jobs before fetch (%s rows)", deleted)
            self.stdout.write(
                "  International: verified worldwide remote, public application form, supported roles."
                " Georgian boards: local categories."
            )
            logger.info("Starting job fetch command")
            
        except Exception as e:
            error_msg = f"Database connection failed: {str(e)}"
            self.stdout.write(self.style.ERROR(error_msg))
            logger.error(error_msg)
            sys.exit(1)
        
        hidden = hide_disallowed_international_jobs()
        if hidden:
            self.stdout.write(f"  Hid {hidden} ineligible international job(s)")

        # New jobs are capped to what the free AI quota can summarize today. International sources
        # (a few new jobs a day) go first; the Georgian boards split what is left.
        new_budget = None
        if not options.get("no_ai_limit"):
            ai_on = ai_enrichment_enabled()
            capacity = ai_jobs_per_day() if ai_on else 0
            waiting = Job.objects.filter(ai_pending_q()).count()
            new_budget = max(0, capacity - waiting)
            self.stdout.write(
                f"  AI capacity: {capacity} job(s)/day, {waiting} waiting for a summary"
                f" → up to {new_budget} new job(s) this run"
            )
            if not ai_on:
                self.stdout.write(self.style.WARNING(
                    "  ⚠ GROQ_API_KEY / GEMINI_API_KEY not set: no new jobs are added (stored jobs are still refreshed)"
                ))

        run_started_at = timezone.now()
        total = 0
        seen_total = 0
        held_back_total = 0
        errors = []
        stop_fetching = False
        local_owner: dict = {}
        companies = sorted([*COMPANIES, *approved], key=lambda c: c.get("platform") in LOCAL_GE_PLATFORMS)
        if international_only:
            companies = [c for c in companies if c["platform"] not in LOCAL_GE_PLATFORMS]
        local_left = sum(1 for c in companies if c.get("platform") in LOCAL_GE_PLATFORMS)
        # International sources get at most this share; what they leave goes to the Georgian boards.
        intl_left = None
        if new_budget is not None:
            share_pct = min(100, max(0, int(os.environ.get("AI_INTERNATIONAL_SHARE", "50"))))
            intl_left = new_budget * share_pct // 100 if local_left else new_budget

        polled = False
        for comp in companies:
            if stop_fetching:
                break
            platform = comp.get("platform")
            if blocked_source(comp) or platform not in PLATFORM_TO_FETCHER:
                continue
            if platform in FREE_FEEDS or platform == "jobseveryhour":
                key = f"{platform}:{comp['handle']}" if platform == "jobseveryhour" else platform
                polled = True
                if not reserve_poll(key):
                    self.stdout.write(f"  {key}: respecting polling interval")
                    continue
            company_name = comp.get("name")
            company_logo = get_logo_url(company_name)
            if new_budget is None:
                new_share = None
            elif platform in LOCAL_GE_PLATFORMS:
                new_share = new_budget // max(1, local_left)
                local_left -= 1
            else:
                new_share = min(new_budget, intl_left)
            # Boards that open a page per job stop once the share is covered (some pages are skipped as thin).
            detail_cap = None if new_share is None else (2 * new_share + 5 if new_share else 0)

            company_obj = None
            if not comp.get("dynamic_company"):
                company_obj, _ = Company.objects.get_or_create(
                    name=company_name, defaults={"logo": company_logo, "platform": platform}
                )

            logger.info("Fetching jobs for %s (%s)", company_name, platform)
            self.stdout.write(f"Fetching jobs for {company_name} ({platform})...")

            fetcher = PLATFORM_TO_FETCHER.get(platform)
            if not fetcher:
                logger.warning("No fetcher for platform: %s", platform)
                self.stdout.write(self.style.ERROR(f"  ✗ No fetcher for platform: {platform}"))
                continue

            try:
                if platform in FREE_FEEDS:
                    jobs_data = fetcher(platform)
                elif platform == "jobseveryhour":
                    jobs_data = fetcher(comp["handle"])
                elif platform in APPROVED_ATS:
                    jobs_data = fetcher(comp.get("handle"), company_name)
                elif platform == "jobs.ge":
                    cap = {} if detail_cap is None else {"max_detail_fetches": detail_cap}
                    jobs_data = fetcher(
                        comp.get("url"),
                        company_name,
                        logo=company_logo,
                        limit=comp.get("limit"),
                        known_ids=_stored_detail_ids(platform),
                        **cap,
                    )
                elif platform == "hr.ge":
                    jobs_data = fetcher(
                        company_name=company_name,
                        logo=company_logo,
                        known_ids=_stored_detail_ids(platform),
                        max_detail_fetches=detail_cap,
                    )
                elif platform in ("myjobs.ge", "jobs.ss.ge"):
                    jobs_data = fetcher(company_name=company_name, logo=company_logo)
                else:
                    jobs_data = fetcher(comp.get("url") or comp.get("handle"), company_name)
            except Exception as e:
                error_msg = f"Error fetching jobs for {company_name}: {str(e)}"
                logger.exception(error_msg)
                self.stdout.write(self.style.ERROR(f"  ✗ {error_msg}"))
                errors.append(error_msg)
                continue

            if not jobs_data and platform != "jobseveryhour":
                self.stdout.write(self.style.WARNING(f"  ⊘ No jobs found for {company_name}"))
                continue

            found_ids = set()
            company_job_count = 0
            new_count = 0
            skipped_new = 0
            company_complete = True
            n_feed = len(jobs_data)
            batch_size = 50
            for idx, j in enumerate(jobs_data):
                try:
                    if blocked_source(j):
                        continue
                    ext_id = j.get("external_job_id") or j.get("apply_url")
                    if ext_id is not None:
                        ext_id = str(ext_id).strip()[:255]
                    if not ext_id:
                        continue
                    # Georgian boards: keep local listings, but only the first copy of an ad
                    # cross-posted on several of them. Other platforms: worldwide remote + role families.
                    if platform in LOCAL_GE_PLATFORMS:
                        if _LOCAL_NON_JOB_TITLE.search(j.get("title") or ""):
                            continue
                        if j.get("title"):
                            local_key = _local_job_key(j)
                            if local_owner.setdefault(local_key, platform) != platform:
                                continue
                    else:
                        if j.get("detail_failed"):
                            company_complete = False
                            continue
                        if (j.get("seen_only") or j.get("platform") != platform
                                or not is_supported_role(j) or not verifier.verify(j)
                                or not is_international_listing_allowed(j)):
                            Job.objects.filter(platform=platform, external_job_id=ext_id, is_active=True).update(
                                is_active=False
                            )
                            continue

                    # Listed in the feed, but details were not loaded (already stored, over the
                    # per-run cap, or the request failed): keep the stored row and mark it seen.
                    if j.get("seen_only"):
                        found_ids.add(ext_id)
                        seen_update = {"last_seen_at": run_started_at, "is_active": True}
                        if j.get("deadline"):
                            seen_update["deadline"] = j["deadline"]
                        Job.objects.filter(platform=platform, external_job_id=ext_id).update(**seen_update)
                        seen_total += 1
                        continue

                    is_new = (
                        new_share is not None
                        and not Job.objects.filter(platform=platform, external_job_id=ext_id).exists()
                    )
                    if is_new and new_count >= new_share:
                        skipped_new += 1
                        continue

                    # Parse posted_at only when fetcher provided it; avoid overwriting with None
                    raw_posted = j.get("posted_at")
                    parsed_posted = parse_date(raw_posted) if raw_posted else None
                    raw_location = j.get("location")
                    # Source country is evidence. It does not override a location that
                    # is positively the U.S. state of Georgia (or another country).
                    explicit_country = (j.get("location_country") or "").strip() or None
                    resolved = resolve_location(
                        raw_location,
                        explicit_country=explicit_country,
                        platform=platform,
                        context=j.get("description"),
                    )
                    if resolved.city is not None:
                        ploc = resolved.city
                    else:
                        ploc = (str(raw_location).strip() if raw_location else "") or None
                    pcountry = resolved.country

                    job_company_obj = company_obj
                    if comp.get("dynamic_company"):
                        co_name = ((j.get("company") or company_name) or "").strip() or company_name
                        if len(co_name) > 200:
                            co_name = co_name[:200]
                        job_company_obj, _ = Company.objects.get_or_create(
                            name=co_name,
                            defaults={
                                "logo": get_logo_url(co_name),
                                "platform": platform,
                            },
                        )

                    raw_apply = (j.get("apply_url") or "").strip()
                    # For most platforms the listing URL doubles as apply_url; for jobs.ge
                    # we only store a real registration link (or leave empty when email-only).
                    if not raw_apply and platform in LOCAL_GE_PLATFORMS and platform != "jobs.ge":
                        raw_apply = (ext_id or "").strip()
                    if len(raw_apply) > 2048:
                        raw_apply = raw_apply[:2048]

                    raw_apply_email = (j.get("apply_email") or "").strip() or None
                    if raw_apply_email and len(raw_apply_email) > 254:
                        raw_apply_email = raw_apply_email[:254]

                    defaults = {
                        "title": j.get("title") or "",
                        "company": job_company_obj,
                        "location": ploc if ploc is not None else raw_location,
                        "description": j.get("description"),
                        "apply_url": raw_apply or None,
                        "apply_email": raw_apply_email,
                        "raw": j.get("raw") or {},
                        "is_active": platform in LOCAL_GE_PLATFORMS,
                        "last_seen_at": run_started_at,
                    }
                    if platform not in LOCAL_GE_PLATFORMS:
                        defaults.update(workplace_type="Remote", deadline=j.get("deadline"))
                    if "salary" in j:
                        defaults["salary"] = str(j["salary"] or "").strip()[:500] or None
                    if j.get("workplace_type") and platform in LOCAL_GE_PLATFORMS:
                        defaults["workplace_type"] = j["workplace_type"]
                    if resolved.country_authoritative:
                        defaults["location_country"] = resolved.country
                        defaults["location_region"] = resolved.region
                    elif pcountry is not None:
                        defaults["location_country"] = pcountry
                    if j.get("deadline"):
                        defaults["deadline"] = j["deadline"]
                    if parsed_posted is not None:
                        defaults["posted_at"] = parsed_posted

                        # Check if job is older than 5 months (approx 150 days)
                        cutoff_date = timezone.now() - timedelta(days=150)
                        
                        # parsed_posted might be offset-naive or offset-aware
                        # Ensure we compare correctly
                        if timezone.is_aware(parsed_posted):
                            check_date = parsed_posted
                        else:
                            check_date = timezone.make_aware(parsed_posted, timezone.get_current_timezone())
                            
                        if check_date < cutoff_date:
                            self.stdout.write(f"  ⊘ Skipping job '{defaults['title']}' - posted too long ago ({parsed_posted})")
                            continue

                    job_obj, created = Job.objects.update_or_create(
                        platform=platform,
                        external_job_id=ext_id,
                        defaults=defaults,
                    )

                    # If posted_at still missing, try raw (first_published, updated_at, created_at)
                    if not job_obj.posted_at and isinstance(job_obj.raw, dict):
                        for key in ("first_published", "updated_at", "created_at", "postDate", "datePosted"):
                            val = job_obj.raw.get(key)
                            if val:
                                filled = parse_date(val)
                                if filled:
                                    job_obj.posted_at = filled
                                    job_obj.save(update_fields=["posted_at"])
                                    break

                    # Auto-fill parsed data for every new/updated job (responsibilities, qualifications, summary, workplace_type, skills_required)
                    skills_already_stored = has_stored_skills(job_obj.skills_required)
                    if job_obj.description:
                        try:
                            parsed = parse_job_posting_for_db(
                                job_obj.description, location=(raw_location or job_obj.location or "")
                            )
                            updated = False
                            if parsed.get("responsibilities"):
                                job_obj.responsibilities = parsed["responsibilities"]
                                updated = True
                            if parsed.get("qualifications"):
                                job_obj.qualifications = parsed["qualifications"]
                                updated = True
                            if parsed.get("job_description_summary"):
                                if not job_obj.structured_description:
                                    job_obj.structured_description = {}
                                if isinstance(job_obj.structured_description, dict):
                                    job_obj.structured_description["summary"] = parsed["job_description_summary"]
                                    updated = True
                            if parsed.get("workplace_type"):
                                job_obj.workplace_type = parsed["workplace_type"]
                                updated = True
                            if parsed.get("skills_required") and not skills_already_stored:
                                job_obj.skills_required = parsed["skills_required"]
                                updated = True
                            if updated:
                                job_obj.save(update_fields=[
                                    "responsibilities", "qualifications", "structured_description",
                                    "workplace_type", "skills_required",
                                ])
                        except Exception as e:
                            logger.warning(f"Job posting parser failed for {job_obj.title}: {e}")
                        # Also run process_job_description for benefits, etc.
                        try:
                            processed = process_job_description(job_obj.description)
                            if processed:
                                updated = False
                                b = processed.get("benefits")
                                if b and is_valid_benefits_text(b):
                                    job_obj.benefits = b
                                    updated = True
                                elif job_obj.benefits and not is_valid_benefits_text(job_obj.benefits):
                                    job_obj.benefits = ""
                                    updated = True
                                if not job_obj.structured_description:
                                    job_obj.structured_description = {}
                                if isinstance(job_obj.structured_description, dict):
                                    job_obj.structured_description.update({
                                        "company_overview": processed.get("company_overview"),
                                        "role_description": processed.get("role_description"),
                                    })
                                    updated = True
                                if updated:
                                    job_obj.save(update_fields=[
                                        "benefits", "structured_description"
                                    ])
                        except Exception as e:
                            logger.warning(f"Failed to process job description for {job_obj.title}: {e}")

                    # Always populate matching fields for this fetched job (work_mode, seniority, role_category, skills, etc.)
                    if job_obj.title and (job_obj.description or job_obj.qualifications):
                        try:
                            norm = normalize_job_fields(
                                title=job_obj.title,
                                description_raw=job_obj.description,
                                location=raw_location or job_obj.location,
                                qualifications_text=job_obj.qualifications,
                                source_platform=platform,
                                explicit_country=explicit_country,
                            )
                            job_obj.work_mode = norm.get("work_mode", "unknown")
                            # Seniority is resolved on save from the stored field, then the title.
                            job_obj.role_category = norm.get("role_category")
                            job_obj.min_years_experience = norm.get("min_years_experience")
                            if not skills_already_stored:
                                job_obj.skills_required = norm.get("skills_required") or []
                            job_obj.skills_preferred = norm.get("skills_preferred") or []
                            job_obj.tech_stack = norm.get("tech_stack") or []
                            job_obj.tech_stack_candidates = norm.get("tech_stack_candidates") or []
                            job_obj.languages_required = norm.get("languages_required") or []
                            job_obj.embedding_text = norm.get("embedding_text")
                            job_obj.data_completeness_score = norm.get("data_completeness_score", 0)
                            if norm.get("canonical_location") is not None:
                                job_obj.location = norm["canonical_location"]
                            if norm.get("location_country_authoritative"):
                                job_obj.location_country = norm.get("location_country")
                                job_obj.location_region = norm.get("location_region")
                            elif norm.get("location_country") is not None:
                                job_obj.location_country = norm["location_country"]
                            job_obj.visa_sponsorship = extract_visa_sponsorship(job_obj.description) or "unknown"
                            job_obj.work_authorization_required = extract_work_authorization_required(job_obj.description) or "unknown"
                            _compute_industry_tags(job_obj, j, created, logger)
                            match_fields = [
                                "work_mode", "seniority", "role_category", "min_years_experience",
                                "skills_required", "skills_preferred", "tech_stack", "tech_stack_candidates",
                                "languages_required", "embedding_text", "data_completeness_score",
                                "visa_sponsorship", "work_authorization_required",
                                "industry_tags",
                            ]
                            if norm.get("canonical_location") is not None:
                                match_fields.append("location")
                            if norm.get("location_country_authoritative"):
                                match_fields.append("location_country")
                                match_fields.append("location_region")
                            elif norm.get("location_country") is not None:
                                match_fields.append("location_country")
                            job_obj.save(update_fields=match_fields)
                        except Exception as e:
                            logger.warning(f"Matching fields normalizer failed for {job_obj.title}: {e}")
                    else:
                        # No description/qualifications: still compute industry_tags from title + company
                        if job_obj.title:
                            _compute_industry_tags(job_obj, j, created, logger)
                            job_obj.save(update_fields=["industry_tags"])

                    # Publish only after normalization and rechecking the persisted evidence.
                    if platform not in LOCAL_GE_PLATFORMS:
                        check = {
                            **j, "location": job_obj.location, "location_country": job_obj.location_country,
                            "workplace_type": job_obj.workplace_type, "work_mode": job_obj.work_mode,
                            "apply_url": job_obj.apply_url, "raw": job_obj.raw,
                        }
                        if not is_international_listing_allowed(check):
                            continue
                        Job.objects.filter(pk=job_obj.pk).update(
                            is_active=True, work_mode="remote", workplace_type="Remote"
                        )

                    found_ids.add(ext_id)
                    total += 1
                    company_job_count += 1
                    if is_new:
                        new_count += 1

                    if max_jobs is not None and total >= max_jobs:
                        if idx + 1 < n_feed:
                            company_complete = False
                        stop_fetching = True
                        break
                    
                    # Commit in batches to ensure persistence without slowing down too much
                    if company_job_count % batch_size == 0:
                        logger.debug(f"Processed batch of {batch_size} jobs for {company_name}")

                except Exception as e:
                    company_complete = False
                    error_msg = f"Failed to save job {j.get('title')}: {str(e)}"
                    logger.exception(error_msg)
                    errors.append(error_msg)

            # Hide jobs no longer in this feed (only if we processed the full feed for this company;
            # skip when --max-jobs stopped mid-company to avoid wrong inactive flags).
            # The feed was non-empty, so an empty found_ids means nothing passed the filters.
            try:
                if company_complete and platform not in FREE_FEEDS:
                    if platform == "jobseveryhour":
                        qs = Job.objects.filter(platform=platform, raw__feed=comp["handle"])
                    elif comp.get("dynamic_company"):
                        qs = Job.objects.filter(platform=platform)
                    else:
                        qs = Job.objects.filter(platform=platform, company=company_obj)
                    if platform in LOCAL_GE_PLATFORMS:
                        qs = qs.exclude(deadline__gte=deadline_cutoff_ge(run_started_at))
                    inactive_count = (
                        qs.filter(is_active=True)
                        .exclude(external_job_id__in=found_ids)
                        .update(is_active=False)
                    )
                    if inactive_count > 0:
                        self.stdout.write(f"  ⊘ Marked {inactive_count} old jobs as inactive")
            except Exception as e:
                error_msg = f"Failed to mark inactive jobs for {company_name} ({platform}): {str(e)}"
                logger.exception(error_msg)
                errors.append(error_msg)

            if new_budget is not None:
                new_budget = max(0, new_budget - new_count)
                if platform not in LOCAL_GE_PLATFORMS:
                    intl_left = max(0, intl_left - new_count)
            held_back_total += skipped_new
            if skipped_new:
                self.stdout.write(f"  ⊘ Left {skipped_new} new job(s) for a later run (AI daily capacity)")
            self.stdout.write(self.style.SUCCESS(f"  ✓ Fetched {company_job_count} jobs for {company_name}"))

        # Preserve international history, and retain the existing Georgian cleanup policy.
        try:
            stale_cutoff = run_started_at - timedelta(days=STALE_JOB_GRACE_DAYS)
            stale_qs = (
                Job.objects.filter(platform__in=LOCAL_GE_PLATFORMS)
                .filter(
                    Q(last_seen_at__lt=stale_cutoff)
                    | Q(last_seen_at__isnull=True, fetched_at__lt=stale_cutoff)
                )
                .exclude(deadline__gte=deadline_cutoff_ge(run_started_at))
            )
            if international_only:
                stale_qs = stale_qs.none()
            deleted_count, _ = stale_qs.delete()
            if deleted_count > 0:
                self.stdout.write(self.style.WARNING(
                    f"  🗑 Deleted {deleted_count} row(s) for jobs unseen for {STALE_JOB_GRACE_DAYS}+ days"
                ))
                logger.info("Deleted %d rows for jobs unseen for %d+ days", deleted_count, STALE_JOB_GRACE_DAYS)
        except Exception as e:
            logger.exception("Failed to delete inactive jobs: %s", e)
            self.stdout.write(self.style.WARNING(f"  ⚠ Could not delete inactive jobs: {e}"))
        
        # Verify jobs were actually saved to database
        try:
            connection.close()  # Close connection to force flush
            
            # Reconnect and verify
            connection.ensure_connection()
            
            # Count active jobs in database
            saved_count = Job.objects.filter(is_active=True).count()
            self.stdout.write(f"  📊 Active jobs in database: {saved_count}")
            logger.info("Active jobs in database after fetch: %d", saved_count)
            
        except Exception as e:
            self.stdout.write(self.style.WARNING(f"  ⚠ Could not verify database: {str(e)}"))
            logger.warning("Could not verify database after fetch: %s", str(e))
        
        self.stdout.write('')
        if errors:
            self.stdout.write(self.style.WARNING(f"Encountered {len(errors)} errors during fetch"))
            for error in errors[:5]:  # Show first 5 errors
                logger.error(error)
        
        if total > 0 or seen_total > 0 or held_back_total > 0 or (polled and not errors):
            self.stdout.write(self.style.SUCCESS(
                f"✓ Successfully fetched/updated {total} jobs ({seen_total} more still listed, unchanged;"
                f" {held_back_total} new left for later runs)"
            ))
            logger.info("Job fetch completed successfully. Total jobs: %d", total)
        else:
            logger.warning("Job fetch completed but no jobs were found/updated")
            raise CommandError("No jobs were fetched from any source")


