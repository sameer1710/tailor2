import logging
from time import perf_counter

from django.db import connection


logger = logging.getLogger('django.request.performance')


class RequestTimingMiddleware:
    """Measure requests without recording SQL, credentials, or request bodies."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        query_ms = 0
        query_count = 0

        def measure(execute, sql, params, many, context):
            nonlocal query_ms, query_count
            start = perf_counter()
            try:
                return execute(sql, params, many, context)
            finally:
                query_count += 1
                query_ms += (perf_counter() - start) * 1000

        start = perf_counter()
        with connection.execute_wrapper(measure):
            response = self.get_response(request)
        elapsed_ms = (perf_counter() - start) * 1000
        timings = [f'app;dur={elapsed_ms:.1f}', f'db;dur={query_ms:.1f};desc="{query_count} queries"']
        auth_ms = getattr(request, 'authentication_ms', None)
        if auth_ms is not None:
            timings.append(f'auth;dur={auth_ms:.1f}')
        existing = response.get('Server-Timing')
        response['Server-Timing'] = ', '.join(([existing] if existing else []) + timings)
        if elapsed_ms >= 1000:
            logger.warning(
                'Slow request method=%s path=%s status=%s app_ms=%.1f db_ms=%.1f queries=%s auth_ms=%s',
                request.method, request.path, response.status_code, elapsed_ms,
                query_ms, query_count, round(auth_ms, 1) if auth_ms is not None else '-',
            )
        return response
