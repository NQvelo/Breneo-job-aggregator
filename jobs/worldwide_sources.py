"""Free published feeds and verification of public, account-free application forms."""
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup
from django.utils import timezone as django_time

from .fetchers import clean_html_to_text
from .models import FeedPoll
from .remote_worldwide_filter import blocked_source, direct_form_url, is_remote_worldwide_listing
from .tech_roles import may_be_tech_role
from .utils import parse_date

logger = logging.getLogger(__name__)
HEADERS = {"User-Agent": "BreneoJobAggregator/1.0"}
JEH = "https://jobseveryhour.com"
# Never exchange a board's mandatory application link for an extracted employer link.
FREE_FEEDS = {
    "himalayas": ("Himalayas", "https://himalayas.app/jobs/api/search?worldwide=true&page=1"),
    "jobicy": ("Jobicy", "https://jobicy.com/api/jobs?count=100"),
    "remotejobs.org": ("RemoteJobs.org", "https://remotejobs.org/api/v1/jobs?limit=50"),
    "remotive": ("Remotive", "https://remotive.com/api/remote-jobs"),
}
JEH_EMPLOYERS = ("supabase", "canonical", "railway", "automattic", "posthog", "zapier", "n8n")
APPROVED_ATS = {"ashby", "greenhouse", "lever"}


def reserve_poll(source, now=None):
    """One conditional UPDATE prevents competing workers from polling the same feed."""
    now = now or django_time.now()
    FeedPoll.objects.get_or_create(source=source, defaults={"next_allowed_at": now})
    interval = timedelta(hours=6 if source == "remotive" else 1)
    return bool(FeedPoll.objects.filter(source=source, next_allowed_at__lte=now).update(
        next_allowed_at=now + interval
    ))


def _date(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc)
    result = parse_date(value)
    if result and result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result


def fetch_free_feed(platform):
    name, endpoint = FREE_FEEDS[platform]
    response = httpx.get(endpoint, headers=HEADERS, timeout=30)
    response.raise_for_status()
    payload = response.json()
    rows = payload["data" if platform == "remotejobs.org" else "jobs"]
    results = []
    for row in rows:
        if blocked_source(row):
            continue
        if platform == "himalayas":
            if row.get("locationRestrictions") != [] or "timezoneRestrictions" not in row:
                continue
            link, company, location = row.get("applicationLink"), row.get("companyName"), "Worldwide"
        elif platform == "jobicy":
            link, company, location = row.get("url"), row.get("companyName"), row.get("jobGeo")
        elif platform == "remotejobs.org":
            geo = row.get("location_normalization") or {}
            if geo.get("status") != "known" or geo.get("scope") != "worldwide" or row.get("direct_apply") is not True:
                continue
            if any(geo.get(k) for k in ("regions", "excluded_countries", "countries", "timezones")):
                continue
            link, company, location = row.get("apply_url"), row["company"]["name"], row.get("location")
        else:
            link, company = row.get("url"), row.get("company_name")
            location = row.get("candidate_required_location")
        # Free tiers currently supply intermediary pages. Do not crawl those pages,
        # purchase URLs, or publish an intermediary page as a direct application.
        if not direct_form_url(link):
            continue
        deadline = _date(row.get("expiryDate"))
        if deadline and deadline <= django_time.now():
            continue
        results.append({
            "platform": platform, "external_job_id": row.get("id") or row.get("guid"),
            "title": row.get("title") or row.get("jobTitle"), "company": company,
            "location": location, "workplace_type": "Remote",
            "description": clean_html_to_text(row.get("description") or row.get("jobDescription")),
            "posted_at": _date(row.get("posted_at") or row.get("pubDate") or row.get("publication_date")),
            "deadline": deadline, "apply_url": link,
            "raw": {**row, "source": name, "source_url": row.get("guid") or "https://" + urlsplit(endpoint).netloc},
        })
    logger.info("%s: %d listings, %d potential direct forms", name, len(rows), len(results))
    return results


def _job_detail(client, slug):
    # The public get_job method explicitly returns the original employer application link.
    response = client.post(f"{JEH}/mcp", headers={"Accept": "application/json, text/event-stream"},
                           json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                 "params": {"name": "get_job", "arguments": {"job": slug}}})
    response.raise_for_status()
    data = response.json()["result"]
    if data.get("isError"):
        raise ValueError("Job detail lookup failed")
    header, _, body = data["content"][0]["text"].partition("\n\n")
    match = re.search(r"^Open: .*?Apply on the employer's site: (https://\S+)$", header, re.M)
    if not match or not body.strip() or f"Page: {JEH}/job/{slug}/" not in header:
        return None
    return match.group(1), body.strip()


def fetch_jobs_every_hour(handle):
    if handle not in JEH_EMPLOYERS:
        raise ValueError("Unknown employer feed")
    with httpx.Client(headers=HEADERS, timeout=20) as client:
        response = client.get(f"{JEH}/api/v1/companies/{handle}.json")
        response.raise_for_status()
        return jobs_from_rows(client, handle, response.json()["jobs"])


def jobs_from_rows(client, handle, rows):
    jobs = []
    for row in rows:
        job = {
            "title": row["title"], "company": row["company"], "location": row["location"],
            "platform": "jobseveryhour", "external_job_id": row["id"],
            "posted_at": _date(row.get("posted_at") or row.get("posted")),
            "salary": row.get("salary") or None,
            "raw": {"source": "Jobs Every Hour", "source_url": row["url"], "feed": handle},
        }
        if not row.get("remote") and not re.search(r"home based|remote", row["location"] or "", re.I):
            continue
        job["workplace_type"] = "Remote"
        if not is_remote_worldwide_listing(job) or not may_be_tech_role(job["title"]) or blocked_source(job):
            continue
        if row["url"] != f"{JEH}/job/{row['id']}/" or not re.fullmatch(r"[a-z0-9-]+", row["id"]):
            continue
        if job["posted_at"] and job["posted_at"] < django_time.now() - timedelta(days=150):
            continue
        try:
            detail = _job_detail(client, row["id"])
        except (httpx.HTTPError, KeyError, ValueError, IndexError) as exc:
            logger.warning("Incomplete detail for %s: %s", row["id"], exc)
            jobs.append({**job, "detail_failed": True})
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                break
            continue
        if detail:
            job["apply_url"], job["description"] = detail
            jobs.append(job)
    return jobs


class FormVerifier:
    """Only perform read-only checks on fixed ATS hosts. Never follow redirects."""

    def __init__(self):
        self.ashby_boards = {}

    def verify(self, job):
        url = job.get("apply_url") or ""
        raw = job.get("raw") or {}
        if blocked_source(job) or raw.get("requires_registration") or raw.get("direct_apply") is False:
            return False
        if not job.get("description") or not is_remote_worldwide_listing(job):
            return False
        # Only Jobs Every Hour permits resolving the original posting into its form.
        if job["platform"] == "jobseveryhour":
            if re.fullmatch(r"https://jobs\.ashbyhq\.com/[\w-]+/[\w-]+", url, re.ASCII):
                url += "/application"
            elif re.fullmatch(r"https://jobs(?:\.eu)?\.lever\.co/[\w-]+/[\w-]+", url, re.ASCII):
                url += "/apply"
        if not direct_form_url(url):
            return False
        if urlsplit(url).hostname == "jobs.ashbyhq.com":
            handle = urlsplit(url).path.split("/")[1]
            if handle not in self.ashby_boards:
                response = httpx.get(f"https://api.ashbyhq.com/posting-api/job-board/{handle}",
                                     headers=HEADERS, timeout=20)
                response.raise_for_status()
                self.ashby_boards[handle] = {j["applyUrl"]: j for j in response.json()["jobs"]
                                             if j.get("isListed") is True and j.get("isRemote") is True}
            posting = self.ashby_boards[handle].get(url)
            if not posting or not is_remote_worldwide_listing({
                "raw": posting, "title": posting["title"], "location": posting.get("location"),
                "description": posting.get("descriptionPlain"), "workplace_type": "Remote",
            }):
                return False
            page = httpx.get(url, headers=HEADERS, timeout=15)
            if page.status_code in (404, 410) or page.is_redirect:
                return False
            page.raise_for_status()
            title = BeautifulSoup(page.content, "html.parser").title
            if (not title or posting["title"].casefold() not in title.get_text().casefold()
                    or 'type="password"' in page.text.lower()):
                return False
            evidence = "ashby_listed_application"
        else:
            response = httpx.get(url, headers=HEADERS, timeout=15)
            if response.status_code in (404, 410) or response.is_redirect:
                return False
            response.raise_for_status()
            form = BeautifulSoup(response.content, "html.parser").select_one("form#application-form")
            if (not form or form.select_one('input[type=password]') or
                    not form.select_one('input#email, input[type=email], input[name=email]') or
                    not form.select_one('button[type=submit], input[type=submit], button#btn-submit')):
                return False
            evidence = "public_html_form"
        if raw.get("source_url") and job["platform"] in {*FREE_FEEDS, "jobseveryhour"}:
            job["description"] = job["description"].rstrip() + f"\n\nSource: {raw['source']} — {raw['source_url']}"
        job["apply_url"] = url
        job["raw"] = {**raw, "verified_form_url": url, "form_evidence": evidence,
                      "requires_registration": False, "direct_apply": True,
                      "verified_at": django_time.now().isoformat()}
        return True
