"""Business logic for job applications."""

from __future__ import annotations

import logging

from django.db import IntegrityError

from ..application_exceptions import (
    AlreadyAppliedError,
    ApplicationNotFoundError,
    EmployerJobOnlyError,
    ForbiddenJobAccessError,
    JobNotAcceptingApplicationsError,
    JobNotFoundError,
)
from ..applicant_profile import ApplicantProfile, enrich_applicant_profile
from ..applied_jobs import bump_applied_jobs_version
from ..job_apply_eligibility import job_supports_in_app_apply
from ..models import CompanyStaffMembership, JobApplication
from ..repositories.job_applications import JobApplicationRepository
from .breneo_user_client import fetch_user_profiles

logger = logging.getLogger(__name__)


class JobApplicationService:
    def __init__(self, repository: JobApplicationRepository | None = None):
        self.repo = repository or JobApplicationRepository()

    def apply(self, profile: ApplicantProfile, job_id: int) -> JobApplication:
        profile = enrich_applicant_profile(profile)
        user_id = profile.user_id
        job = self.repo.get_job(job_id)
        if not job:
            raise JobNotFoundError("Job not found")
        if not job.is_active:
            raise JobNotAcceptingApplicationsError("Job is not accepting applications")
        if not job_supports_in_app_apply(job):
            raise EmployerJobOnlyError(
                "In-app apply is only available for jobs posted on the Breneo platform. "
                "Use the external apply link for this job."
            )

        existing = self.repo.get_application_row(user_id, job_id)
        if existing:
            if existing.withdrawn_at is None:
                if existing.status == JobApplication.Status.SAVED:
                    application = self.repo.mark_applied(existing, profile)
                    bump_applied_jobs_version(user_id)
                    return application
                raise AlreadyAppliedError("You have already applied to this job.")
            application = self.repo.reactivate(existing, profile)
            bump_applied_jobs_version(user_id)
            return application

        try:
            application = self.repo.create_application(profile, job)
            bump_applied_jobs_version(user_id)
            logger.info("User %s applied to job %s", user_id, job_id)
            return application
        except IntegrityError:
            raise AlreadyAppliedError("You have already applied to this job.") from None

    def save_job(self, profile: ApplicantProfile, job_id: int) -> tuple[JobApplication, bool]:
        profile = enrich_applicant_profile(profile)
        job = self.repo.get_job(job_id)
        if not job:
            raise JobNotFoundError("Job not found")

        existing = self.repo.get_application_row(profile.user_id, job_id)
        if existing:
            if existing.withdrawn_at is not None or existing.status == JobApplication.Status.SAVED:
                return self.repo.save_existing(existing, profile), False
            return existing, False

        try:
            application = self.repo.create_application(
                profile,
                job,
                status=JobApplication.Status.SAVED,
            )
            return application, True
        except IntegrityError:
            existing = self.repo.get_application_row(profile.user_id, job_id)
            if not existing:
                raise
            return existing, False

    def unsave_job(self, user_id: str, job_id: int) -> None:
        application = self.repo.get_application_row(user_id, job_id)
        if not application or application.withdrawn_at is not None:
            raise ApplicationNotFoundError("Saved job not found.")
        if application.status != JobApplication.Status.SAVED:
            raise AlreadyAppliedError("An applied job cannot be removed from your application history.")
        application.delete()

    def confirm_external_application(self, profile: ApplicantProfile, job_id: int) -> JobApplication:
        profile = enrich_applicant_profile(profile)
        job = self.repo.get_job(job_id)
        if not job:
            raise JobNotFoundError("Job not found")
        if not job.is_active:
            raise JobNotAcceptingApplicationsError("Job is not accepting applications")
        if job_supports_in_app_apply(job):
            raise EmployerJobOnlyError(
                "Use the in-app apply endpoint for Breneo employer-posted jobs."
            )

        existing = self.repo.get_application_row(profile.user_id, job_id)
        if existing:
            if existing.withdrawn_at is not None or existing.status == JobApplication.Status.SAVED:
                application = self.repo.mark_applied(existing, profile)
                bump_applied_jobs_version(profile.user_id)
                return application
            return existing

        try:
            application = self.repo.create_application(profile, job)
            bump_applied_jobs_version(profile.user_id)
            return application
        except IntegrityError:
            existing = self.repo.get_application_row(profile.user_id, job_id)
            if not existing:
                raise
            return existing

    def withdraw(self, user_id: str, job_id: int) -> JobApplication:
        application = self.repo.get_active_application(user_id, job_id)
        if not application:
            raise ApplicationNotFoundError("No active application found for this job.")
        withdrawn = self.repo.withdraw(application)
        bump_applied_jobs_version(user_id)
        logger.info("User %s withdrew application for job %s", user_id, job_id)
        return withdrawn

    def update_status(self, user_id: str, job_id: int, new_status: str) -> JobApplication:
        application = self.repo.get_application_row(user_id, job_id)
        if not application or application.withdrawn_at is not None:
            raise ApplicationNotFoundError("No active saved job or application found for this job.")

        previous_status = application.status
        application.status = new_status
        if new_status == JobApplication.Status.SAVED:
            application.applied_at = None
        elif application.applied_at is None:
            application.applied_at = timezone.now()
        application.save(update_fields=["status", "applied_at", "updated_at"])
        if (previous_status == JobApplication.Status.SAVED) != (
            new_status == JobApplication.Status.SAVED
        ):
            bump_applied_jobs_version(user_id)
        return application

    def list_user_applications(
        self,
        user_id: str,
        sort: str = "-applied_at",
        status: str | None = None,
    ):
        return self.repo.list_for_user(user_id, sort=sort, status=status)

    def list_job_applicants(
        self,
        job_id: int,
        *,
        requester_user_id: str | None = None,
        sort: str = "-applied_at",
        auth_token: str | None = None,
    ):
        job = self.repo.get_job(job_id)
        if not job:
            raise JobNotFoundError("Job not found")
        if requester_user_id and not CompanyStaffMembership.objects.filter(
            company=job.company,
            external_user_id=requester_user_id,
            status__in=CompanyStaffMembership.access_statuses(),
        ).exists():
            raise ForbiddenJobAccessError("Not authorized for this company's jobs.")

        applications = list(self.repo.list_for_job(job_id, sort=sort))
        user_ids = [a.external_user_id for a in applications]
        profiles = fetch_user_profiles(user_ids, auth_token=auth_token)
        return applications, profiles, job
