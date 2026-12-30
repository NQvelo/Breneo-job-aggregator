from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import TestCase

from .industry_taxonomy import determine_industry_tags
from .match_score import parse_snapshot, score_job
from .models import Company, Job


class IndustryTests(TestCase):
    def job(self, key, company="Acme", **kwargs):
        org, _ = Company.objects.get_or_create(name=company)
        return Job.objects.create(company=org, title="Backend Developer", platform="employer",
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

    def test_specific_employer_names_and_sector_aliases(self):
        from .industry_catalog import ALIASES, COMPANIES, canonical
        self.assertTrue(set(COMPANIES.values()) <= set(ALIASES.values()))
        for name, expected in [
            ("შპს თიბისი ლიზინგი", "lending"), ("TBC Bank LLC", "banking"),
            ("ჯორჯიან ქარდი", "payments"), ("UGT Cloudforce", "cloud"),
            ("სს თელმიკო", "energy"), ("TAV Georgia", "aviation"),
        ]:
            self.assertEqual(determine_industry_tags(name, "Designer"), (expected, "company_map"))
        self.assertEqual(canonical("ლოჯისტიკა"), "logistics")
        self.assertEqual(canonical("ლიზინგი"), "lending")
        self.assertFalse(determine_industry_tags("TAV Georgia Partner", "Coordinator")[0])
        self.assertFalse(self.job("category", raw={"category": "accounting"}).industry_tags)

    def test_contradictory_or_incidental_mentions_are_not_evidence(self):
        for text in [
            "ჩვენი კლიენტებია ბანკი და სადისტრიბუციო კომპანია.",
            "კომპანიის პირველი ნაბიჯები ხორცპროდუქტების წარმოებას უკავშირდება.",
            "ჩვენი გუნდი თანამშრომლობს სხვადასხვა სტომატოლოგიურ კლინიკასთან.",
            "HR საკონსულტაციო კომპანია პარტნიორი ჰოლდინგისთვის ეძებს ასისტენტს.",
            "Benefits: fitness club and insurance company discounts.",
            "Requirements: prior work at a shipping company.",
            "Clients include a medical device manufacturer.",
            "Formerly a leasing company.",
            "We are not a consulting firm.",
            "A consulting firm and a leasing company.",
            "სადისტრიბუციო კომპანია და სამედიცინო ცენტრი.",
        ]:
            self.assertEqual(determine_industry_tags("Acme", "Coordinator", None, text)[0], "", text)

    def test_weak_evidence_stays_local_and_is_recomputed(self):
        job = self.job("local", description="სადისტრიბუციო კომპანია აცხადებს ვაკანსიას.")
        self.assertEqual((job.industry_tags, job.industry_source), ("distribution", "business_text"))
        self.assertFalse(self.job("peer").industry_tags)
        job.description = "Requirements: work at a consulting firm."
        job.save(update_fields=["description"])
        job.refresh_from_db()
        self.assertFalse(job.industry_tags)
        for key, intro, expected in [
            ("named", "dxFeed is pleased to announce a vacancy for an analyst.", "fintech"),
            ("provider", "We are partnering with our client, a healthcare interpreting and language services provider.", "language services"),
            ("other", "Tools include dxFeed.", ""),
        ]:
            self.assertEqual(self.job(key, "HR.ge", description=intro).industry_tags or "", expected)

    @patch("jobs.ai_job_enrichment._generate", side_effect=AssertionError("no model"))
    def test_missing_visible_scope_and_reviewed_plan(self, generate):
        live = self.job("live", "TAV Georgia")
        closed = self.job("closed", "TAV Georgia", is_active=False)
        manual = self.job("manual", "UGT", industry_tags="retail")
        untouched = self.job("prior", "Georgian Card")
        Job.objects.filter(pk__in=[live.pk, closed.pk]).update(industry_tags=None, industry_source=None)
        Job.objects.filter(pk=untouched.pk).update(industry_tags="banking", industry_source="company_map")

        def run(**kwargs):
            out = StringIO()
            call_command("backfill_industry_tags", missing_visible=True, stdout=out, **kwargs)
            return out.getvalue()

        preview = run(dry_run=True)
        self.assertIn("processed=1 changed=1", preview)
        with self.assertRaises(CommandError):
            run(expect_plan="old")
        live.refresh_from_db()
        self.assertFalse(live.industry_tags)
        run(expect_plan=preview.split("plan=")[1].splitlines()[0])
        for job, expected in [(live, "aviation"), (closed, None), (manual, "retail"), (untouched, "banking")]:
            job.refresh_from_db()
            self.assertEqual(job.industry_tags, expected)
        self.assertIn("changed=0", run())
        generate.assert_not_called()

    def test_separate_about_section_and_client_specific_roles(self):
        examples = [
            ("ანაზღაურება: შეთანხმებით. კომპანიის შესახებ Acme არის ჯანსაღი კვების კომპანია.", "food service"),
            ("Salary: negotiable. About the company We are a SaaS startup.", "saas"),
            ("ვაკანსია. სამუშაო პირობები: შეღავათი. კომპანიის შესახებ Benefits: fitness club.", ""),
            ("საფინანსო კომპანია აცხადებს ვაკანსიას.", "financial institution"),
            ("მიკროსაფინანსო ორგანიზაცია აცხადებს ვაკანსიას.", "lending"),
        ]
        for description, expected in examples:
            self.assertEqual(determine_industry_tags("Acme", "Coordinator", None, description)[0], expected)
        self.job("provider", "One Point", raw={"sector": "retail"})
        self.assertFalse(self.job("unrelated", "One Point").industry_tags)
