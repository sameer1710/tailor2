import json
from decimal import Decimal
from unittest.mock import patch

from django.contrib.messages.storage.fallback import FallbackStorage
from django.db import connection
from django.http import Http404
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from . import views
from .models import Company, ClientMaster, UpperMaap, LowerMaap, User, create_bill, advance_list


class LoadingPerformanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(company_name='Test shop', name='Owner', email='owner@example.com')
        cls.other_company = Company.objects.create(company_name='Other shop', name='Other', email='other@example.com')
        cls.owner = User.objects.create(username='owner', company=cls.company, is_company_owner=True)
        cls.employee = User.objects.create(username='employee', company=cls.company)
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
                        total_bill=100, total_amount_received=25, amount_receivable=75)
            for i, client in enumerate(cls.clients[:25])
        ])
        advance_list.objects.bulk_create([
            advance_list(company=cls.company, invoice=bill, amount_received=25) for bill in bills
        ])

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
            with patch('api.views.render', wraps=views.render) as render:
                response = views.bill_list(self.request())
        context = render.call_args.args[2]
        self.assertEqual(context['total_bill_sum'], Decimal('2500'))
        self.assertEqual(context['total_amount_received_sum'], Decimal('625'))
        self.assertEqual(context['balance_receivable_sum'], Decimal('1875'))
        self.assertContains(response, 'Customer 024')
        self.assertLessEqual(len(queries), 2)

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
