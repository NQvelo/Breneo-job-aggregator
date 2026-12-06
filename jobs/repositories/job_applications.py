"""Database queries for job applications."""

from __future__ import annotations

from django.db.models import QuerySet
from django.db.models.functions import Coalesce
from django.utils import timezone

from ..applicant_profile import ApplicantProfile
from ..models import Job, JobApplication


class JobApplicationRepository:
    SORT_FIELDS = {
        "applied_at": "applied_at",
        "-applied_at": "-applied_at",
        "created_at": "created_at",
        "-created_at": "-created_at",
        "status": "status",
        "-status": "-status",
    }

    @staticmethod
    def active_applications() -> QuerySet[JobApplication]:
        return JobApplication.objects.filter(withdrawn_at__isnull=True)

    @staticmethod
    def get_job(job_id: int) -> Job | None:
        return Job.objects.filter(pk=job_id).select_related("company").first()

    @staticmethod
    def get_active_application(user_id: str, job_id: int) -> JobApplication | None:
        return (
            JobApplicationRepository.active_applications()
            .filter(external_user_id=user_id, job_id=job_id)
            .exclude(status=JobApplication.Status.SAVED)
            .select_related("job", "job__company")
            .first()
        )

    @staticmethod
    def get_application_row(user_id: str, job_id: int) -> JobApplication | None:
        return (
            JobApplication.objects.filter(external_user_id=user_id, job_id=job_id)
            .select_related("job", "job__company")
            .first()
        )

    @staticmethod
    def list_for_user(
        user_id: str,
        sort: str = "-applied_at",
        status: str | None = None,
    ) -> QuerySet[JobApplication]:
        order = JobApplicationRepository.SORT_FIELDS.get(sort, "-applied_at")
        queryset = JobApplicationRepository.active_applications().filter(
            external_user_id=user_id
        ).select_related("job", "job__company")
        if order in ("applied_at", "-applied_at"):
            ordering = Coalesce("applied_at", "created_at")
            ordering = ordering.desc() if order.startswith("-") else ordering.asc()
        else:
            ordering = order
        queryset = (
            queryset.order_by(ordering, "-id")
        )
        return queryset.filter(status=status) if status else queryset

    @staticmethod
    def list_for_job(job_id: int, sort: str = "-applied_at") -> QuerySet[JobApplication]:
        order = JobApplicationRepository.SORT_FIELDS.get(sort, "-applied_at")
        return (
            JobApplicationRepository.active_applications()
            .filter(job_id=job_id)
            .exclude(status=JobApplication.Status.SAVED)
            .select_related("job", "job__company")
            .order_by(order, "-id")
        )

    @staticmethod
    def create_application(
        profile: ApplicantProfile,
        job: Job,
        *,
        status: str = JobApplication.Status.APPLIED,
    ) -> JobApplication:
        kwargs = profile.as_create_kwargs()
        return JobApplication.objects.create(
            external_user_id=profile.user_id,
            external_user_email=kwargs["external_user_email"],
            external_user_name=kwargs["external_user_name"],
            external_user_surname=kwargs["external_user_surname"],
            job=job,
            applied_at=timezone.now() if status != JobApplication.Status.SAVED else None,
            status=status,
        )

    @staticmethod
    def reactivate(application: JobApplication, profile: ApplicantProfile) -> JobApplication:
        application.withdrawn_at = None
        application.status = JobApplication.Status.APPLIED
        application.applied_at = timezone.now()
        JobApplicationRepository._update_profile(application, profile)
        application.save(
            update_fields=[
                "withdrawn_at",
                "status",
                "applied_at",
                "external_user_email",
                "external_user_name",
                "external_user_surname",
                "updated_at",
            ]
        )
        return application

    @staticmethod
    def save_existing(application: JobApplication, profile: ApplicantProfile) -> JobApplication:
        application.withdrawn_at = None
        application.status = JobApplication.Status.SAVED
        application.applied_at = None
        JobApplicationRepository._update_profile(application, profile)
        application.save(
            update_fields=[
                "withdrawn_at",
                "status",
                "applied_at",
                "external_user_email",
                "external_user_name",
                "external_user_surname",
                "updated_at",
            ]
        )
        return application

    @staticmethod
    def mark_applied(application: JobApplication, profile: ApplicantProfile) -> JobApplication:
        application.withdrawn_at = None
        application.status = JobApplication.Status.APPLIED
        application.applied_at = timezone.now()
        JobApplicationRepository._update_profile(application, profile)
        application.save(
            update_fields=[
                "withdrawn_at",
                "status",
                "applied_at",
                "external_user_email",
                "external_user_name",
                "external_user_surname",
                "updated_at",
            ]
        )
        return application

    @staticmethod
    def _update_profile(application: JobApplication, profile: ApplicantProfile) -> None:
        kwargs = profile.as_create_kwargs()
        application.external_user_email = kwargs["external_user_email"] or application.external_user_email
        application.external_user_name = kwargs["external_user_name"] or application.external_user_name
        application.external_user_surname = kwargs["external_user_surname"] or application.external_user_surname

    @staticmethod
    def withdraw(application: JobApplication) -> JobApplication:
        application.withdrawn_at = timezone.now()
        application.save(update_fields=["withdrawn_at", "updated_at"])
        return application
