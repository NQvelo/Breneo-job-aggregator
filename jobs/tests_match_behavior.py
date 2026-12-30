"""Integration checks for personalization from authenticated candidate activity."""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .applicant_profile import ApplicantProfile
from .match_behavior import georgia_date, load_preferences
from .models import Company, Job, JobApplication, JobDetailView, UserJobMatch
from .services.job_applications import JobApplicationService
from .user_match_store import refresh_all_stored_profiles

PATH = "/internal/job-matches"
KEY = "test-activity"
SKILLS = ["Python", "Docker", "Django", "Git", "Redis"]


@override_settings(INTERNAL_API_KEY=KEY)
class BehaviorTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.company = Company.objects.create(name="Match behavior")
        self.who = ApplicantProfile("candidate-1")
        self.service = JobApplicationService()
        self.profile = dict(userId=self.who.user_id, profileVersion="same", scope="worldwide",
                            profession="Backend Developer", skills=["Python"], seniority="mid",
                            industryYears={"fintech": 2}, limit=1)
        self.origin = self.job("source", location_country="Georgia", location="Tbilisi")
        self.similar = self.job("similar")
        self.other = self.job("other", work_mode="onsite")

    def job(self, key, **fields):
        args = dict(company=self.company, title="Backend Engineer", external_job_id=key,
                    platform="employer", posted_at=timezone.now(), location_country="Germany",
                    location="Berlin", skills_required=SKILLS, industry_tags="fintech",
                    seniority="mid", work_mode="remote")
        return Job.objects.create(**(args | fields))

    def post(self, suffix="", **kwargs):
        response = self.client.post(PATH + suffix, self.profile | kwargs, format="json", HTTP_X_INTERNAL_KEY=KEY)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def one(self, job=None, **kwargs):
        return self.post("/one", jobId=(job or self.similar).pk, **kwargs)

    def view(self):
        return self.post("/view", jobId=self.origin.pk)["recorded"]

    def test_explicit_visible_view_only_no_passive_tracking_or_self_boost(self):
        self.one()
        self.post()
        self.post("/search")
        self.assertFalse(JobDetailView.objects.exists())
        body = {"jobId": self.origin.pk, "userId": self.who.user_id}
        self.assertEqual(self.client.post(PATH + "/view", body, format="json").status_code, 401)
        for change, code in (({"userId": ""}, 400), ({"jobId": True}, 400),
                             ({"jobId": self.job("hidden", is_active=False).pk}, 404)):
            response = self.client.post(PATH + "/view", body | change, format="json", HTTP_X_INTERNAL_KEY=KEY)
            self.assertEqual(response.status_code, code)
        self.assertFalse(JobDetailView.objects.exists())
        self.assertTrue(self.view())
        self.assertFalse(self.view())
        self.assertEqual(JobDetailView.objects.count(), 1)
        self.assertEqual(self.one(self.origin)["behavior_bonus"], 0)
        JobDetailView.objects.update(viewed_on=georgia_date() - timedelta(days=1))
        self.assertTrue(self.view())
        self.assertEqual(JobDetailView.objects.count(), 1)

    @patch("jobs.ai_job_enrichment._generate", side_effect=AssertionError("no AI"))
    def test_same_day_reranking_user_isolation_and_consistency(self, provider):
        before = self.one()
        self.assertEqual(before["match_percent"], 72)
        self.assertEqual(before["behavior_bonus"], 0)
        self.assertEqual(self.post()[0]["id"], self.other.pk)
        self.view()
        scored = self.one()
        self.assertGreater(scored["match_percent"], before["match_percent"])
        self.assertEqual(scored["base_match_percent"], before["match_percent"])
        self.assertEqual(self.post()[0], scored)
        self.assertEqual(self.post("/search")[0], scored)
        self.assertEqual(self.post("/search", sort="date")[0]["id"], self.other.pk)
        self.assertEqual(self.one(userId="different"), before)
        self.assertEqual(self.post(userId="different")[0]["id"], self.other.pk)
        self.assertEqual(self.one(userId="different", behavior_bonus=10, preferences={"remote": 100}), before)
        provider.assert_not_called()

    def test_save_apply_replace_each_other_unsave_and_withdraw_revert(self):
        self.view()
        viewed = self.one()["behavior_bonus"]
        self.service.save_job(self.who, self.origin.pk)
        saved = self.one()["behavior_bonus"]
        self.assertGreater(saved, viewed)
        self.service.unsave_job(self.who.user_id, self.origin.pk)
        self.assertEqual(self.one()["behavior_bonus"], viewed)
        self.service.save_job(self.who, self.origin.pk)
        self.service.apply(self.who, self.origin.pk)
        applied = self.one()["behavior_bonus"]
        self.assertGreater(applied, saved)
        self.assertEqual(load_preferences(self.who.user_id).total, 6)
        self.assertEqual(self.post(scope="georgia"), [])
        self.service.withdraw(self.who.user_id, self.origin.pk)
        self.assertEqual(self.one()["behavior_bonus"], viewed)

    def test_existing_applications_decay_expire_and_cron_uses_fresh_evidence(self):
        self.post()
        user = self.who.user_id
        app = JobApplication.objects.create(external_user_id=user, job=self.origin, applied_at=timezone.now())
        recent = self.one()
        refresh_all_stored_profiles()
        stored = UserJobMatch.objects.get(user_id=user, job=self.similar)
        self.assertEqual(stored.match_percent, recent["match_percent"])
        app.applied_at -= timedelta(days=60)
        app.status = JobApplication.Status.INTERVIEW
        app.save()
        older = self.one()["behavior_bonus"]
        self.assertTrue(0 < older < recent["behavior_bonus"])
        app.applied_at -= timedelta(days=30)
        app.save()
        JobDetailView.objects.create(user_id=user, job=self.other, viewed_on=georgia_date() - timedelta(days=90))
        refresh_all_stored_profiles()
        self.assertFalse(JobDetailView.objects.exists())
        self.assertEqual(self.one()["behavior_bonus"], 0)
        self.assertEqual(self.post()[0]["id"], self.other.id)

    def test_behavior_cannot_bypass_minimum_or_profession_and_is_bounded(self):
        for i in range(12):
            JobApplication.objects.create(external_user_id=self.who.user_id, job=self.job(str(i)),
                                          applied_at=timezone.now())
        self.assertTrue(0 < self.one()["behavior_bonus"] <= 10)
        conflict = self.job("conflict", title="Product Designer")
        self.assertEqual(self.one(conflict)["behavior_bonus"], 0)
        weak = dict(profession="", seniority="unknown", industryYears={})
        self.assertEqual(self.one(**weak)["match_percent"], 20)
        self.assertEqual(self.post(**weak), [])
        self.assertEqual(self.post(skills=[], profession=""), [])
        self.assertLessEqual(self.one(skills=SKILLS)["match_percent"], 100)

    def test_one_batch_of_history_queries_for_many_jobs(self):
        self.view()
        for i in range(12):
            self.job(str(i))
        with self.assertNumQueries(3):
            preferences = load_preferences(self.who.user_id)
        jobs = list(Job.objects.all())
        with self.assertNumQueries(0):
            for job in jobs:
                preferences.affinity(job)


class MatchingReadinessTests(TestCase):
    def test_matching_readiness_checks_migrations_and_columns(self):
        from django.db import DatabaseError
        from django.db.migrations.recorder import MigrationRecorder

        self.assertEqual(self.client.get("/health/matching/").content, b"ok")
        with patch.object(MigrationRecorder.Migration.objects, "filter",
                          return_value=MigrationRecorder.Migration.objects.none()):
            self.assertEqual(self.client.get("/health/matching/").status_code, 503)
        with patch.object(JobDetailView.objects, "filter", side_effect=DatabaseError("DB details")):
            response = self.client.get("/health/matching/")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.content, b"unavailable")
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(self.client.get("/health/").status_code, 200)


@override_settings(INTERNAL_API_KEY=KEY)
class RecommendationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.company = Company.objects.create(name="Examples")
        self.uid = "candidate"
        self.profile = dict(userId=self.uid, profileVersion="1", scope="worldwide", limit=9,
                            skills=["Figma"], profession="Product Designer", seniority="mid")

    def job(self, title, skills=()):
        # These fixtures exercise profession ranking independently of catalog admission.
        job = Job.objects.create(title=title, company=self.company, external_job_id=title,
                                  platform="employer", location_country="Germany", location="Berlin",
                                  skills_required=list(skills), seniority="mid")
        Job.objects.filter(pk=job.pk).update(is_tech_role=True)
        return job

    def request(self, path="", **body):
        return self.client.post(PATH + path, self.profile | body, format="json", HTTP_X_INTERNAL_KEY=KEY)

    def test_roles_partial_skills_and_related_only_when_empty(self):
        from .match_roles import resolve_role
        for title, slug in [("პროექტების ხელმძღვანელი", "project_manager"),
                            ("მონაცემების ანალიტიკოსი", "data_analyst"),
                            ("გრაფიკული დიზაინერის", "graphic")]:
            self.assertEqual(resolve_role(title).specialty, slug)
        related = self.job("გრაფიკული დიზაინერი", ["Figma", "Photoshop"])
        self.job("Accountant", ["Figma"])
        rows = self.request().data
        self.assertEqual([r["id"] for r in rows], [related.pk])
        self.assertEqual(rows[0]["recommendation_kind"], "related")
        self.assertGreaterEqual(rows[0]["base_match_percent"], 35)
        direct = self.job("დიზაინ კოორდინატორი", ["Figma", "Excel", "Jira", "Git"])
        refresh_all_stored_profiles()
        rows = self.request().data
        self.assertEqual([r["id"] for r in rows], [direct.pk])
        self.assertEqual(rows[0]["recommendation_kind"], "direct")
        self.assertEqual(rows[0]["skills_percent"], 25)
        self.assertEqual(rows[0]["profession_percent"], 75)
        self.assertEqual(rows[0]["match_percent"], 64)
        self.assertEqual(self.request("/one", jobId=direct.id).data, rows[0])

    def test_expired_last_direct_card_activates_related_on_next_request(self):
        primary = self.job("Product Designer")
        secondary = self.job("Graphic Designer")
        self.assertEqual([r["id"] for r in self.request().data], [primary.pk])
        Job.objects.filter(pk=primary.pk).update(is_active=False)
        self.assertEqual([r["id"] for r in self.request().data], [secondary.pk])

    def test_unrelated_job_with_shared_skills_is_not_project_management(self):
        for title in ("ლაივისა და ვიდეოკონტენტის წამყვანი", "სერვის კოორდინატორი"):
            self.job(title, ["Excel", "Word"])
        self.assertEqual(self.request(profession="Project Lead", skills=["Excel", "Word"]).data, [])

    def test_related_cannot_cross_cutoff_or_hide_applied(self):
        job = self.job("Graphic Designer", ["Excel", "Jira", "Git", "Word"])
        self.assertEqual(self.request(seniority="unknown").data, [])
        JobApplication.objects.create(job=job, external_user_id=self.uid, applied_at=timezone.now())
        self.assertEqual(self.request(skills=["Excel"]).data, [])

    def test_daily_impressions_trusted_rank_and_conversions(self):
        from .models import MatchImpression
        from .match_metrics import metrics
        from .match_behavior import record_view
        origin = self.job("UX Designer")
        job = self.job("UX Designer (Web)")
        self.job("UI Designer")
        record_view(self.uid, origin.pk)
        rows = self.request(includeImpressions=True).data
        token = next(r["impression_token"] for r in rows if r["id"] == job.pk)
        self.assertEqual(self.request("/impressions", tokens=[token], userId="other").status_code, 400)
        self.assertEqual(self.request("/impressions", tokens=[token + "x"]).status_code, 400)
        for _ in range(2):
            self.assertEqual(self.request("/impressions", tokens=[token, token]).status_code, 200)
        impression = MatchImpression.objects.get()
        self.assertLess(impression.position, impression.base_position)
        self.assertEqual(JobDetailView.objects.count(), 1)
        svc = JobApplicationService()
        who = ApplicantProfile(self.uid)
        with self.captureOnCommitCallbacks(execute=True):
            svc.save_job(who, job.pk)
        with self.captureOnCommitCallbacks(execute=True):
            svc.apply(who, job.pk)
        counts = next(row for row in metrics(28, True) if row["promoted"] and not row["related"])
        self.assertEqual((counts["impressions"], counts["saves"], counts["applies"]), (1, 1, 1))
        self.assertFalse(any(row["impressions"] for row in metrics(28)))
