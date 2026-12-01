import base64
import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from wsgiref.validate import validator

from app import Calendar, Problem, app, hosted_config
from storage import StorageError, SupabaseStore


FILTERS = {'minutes': 30, 'budget': 'free', 'energy': 'low'}
PASSWORD = 'a-test-password-not-for-production'
CONFIG = {'ADVENT_STORAGE': 'supabase', 'SUPABASE_URL': 'https://test.supabase.co',
          'SUPABASE_SECRET_KEY': 'sb_secret_test', 'ADVENT_PASSWORD': PASSWORD}


class FakeDataApi:
    """Model PostgREST's filtered PATCH and force overlapping reads when requested."""
    def __init__(self):
        self.row = {'state': {}, 'revision': 0}
        self.lock = Lock()
        self.barrier = None
        self.reads_to_sync = 0

    def open(self, request, timeout):
        query = parse_qs(urlsplit(request.full_url).query)
        assert request.get_header('Apikey') == 'sb_secret_test'
        assert query['id'] == ['eq.1']
        wait = False
        with self.lock:
            if request.method == 'GET':
                result = json.dumps([self.row]).encode()
                if self.reads_to_sync:
                    self.reads_to_sync -= 1
                    wait = True
            else:
                assert request.method == 'PATCH'
                assert request.get_header('Prefer') == 'return=representation'
                if query['revision'] == [f'eq.{self.row["revision"]}']:
                    self.row = json.loads(request.data)
                    result = json.dumps([{'revision': self.row['revision']}]).encode()
                else:
                    result = b'[]'
        if wait:
            self.barrier.wait(timeout=3)
        return io.BytesIO(result)

    def store(self):
        store = SupabaseStore(CONFIG['SUPABASE_URL'], CONFIG['SUPABASE_SECRET_KEY'])
        store.opener = self
        return store


class HostedTest(unittest.TestCase):
    def setUp(self):
        hosted_config.cache_clear()
        self.addCleanup(hosted_config.cache_clear)
        self.api = FakeDataApi()

    def call(self, path, body=None, password=PASSWORD):
        path, _, query = path.partition('?')
        raw = json.dumps(body).encode() if body is not None else b''
        environ = {'SCRIPT_NAME': '', 'PATH_INFO': path, 'REQUEST_METHOD': 'GET' if body is None else 'POST',
                   'CONTENT_LENGTH': str(len(raw)), 'CONTENT_TYPE': 'application/json',
                   'HTTP_AUTHORIZATION': '' if password is None else 'Basic ' +
                   base64.b64encode(f'family:{password}'.encode()).decode(),
                   'wsgi.input': io.BytesIO(raw), 'wsgi.url_scheme': 'https', 'wsgi.version': (1, 0),
                   'wsgi.errors': io.StringIO(), 'wsgi.multithread': False, 'wsgi.multiprocess': False,
                   'wsgi.run_once': False, 'SERVER_NAME': 'example.test', 'SERVER_PORT': '443',
                    'SERVER_PROTOCOL': 'HTTP/1.1', 'QUERY_STRING': query}

        def start_response(status, headers, exc_info=None):
            meta.update(status=int(status.split()[0]), headers=dict(headers))

        meta = {}
        result = validator(app)(environ, start_response)
        try:
            contents = b''.join(result)
        finally:
            result.close()
        return meta['status'], meta['headers'], contents

    def test_hosted_routes_auth_and_persistence_across_instances(self):
        with patch.dict('os.environ', CONFIG, clear=True), patch('storage.build_opener', return_value=self.api):
            for route, body in (('/', None), ('/test', None), ('/api/days', None), ('/api/days/1/open', FILTERS)):
                status, headers, _ = self.call(route, body, password=None)
                self.assertEqual(status, 401)
                self.assertIn('WWW-Authenticate', headers)
            for route in ('/', '/style.css', '/app.js', '/icons.svg', '/api/availability'):
                status, headers, contents = self.call(route)
                self.assertEqual(status, 200)
                self.assertEqual(headers['Cache-Control'], 'no-store')
                self.assertTrue(contents)
            self.assertEqual(self.call('/api/days/2/open', FILTERS)[0], 409)
            status, _, raw = self.call('/api/days/1/open', FILTERS)
            self.assertEqual(status, 200)
            self.assertNotIn('activity', json.loads(raw))
            hosted_config.cache_clear()
            self.assertEqual(json.loads(self.call('/api/days')[2]), {'1': json.loads(raw)})
            status, _, raw = self.call('/api/days/1/lock', {'rerollsLeft': 3})
            self.assertEqual(status, 200)
            self.assertIn('activity', json.loads(raw))
            self.assertEqual(self.call('/api/days/2/open', FILTERS)[0], 200)

    def test_hosted_catalog_uses_query_string_without_accessing_progress(self):
        with patch.dict('os.environ', CONFIG, clear=True), patch('storage.build_opener', return_value=self.api), \
                patch.object(self.api, 'open', side_effect=AssertionError('Catalog must not access progress')):
            status, _, raw = self.call('/test?sort=budget&order=desc')
            self.assertEqual(status, 200)
            self.assertIn(b'Sorted by budget (descending)', raw)
            self.assertIn(b'<option value="budget" selected>', raw)

    def test_hosted_sign_in_accepts_short_and_unicode_passwords(self):
        for password in ('x', 'café🔔'):
            with self.subTest(ascii=password.isascii()), \
                    patch.dict('os.environ', {**CONFIG, 'ADVENT_PASSWORD': password}, clear=True):
                hosted_config.cache_clear()
                self.assertEqual(self.call('/test', password=None)[0], 401)
                self.assertEqual(self.call('/test', password='wrong')[0], 401)
                self.assertEqual(self.call('/test', password=password)[0], 200)

    def test_hosted_config_fails_closed(self):
        cases = {'ADVENT_STORAGE': 'json', 'ADVENT_PASSWORD': '',
                 'SUPABASE_URL': 'https://[bad-host-secret]', 'SUPABASE_SECRET_KEY': 'sb_publishable_test'}
        for name, value in cases.items():
            with self.subTest(name=name), patch.dict('os.environ', {**CONFIG, name: value}, clear=True):
                with self.assertLogs(level='WARNING') as logs:
                    status, _, raw = self.call('/')
                self.assertEqual(status, 503)
                self.assertEqual(json.loads(raw), {'error': 'Calendar hosting is not configured.'})
                output = '\n'.join(logs.output)
                self.assertIn(name, output)
                for secret in (PASSWORD, CONFIG['SUPABASE_SECRET_KEY'], 'bad-host-secret', 'sb_publishable_test'):
                    self.assertNotIn(secret, output)

    def test_hosted_config_logs_missing_deck_without_exposing_paths(self):
        with patch.dict('os.environ', CONFIG, clear=True), \
                patch('app.Path.read_text', side_effect=FileNotFoundError('private-build-path')):
            with self.assertLogs(level='WARNING') as logs:
                self.assertEqual(self.call('/')[0], 503)
        self.assertIn('activities.json', logs.output[0])
        self.assertNotIn('private-build-path', logs.output[0])

    def test_concurrent_rerolls_and_lock_cannot_overwrite_newer_progress(self):
        first = Calendar(None, store=self.api.store())
        second = Calendar(None, store=self.api.store())
        first.act('1', 'open', FILTERS)
        for actions in (('reroll', 'reroll'), ('reroll', 'lock')):
            previous = first.snapshot()['1']['rerollsLeft']
            revision = self.api.row['revision']
            self.api.barrier = Barrier(2)
            self.api.reads_to_sync = 2

            def attempt(pair):
                calendar, action = pair
                try:
                    return calendar.act('1', action, {'rerollsLeft': previous})
                except Problem as error:
                    return error.status

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(attempt, zip((first, second), actions)))
            self.assertEqual(results.count(409), 1)
            saved = first.snapshot()['1']
            self.assertIn(saved, results)
            self.assertEqual(self.api.row['revision'], revision + 1)
            self.assertEqual(saved['rerollsLeft'], previous if saved['locked'] else previous - 1)

    def test_missing_cloud_row_does_not_fall_back_to_local_file(self):
        with tempfile.TemporaryDirectory() as folder:
            store = self.api.store()
            with patch.object(store, 'request', return_value=[]):
                with self.assertRaises(StorageError):
                    Calendar(folder, store=store).snapshot()