from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import httpx
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from .management.commands import fetch_jobs
from .models import Company, Job
from .remote_worldwide_filter import (
    blocked_source, direct_form_url, is_international_listing_allowed, is_remote_worldwide_listing,
)
from .serializers import NestedJobSerializer
from .worldwide_sources import (
    FREE_FEEDS, FormVerifier, fetch_free_feed, fetch_jobs_every_hour, reserve_poll,
)

GH = "https://job-boards.greenhouse.io/example/jobs/123"
ASHBY = "https://jobs.ashbyhq.com/example/123/application"
FORM = '<form id="application-form"><input id="email"><button type="submit">Apply</button></form>'


def response(data=None, html="", code=200):
    return httpx.Response(code, json=data, request=httpx.Request("GET", GH)) if data else httpx.Response(
        code, text=html, request=httpx.Request("GET", GH)
    )


def listing(**extra):
    return {
        "title": "Software Engineer", "location": "Home based - Worldwide", "company": "Example",
        "platform": "jobseveryhour", "external_job_id": "engineer", "apply_url": GH,
        "description": "Design software. This is a globally remote role.",
        "raw": {"source": "Jobs Every Hour", "source_url": "https://jobseveryhour.com/job/engineer/",
                "feed": "canonical"}, **extra,
    }


class StrictEligibilityTests(SimpleTestCase):
    def test_reject_counterexamples(self):
        for text in (
            "You must be based in Kenya.", "This role is US only.", "Work from anywhere within Europe.",
            "Applicants must have the right to work in Canada.", "Only open to residents of Brazil.",
            "You need to be located in France.", "Worldwide except Australia.", "UTC+10 required.",
            "4 hours of overlap with Berlin.", "Applicants from listed countries and similar regions.",
            "This is a hybrid role.", "Remote - EMEA", "Candidates based in India.",
        ):
            with self.subTest(text=text):
                self.assertFalse(is_remote_worldwide_listing(listing(description="x" * 17000 + " " + text)))
        for text in ("Remote first. We serve customers worldwide.", "Fully distributed team.",
                     "A global company across all time zones."):
            self.assertFalse(is_remote_worldwide_listing(listing(location="Remote", description=text)))
        for raw in ({"timezoneRestrictions": [-5]}, {"locationRestrictions": ["France"]},
                    {"applicantLocationRequirements": {"name": "UK"}}, {"isRemote": False}):
            self.assertFalse(is_remote_worldwide_listing(listing(raw=raw)))
        self.assertFalse(is_remote_worldwide_listing(listing(location_country="USA")))

    def test_never_follow_aggregators_or_untrusted_urls(self):
        for url in ("", "https://remotejobs.org/remote-jobs/123", "https://jobicy.com/jobs/123",
                    "https://jobs.ashbyhq.com.evil.example/example/123/application",
                    GH + "?next=https://example.com", "http://jobs.lever.co/org/id/apply",
                    "https://jobs.lever.co/org/id", "https://example.com/login"):
            self.assertFalse(direct_form_url(url))
        self.assertFalse(is_international_listing_allowed(listing()))

    @patch("jobs.worldwide_sources.httpx.get")
    def test_form_or_registration_gate(self, get):
        for html in ("Login", FORM.replace("email", "username"), FORM.replace("<input", '<input type="password"><input')):
            get.return_value = response(html=html)
            self.assertFalse(FormVerifier().verify(listing()))
        get.return_value = response(code=302)
        self.assertFalse(FormVerifier().verify(listing()))
        get.return_value = response(html=FORM)
        job = listing()
        self.assertTrue(FormVerifier().verify(job))
        self.assertTrue(is_international_listing_allowed(job))
        for text in ("Registration required.", "Sign in to apply", "You must create an account first."):
            self.assertFalse(is_international_listing_allowed({**job, "description": text}))
        self.assertFalse(is_international_listing_allowed({**job, "apply_url": GH + "4"}))

    @patch("jobs.worldwide_sources.httpx.get")
    def test_ashby_requires_current_listed_remote_application(self, get):
        posting = {"isListed": True, "isRemote": True, "applyUrl": ASHBY, "title": "Software Engineer",
                   "location": "Remote, Global", "descriptionPlain": "Work from anywhere."}
        job = listing(apply_url=ASHBY.removesuffix("/application"))
        for change in ({"isListed": False}, {"location": "Remote, US"}, {"isRemote": False}):
            get.return_value = response({"jobs": [{**posting, **change}]})
            self.assertFalse(FormVerifier().verify(job))
        get.side_effect = [response({"jobs": [posting]}), response(html="<title>Software Engineer @ Example</title>")]
        self.assertTrue(FormVerifier().verify(job))
        self.assertEqual(job["apply_url"], ASHBY)
        self.assertTrue(is_international_listing_allowed(job))

    @patch("jobs.worldwide_sources.httpx.get")
    def test_free_board_links_are_not_bypassed(self, get):
        for platform in FREE_FEEDS:
            row = {"title": "Engineer", "locationRestrictions": [], "timezoneRestrictions": [],
                   "location_normalization": {"status": "known", "scope": "worldwide"},
                   "company": {"name": "Example"}, "direct_apply": True,
                   "url": "https://board.example/job", "applicationLink": "https://board.example/job",
                   "apply_url": "https://board.example/job", "description": f"Go to {GH}"}
            get.return_value = response({"data": [row], "jobs": [row]})
            self.assertEqual(fetch_free_feed(platform), [])
            self.assertNotIn("Authorization", get.call_args.kwargs["headers"])

    @patch("jobs.worldwide_sources.httpx.Client")
    def test_company_feed_reads_only_eligible_details(self, client):
        api = client.return_value.__enter__.return_value
        item = dict(id="engineer", title="Software Engineer", company="Example", remote=True,
                    location="Remote, Global", url="https://jobseveryhour.com/job/engineer/")
        api.get.return_value = response({"jobs": [item, {**item, "location": "UK"}]})
        text = f"Engineer\nOpen: last seen today. Apply on the employer's site: {GH}\nPage: {item['url']}\n\nBuild software."
        api.post.return_value = response({"result": {"content": [{"text": text}]}})
        jobs = fetch_jobs_every_hour("canonical")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["apply_url"], GH)
        self.assertEqual(api.post.call_count, 1)
        self.assertEqual(api.post.call_args.kwargs["json"]["params"]["name"], "get_job")

    def test_retired_source_variants(self):
        for job in ({"platform": "We Work Remotely"}, {"platform": "WWR"},
                    {"raw": {"source": "weworkremotely"}}, {"apply_url": "https://weworkremotely.com/jobs/1"}):
            self.assertTrue(blocked_source(job))
        self.assertNotIn("weworkremotely", fetch_jobs.PLATFORM_TO_FETCHER)


class ImportTests(TestCase):
    def test_shared_rate_limit(self):
        now = timezone.now()
        for name, hours in (("jobicy", 1), ("remotive", 6)):
            self.assertTrue(reserve_poll(name, now))
            self.assertFalse(reserve_poll(name, now + timedelta(minutes=59)))
            self.assertTrue(reserve_poll(name, now + timedelta(hours=hours)))

    def test_database_rejects_retired_jobs(self):
        company = Company.objects.create(name="Test")
        for platform, link in (("We Work Remotely", GH), ("weworkremotely", None),
                               ("feed", "https://weworkremotely.com/jobs/1")):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Job.objects.bulk_create([Job(company=company, title="Test", platform=platform,
                                             apply_url=link, external_job_id="job")])

    @patch("jobs.worldwide_sources.httpx.get")
    def test_full_pipeline_preserves_other_employers_and_local_jobs(self, get):
        get.return_value = response(html=FORM)
        co = Company.objects.create(name="Test")
        for platform in ("jobs.ge", "employer"):
            Job.objects.create(company=co, title="Local", platform=platform, external_job_id="1")
        source = {"name": "canonical", "platform": "jobseveryhour", "handle": "canonical", "dynamic_company": True}
        with patch.object(fetch_jobs, "COMPANIES", [source]), patch.dict(
            fetch_jobs.PLATFORM_TO_FETCHER,
            {"jobseveryhour": lambda handle: [listing(), listing(location="Remote - Spain", external_job_id="2")]}
        ):
            call_command("fetch_jobs", "--international-only", "--no-ai-limit", stdout=StringIO())
        self.assertEqual(Job.objects.filter(is_active=True).count(), 3)
        job = Job.objects.get(platform="jobseveryhour")
        output = NestedJobSerializer(job).data
        self.assertEqual(output["apply_url"], GH)
        self.assertEqual(output["source_name"], "Jobs Every Hour")
        self.assertIn(output["source_url"], output["description"])
        self.assertTrue(output["direct_apply"])
        self.assertFalse(output["requires_registration"])
        self.assertEqual(job.work_mode, "remote")
        self.assertEqual(fetch_jobs.hide_disallowed_international_jobs(), 0)
        Job.objects.filter(pk=job.pk).update(apply_url="https://example.com/login")
        self.assertEqual(fetch_jobs.hide_disallowed_international_jobs(), 1)
        self.assertEqual(Job.objects.filter(is_active=True).count(), 2)
