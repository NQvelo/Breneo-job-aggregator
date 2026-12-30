from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.db import DatabaseError
from django.db.migrations.recorder import MigrationRecorder
from django.http import HttpResponse
from django.urls import path, include
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

from django.views.generic import TemplateView

from jobs.internal_match_views import JobMatchOneView, JobMatchSearchView, JobMatchesView, RecordJobView, MatchImpressionsView
from jobs.models import Job, JobDetailView, UserJobMatch, MatchImpression


def health(request):
    """Minimal health check: no DB, no template. Use for Railway/load balancer health checks."""
    return HttpResponse("ok", content_type="text/plain")


@never_cache
@require_safe
def matching_ready(request):
    """Check the deployed schema independently of the DB-free liveness probe."""
    required = {"0047_match_profession", "0048_candidate_job_views", "0049_match_impressions", "0050_industry_source"}
    try:
        applied = MigrationRecorder.Migration.objects.filter(app="jobs", name__in=required)
        ready = set(applied.values_list("name", flat=True)) == required
        # Resolve the actual columns without selecting any candidate records.
        UserJobMatch.objects.filter(pk=0, profession_percent=0).exists()
        Job.objects.filter(pk=0, industry_source=None).exists()
        MatchImpression.objects.filter(pk=0, base_position=0).exists()
        JobDetailView.objects.filter(pk=0, viewed_on__isnull=False).exists()
    except DatabaseError:
        ready = False
    return HttpResponse("ok" if ready else "unavailable", status=200 if ready else 503,
                        content_type="text/plain")


urlpatterns = [
    path("health/", health),
    path("health/matching/", matching_ready),
    path("internal/job-matches", JobMatchesView.as_view(), name="internal_job_matches"),
    path("internal/job-matches/", JobMatchesView.as_view(), name="internal_job_matches_slash"),
    path("internal/job-matches/search", JobMatchSearchView.as_view(), name="internal_job_match_search"),
    path("internal/job-matches/search/", JobMatchSearchView.as_view(), name="internal_job_match_search_slash"),
    path("internal/job-matches/impressions", MatchImpressionsView.as_view()),
    path("internal/job-matches/view", RecordJobView.as_view(), name="internal_job_view"),
    path("internal/job-matches/one", JobMatchOneView.as_view(), name="internal_job_match_one"),
    path("internal/job-matches/one/", JobMatchOneView.as_view(), name="internal_job_match_one_slash"),
    path('', TemplateView.as_view(template_name='index.html'), name='home'),
    path('admin/', admin.site.urls),
    path('api/', include('jobs.urls')),
    path('api/v1/', include('jobs.urls_v1')),
    path('api/v1/interview/', include('interview_api.urls')),
    # OpenAPI Schema and Documentation
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
]

# Serve static files in development (DEBUG=True)
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
