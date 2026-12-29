# from rest_framework import generics
# from .models import Job
# from .serializers import JobSerializer

# class JobListView(generics.ListAPIView):
#     serializer_class = JobSerializer

#     def get_queryset(self):
#         return Job.objects.all().order_by("?")


from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.db.models import Q, Prefetch
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from urllib.parse import unquote
import base64
from .job_search import apply_search, multi_values, read_filters
from .models import Company, Job, visible_jobs_q
from .serializers import (
    CompanyJobsSerializer,
    NestedJobSerializer,
    CompanyDetailSerializer,
    EmployerJobCreateSerializer,
    EmployerJobUpdateSerializer,
    ParseJobDescriptionSerializer,
)
from .permissions import CanPostEmployerJob
from .employer_jobs import create_employer_job, get_employer_job_or_none, update_employer_job
from .gemini_job_parser import parse_job_description_with_gemini
from .search_schema import SEARCH_PARAMETERS


def _to_employer_job_payload(data):
    """
    Employer API naming:
    - city (instead of location)
    - country (instead of location_country)

    Applied recursively so nested payloads (e.g. raw.employer_submitted) are normalized too.
    Country is always present in output (empty string when missing) so frontend can render consistently.
    """
    if isinstance(data, list):
        return [_to_employer_job_payload(item) for item in data]
    if not isinstance(data, dict):
        return data

    payload = {}
    for key, value in data.items():
        if key == "location":
            payload["city"] = _to_employer_job_payload(value)
            continue
        if key == "location_country":
            normalized = _to_employer_job_payload(value)
            payload["country"] = "" if normalized in (None,) else normalized
            continue
        payload[key] = _to_employer_job_payload(value)
    if "country" not in payload:
        payload["country"] = ""
    return payload

class JobsGroupedByCompany(APIView):
    """
    Returns jobs grouped by company.
    Only returns companies that have active jobs.
    """

    def get(self, request):
        # Prefetch only active jobs and filter companies that have at least one active job
        visible_jobs = Job.objects.filter(visible_jobs_q())
        companies = (
            Company.objects.prefetch_related(
                Prefetch("jobs", queryset=visible_jobs),
                "industries",
            )
            .filter(jobs__in=visible_jobs)
            .distinct()
        )
        serializer = CompanyJobsSerializer(
            companies, many=True, context={"request": request}
        )
        return Response(_to_employer_job_payload(serializer.data))


def _get_multi_value_param(request, key, split_comma=True):
    return multi_values(request.query_params, key, split_comma)


class JobSearchView(APIView):
    """Search visible jobs. Combine distinct filters with AND and values within a filter with OR."""

    @extend_schema(
        parameters=[*SEARCH_PARAMETERS, *(OpenApiParameter(name, int) for name in
                                         ("offset", "limit", "page", "num_pages"))],
        responses=inline_serializer(name="JobSearchResponse", fields={
            "results": NestedJobSerializer(many=True),
            "pagination": serializers.DictField(),
            "filters": serializers.DictField(),
        }),
    )
    def get(self, request):
        from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger

        filters = read_filters(request.query_params)

        # Handle pagination - support both offset/limit and page/num_pages
        try:
            offset = int(request.query_params.get('offset', 0))
            if offset < 0:
                offset = 0
        except (ValueError, TypeError):
            offset = 0
        
        try:
            limit = int(request.query_params.get('limit', 0))
            if limit < 1:
                limit = 0  # Will use page/num_pages if limit not provided
            elif limit > 100:
                limit = 100
        except (ValueError, TypeError):
            limit = 0
        
        # Handle legacy pagination parameters
        try:
            page = int(request.query_params.get('page', 1))
            if page < 1:
                page = 1
        except (ValueError, TypeError):
            page = 1
        
        try:
            num_pages = int(request.query_params.get('num_pages', 20))
            if num_pages < 1:
                num_pages = 20
            elif num_pages > 100:
                num_pages = 100
        except (ValueError, TypeError):
            num_pages = 20
        
        # Use offset/limit if provided, otherwise use page/num_pages
        use_offset_limit = limit > 0
        if not use_offset_limit:
            limit = num_pages
        
        # Active jobs whose deadline hasn't been reached; prefetch company for better performance
        jobs = Job.objects.filter(visible_jobs_q()).select_related("company").prefetch_related(
            "company__industries",
            "company__staff_memberships",
        )
        
        jobs, parsed_title_filter = apply_search(jobs, filters)

        # Get total count before pagination
        total_results = jobs.count()
        
        # Apply pagination
        if use_offset_limit:
            # Use offset/limit pagination
            jobs_list = list(jobs[offset:offset + limit])
            total_pages = (total_results + limit - 1) // limit if limit > 0 else 1
            current_page = (offset // limit) + 1 if limit > 0 else 1
            has_next = (offset + limit) < total_results
            has_previous = offset > 0
        else:
            # Use page-based pagination
            try:
                paginator = Paginator(jobs, num_pages)
                total_pages = paginator.num_pages
                
                try:
                    page_obj = paginator.page(page)
                    jobs_list = list(page_obj.object_list)
                    current_page = page
                    has_next = page_obj.has_next()
                    has_previous = page_obj.has_previous()
                except PageNotAnInteger:
                    page_obj = paginator.page(1)
                    jobs_list = list(page_obj.object_list)
                    current_page = 1
                    has_next = page_obj.has_next()
                    has_previous = page_obj.has_previous()
                except EmptyPage:
                    page_obj = paginator.page(paginator.num_pages)
                    jobs_list = list(page_obj.object_list)
                    current_page = paginator.num_pages
                    has_next = False
                    has_previous = page_obj.has_previous()
            except Exception as e:
                # Fallback if pagination fails
                return Response(
                    {'error': 'Pagination error', 'detail': str(e)},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )
        
        # Serialize jobs
        serializer = NestedJobSerializer(
            jobs_list, many=True, context={"request": request}
        )
        
        # Prepare response
        response_data = {
            'results': serializer.data,
            'pagination': {
                'offset': offset if use_offset_limit else None,
                'limit': limit if use_offset_limit else None,
                'page': current_page if not use_offset_limit else None,
                'num_pages': num_pages if not use_offset_limit else None,
                'total_pages': total_pages,
                'total_results': total_results,
                'has_next': has_next,
                'has_previous': has_previous,
            },
            'filters': {
                **{k: None if v in ("", []) else v for k, v in filters.items()},
                'title_filter': parsed_title_filter or None,
                'date_posted': filters['date_posted'] if filters['date_posted'] != 'all' else None,
            }
        }
        
        return Response(response_data)


class CompanyDetailView(APIView):
    """
    Get detailed information for a specific company.
    Query parameters:
    - name: Company name (case-insensitive search)
    - id: Company ID (alternative to name)
    
    URL path parameter:
    - company_name: Company name in URL path (e.g., /api/companies/Airbnb)
    """
    
    def get(self, request, company_name=None):
        from urllib.parse import unquote
        
        # Get company name from URL path or query parameter
        if company_name:
            # URL path parameter (e.g., /api/companies/Airbnb)
            company_name = unquote(company_name).strip()
        else:
            # Query parameter (e.g., /api/companies?name=Airbnb)
            company_name = request.query_params.get('name', '').strip()
            company_id = request.query_params.get('id', '').strip()
            
            if company_id:
                try:
                    company = Company.objects.get(id=int(company_id))
                    serializer = CompanyDetailSerializer(
                        company, context={"request": request}
                    )
                    return Response(serializer.data)
                except (ValueError, Company.DoesNotExist):
                    return Response(
                        {'error': 'Company not found'},
                        status=status.HTTP_404_NOT_FOUND
                    )
        
        if not company_name:
            return Response(
                {'error': 'Company name or ID is required. Use ?name=CompanyName or ?id=123'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Try to find company by name (case-insensitive)
        try:
            company = Company.objects.get(name__iexact=company_name)
        except Company.DoesNotExist:
            # Try partial match
            companies = Company.objects.filter(name__icontains=company_name)
            if companies.count() == 1:
                company = companies.first()
            elif companies.count() > 1:
                # Multiple matches, return list
                serializer = CompanyDetailSerializer(
                    companies, many=True, context={"request": request}
                )
                return Response({
                    'matches': serializer.data,
                    'message': f'Multiple companies found matching "{company_name}". Please be more specific.'
                })
            else:
                return Response(
                    {'error': f'Company not found: {company_name}'},
                    status=status.HTTP_404_NOT_FOUND
                )
        
        serializer = CompanyDetailSerializer(
            company, context={"request": request}
        )
        return Response(serializer.data)


class JobDetailsView(APIView):
    """
    Get detailed information for a specific job.
    Query parameters:
    - job_id: Job ID (can be primary key ID or external_job_id, optionally URL-encoded)
    """

    def get(self, request):
        job_id = request.query_params.get('job_id', '').strip()
        
        if not job_id:
            return Response(
                {'error': 'job_id parameter is required'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Decode URL-encoded job_id if needed
        try:
            job_id = unquote(job_id)
        except Exception:
            pass
        
        # Try to decode base64 if it looks like base64
        try:
            if '=' in job_id or len(job_id) > 20:
                decoded = base64.b64decode(job_id + '==')  # Add padding if needed
                job_id = decoded.decode('utf-8')
        except Exception:
            pass
        
        # Hidden international imports must not be retrievable by old links.
        available = Job.objects.filter(visible_jobs_q())
        # Try to find job by primary key first
        try:
            job = (
                available.select_related("company")
                .prefetch_related("company__industries", "company__staff_memberships")
                .get(id=int(job_id))
            )
        except (ValueError, Job.DoesNotExist):
            # If not found by primary key, try external_job_id
            try:
                # Try exact match on external_job_id
                job = (
                    available.select_related("company")
                    .prefetch_related("company__industries", "company__staff_memberships")
                    .get(external_job_id=job_id)
                )
            except Job.DoesNotExist:
                # Try with platform if job_id contains platform info
                # Or try case-insensitive match
                job = (
                    available.select_related("company")
                    .prefetch_related("company__industries", "company__staff_memberships")
                    .filter(
                        Q(external_job_id__iexact=job_id)
                        | Q(external_job_id__icontains=job_id)
                    )
                    .first()
                )
                
                if not job:
                    return Response(
                        {'error': 'Job not found'},
                        status=status.HTTP_404_NOT_FOUND
                    )
        
        # Serialize job details
        serializer = NestedJobSerializer(job, context={"request": request})

        return Response(serializer.data)


class ParseJobDescriptionView(APIView):
    """
    POST /api/jobs/parse-description

    Uses Gemini (GEMINI_API_KEY) to return responsibilities, qualifications, skills_required
    as JSON arrays. Same authentication as other employer routes.

    Request JSON: { "description": "...", "source": "employer_manual" }
    Response: { "responsibilities": [...], "qualifications": [...], "skills_required": [...] }

    If GEMINI_API_KEY is unset or the model fails, returns empty arrays (does not 500).
    """

    authentication_classes = []
    permission_classes = [CanPostEmployerJob]

    def post(self, request):
        ser = ParseJobDescriptionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        description = ser.validated_data["description"]
        result = parse_job_description_with_gemini(description)
        return Response(result)


class EmployerJobCreateView(APIView):
    """
    Create a job posted by an employer. Full description is stored in `raw` (employer payload + body)
    and in `description` so the same parsing/normalization pipeline as fetched jobs runs.

    Auth: set env EMPLOYER_POST_SECRET and send header X-Employer-Key: <secret>, OR use a
    logged-in user in the Django group "Employer".

    POST JSON body:
    - title, company (name), location (optional), work_mode (remote|hybrid|onsite|on-site|unknown)
    - full_description (full text; responsibilities/qualifications/etc. derived on save)
    - salary (optional), apply_url (optional), is_active (default true)
    """

    # Empty auth classes: if we use Session/Basic here, DRF turns a failed permission into
    # NotAuthenticated ("credentials not provided") when no session/basic succeeds — even when
    # the real check is X-Employer-Key (see APIView.permission_denied).
    authentication_classes = []
    permission_classes = [CanPostEmployerJob]

    def get(self, request):
        """
        Employer dashboard listing (includes active + inactive jobs).
        Filter by company, not platform:
        - ?company_id=<id> (preferred)
        - ?company=<exact company name>
        """
        jobs = Job.objects.select_related("company").prefetch_related(
            "company__industries",
            "company__staff_memberships",
        )
        company_id = request.query_params.get("company_id", "").strip()
        company_name = request.query_params.get("company", "").strip()

        if company_id:
            try:
                jobs = jobs.filter(company_id=int(company_id))
            except ValueError:
                return Response({"error": "company_id must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
        elif company_name:
            jobs = jobs.filter(company__name__iexact=company_name)

        jobs = jobs.order_by("-posted_at", "-fetched_at")
        serializer = NestedJobSerializer(
            jobs, many=True, context={"request": request}
        )
        return Response(serializer.data)

    def post(self, request):
        ser = EmployerJobCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        city = data.get("city")
        job = create_employer_job(
            title=data["title"],
            company_name=data["company"],
            location=(city if city is not None else data.get("location")) or "",
            work_mode=data["work_mode"],
            full_description=data["full_description"],
            skills_required=data.get("skills_required"),
            salary=data.get("salary") or "",
            apply_url=data.get("apply_url") or None,
            is_active=data.get("is_active", True),
        )
        out = NestedJobSerializer(job, context={"request": request}).data
        return Response(_to_employer_job_payload(out), status=status.HTTP_201_CREATED)


def _resolve_employer_job(request, job_id: int):
    """
    Load job by primary key. If ?company_id= is present, require job.company_id to match.
    Returns (job, error_tag): error_tag is None, "not_found", or "bad_request".
    """
    job = get_employer_job_or_none(job_id)
    if not job:
        return None, "not_found"
    company_id = request.query_params.get("company_id", "").strip()
    if company_id:
        try:
            if job.company_id != int(company_id):
                return None, "not_found"
        except ValueError:
            return None, "bad_request"
    return job, None


class EmployerJobDetailView(APIView):
    """
    Single employer job by primary key.

    GET    /api/employer/jobs/<job_id>  — full nested job payload
    PATCH  /api/employer/jobs/<job_id>  — partial update (JSON body)
    POST   /api/employer/jobs/<job_id>  — same as PATCH (for clients that cannot send PATCH)
    DELETE /api/employer/jobs/<job_id>  — remove job

    Optional query (all methods): ?company_id=<id> to scope access to that company’s jobs.
    """

    authentication_classes = []
    permission_classes = [CanPostEmployerJob]

    def get(self, request, job_id: int):
        job, err = _resolve_employer_job(request, job_id)
        if err == "bad_request":
            return Response({"error": "company_id must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
        if err == "not_found" or job is None:
            return Response({"error": "Job not found"}, status=status.HTTP_404_NOT_FOUND)

        return Response(
            _to_employer_job_payload(NestedJobSerializer(job, context={"request": request}).data)
        )

    def _update(self, request, job_id: int):
        job, err = _resolve_employer_job(request, job_id)
        if err == "bad_request":
            return Response({"error": "company_id must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
        if err == "not_found" or job is None:
            return Response({"error": "Job not found"}, status=status.HTTP_404_NOT_FOUND)

        ser = EmployerJobUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        if "city" in data and "location" not in data:
            data["location"] = data.pop("city")
        if "country" in data and "location_country" not in data:
            data["location_country"] = data.pop("country")

        if not data:
            return Response({"error": "No fields provided for update"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            updated = update_employer_job(job, data)
        except ValueError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            _to_employer_job_payload(NestedJobSerializer(updated, context={"request": request}).data),
            status=status.HTTP_200_OK,
        )

    def patch(self, request, job_id: int):
        return self._update(request, job_id)

    def post(self, request, job_id: int):
        """Alias for PATCH — update job with JSON body."""
        return self._update(request, job_id)

    def delete(self, request, job_id: int):
        job, err = _resolve_employer_job(request, job_id)
        if err == "bad_request":
            return Response({"error": "company_id must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
        if err == "not_found" or job is None:
            return Response({"error": "Job not found"}, status=status.HTTP_404_NOT_FOUND)
        job.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
