import json
import re
import tempfile
import threading
import unittest
from html import unescape
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import BUDGETS, LEVELS, ROOT, Calendar, make_server


class CalendarTest(unittest.TestCase):
    def assert_preview_only(self, entry):
        self.assertFalse(entry['locked'])
        self.assertNotIn('activity', entry)
        self.assertEqual(set(entry['preview']), {'hint', 'minutes', 'budget', 'energy', 'needsSupplies'})
        self.assertIsInstance(entry['preview']['needsSupplies'], bool)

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
            self.assert_preview_only(entry)
            preview = entry['preview']
            self.assertLessEqual(preview['minutes'], 30)
            self.assertEqual((preview['energy'], preview['budget']), ('low', 'free'))
            self.assertNotIn(preview['hint'], seen)
            seen.add(preview['hint'])
            self.assertEqual(entry['rerollsLeft'], left)
            self.assertEqual(self.call('/api/days')['1'], entry)
            current = {'rerollsLeft': left}
            if left:
                entry = self.call(path + 'reroll', current)
        self.assert_error(409, path + 'reroll', current)
        locked = self.call(path + 'lock', current)
        self.assertTrue(locked['locked'])
        self.assertEqual(locked['preview'], entry['preview'])
        activity = locked['activity']
        self.assertTrue(all(activity[key] for key in ('title', 'description', 'parent', 'child')))
        self.assertEqual(activity['hint'], preview['hint'])
        self.assertEqual(bool(activity['supplies']), preview['needsSupplies'])
        self.assertEqual(self.call('/api/days')['1'], locked)
        self.assertEqual(Calendar(self.temp.name).snapshot(), {'1': locked})
        disk = json.loads((Path(self.temp.name) / 'progress.json').read_text())
        self.assertEqual(len(disk['1']['seen']), 4)

    def test_invalid_requests_and_reroll_after_early_lock(self):
        self.assert_error(404, '/api/days/26/open', self.filters)
        path = '/api/days/1/'
        self.assert_error(400, path + 'open', {**self.filters, 'minutes': 45})
        self.assert_error(409, path + 'lock', {})
        entry = self.call(path + 'open', self.filters)
        previous = {'rerollsLeft': entry['rerollsLeft']}
        entry = self.call(path + 'reroll', previous)
        self.assert_error(409, path + 'lock', previous)
        self.assert_error(409, path + 'reroll', previous)
        current = {'rerollsLeft': entry['rerollsLeft']}
        self.assertTrue(self.call(path + 'lock', current)['locked'])
        self.assert_error(409, path + 'reroll', current)

    def test_doors_unlock_in_order_only_after_locking(self):
        self.assert_error(409, '/api/days/2/open', self.filters)
        self.assertEqual(self.call('/api/days'), {})
        self.call('/api/days/1/open', self.filters)
        preview = self.call('/api/days/1/reroll', {'rerollsLeft': 3})
        self.assert_error(409, '/api/days/2/open', self.filters)
        first = self.call('/api/days/1/lock', {'rerollsLeft': preview['rerollsLeft']})
        self.assert_error(409, '/api/days/3/open', self.filters)
        self.assert_preview_only(self.call('/api/days/2/open', self.filters))
        self.assertEqual(self.call('/api/days/1/open', self.filters), first)

    def test_existing_later_preview_waits_for_earlier_plans(self):
        calendar = self.server.calendar
        activity_id = calendar.matching(self.filters)[0]['id']
        saved = {'filters': self.filters, 'seen': [activity_id], 'locked': False}
        calendar.store.write({'2': saved, '3': {**saved, 'locked': True}})
        self.assertNotIn('2', self.call('/api/days'))
        self.assertTrue(self.call('/api/days')['3']['locked'])
        self.assert_error(409, '/api/days/2/lock', {'rerollsLeft': 3})
        self.assert_error(409, '/api/days/2/reroll', {'rerollsLeft': 3})
        self.call('/api/days/1/open', self.filters)
        self.call('/api/days/1/lock', {'rerollsLeft': 3})
        self.assertEqual(self.call('/api/days')['2'], calendar.public(saved))

    def test_full_deck_does_not_repeat_when_alternatives_exist(self):
        filters = self.filters
        entries = []
        for day in range(1, 26):
            entries.append(self.call(f'/api/days/{day}/open', filters))
            self.call(f'/api/days/{day}/lock', {'rerollsLeft': 3})
        self.assertEqual(len({entry['preview']['hint'] for entry in entries}), 25)

    def test_two_hour_limit_includes_long_activities_and_preserves_other_limits(self):
        calendar = self.server.calendar
        filters = {'minutes': 120, 'budget': 'medium', 'energy': 'medium'}
        entry = self.call('/api/days/1/open', filters)
        self.assertEqual(entry['filters'], filters)
        short_ids = {a['id'] for a in calendar.matching({**filters, 'minutes': 60})}
        full_pool = calendar.matching(filters)
        long_pool = [a for a in full_pool if a['id'] not in short_ids]
        self.assertTrue(any(a['minutes'] == 120 and a['budget'] == 'medium' for a in long_pool))
        self.assertTrue(all(60 < a['minutes'] <= 120 for a in long_pool))
        self.assertTrue(all(a['budget'] == 'medium' and a['energy'] == 'medium' for a in full_pool))
        self.assertTrue(any(a['budget'] == 'high' and a['minutes'] == 120 for a in calendar.matching(
            {'minutes': 120, 'budget': 'high', 'energy': 'high'})))
        self.call('/api/days/1/lock', {'rerollsLeft': 3})
        self.assert_error(400, '/api/days/2/open', {**filters, 'minutes': 121})

    def test_matching_choices_on_preview_and_reroll_without_fallback(self):
        availability = self.call('/api/availability')
        self.assertEqual(sum(n for times in availability.values() for budgets in times.values()
                             for n in budgets.values()), 100)
        self.assertEqual(availability['30']['high']['high'], 0)
        self.assert_error(409, '/api/days/1/open', {'minutes': 30, 'budget': 'high', 'energy': 'high'})
        self.assertEqual(self.call('/api/days'), {})
        filters = {'minutes': 120, 'budget': 'high', 'energy': 'medium'}
        entry = self.call('/api/days/1/open', filters)
        for left in (3, 2, 1, 0):
            preview = entry['preview']
            self.assertTrue(60 < preview['minutes'] <= 120)
            self.assertEqual((preview['budget'], preview['energy']), ('high', 'medium'))
            if left:
                entry = self.call('/api/days/1/reroll', {'rerollsLeft': left})

    def test_legacy_mismatched_preview_returns_to_setup(self):
        calendar = self.server.calendar
        activity_id = calendar.matching(self.filters)[0]['id']
        filters = {'minutes': 120, 'budget': 'high', 'energy': 'medium'}
        saved = {'filters': filters, 'seen': [activity_id], 'locked': False}
        calendar.store.write({'1': saved, '2': {**saved, 'locked': True}})
        self.assertNotIn('1', self.call('/api/days'))
        self.assertEqual(self.call('/api/days')['2']['activity']['id'], activity_id)
        self.assert_error(409, '/api/days/1/lock', {'rerollsLeft': 3})
        self.assertEqual(self.call('/api/days/1/open', filters)['preview']['budget'], 'high')

    def test_activity_catalog(self):
        catalog = self.server.calendar.activities
        raw_deck = json.loads((ROOT / 'activities.json').read_text(encoding='utf-8'))
        self.assertEqual(len(raw_deck), 100)
        self.assertEqual(len(catalog), len(raw_deck), 'Every activity needs a unique ID')
        self.assertEqual(len({a['title'] for a in raw_deck}), len(raw_deck))
        self.assertEqual(len({a[role] for a in raw_deck for role in ('parent', 'child')}),
                         2 * len(raw_deck), 'Each secret mission should have its own tell')
        self.assertGreaterEqual(len(self.server.calendar.matching(self.filters)), 25)
        for activity in catalog.values():
            self.assertTrue(all(activity[k] for k in ('title', 'hint', 'description', 'child', 'parent')))
            self.assertIn(activity['energy'], LEVELS)
            self.assertIn(activity['budget'], BUDGETS)
            self.assertTrue(0 < activity['minutes'] <= 120)
            self.assertIsInstance(activity['supplies'], list)
            self.assertTrue(all(isinstance(item, str) and item for item in activity['supplies']))

    def test_catalog_route_sorts_the_full_deck_without_changing_progress(self):
        preview = self.call('/api/days/1/open', self.filters)
        activities = self.server.calendar.activities
        by_title = {a['title']: a for a in activities.values()}
        sort_keys = {'title': str.casefold, 'minutes': lambda t: by_title[t]['minutes'],
                     'energy': lambda t: LEVELS.index(by_title[t]['energy']),
                     'budget': lambda t: BUDGETS.index(by_title[t]['budget']),
                     'supplies': lambda t: bool(by_title[t]['supplies'])}

        def titles(path):
            with urlopen(self.base + path, timeout=3) as response:
                self.assertEqual(response.headers.get_content_type(), 'text/html')
                self.assertEqual(response.headers['X-Robots-Tag'], 'noindex')
                page = response.read().decode('utf-8')
            self.assertIn('Secret missions', page)
            return [unescape(title) for title in re.findall(r'<span class="catalog-title">(.*?)</span>', page)]

        alphabetic = sorted(by_title, key=str.casefold)
        self.assertEqual(titles('/test'), alphabetic)
        self.assertEqual(titles('/test/?sort=unknown&order=unknown'), alphabetic)
        for sort, key in sort_keys.items():
            for order in ('asc', 'desc'):
                with self.subTest(sort=sort, order=order):
                    self.assertEqual(titles(f'/test?sort={sort}&order={order}'),
                                     sorted(alphabetic, key=key, reverse=order == 'desc'))
        self.assertEqual(self.call('/api/days'), {'1': preview})