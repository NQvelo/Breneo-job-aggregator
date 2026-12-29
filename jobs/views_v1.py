from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiParameter
from rest_framework import viewsets, pagination
from rest_framework.response import Response

from .job_search import apply_search, read_filters
from .models import Job, visible_jobs_q
from .search_schema import SEARCH_PARAMETERS
from .serializers import NestedJobSerializer


class CustomPagination(pagination.PageNumberPagination):
    page_size = 20
    page_size_query_param = 'limit'
    max_page_size = 100

    def get_paginated_response_schema(self, schema):
        fields = ["current", "limit", "total_pages", "total_items"]
        return {
            "type": "object", "required": ["pagination", "results"],
            "properties": {
                "pagination": {
                    "type": "object", "required": fields,
                    "properties": {key: {"type": "integer"} for key in fields},
                },
                "results": schema,
            },
        }

    def get_paginated_response(self, data):
        response = Response({
            'pagination': {
                'current': self.page.number,
                'limit': self.page.paginator.per_page,
                'total_pages': self.page.paginator.num_pages,
                'total_items': self.page.paginator.count,
            },
            'results': data
        })
        response['X-Total-Count'] = self.page.paginator.count
        
        # Link header logic
        links = []
        if self.get_next_link():
            links.append(f'<{self.get_next_link()}>; rel="next"')
        if self.get_previous_link():
            links.append(f'<{self.get_previous_link()}>; rel="prev"')
        if links:
            response['Link'] = ', '.join(links)
            
        return response

@extend_schema_view(list=extend_schema(parameters=[
    *SEARCH_PARAMETERS, OpenApiParameter("fields", description="CSV of response fields."),
]))
class JobViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for viewing job listings.
    """
    queryset = Job.objects.filter(is_active=True).select_related("company").prefetch_related(
        "company__industries",
        "company__staff_memberships",
    )
    serializer_class = NestedJobSerializer
    pagination_class = CustomPagination

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return NestedJobSerializer
        return NestedJobSerializer # Default

    def get_queryset(self):
        queryset = super().get_queryset().filter(visible_jobs_q())
        
        if self.action == "list":
            queryset, _ = apply_search(queryset, read_filters(self.request.query_params))
        return queryset

    def get_serializer(self, *args, **kwargs):
        """
        Handle field selection via the 'fields' query parameter.
        """
        fields = self.request.query_params.get('fields')
        if fields:
            kwargs['context'] = self.get_serializer_context()
            kwargs['fields'] = fields.split(',')
        return super().get_serializer(*args, **kwargs)
