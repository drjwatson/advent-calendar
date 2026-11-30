"""Advent calendar for local Docker or a hosted WSGI runtime."""
import base64
import hmac
import json
import logging
import os
import random
import re
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from storage import JsonStore, StorageError, SupabaseStore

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
    def __init__(self, data_dir, *, store=None):
        self.store = JsonStore(data_dir) if store is None else store
        self.activities = {a['id']: a for a in json.loads((ROOT / 'activities.json').read_text(encoding='utf-8'))}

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
        state = self.store.read()
        next_day = self.next_day(state)
        return {day: self.public(entry) for day, entry in state.items()
                if (entry['locked'] or int(day) == next_day) and self.valid_entry(entry)}

    @staticmethod
    def next_day(state):
        return next((day for day in range(1, LAST_DAY + 1)
                     if not state.get(str(day), {}).get('locked')), None)

    def act(self, day, action, body):
        def change(state):
            entry = state.get(day)
            next_day = self.next_day(state)
            if not (entry and entry['locked']) and int(day) != next_day:
                raise Problem(409, f'Lock in December {next_day} before opening later doors.')
            if action == 'open':
                if entry and self.valid_entry(entry):
                    return self.public(entry), False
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
            return self.public(entry), True

        return self.store.update(change)


def response(status, data, kind='application/json', extra=()):
    if not isinstance(data, bytes):
        data = json.dumps(data).encode()
    return status, [('Content-Type', kind + '; charset=utf-8'), ('Content-Length', str(len(data))),
                    ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'),
                    ('Content-Security-Policy', "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
                    *extra], data


def dispatch(calendar, method, path, content_type, content_length, stream):
    try:
        if method in ('GET', 'HEAD'):
            if path == '/api/days':
                return response(200, calendar.snapshot())
            if path == '/api/availability':
                return response(200, calendar.availability())
            if path in ASSETS:
                name, kind = ASSETS[path]
                return response(200, (ROOT / 'static' / name).read_bytes(), kind)
        elif method == 'POST':
            match = re.fullmatch(r'/api/days/([1-9]|1[0-9]|2[0-5])/(open|reroll|lock)', path)
            if match:
                if content_type.split(';', 1)[0].strip().lower() != 'application/json':
                    raise Problem(415, 'Send a JSON request.')
                try:
                    size = int(content_length or '0')
                    if not 0 < size <= 1024:
                        raise ValueError
                    body = json.loads(stream.read(size))
                    if not isinstance(body, dict):
                        raise ValueError
                except ValueError:
                    raise Problem(400, 'Invalid request.') from None
                return response(200, calendar.act(*match.groups(), body))
        raise Problem(404, 'Not found.')
    except Problem as error:
        return response(error.status, {'error': error.message})
    except StorageError:
        logging.warning('Supabase progress request unsuccessful; check connectivity and configuration.')
        return response(503, {'error': 'Calendar storage is temporarily unavailable. Please try again.'})
    except (OSError, ValueError, KeyError):
        logging.warning('Unable to read or save calendar data.')
        return response(500, {'error': 'Could not load or save the calendar. Please try again.'})


def configured_calendar(data_dir, *, hosted=False):
    mode = os.environ.get('ADVENT_STORAGE', 'json')
    if hosted and mode != 'supabase':
        raise ValueError('Hosted mode requires ADVENT_STORAGE=supabase.')
    if mode == 'json':
        return Calendar(data_dir)
    if mode == 'supabase':
        return Calendar(data_dir, store=SupabaseStore(os.environ.get('SUPABASE_URL', ''),
                                                       os.environ.get('SUPABASE_SECRET_KEY', '')))
    raise ValueError('ADVENT_STORAGE must be json or supabase.')


def configured_password(*, required=False):
    password = os.environ.get('ADVENT_PASSWORD', '')
    if (required or password) and (len(password) < 20 or not password.isascii()):
        raise ValueError('ADVENT_PASSWORD must contain at least 20 ASCII characters.')
    return password.encode('ascii')


def authorized_request(calendar, password, authorization, *request):
    if password:
        scheme, _, token = authorization.partition(' ')
        try:
            credentials = base64.b64decode(token, validate=True) if scheme.lower() == 'basic' else b''
        except ValueError:
            credentials = b''
        if not hmac.compare_digest(credentials, b'family:' + password):
            return response(401, {'error': 'Sign in to the family calendar.'},
                            extra=(('WWW-Authenticate', 'Basic realm="Family Advent Calendar", charset="UTF-8"'),))
    return dispatch(calendar, *request)


@lru_cache(maxsize=1)
def hosted_config():
    return configured_calendar(None, hosted=True), configured_password(required=True)


def app(environ, start_response):
    """Vercel WSGI entry point; refuses to run without cloud storage and a password."""
    method = environ['REQUEST_METHOD']
    try:
        calendar, password = hosted_config()
    except (OSError, ValueError):
        logging.warning('Hosted Advent configuration is missing or invalid.')
        status, headers, data = response(503, {'error': 'Calendar hosting is not configured.'})
    else:
        status, headers, data = authorized_request(
            calendar, password, environ.get('HTTP_AUTHORIZATION', ''), method, environ.get('PATH_INFO', '/'),
            environ.get('CONTENT_TYPE', ''), environ.get('CONTENT_LENGTH', ''), environ['wsgi.input'])
    start_response(f'{status} {HTTPStatus(status).phrase}', headers)
    return [data if method != 'HEAD' else b'']


class Handler(BaseHTTPRequestHandler):
    def handle_calendar(self):
        status, headers, data = authorized_request(
            self.server.calendar, self.server.password, self.headers.get('Authorization', ''),
            self.command, urlsplit(self.path).path, self.headers.get('Content-Type', ''),
            self.headers.get('Content-Length', ''), self.rfile)
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    do_GET = do_HEAD = do_POST = handle_calendar


def make_server(host, port, data_dir, *, calendar=None, password=b''):
    server = ThreadingHTTPServer((host, port), Handler)
    server.calendar = Calendar(data_dir) if calendar is None else calendar
    server.password = password
    return server


if __name__ == '__main__':
    data_dir = os.environ.get('ADVENT_DATA_DIR', ROOT / 'data')
    calendar = configured_calendar(data_dir)
    password = configured_password(required=isinstance(calendar.store, SupabaseStore))
    with make_server(os.environ.get('ADVENT_HOST', '127.0.0.1'), int(os.environ.get('PORT', '8080')),
                     data_dir, calendar=calendar, password=password) as server:
        print(f'Advent calendar listening on {server.server_address}', flush=True)
        server.serve_forever()