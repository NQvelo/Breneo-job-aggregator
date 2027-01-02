import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from .models import Company, CompanyStaffMembership, Job, JobApplication


def _bff_headers(user_id: str, *, app_key: str = "test-application-api-secret") -> dict[str, str]:
    return {
        "HTTP_X_APPLICATION_KEY": app_key,
        "HTTP_CONTENT_TYPE": "application/json",
    }


@patch.dict(
    os.environ,
    {
        "APPLICATION_API_SECRET": "test-application-api-secret",
        "EMPLOYER_POST_SECRET": "test-employer-secret",
    },
)
class JobApplicationAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user_id = "breneo-user-42"
        self.other_user_id = "breneo-user-99"
        self.company = Company.objects.create(name="Apply Co", employer_created=True)
        self.job = Job.objects.create(
            title="Backend Engineer",
            company=self.company,
            platform="employer",
            external_job_id="employer-test-1",
            is_active=True,
        )
        CompanyStaffMembership.objects.create(
            company=self.company,
            external_user_id=self.user_id,
        )

    def _assert_success_envelope(self, response, *, success: bool = True):
        self.assertIn("success", response.data)
        self.assertEqual(response.data["success"], success)
        self.assertIn("message", response.data)
        self.assertIn("data", response.data)

    def test_apply_creates_application(self):
        url = reverse("job_apply", kwargs={"job_id": self.job.id})
        response = self.client.post(
            url,
            {
                "external_user_id": self.user_id,
                "external_user_email": "jane@example.com",
                "external_user_name": "Jane",
                "external_user_surname": "Doe",
            },
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self._assert_success_envelope(response)
        data = response.data["data"]
        self.assertEqual(data["user_id"], self.user_id)
        self.assertEqual(data["external_user_id"], self.user_id)
        self.assertEqual(data["user_email"], "jane@example.com")
        self.assertEqual(data["external_user_email"], "jane@example.com")
        self.assertEqual(data["user_name"], "Jane")
        self.assertEqual(data["external_user_name"], "Jane")
        self.assertEqual(data["user_surname"], "Doe")
        self.assertEqual(data["external_user_surname"], "Doe")
        row = JobApplication.objects.get(pk=data["id"])
        self.assertEqual(row.external_user_email, "jane@example.com")
        self.assertEqual(row.status, JobApplication.Status.APPLIED)

    def test_admin_shows_only_active_applications_on_the_specific_job(self):
        staff = get_user_model().objects.create_superuser(username="admin")
        browser = Client()
        browser.force_login(staff)
        other = Job.objects.create(
            title="Other role", company=self.company, platform="employer",
            external_job_id="employer-test-2",
        )
        JobApplication.objects.create(
            job=other, external_user_id="other-applicant", applied_at=timezone.now(),
        )
        JobApplication.objects.create(
            job=self.job, external_user_id="saved-only", status=JobApplication.Status.SAVED,
        )
        listing = reverse("admin:jobs_job_changelist")
        detail = reverse("admin:jobs_job_change", args=[self.job.pk])

        def indicators():
            rows = browser.get(listing).context["cl"].result_list
            return {job.pk: job.has_applications for job in rows}

        self.assertEqual(indicators(), {self.job.pk: False, other.pk: True})
        response = self.client.post(
            reverse("job_apply", kwargs={"job_id": self.job.pk}),
            {"external_user_id": self.user_id}, format="json", **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(indicators()[self.job.pk])
        page = browser.get(detail)
        self.assertContains(page, self.user_id)
        self.assertNotContains(page, "saved-only")
        self.assertNotContains(page, "other-applicant")
        active = JobApplication.objects.filter(job=self.job, external_user_id=self.user_id)
        active.update(status=JobApplication.Status.INTERVIEW)
        self.assertTrue(indicators()[self.job.pk])
        active.update(withdrawn_at=timezone.now())
        self.assertFalse(indicators()[self.job.pk])
        self.assertNotContains(browser.get(detail), self.user_id)

    def test_apply_accepts_camelcase_bff_fields(self):
        url = reverse("job_apply", kwargs={"job_id": self.job.id})
        response = self.client.post(
            url,
            {
                "external_user_id": self.user_id,
                "email": "camel@example.com",
                "firstName": "Camel",
                "lastName": "Case",
            },
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        data = response.data["data"]
        self.assertEqual(data["external_user_email"], "camel@example.com")
        self.assertEqual(data["external_user_name"], "Camel")
        self.assertEqual(data["external_user_surname"], "Case")

    def test_few_skills_allow_save_and_apply(self):
        self.job.skills_required = ["Python", "Docker", "Git", "Django"]
        self.job.save(update_fields=["skills_required"])
        for route in ("job_save", "job_apply"):
            response = self.client.post(
                reverse(route, kwargs={"job_id": self.job.pk}), {"external_user_id": self.user_id},
                format="json", **_bff_headers(self.user_id),
            )
            self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(JobApplication.objects.filter(job=self.job, status=JobApplication.Status.APPLIED).exists())

    def test_save_job_creates_saved_record_and_status_filter_returns_it(self):
        external_job = Job.objects.create(
            title="ATS Role",
            company=self.company,
            platform="greenhouse",
            external_job_id="gh-save-123",
            apply_url="https://boards.greenhouse.io/apply",
            is_active=True,
        )
        response = self.client.post(
            reverse("job_save", kwargs={"job_id": external_job.id}),
            {"external_user_id": self.user_id},
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["data"]["status"], JobApplication.Status.SAVED)
        row = JobApplication.objects.get(external_user_id=self.user_id, job=external_job)
        self.assertIsNone(row.applied_at)

        list_response = self.client.get(
            reverse("user_applications"),
            {"external_user_id": self.user_id, "status": "saved"},
            **_bff_headers(self.user_id),
        )
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(list_response.data["data"]["items"][0]["job_id"], external_job.id)

    def test_apply_transitions_saved_in_app_job_to_applied(self):
        save_response = self.client.post(
            reverse("job_save", kwargs={"job_id": self.job.id}),
            {"external_user_id": self.user_id},
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(save_response.status_code, status.HTTP_201_CREATED)

        apply_response = self.client.post(
            reverse("job_apply", kwargs={"job_id": self.job.id}),
            {"external_user_id": self.user_id},
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(apply_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(apply_response.data["data"]["status"], JobApplication.Status.APPLIED)
        self.assertIsNotNone(
            JobApplication.objects.get(external_user_id=self.user_id, job=self.job).applied_at
        )

    def test_external_application_changes_to_applied_only_after_confirmation(self):
        external_job = Job.objects.create(
            title="ATS Role",
            company=self.company,
            platform="greenhouse",
            external_job_id="gh-confirm-123",
            apply_url="https://boards.greenhouse.io/apply",
            is_active=True,
        )
        self.client.post(
            reverse("job_save", kwargs={"job_id": external_job.id}),
            {"external_user_id": self.user_id},
            format="json",
            **_bff_headers(self.user_id),
        )
        row = JobApplication.objects.get(external_user_id=self.user_id, job=external_job)
        self.assertEqual(row.status, JobApplication.Status.SAVED)

        response = self.client.post(
            reverse("job_confirm_external_application", kwargs={"job_id": external_job.id}),
            {"external_user_id": self.user_id},
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["data"]["status"], JobApplication.Status.APPLIED)
        row.refresh_from_db()
        self.assertIsNotNone(row.applied_at)

    def test_external_confirmation_cannot_bypass_in_app_apply(self):
        response = self.client.post(
            reverse("job_confirm_external_application", kwargs={"job_id": self.job.id}),
            {"external_user_id": self.user_id},
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            JobApplication.objects.filter(external_user_id=self.user_id, job=self.job).exists()
        )

    def test_user_can_update_own_application_status(self):
        application = JobApplication.objects.create(
            external_user_id=self.user_id,
            job=self.job,
            applied_at=timezone.now(),
        )
        response = self.client.patch(
            reverse("job_application_status", kwargs={"job_id": self.job.id}),
            {"external_user_id": self.user_id, "status": "interview"},
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["data"]["status"], JobApplication.Status.INTERVIEW)
        application.refresh_from_db()
        self.assertEqual(application.status, JobApplication.Status.INTERVIEW)

    def test_status_update_rejects_unknown_status(self):
        JobApplication.objects.create(
            external_user_id=self.user_id,
            job=self.job,
            applied_at=timezone.now(),
        )
        response = self.client.patch(
            reverse("job_application_status", kwargs={"job_id": self.job.id}),
            {"external_user_id": self.user_id, "status": "rejected"},
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_status_update_only_changes_authenticated_users_application(self):
        JobApplication.objects.create(
            external_user_id=self.other_user_id,
            job=self.job,
            applied_at=timezone.now(),
        )
        response = self.client.patch(
            reverse("job_application_status", kwargs={"job_id": self.job.id}),
            {"external_user_id": self.user_id, "status": "done"},
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        other_application = JobApplication.objects.get(
            external_user_id=self.other_user_id,
            job=self.job,
        )
        self.assertEqual(other_application.status, JobApplication.Status.APPLIED)

    def test_unsave_deletes_saved_row_but_not_an_application(self):
        save_url = (
            f"{reverse('job_save', kwargs={'job_id': self.job.id})}"
            f"?external_user_id={self.user_id}"
        )
        self.client.post(
            save_url,
            {"external_user_id": self.user_id},
            format="json",
            **_bff_headers(self.user_id),
        )
        response = self.client.delete(save_url, **_bff_headers(self.user_id))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(
            JobApplication.objects.filter(external_user_id=self.user_id, job=self.job).exists()
        )

        JobApplication.objects.create(
            external_user_id=self.user_id,
            job=self.job,
            applied_at=timezone.now(),
        )
        response = self.client.delete(save_url, **_bff_headers(self.user_id))
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertTrue(
            JobApplication.objects.filter(external_user_id=self.user_id, job=self.job).exists()
        )

    def test_list_applications_includes_all_user_fields(self):
        JobApplication.objects.create(
            external_user_id=self.user_id,
            external_user_email="list@example.com",
            external_user_name="List",
            external_user_surname="User",
            job=self.job,
            applied_at=timezone.now(),
        )
        url = reverse("user_applications")
        response = self.client.get(
            url,
            {"external_user_id": self.user_id},
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        item = response.data["data"]["items"][0]
        for key in (
            "external_user_id",
            "external_user_email",
            "external_user_name",
            "external_user_surname",
            "user_id",
            "user_email",
            "user_name",
            "user_surname",
        ):
            self.assertIn(key, item, msg=f"missing {key}")
        self.assertEqual(item["external_user_email"], "list@example.com")

    def test_apply_requires_bff_key(self):
        url = reverse("job_apply", kwargs={"job_id": self.job.id})
        response = self.client.post(
            url,
            {"external_user_id": self.user_id},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_apply_rejects_fetched_job(self):
        fetched = Job.objects.create(
            title="ATS Role",
            company=self.company,
            platform="greenhouse",
            external_job_id="gh-123",
            apply_url="https://boards.greenhouse.io/apply",
            is_active=True,
        )
        url = reverse("job_apply", kwargs={"job_id": fetched.id})
        response = self.client.post(
            url,
            {"external_user_id": self.user_id},
            format="json",
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data.get("error"), "employer_job_only")

    def test_list_my_applications(self):
        JobApplication.objects.create(
            external_user_id=self.user_id,
            job=self.job,
            applied_at=timezone.now(),
        )
        url = reverse("user_applications")
        response = self.client.get(
            url,
            {"external_user_id": self.user_id},
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data["data"]["items"]), 1)

    def test_withdraw_application(self):
        JobApplication.objects.create(
            external_user_id=self.user_id,
            job=self.job,
            applied_at=timezone.now(),
        )
        url = reverse("job_withdraw_application", kwargs={"job_id": self.job.id})
        response = self.client.delete(
            url,
            {"external_user_id": self.user_id},
            **_bff_headers(self.user_id),
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        app = JobApplication.objects.get(external_user_id=self.user_id, job=self.job)
        self.assertIsNotNone(app.withdrawn_at)

    def test_applicants_with_employer_key(self):
        JobApplication.objects.create(
            external_user_id=self.other_user_id,
            job=self.job,
            applied_at=timezone.now(),
        )
        url = reverse("job_applicants", kwargs={"job_id": self.job.id})
        self.client.credentials(HTTP_X_EMPLOYER_KEY="test-employer-secret")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_saved_job_is_not_listed_as_an_employer_applicant(self):
        JobApplication.objects.create(
            external_user_id=self.other_user_id,
            job=self.job,
            applied_at=None,
            status=JobApplication.Status.SAVED,
        )
        url = reverse("job_applicants", kwargs={"job_id": self.job.id})
        self.client.credentials(HTTP_X_EMPLOYER_KEY="test-employer-secret")
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["data"]["items"], [])
