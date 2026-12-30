from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from .industry_taxonomy import determine_industry_tags
from .match_score import parse_snapshot, score_job
from .models import Company, Job


class IndustryTests(TestCase):
    def job(self, key, company="Acme", **kwargs):
        org, _ = Company.objects.get_or_create(name=company)
        return Job.objects.create(company=org, title="Coordinator", platform="employer",
                                  external_job_id=key, **kwargs)

    def test_employer_aliases_and_bilingual_source(self):
        for name in ["თიბისი", "სს თიბისი ბანკი", "TBC Bank LLC", "ლიბერთი, ბაზისბანკ ჯგუფი"]:
            self.assertEqual(determine_industry_tags(name, "Designer")[0], "banking")
        self.assertEqual(determine_industry_tags("თიბისი დაზღვევა", "Analyst")[0], "insurance")
        self.assertEqual(determine_industry_tags("Supabase", "Analyst")[0], "technology")
        self.assertEqual(determine_industry_tags("თიბისი", "Manager", "საცალო ვაჭრობა")[0], "retail")
        self.assertEqual(determine_industry_tags("უცნობი", "პროექტების მენეჯერი ტურიზმის სფეროში")[0], "travel")
        self.assertEqual(determine_industry_tags("Company", "Sales", "N/A")[0], "")

    def test_description_is_separate_from_benefits_and_agency(self):
        agency = "HH Recruitment"
        job = self.job("client", agency, description="Recruiting a Design Coordinator for a real estate development company.")
        self.assertEqual(job.industry_tags, "real estate")
        self.assertFalse(self.job("other", agency).industry_tags)
        job.description = "Benefits: insurance company discount and weekly travel."
        job.save(update_fields=["description"])
        job.refresh_from_db()
        self.assertFalse(job.industry_tags)
        self.assertFalse(self.job("benefits", description="გთავაზობთ ჯანმრთელობის დაზღვევას და საბანკო პროდუქტებს.").industry_tags)
        self.assertEqual(self.job("factory", description="ვენტილაციის წარმოებაში ვეძებთ პროექტის მენეჯერს").industry_tags,
                         "manufacturing")

    def test_unknown_legacy_import_is_preserved_but_never_shared(self):
        org = Company.objects.create(name="Imported service provider")
        original = Job.objects.create(company=org, title="Analyst", platform="lever", external_job_id="one",
                                      industry_tags="insurance", is_active=False)
        peer = self.job("peer", org.name)
        call_command("backfill_industry_tags", all=True, stdout=StringIO())
        original.refresh_from_db()
        peer.refresh_from_db()
        self.assertEqual((original.industry_tags, original.industry_source), ("insurance", "legacy"))
        self.assertFalse(peer.industry_tags)

    def test_only_consistent_company_evidence_is_reused(self):
        self.job("trusted", raw={"sector": "ჯანდაცვა"})
        peer = self.job("peer")
        self.assertEqual((peer.industry_tags, peer.industry_source), ("healthcare", "company_history"))
        self.job("conflict", industry_tags="retail")
        self.assertFalse(self.job("other").industry_tags)
        self.job("generic1", "კომპანია", industry_tags="retail")
        self.assertFalse(self.job("generic2", "კომპანია").industry_tags)

    @patch("jobs.ai_job_enrichment._generate", side_effect=AssertionError("no model"))
    def test_backfill_dry_run_preservation_convergence_and_no_ai(self, provider):
        peer = self.job("old")
        manual = self.job("manual", industry_tags="insurance")
        before = peer.fetched_at
        call_command("backfill_industry_tags", all=True, dry_run=True, stdout=StringIO())
        peer.refresh_from_db()
        self.assertFalse(peer.industry_tags)
        call_command("backfill_industry_tags", all=True, stdout=StringIO())
        peer.refresh_from_db()
        manual.refresh_from_db()
        self.assertEqual(peer.fetched_at, before)
        self.assertEqual(peer.industry_tags, "insurance")
        self.assertEqual(manual.industry_source, "manual")
        output = StringIO()
        call_command("backfill_industry_tags", all=True, stdout=output)
        self.assertIn("changed=0", output.getvalue())
        provider.assert_not_called()

    def test_missing_different_and_synonymous_industries(self):
        job = self.job("one", "საქართველოს ბანკი")
        def score(years):
            return score_job(job, parse_snapshot(dict(userId="u", profileVersion="1", industryYears=years)))
        self.assertIsNone(score({}).industry_percent)
        self.assertEqual(score({"საბანკო სექტორი": 1}).industry_percent, 100)
        self.assertEqual(score({"ჯანდაცვა": 1}).industry_percent, 0)
        job.industry_tags = "unknown"
        self.assertIsNone(score({"technology": 1}).industry_percent)
