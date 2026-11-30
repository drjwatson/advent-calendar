"""Local Advent calendar server; no third-party dependencies."""
import json
import os
import random
import re
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
LEVELS = ('low', 'medium', 'high')
BUDGETS = ('free', *LEVELS)
TIME_FLOORS = {30: 0, 60: 30, 120: 60}
MAX_REROLLS = 3
LAST_DAY = 25
ASSETS = {'/': ('index.html', 'text/html'), '/style.css': ('style.css', 'text/css'),
          '/app.js': ('app.js', 'text/javascript'), '/icons.svg': ('icons.svg', 'image/svg+xml')}


class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


class Calendar:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / 'progress.json'
        self.activities = {a['id']: a for a in json.loads((ROOT / 'activities.json').read_text(encoding='utf-8'))}
        self.lock = threading.Lock()

    def read(self):
        try:
            return json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}

    def write(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent, delete=False) as file:
            temporary = Path(file.name)
            try:
                json.dump(state, file, indent=2)
                file.flush()
                os.fsync(file.fileno())
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def fits(activity, filters):
        minutes = filters['minutes']
        return (TIME_FLOORS[minutes] < activity['minutes'] <= minutes
                and activity['energy'] == filters['energy'] and activity['budget'] == filters['budget'])

    def matching(self, filters, excluded=()):
        return [a for a in self.activities.values()
                if a['id'] not in excluded and self.fits(a, filters)]

    def valid_entry(self, entry):
        return entry['locked'] or self.fits(self.activities[entry['seen'][-1]], entry['filters'])

    def availability(self):
        return {str(minutes): {budget: {energy: len(self.matching(
            {'minutes': minutes, 'budget': budget, 'energy': energy})) for energy in LEVELS}
            for budget in BUDGETS} for minutes in TIME_FLOORS}

    def public(self, entry):
        activity = self.activities[entry['seen'][-1]]
        result = {'preview': {key: activity[key] for key in ('hint', 'minutes', 'energy', 'budget')},
                  'locked': entry['locked'], 'filters': entry['filters'],
                  'rerollsLeft': MAX_REROLLS + 1 - len(entry['seen']),
                  'hasAlternatives': not entry['locked'] and bool(self.matching(entry['filters'], entry['seen']))}
        result['preview']['needsSupplies'] = bool(activity['supplies'])
        if entry['locked']:
            result['activity'] = activity
        return result

    def snapshot(self):
        with self.lock:
            state = self.read()
            next_day = self.next_day(state)
            return {day: self.public(entry) for day, entry in state.items()
                    if (entry['locked'] or int(day) == next_day) and self.valid_entry(entry)}

    @staticmethod
    def next_day(state):
        return next((day for day in range(1, LAST_DAY + 1)
                     if not state.get(str(day), {}).get('locked')), None)

    def act(self, day, action, body):
        with self.lock:
            state = self.read()
            entry = state.get(day)
            next_day = self.next_day(state)
            if not (entry and entry['locked']) and int(day) != next_day:
                raise Problem(409, f'Lock in December {next_day} before opening later doors.')
            if action == 'open':
                if entry and self.valid_entry(entry):
                    return self.public(entry)
                if (type(body.get('minutes')) is not int or body['minutes'] not in TIME_FLOORS
                        or body.get('energy') not in LEVELS or body.get('budget') not in BUDGETS):
                    raise Problem(400, 'Choose a time, budget, and energy limit first.')
                filters = {k: body[k] for k in ('minutes', 'energy', 'budget')}
                entry = {'filters': filters, 'seen': [], 'locked': False}
            elif not entry or not self.valid_entry(entry):
                raise Problem(409, 'Preview an activity for this door first.')
            elif action == 'reroll' and (entry['locked'] or len(entry['seen']) > MAX_REROLLS):
                raise Problem(409, 'This door cannot be rerolled.')
            # The remaining count identifies the current draw without revealing its activity ID.
            elif (type(body.get('rerollsLeft')) is not int
                  or body['rerollsLeft'] != MAX_REROLLS + 1 - len(entry['seen'])):
                raise Problem(409, 'The activity changed in another tab. Reopen the door to see it.')
            elif action == 'lock':
                entry['locked'] = True

            if action in ('open', 'reroll'):
                options = self.matching(entry['filters'], entry['seen'])
                if not options:
                    raise Problem(409, 'No activities match that combination.' if action == 'open'
                                  else 'No other activities match your choices.')
                used = {other['seen'][-1] for other in state.values()}
                unused = [a for a in options if a['id'] not in used]
                entry['seen'].append(random.choice(unused or options)['id'])
            state[day] = entry
            self.write(state)
            return self.public(entry)


class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, data, kind):
        self.send_response(status)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def respond(self, status, value):
        self.send_data(status, json.dumps(value).encode(), 'application/json')

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/api/days':
            try:
                self.respond(200, self.server.calendar.snapshot())
            except (OSError, ValueError, KeyError):
                self.log_error('Unable to read calendar progress')
                self.respond(500, {'error': 'Could not read your saved doors. Try again in a moment.'})
        elif path == '/api/availability':
            self.respond(200, self.server.calendar.availability())
        elif path in ASSETS:
            name, kind = ASSETS[path]
            self.send_data(200, (ROOT / 'static' / name).read_bytes(), kind)
        else:
            self.respond(404, {'error': 'Not found.'})

    def do_POST(self):
        match = re.fullmatch(r'/api/days/([1-9]|1[0-9]|2[0-5])/(open|reroll|lock)', self.path)
        if not match:
            self.respond(404, {'error': 'Not found.'})
            return
        try:
            if self.headers.get_content_type() != 'application/json':
                raise Problem(415, 'Send a JSON request.')
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 1024:
                    raise ValueError
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                raise Problem(400, 'Invalid request.') from None
            self.respond(200, self.server.calendar.act(*match.groups(), body))
        except Problem as error:
            self.respond(error.status, {'error': error.message})
        except (OSError, ValueError, KeyError):
            self.log_error('Unable to save calendar progress')
            self.respond(500, {'error': 'Could not save your door. Try again in a moment.'})


def make_server(host, port, data_dir):
    server = ThreadingHTTPServer((host, port), Handler)
    server.calendar = Calendar(data_dir)
    return server


if __name__ == '__main__':
    with make_server(os.environ.get('ADVENT_HOST', '127.0.0.1'), int(os.environ.get('PORT', '8080')),
                     os.environ.get('ADVENT_DATA_DIR', ROOT / 'data')) as server:
        print(f'Advent calendar listening on {server.server_address}', flush=True)
        server.serve_forever()