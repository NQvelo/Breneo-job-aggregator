from io import StringIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from .ai_job_enrichment import ai_pending_q, apply_ai_result, validate_ai_result
from .gemini_job_parser import apply_parsed_to_job, validate_and_normalize_parsed
from .match_score import parse_snapshot, score_job
from .models import Company, Job, UserJobMatch, visible_jobs_q
from .skill_variants import distinct_ai_skills

FIVE = ["Python", "Django", "Docker", "Git", "Redis"]
DESCRIPTION = "Requirements: Python, Django, Docker, Git and Redis. Preferred: JavaScript, Jira."
PROFILE = {
    "userId": "minimum", "profileVersion": "1", "skills": ["Python"], "seniority": "mid",
    "yearsExperienceTotal": None, "industryYears": {}, "languages": [], "scope": "worldwide", "limit": 10,
}


def ai_result(skills):
    return validate_ai_result({
        "summary": "Backend role.",
        "skills_required": [{"name": s, "evidence": s} for s in skills],
        "skills_preferred": [{"name": "JavaScript", "evidence": "JavaScript"}],
        "tools": [{"name": "Jira", "evidence": "Jira"}],
    }, DESCRIPTION)


@override_settings(INTERNAL_API_KEY="test-minimum", AI_ONLY_LISTINGS=True)
class MinimumSkillsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.company = Company.objects.create(name="Minimum Co")

    def job(self, key, skills, platform="employer", description=""):
        return Job.objects.create(company=self.company, title="Backend Engineer", platform=platform,
                                  external_job_id=key, skills_required=skills, description=description,
                                  location="Berlin", location_country="Germany", seniority="mid")

    def post(self, suffix="", **extra):
        return self.client.post("/internal/job-matches" + suffix, PROFILE | extra, format="json",
                                HTTP_X_INTERNAL_KEY="test-minimum")

    def test_aliases_and_unverified_items_do_not_count(self):
        skills = ["Python", "Docker", "Git", "JavaScript", "JS", " javascript ", "", None, 1]
        self.assertEqual(len(distinct_ai_skills(skills)), 4)
        self.assertEqual(len(validate_and_normalize_parsed({"skills_required": skills})["skills_required"]), 4)
        self.assertCountEqual(ai_result([*FIVE[:4], "Python", "Java", "Rust"])["skills_required"], FIVE[:4])
        self.assertEqual(len(ai_result(FIVE)["skills_required"]), 5)
        self.assertEqual(len(distinct_ai_skills([f"S{i}" for i in range(25)])), 20)

    def test_short_list_is_searchable_and_visible_in_detail(self):
        valid = self.job("valid", FIVE)
        short = self.job("short", [*FIVE[:4], " python ", ""])
        self.assertEqual(score_job(short, parse_snapshot(PROFILE)).skills_percent, 25)
        self.assertEqual(score_job(valid, parse_snapshot(PROFILE)).skills_percent, 20)
        for path in (reverse("job_search"), reverse("job-list")):
            response = self.client.get(path, {"limit": 2, "skills": "python"})
            self.assertCountEqual([r["id"] for r in response.data["results"]], [valid.pk, short.pk])
            page = response.data["pagination"]
            self.assertEqual(page.get("total_items", page.get("total_results")), 2)
        self.assertEqual(self.client.get(reverse("job-detail", args=[short.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("job_details"), {"job_id": short.pk}).status_code, 200)
        grouped = self.client.get(reverse("jobs_grouped_by_company"))
        self.assertCountEqual([j["id"] for j in grouped.data[0]["jobs"]], [valid.pk, short.pk])

    def test_current_ai_result_cannot_be_padded_by_preferred_tools_or_fallback(self):
        job = self.job("imported", FIVE, "jobs.ge", DESCRIPTION)
        self.assertEqual(self.post("/one", jobId=job.pk).status_code, 404)
        apply_ai_result(job, ai_result(FIVE[:4]))
        job.save()
        job.refresh_from_db()
        job.save()
        self.assertEqual(len(job.skills_required), 4)
        self.assertEqual(self.post("/one", jobId=job.pk).data["skills_percent"], 25)
        self.assertTrue(Job.objects.filter(visible_jobs_q()).exists())
        self.assertFalse(Job.objects.filter(ai_pending_q()).exists())
        with override_settings(AI_ONLY_LISTINGS=False):
            self.assertTrue(Job.objects.filter(visible_jobs_q()).exists())
        job.description = DESCRIPTION + " Responsibilities changed."
        job.save(update_fields=["description"])
        self.assertTrue(Job.objects.filter(ai_pending_q()).exists())
        apply_ai_result(job, ai_result(FIVE))
        job.save()
        self.assertEqual(self.post("/one", jobId=job.pk).data["skills_percent"], 20)

    def test_unscored_jobs_stay_searchable_without_becoming_recommendations(self):
        short = self.job("no-overlap", ["Go", "Rust"])
        empty = self.job("zero", [])
        Job.objects.filter(pk=empty.pk).update(seniority=None)
        self.job("unrelated", ["Go", "Rust", "C++", "Ruby", "Docker"])
        self.assertEqual(self.post().data, [])
        rows = self.post("/search").data
        self.assertEqual({row["id"]: (row["match_percent"], row["skills_percent"]) for row in rows},
                         {short.pk: (38, 0), empty.pk: (0, None)})
        self.assertEqual(self.post("/one", jobId=empty.pk).data["match_percent"], 0)

    @patch.dict("os.environ", {"EMPLOYER_POST_SECRET": "test-editor"})
    @patch("jobs.gemini_job_parser.maybe_parse_employer_description_with_gemini", return_value=False)
    def test_manual_create_and_edit_only_change_scoring(self, _parse):
        headers = {"HTTP_X_EMPLOYER_KEY": "test-editor"}
        response = self.client.post(reverse("employer_job_create"), {
            "title": "Backend Engineer", "company": self.company.name, "work_mode": "remote",
            "full_description": DESCRIPTION, "skills_required": [*FIVE[:4], "python"],
        }, format="json", **headers)
        self.assertEqual(response.status_code, 201, response.content)
        job_id = response.data["id"]
        self.assertEqual(self.post("/one", jobId=job_id).data["skills_percent"], 25)
        self.assertTrue(Job.objects.filter(visible_jobs_q()).exists())
        response = self.client.patch(reverse("employer_job_detail", args=[job_id]), {
            "skills_required": FIVE, "full_description": DESCRIPTION + " Updated."
        }, format="json", **headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Job.objects.filter(visible_jobs_q(), pk=job_id).exists())
        self.assertEqual(self.post("/one", jobId=job_id).data["skills_percent"], 20)

    def test_employer_ai_short_list_stays_searchable_on_reload(self):
        job = self.job("manual", FIVE, description=DESCRIPTION)
        apply_parsed_to_job(job, {"skills_required": FIVE[:4]})
        job.save()
        job.refresh_from_db()
        job.save()
        self.assertTrue(Job.objects.filter(visible_jobs_q()).exists())

    def test_search_stored_list_and_single_score_redistribute_skill_weight(self):
        job = self.job("cached", FIVE)
        for skills, expected in [(FIVE, (67, 20)), (FIVE[:4], (73, 25)), (FIVE, (67, 20))]:
            job.skills_required = skills
            job.save(update_fields=["skills_required"])
            for path in ("", "/search", "/one"):
                response = self.post(path, jobId=job.pk, profession="Backend Developer")
                row = response.data if path == "/one" else response.data[0]
                self.assertEqual(row["id"], job.pk)
                self.assertEqual((row["match_percent"], row["skills_percent"]), expected)
        self.assertTrue(UserJobMatch.objects.filter(job=job).exists())

    @override_settings(GROQ_API_KEY="test", GEMINI_API_KEY="")
    def test_insufficient_is_completed_and_no_more_quota_used(self):
        self.job("import", FIVE, "jobs.ge", DESCRIPTION)
        output = StringIO()
        with patch("jobs.management.commands.enrich_jobs_ai.summarize_job_with_ai",
                   return_value=ai_result(FIVE[:4])) as provider:
            call_command("enrich_jobs_ai", stdout=output)
            call_command("enrich_jobs_ai", stdout=output)
        self.assertEqual(provider.call_count, 1)
        self.assertIn("1 below full skill weight", output.getvalue())
        self.assertTrue(Job.objects.filter(visible_jobs_q()).exists())

    @override_settings(GROQ_API_KEY="test", GEMINI_API_KEY="")
    def test_quota_exhaustion_respects_visibility_and_does_not_retry_on_match(self):
        from .ai_job_enrichment import AIQuotaExhausted

        job = self.job("pending", FIVE, "greenhouse", DESCRIPTION)
        output = StringIO()
        with patch("jobs.management.commands.enrich_jobs_ai.summarize_job_with_ai",
                   side_effect=AIQuotaExhausted) as provider:
            call_command("enrich_jobs_ai", stdout=output)
            self.assertIn("quota used up", output.getvalue())
            self.assertEqual(self.post(profession="Backend Engineer").data, [])
            with override_settings(AI_ONLY_LISTINGS=False):
                call_command("refresh_job_matches", stdout=output)
                for path in ("", "/search", "/one"):
                    result = self.post(path, profession="Backend Engineer", jobId=job.id).data
                    row = result if path == "/one" else result[0]
                    self.assertEqual(row["id"], job.id)
                    self.assertEqual(row["profession_percent"], 100)
            self.assertEqual(self.post(profession="Backend Engineer").data, [])
            self.assertEqual(provider.call_count, 1)
            self.assertTrue(Job.objects.filter(pk=job.pk).filter(ai_pending_q()).exists())
