from django import forms
from django.contrib import admin
from django.db.models import Exists, OuterRef
from django.utils.html import format_html
from .applied_jobs import active_applications
from .models import (
    Job,
    Company,
    CompanyStaffMembership,
    Industry,
    JobApplication,
    JobApplicantCvView,
    UserJobMatch,
    UserMatchSnapshot,
)


class JobAdminForm(forms.ModelForm):
    class Meta:
        model = Job
        fields = "__all__"
        labels = {
            "location": "City",
            "location_country": "Country",
        }


@admin.register(UserMatchSnapshot)
class UserMatchSnapshotAdmin(admin.ModelAdmin):
    list_display = ("user_id", "scope", "profile_version", "match_limit", "last_refreshed_at")
    list_filter = ("scope",)
    search_fields = ("user_id", "profile_version")
    readonly_fields = ("created_at", "updated_at", "last_refreshed_at")


@admin.register(UserJobMatch)
class UserJobMatchAdmin(admin.ModelAdmin):
    list_display = ("user_id", "scope", "job", "match_percent", "first_matched_at", "last_scored_at")
    list_filter = ("scope",)
    search_fields = ("user_id", "job__title", "job__company__name")
    list_select_related = ("job", "job__company")
    autocomplete_fields = ("job",)
    readonly_fields = ("first_matched_at", "last_scored_at")


@admin.register(JobApplication)
class JobApplicationAdmin(admin.ModelAdmin):
    list_display = (
        "external_user_id",
        "external_user_email",
        "external_user_name",
        "external_user_surname",
        "job",
        "status",
        "applied_at",
        "withdrawn_at",
    )
    list_filter = ("status",)
    search_fields = (
        "external_user_id",
        "external_user_email",
        "external_user_name",
        "external_user_surname",
        "job__title",
        "job__company__name",
    )
    list_select_related = ("job", "job__company")
    autocomplete_fields = ("job",)
    readonly_fields = ("created_at", "updated_at")


@admin.register(JobApplicantCvView)
class JobApplicantCvViewAdmin(admin.ModelAdmin):
    list_display = (
        "job",
        "applicant_user_id",
        "viewer_user_id",
        "view_count",
        "applicant_acknowledged_at",
        "first_viewed_at",
        "last_viewed_at",
    )
    search_fields = ("applicant_user_id", "viewer_user_id", "job__title", "job__company__name")
    list_select_related = ("job", "job__company", "application")
    autocomplete_fields = ("job", "application")
    readonly_fields = ("created_at", "updated_at")


@admin.register(CompanyStaffMembership)
class CompanyStaffMembershipAdmin(admin.ModelAdmin):
    list_display = (
        "company",
        "external_user_id",
        "external_user_email",
        "external_user_name",
        "external_user_surname",
        "status",
        "created_at",
    )
    list_filter = ("status",)
    list_select_related = ("company",)
    search_fields = (
        "external_user_id",
        "external_user_email",
        "external_user_name",
        "external_user_surname",
        "company__name",
    )
    autocomplete_fields = ("company",)


@admin.register(Industry)
class IndustryAdmin(admin.ModelAdmin):
    list_display = ("name", "created_at")
    search_fields = ("name",)


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "industries_list", "company_email", "logo_display", "website", "platform", "employees_count", "founded_date", "job_count")
    list_filter = ("platform",)
    search_fields = ("name", "domain", "website", "description", "company_email")
    filter_horizontal = ("industries",)
    readonly_fields = ("created_at", "updated_at", "logo_display", "job_count", "employer_created")
    fieldsets = (
        ("Basic Information", {
            "fields": (
                "name",
                "domain",
                "platform",
                "industries",
                "company_email",
                "logo",
                "logo_upload",
                "logo_display",
            )
        }),
        ("Company Details", {
            "fields": ("description", "website", "founded_date", "employees_count")
        }),
        ("Social & Additional", {
            "fields": ("social_links", "additional_details"),
            "classes": ("collapse",)
        }),
        ("Metadata", {
            "fields": ("employer_created", "created_at", "updated_at", "job_count"),
            "classes": ("collapse",)
        }),
    )
    ordering = ("name",)

    def industries_list(self, obj):
        return ", ".join(obj.industries.values_list("name", flat=True)) or "-"

    industries_list.short_description = "Industries"

    def logo_display(self, obj):
        """Display company logo as image in admin"""
        if getattr(obj, "logo_upload", None) and obj.logo_upload:
            return format_html(
                '<img src="{}" style="max-width: 100px; max-height: 50px;" />',
                obj.logo_upload.url,
            )
        if obj.logo:
            return format_html('<img src="{}" style="max-width: 100px; max-height: 50px;" />', obj.logo)
        return "-"
    logo_display.short_description = "Logo Preview"

    def job_count(self, obj):
        """Display number of jobs for this company"""
        return obj.jobs.count()
    job_count.short_description = "Jobs"


class ActiveApplicationInline(admin.TabularInline):
    model = JobApplication
    verbose_name_plural = "Active applications"
    fields = ("external_user_id", "external_user_name", "external_user_surname",
              "external_user_email", "status", "applied_at")
    readonly_fields = fields
    ordering = ("-applied_at",)
    extra = 0
    can_delete = False

    def get_queryset(self, request):
        return super().get_queryset(request).filter(pk__in=active_applications())

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    inlines = (ActiveApplicationInline,)

    def get_list_display(self, request):
        columns = super().get_list_display(request)
        if self.admin_site.get_model_admin(JobApplication).has_view_permission(request):
            return (*columns[:2], "applied", *columns[2:])
        return columns

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            has_applications=Exists(active_applications().filter(job_id=OuterRef("pk")))
        )

    @admin.display(boolean=True, ordering="has_applications", description="Applied")
    def applied(self, obj):
        return obj.has_applications

    form = JobAdminForm
    list_display = (
        "title",
        "get_company_name",
        "description_short_display",
        "city_display",
        "country_display",
        "work_mode",
        "seniority",
        "platform",
        "posted_at",
        "data_completeness_score",
        "is_active",
        "industry_tags",
    )
    list_filter = ("platform", "company", "work_mode", "seniority", "is_active")
    search_fields = ("title", "company__name", "location", "workplace_type", "description", "responsibilities", "qualifications", "role_category")
    ordering = ("-posted_at", "-fetched_at")
    fieldsets = (
        ("Basic Information", {
            "fields": ("title", "company", "location", "location_country", "platform", "external_job_id")
        }),
        ("Description & role", {
            "fields": ("description", "workplace_type", "work_mode", "skills_required", "skills_preferred", "tech_stack", "tech_stack_candidates", "responsibilities", "qualifications", "salary", "apply_url", "apply_email")
        }),
        ("Matching Fields", {
            "fields": (
                "seniority",
                "role_category",
                "min_years_experience",
                "languages_required",
                "visa_sponsorship",
                "work_authorization_required",
                "industry_tags",
                "embedding_text",
                "data_completeness_score",
                "is_low_quality",
                "is_duplicate",
            ),
            "classes": ("collapse",)
        }),
        ("Metadata", {
            "fields": ("posted_at", "fetched_at", "is_active", "raw"),
            "classes": ("collapse",)
        }),
    )
    readonly_fields = ("fetched_at",)

    def city_display(self, obj):
        return obj.location or "-"

    city_display.short_description = "City"
    city_display.admin_order_field = "location"

    def country_display(self, obj):
        return obj.location_country or "-"

    country_display.short_description = "Country"
    country_display.admin_order_field = "location_country"
    
    def get_company_name(self, obj):
        return obj.company.name if obj.company else "-"
    get_company_name.short_description = "Company"
    get_company_name.admin_order_field = "company__name"

    def description_short_display(self, obj):
        """Short description for table: max 4 lines."""
        short = obj.get_description_short(max_lines=4, max_chars=400)
        if not short:
            return "-"
        # Show first line or first ~80 chars in list cell
        first_line = short.split("\n")[0][:80]
        return first_line + ("..." if len(short) > 80 else "")
    description_short_display.short_description = "Description (short)"
