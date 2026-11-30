import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import BUDGETS, LEVELS, ROOT, Calendar, make_server


class CalendarTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.server = make_server('127.0.0.1', 0, self.temp.name)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.filters = {'minutes': 30, 'budget': 'free', 'energy': 'low'}

    def call(self, path, data=None):
        req = Request(self.base + path) if data is None else Request(
            self.base + path, json.dumps(data).encode(), {'Content-Type': 'application/json'})
        with urlopen(req, timeout=3) as response:
            return json.load(response)

    def assert_error(self, status, path, data):
        with self.assertRaises(HTTPError) as caught:
            self.call(path, data)
        with caught.exception as response:
            self.assertEqual(response.code, status)

    def test_open_three_distinct_rerolls_then_lock_and_reload(self):
        self.assertEqual(self.call('/api/days'), {})
        path = '/api/days/1/'
        entry = self.call(path + 'open', self.filters)
        self.assertEqual(self.call(path + 'open', self.filters), entry)
        seen = set()
        for left in (3, 2, 1, 0):
            activity = entry['activity']
            self.assertLessEqual(activity['minutes'], 30)
            self.assertEqual((activity['energy'], activity['budget']), ('low', 'free'))
            self.assertNotIn(activity['id'], seen)
            seen.add(activity['id'])
            self.assertEqual(entry['rerollsLeft'], left)
            current = {'activityId': activity['id']}
            if left:
                entry = self.call(path + 'reroll', current)
        self.assert_error(409, path + 'reroll', current)
        locked = self.call(path + 'lock', current)
        self.assertTrue(locked['locked'])
        self.assertEqual(Calendar(self.temp.name).snapshot(), {'1': locked})
        disk = json.loads((Path(self.temp.name) / 'progress.json').read_text())
        self.assertEqual(len(disk['1']['seen']), 4)

    def test_invalid_requests_and_reroll_after_early_lock(self):
        self.assert_error(404, '/api/days/26/open', self.filters)
        self.assert_error(400, '/api/days/25/open', {**self.filters, 'minutes': 45})
        self.assert_error(409, '/api/days/25/lock', {})
        entry = self.call('/api/days/25/open', self.filters)
        self.assert_error(409, '/api/days/25/lock', {'activityId': 'stale'})
        current = {'activityId': entry['activity']['id']}
        self.call('/api/days/25/lock', current)
        self.assert_error(409, '/api/days/25/reroll', current)

    def test_full_deck_does_not_repeat_when_alternatives_exist(self):
        filters = {'minutes': 60, 'budget': 'high', 'energy': 'high'}
        entries = [self.call(f'/api/days/{day}/open', filters) for day in range(1, 26)]
        self.assertEqual(len({entry['activity']['id'] for entry in entries}), 25)

    def test_activity_catalog(self):
        catalog = self.server.calendar.activities
        raw_deck = json.loads((ROOT / 'activities.json').read_text(encoding='utf-8'))
        self.assertEqual(len(raw_deck), 100)
        self.assertEqual(len(catalog), len(raw_deck), 'Every activity needs a unique ID')
        self.assertEqual(len({a['title'] for a in raw_deck}), len(raw_deck))
        self.assertGreaterEqual(len(self.server.calendar.matching(self.filters)), 25)
        for activity in catalog.values():
            self.assertTrue(all(activity[k] for k in ('title', 'hint', 'description', 'child', 'parent')))
            self.assertIn(activity['energy'], LEVELS)
            self.assertIn(activity['budget'], BUDGETS)
            self.assertTrue(0 < activity['minutes'] <= 60)
            self.assertIsInstance(activity['supplies'], list)
            self.assertTrue(all(isinstance(item, str) and item for item in activity['supplies']))