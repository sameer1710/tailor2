import json
from io import StringIO
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.messages.storage.fallback import FallbackStorage
from django.db import connection
from django.core.management import call_command, CommandError
from django.http import Http404, JsonResponse
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from . import views
from .middleware import RequestTimingMiddleware
from .models import Company, ClientMaster, UpperMaap, LowerMaap, User, create_bill, advance_list, product_list


class LoadingPerformanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(company_name='Test shop', name='Owner', email='owner@example.com')
        cls.other_company = Company.objects.create(company_name='Other shop', name='Other', email='other@example.com')
        cls.owner = User.objects.create(username='owner', company=cls.company, is_company_owner=True)
        cls.employee = User.objects.create(username='employee', company=cls.company, employee_name='Worker A')
        cls.other_employee = User.objects.create(username='other-worker', company=cls.company, employee_name='Worker B')
        cls.clients = ClientMaster.objects.bulk_create([
            ClientMaster(company=cls.company, client_name=f'Customer {i:03}', client_number=f'90000{i:05}',
                         book_number=i, page_number=i, client_address='Address',
                         client_status='active' if i % 2 == 0 else 'inactive')
            for i in range(120)
        ])
        cls.foreign_client = ClientMaster.objects.create(
            company=cls.other_company, client_name='Private customer', book_number=1, page_number=1)
        UpperMaap.objects.bulk_create([
            UpperMaap(client=client, upper_maap='shirt', upper_length=30) for client in cls.clients
        ])
        LowerMaap.objects.create(client=cls.clients[0], lower_maap='pant', lower_length=40)
        bills = create_bill.objects.bulk_create([
            create_bill(company=cls.company, client=client, bill_number=f'TEST-{i}',
                        bill_date=date(2026, 1, 1) + timedelta(days=i),
                        total_bill=100, total_amount_received=25, amount_receivable=75)
            for i, client in enumerate(cls.clients[:25])
        ])
        advance_list.objects.bulk_create([
            advance_list(company=cls.company, invoice=bill, amount_received=25) for bill in bills
        ])
        cls.bills = bills
        cls.foreign_bill = create_bill.objects.create(
            company=cls.other_company, client=cls.foreign_client, bill_number='PRIVATE', total_bill=9999)
        advance_list.objects.create(company=cls.other_company, invoice=cls.foreign_bill, amount_received=9999)
        cls.products = product_list.objects.bulk_create([
            product_list(company=cls.company, invoice=bills[i % 25], product_name=f'Item {i:03}',
                         product_remark='Finished', product_assignedTo=cls.employee if i % 2 == 0 else cls.other_employee,
                         quantity=i + 1, amount=987654.32 if i == 0 else 100)
            for i in range(120)
        ])
        product_list.objects.create(company=cls.company, invoice=bills[0], product_name='Unassigned', quantity=250)
        product_list.objects.create(company=cls.other_company, invoice=cls.foreign_bill,
                                    product_name='Private product', product_assignedTo=cls.employee)
        product_list.objects.create(company=cls.company, invoice=cls.foreign_bill,
                                    product_name='Mismatched invoice', product_assignedTo=cls.employee)

    def request(self, params=None, user=None):
        request = RequestFactory().get('/', params or {})
        request.user = user or self.owner
        request.session = {}
        request._messages = FallbackStorage(request)
        return request

    def rows(self, params=None):
        response = views.client_table_data(self.request(params))
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content)

    def test_initial_page_does_not_load_clients_or_measurements(self):
        with CaptureQueriesContext(connection) as queries:
            response = views.client_creation(self.request())
        self.assertEqual(response.status_code, 200)
        self.assertLess(len(response.content), 40000)
        self.assertContains(response, 'serverSide: true')
        self.assertNotContains(response, 'UPPER MAAP')
        self.assertFalse(any('api_clientmaster' in q['sql'] or 'api_uppermaap' in q['sql'] for q in queries))

    def test_rows_use_bounded_queries_and_do_not_fetch_measurements(self):
        with CaptureQueriesContext(connection) as queries:
            result = self.rows({'start': 10, 'length': 10, 'draw': 3})
        self.assertEqual(result['draw'], 3)
        self.assertEqual(result['recordsTotal'], 120)
        self.assertEqual(result['recordsFiltered'], 120)
        self.assertEqual(len(result['data']), 10)
        self.assertEqual(result['data'][0][1], self.clients[-11].pk)
        self.assertLessEqual(len(queries), 3)
        self.assertFalse(any('maap' in q['sql'] for q in queries))
        self.assertLess(len(json.dumps(result)), 25000)

    def test_status_search_and_sort_apply_across_all_pages(self):
        result = self.rows({'columns[6][search][value]': '^active$', 'search[value]': '900000011',
                            'order[0][column]': 2, 'order[0][dir]': 'asc', 'length': 2})
        self.assertEqual(result['recordsFiltered'], 5)
        self.assertEqual([r[2] for r in result['data']], ['Customer 110', 'Customer 112'])
        self.assertEqual(self.rows({'columns[6][search][value]': '^inactive$'})['recordsFiltered'], 60)

    def test_numeric_search_and_invalid_pagination_are_safe(self):
        self.assertEqual(self.rows({'search[value]': str(self.clients[0].client_number)})['recordsFiltered'], 1)
        for params, expected_length in [({'length': -1}, 1), ({'length': 10000}, 100),
                                        ({'length': 'bad', 'start': '-3', 'draw': '<script>'}, 10)]:
            result = self.rows(params)
            self.assertEqual(len(result['data']), expected_length)
            self.assertIsInstance(result['draw'], int)

    def test_export_includes_filtered_records_outside_current_page(self):
        result = self.rows({'export': 1, 'start': 50, 'length': 1, 'columns[6][search][value]': '^active$'})
        self.assertEqual(len(result['data']), 60)
        self.assertTrue(all(row[0] == '' for row in result['data']))
        self.assertTrue(all(row[2] != 'Private customer' for row in result['data']))

    def test_empty_filter_result_preserves_total(self):
        result = self.rows({'search[value]': 'Does not exist'})
        self.assertEqual(result['recordsTotal'], 120)
        self.assertEqual(result['recordsFiltered'], 0)
        self.assertEqual(result['data'], [])

    def test_status_filter_matches_capitalized_imported_statuses(self):
        ClientMaster.objects.filter(company=self.company, client_status='active').update(client_status='Active')
        self.assertEqual(self.rows({'columns[6][search][value]': '^active$'})['recordsFiltered'], 60)

    def test_measurements_are_loaded_only_for_selected_client(self):
        with CaptureQueriesContext(connection) as queries:
            response = views.client_measurements(self.request(), self.clients[0].pk)
        self.assertContains(response, 'UPPER MAAP')
        self.assertContains(response, 'LOWER MAAP')
        self.assertContains(response, 'Customer 000')
        self.assertNotContains(response, 'Customer 002')
        self.assertEqual(len(queries), 3)

    def test_new_endpoints_require_login_and_company_owner(self):
        for url in [reverse('client_table_data'), reverse('client_measurements', args=[self.clients[0].pk])]:
            self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.employee)
        for url in [reverse('client_table_data'), reverse('client_measurements', args=[self.clients[0].pk])]:
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_measurements_cannot_be_read_from_another_company(self):
        with self.assertRaises(Http404):
            views.client_measurements(self.request(), self.foreign_client.pk)

    def test_bill_queries_do_not_grow_with_number_of_rows_and_totals_are_preserved(self):
        with CaptureQueriesContext(connection) as queries:
            response = views.bill_table_data(self.request())
        result = json.loads(response.content)
        self.assertEqual(result['totals'], {'total_bill': '2500.00', 'total_received': '625.00', 'balance': '1875.00'})
        self.assertEqual(len(result['data']), 10)
        self.assertEqual(result['recordsTotal'], 25)
        self.assertEqual(result['data'][0][2], 'Customer 024')
        self.assertLessEqual(len(queries), 3)

    def test_bill_page_contains_no_bill_rows_before_datatable_initialization(self):
        with CaptureQueriesContext(connection) as queries:
            response = views.bill_list(self.request())
        self.assertContains(response, '<tbody></tbody>')
        self.assertContains(response, 'Loading bills...')
        self.assertContains(response, 'data-table-pending')
        self.assertNotContains(response, 'Customer 024')
        self.assertLess(len(response.content), 16000)
        self.assertFalse(any('api_create_bill' in q['sql'] for q in queries))

    def test_bill_search_dates_status_and_totals_filter_together(self):
        create_bill.objects.filter(pk=self.bills[10].pk).update(amount_receivable=0)
        response = views.bill_table_data(self.request({
            'search[value]': 'Customer', 'status': 'outstanding',
            'from_date': '10-01-2026', 'to_date': '2026-01-12',
        }))
        result = json.loads(response.content)
        self.assertEqual(result['recordsTotal'], 25)
        self.assertEqual(result['recordsFiltered'], 2)
        self.assertEqual(result['totals']['total_bill'], '200.00')
        self.assertEqual(result['totals']['balance'], '150.00')
        self.assertEqual([row[3] for row in result['data']], ['12-01-2026', '10-01-2026'])

    def test_bill_paging_sorting_and_displayed_date_search(self):
        response = views.bill_table_data(self.request({'start': 10, 'length': 5,
                                                     'order[0][column]': 3, 'order[0][dir]': 'asc'}))
        self.assertEqual(json.loads(response.content)['data'][0][3], '11-01-2026')
        response = views.bill_table_data(self.request({'search[value]': '11-01-2026'}))
        self.assertEqual(json.loads(response.content)['recordsFiltered'], 1)

    def test_bill_amounts_are_sorted_numerically(self):
        create_bill.objects.filter(pk=self.bills[0].pk).update(total_bill=9)
        create_bill.objects.filter(pk=self.bills[1].pk).update(total_bill=20)
        response = views.bill_table_data(self.request({'order[0][column]': 5, 'order[0][dir]': 'asc', 'length': 2}))
        self.assertEqual([row[5] for row in json.loads(response.content)['data']], ['9.00', '20.00'])

    def test_bill_export_includes_all_filtered_rows_and_no_other_company(self):
        result = json.loads(views.bill_table_data(self.request({'export': '1', 'start': 10, 'length': 1})).content)
        self.assertEqual(len(result['data']), 25)
        self.assertTrue(all(row[0] == '' and row[1] != 'PRIVATE' for row in result['data']))

    def test_empty_bill_results_and_invalid_parameters(self):
        result = json.loads(views.bill_table_data(self.request({'search[value]': 'nonexistent'})).content)
        self.assertEqual(result['data'], [])
        self.assertEqual(result['totals']['total_bill'], '0.00')
        result = json.loads(views.bill_table_data(self.request({
            'draw': '<script>', 'start': '-1', 'length': 'invalid', 'order[0][column]': 'unsafe',
            'from_date': '2026-99-99', 'to_date': 'invalid',
        })).content)
        self.assertEqual(result['draw'], 0)
        self.assertEqual(len(result['data']), 10)

    def test_bill_endpoints_require_login_and_owner_permissions(self):
        for url in [reverse('bill_list'), reverse('bill_table_data')]:
            self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.employee)
        for url in [reverse('bill_list'), reverse('bill_table_data')]:
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_advances_do_not_expose_bills_from_another_company(self):
        result = json.loads(views.get_advances(self.request(), self.foreign_bill.pk).content)
        self.assertEqual(result['advances'], [])

    def test_table_pages_load_export_libraries_on_demand(self):
        response = views.bill_list(self.request())
        self.assertNotContains(response, '<script src="https://')
        self.assertNotContains(response, '<link href="https://')
        self.assertContains(response, 'data-pdf=')
        self.assertNotContains(response, '<script src="/static/vendor/pdfmake')

    def test_request_timings_include_database_and_authentication_durations(self):
        request = self.request()
        request.authentication_ms = 12.5
        response = RequestTimingMiddleware(views.bill_table_data)(request)
        self.assertRegex(response['Server-Timing'], r'app;dur=\d+\.\d')
        self.assertRegex(response['Server-Timing'], r'db;dur=\d+\.\d;desc="3 queries"')
        self.assertIn('auth;dur=12.5', response['Server-Timing'])

    def test_authenticated_users_do_not_load_the_login_form_again(self):
        response = views.custom_login_view(self.request())
        self.assertRedirects(response, reverse('client_creation'), fetch_redirect_response=False)

    def test_login_reports_authentication_timing(self):
        request = RequestFactory().post('/', {'username': 'owner', 'password': 'test'})

        def login(request, user):
            request.user = user

        with patch('api.views.authenticate', return_value=self.owner), patch('api.views.login', side_effect=login):
            response = RequestTimingMiddleware(views.custom_login_view)(request)
        self.assertEqual(response.status_code, 302)
        self.assertRegex(response['Server-Timing'], r'auth;dur=\d+\.\d')

    def test_slow_request_log_omits_query_strings_and_credentials(self):
        request = RequestFactory().get('/bill-master/', {'password': 'private-test-value'})
        with patch('api.middleware.perf_counter', side_effect=[0, 1.1]):
            with self.assertLogs('django.request.performance', level='WARNING') as logs:
                RequestTimingMiddleware(lambda request: JsonResponse({}))(request)
        self.assertIn('path=/bill-master/', logs.output[0])
        self.assertIn('app_ms=1100.0', logs.output[0])
        self.assertNotIn('private-test-value', logs.output[0])

    def test_employee_report_shell_does_not_load_product_rows(self):
        with CaptureQueriesContext(connection) as queries:
            response = views.product_list_view(self.request(user=self.employee))
        self.assertContains(response, '<tbody></tbody>')
        self.assertContains(response, 'Loading employee report...')
        self.assertNotContains(response, 'Item 000')
        self.assertLess(len(response.content), 11000)
        self.assertFalse(any('api_product_list' in q['sql'] for q in queries))

    def test_employee_report_is_paged_and_query_count_is_bounded(self):
        with CaptureQueriesContext(connection) as queries:
            result = json.loads(views.employee_report_data(self.request()).content)
        self.assertEqual(result['recordsTotal'], 121)
        self.assertEqual(len(result['data']), 10)
        self.assertTrue(all(len(row) == 7 for row in result['data']))
        self.assertLessEqual(len(queries), 3)

    def test_employee_sees_only_assigned_products_and_no_financial_values(self):
        result = json.loads(views.employee_report_data(self.request({'export': '1'}, user=self.employee)).content)
        self.assertEqual(result['recordsTotal'], 60)
        self.assertEqual(len(result['data']), 60)
        self.assertTrue(all(len(row) == 6 and row[1] == 'Worker A' for row in result['data']))
        self.assertFalse(any(row[2] in ('Private product', 'Mismatched invoice', 'Unassigned') for row in result['data']))
        self.assertNotIn('987654.32', json.dumps(result))

    def test_employee_cannot_search_or_sort_by_hidden_amounts(self):
        result = json.loads(views.employee_report_data(self.request(
            {'search[value]': '987654.32', 'order[0][column]': 6}, user=self.employee)).content)
        self.assertEqual(result['recordsFiltered'], 0)
        owner_result = json.loads(views.employee_report_data(self.request({'search[value]': '987654.32'})).content)
        self.assertEqual(owner_result['recordsFiltered'], 1)

    def test_employee_report_search_export_and_quantity_sort(self):
        result = json.loads(views.employee_report_data(self.request({
            'search[value]': 'Finished', 'export': '1', 'start': 50, 'length': 1,
            'order[0][column]': 4, 'order[0][dir]': 'asc',
        })).content)
        self.assertEqual(result['recordsFiltered'], 120)
        self.assertEqual(len(result['data']), 120)
        self.assertEqual(result['data'][0][0], 'TEST-0')
        self.assertEqual([row[4] for row in result['data'][:3]], ['1.00', '2.00', '3.00'])

    def test_employee_report_displayed_dates_and_empty_results(self):
        create_bill.objects.filter(pk=self.bills[0].pk).update(delivery_date=date(2026, 12, 11))
        result = json.loads(views.employee_report_data(self.request({'search[value]': '11-12-2026'})).content)
        self.assertEqual(result['recordsFiltered'], 6)
        self.assertEqual(result['data'][0][5], '11-12-2026')
        result = json.loads(views.employee_report_data(self.request({'search[value]': 'notfound'})).content)
        self.assertEqual(result['data'], [])
        self.assertEqual(result['recordsTotal'], 121)

    def test_employee_report_caps_page_size_and_handles_bad_parameters(self):
        result = json.loads(views.employee_report_data(self.request({'length': 100000})).content)
        self.assertEqual(len(result['data']), 100)
        result = json.loads(views.employee_report_data(self.request({
            'draw': '<script>', 'length': 'invalid', 'start': -10, 'order[0][column]': 'invalid',
        })).content)
        self.assertEqual(result['draw'], 0)
        self.assertEqual(len(result['data']), 10)

    def test_employee_report_requires_login_for_html_and_data(self):
        for url in [reverse('product_list_view'), reverse('employee_report_data')]:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_employee_login_redirects_to_the_paged_report(self):
        request = RequestFactory().post('/', {'username': 'employee', 'password': 'test'})

        def login(request, user):
            request.user = user

        with patch('api.views.authenticate', return_value=self.employee), patch('api.views.login', side_effect=login):
            response = views.custom_login_view(request)
        self.assertRedirects(response, reverse('product_list_view'), fetch_redirect_response=False)

    def test_loading_diagnostic_only_reads_records_and_respects_employee_role(self):
        output = StringIO()

        def read_only(execute, sql, params, many, context):
            self.assertTrue(sql.lstrip().upper().startswith(('SELECT', 'PRAGMA')), sql)
            return execute(sql, params, many, context)

        with patch('api.management.commands.diagnose_loading.Command.password_samples', return_value=[5.0]):
            with connection.execute_wrapper(read_only):
                call_command('diagnose_loading', username='employee', samples=1, stdout=output)
        self.assertIn('Synthetic password verification: min=5.0', output.getvalue())
        self.assertIn('Employee report first page: status=200', output.getvalue())
        self.assertNotIn('Bill HTML:', output.getvalue())

    def test_loading_diagnostic_validates_sample_limit(self):
        with self.assertRaises(CommandError):
            call_command('diagnose_loading', samples=6, stdout=StringIO())

    def test_receipt_queries_do_not_grow_with_number_of_rows(self):
        with CaptureQueriesContext(connection) as queries:
            response = views.advance_list_view(self.request())
        self.assertContains(response, 'Customer 024')
        self.assertLessEqual(len(queries), 1)

    def test_non_table_pages_do_not_load_export_libraries(self):
        response = views.home(self.request())
        for library in ['pdfmake', 'jszip', 'datatables', 'flatpickr', 'jsbarcode', 'qrcode.min.js']:
            self.assertNotContains(response, library)

    def test_login_redirect_still_opens_the_correct_page(self):
        def login(request, user):
            request.user = user

        with patch('api.views.authenticate', return_value=self.owner), patch('api.views.login', side_effect=login):
            response = self.client.post(reverse('login'), {'username': 'owner', 'password': 'test'})
        self.assertRedirects(response, reverse('client_creation'), fetch_redirect_response=False)

    def test_https_login_origins_are_accepted_behind_the_proxy(self):
        for hostname in ['tailor.datacubenx.com', 'tailor.zacoinfotech.com']:
            with self.subTest(hostname=hostname):
                initial_request = RequestFactory().get('/')
                token = get_token(initial_request)
                request = RequestFactory().post(
                    reverse('login'), {'csrfmiddlewaretoken': token},
                    HTTP_HOST=hostname, HTTP_ORIGIN=f'https://{hostname}',
                )
                request.COOKIES['csrftoken'] = initial_request.META['CSRF_COOKIE']
                middleware = CsrfViewMiddleware(lambda request: None)
                middleware.process_request(request)
                self.assertIsNone(middleware.process_view(request, views.custom_login_view, (), {}))
