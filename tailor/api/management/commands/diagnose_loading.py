import os
import platform
import secrets
import statistics
from time import perf_counter

import django
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test import RequestFactory
from django.urls import reverse

from api import views
from api.middleware import RequestTimingMiddleware


class Command(BaseCommand):
    help = 'Read-only loading diagnostics: database latency, synthetic password verification, and optional user-scoped pages.'

    def add_arguments(self, parser):
        parser.add_argument('--samples', type=int, default=3)
        parser.add_argument('--username', help='Optional existing username for read-only report/page timings; no password needed.')

    @staticmethod
    def password_samples(samples):
        # Exercise the configured hasher with a synthetic value, never a stored user password.
        value = secrets.token_urlsafe(32)
        encoded = make_password(value)
        results = []
        for _ in range(samples):
            start = perf_counter()
            check_password(value, encoded)
            results.append((perf_counter() - start) * 1000)
        return results

    def handle(self, *args, **options):
        samples = options['samples']
        if not 1 <= samples <= 5:
            raise CommandError('--samples must be between 1 and 5.')
        self.stdout.write(f'Python {platform.python_version()} | Django {django.get_version()}')
        if hasattr(os, 'getloadavg'):
            self.stdout.write('Host load average (1/5/15 min): ' + ', '.join(f'{value:.2f}' for value in os.getloadavg()))
        self.stdout.write(f'Database engine: {connection.settings_dict["ENGINE"]}')
        self.stdout.write(f'Database CONN_MAX_AGE: {connection.settings_dict.get("CONN_MAX_AGE", 0)}')
        already_open = connection.connection is not None
        start = perf_counter()
        connection.ensure_connection()
        connection_ms = (perf_counter() - start) * 1000
        label = 'already open' if already_open else 'new connection'
        self.stdout.write(f'Database connection: {connection_ms:.1f} ms ({label})')
        query_times = []
        with connection.cursor() as cursor:
            if connection.vendor == 'sqlite':
                cursor.execute('PRAGMA journal_mode')
                self.stdout.write(f'SQLite journal mode: {cursor.fetchone()[0]}')
            for _ in range(samples):
                start = perf_counter()
                cursor.execute('SELECT 1')
                cursor.fetchone()
                query_times.append((perf_counter() - start) * 1000)
        self.summarize('SELECT 1', query_times)
        self.summarize('Synthetic password verification', self.password_samples(samples))
        self.stdout.write('No database records or user passwords were changed.')
        if not options.get('username'):
            self.stdout.write('Use --username YOUR_USERNAME to also measure bounded, user-scoped page/data views.')
            return
        User = get_user_model()
        try:
            user = User.objects.select_related('company').get(**{User.USERNAME_FIELD: options['username']})
        except User.DoesNotExist as error:
            raise CommandError('That user does not exist.') from error
        if not user.is_active:
            raise CommandError('Choose an active user.')
        targets = [('Employee report HTML', 'product_list_view', views.product_list_view),
                   ('Employee report first page', 'employee_report_data', views.employee_report_data)]
        if user.is_company_owner:
            targets += [('Client HTML', 'client_creation', views.client_creation),
                        ('Client first page', 'client_table_data', views.client_table_data),
                        ('Bill HTML', 'bill_list', views.bill_list),
                        ('Bill first page', 'bill_table_data', views.bill_table_data)]
        self.stdout.write('View timings below preload the user; they exclude HTTP, authentication, and session middleware.')
        for label, route, view in targets:
            request = RequestFactory().get(reverse(route))
            request.user = user
            request.session = {}
            request._messages = FallbackStorage(request)
            response = RequestTimingMiddleware(view)(request)
            self.stdout.write(f'{label}: status={response.status_code}, bytes={len(response.content)}, {response["Server-Timing"]}')

    def summarize(self, label, values):
        self.stdout.write(f'{label}: min={min(values):.1f} median={statistics.median(values):.1f} max={max(values):.1f} ms')
