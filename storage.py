"""Progress stores shared by the local server and the hosted function."""
import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class StorageError(Exception):
    pass


class JsonStore:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / 'progress.json'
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

    def update(self, change):
        with self.lock:
            state = self.read()
            result, changed = change(state)
            if changed:
                self.write(state)
            return result


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ConfigurationError(ValueError):
    """A configuration failure with a message safe for server logs."""


class SupabaseStore:
    def __init__(self, url, key):
        url_error = 'SUPABASE_URL must be an HTTPS project origin.'
        try:
            origin = urlsplit(url)
        except ValueError:
            raise ConfigurationError(url_error) from None
        if (origin.scheme != 'https' or not origin.hostname or origin.username or origin.password
                or origin.path not in ('', '/') or origin.query or origin.fragment):
            raise ConfigurationError(url_error)
        if not key.startswith('sb_secret_'):
            raise ConfigurationError('SUPABASE_SECRET_KEY must start with sb_secret_.')
        self.url = url.rstrip('/') + '/rest/v1/advent_progress?id=eq.1'
        self.headers = {'apikey': key, 'Accept': 'application/json', 'Cache-Control': 'no-cache'}
        self.opener = build_opener(NoRedirect())

    def request(self, method, query='', body=None):
        headers = dict(self.headers)
        data = None
        if body is not None:
            headers.update({'Content-Type': 'application/json', 'Prefer': 'return=representation'})
            data = json.dumps(body).encode()
        try:
            with self.opener.open(Request(self.url + query, data=data, method=method, headers=headers), timeout=5) as response:
                return json.load(response)
        except (OSError, ValueError) as error:
            raise StorageError('Supabase progress request failed.') from error

    def row(self):
        rows = self.request('GET', '&select=state,revision')
        if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
                or not isinstance(rows[0].get('state'), dict) or type(rows[0].get('revision')) is not int):
            raise StorageError('Supabase progress row is missing or invalid. Check the schema.')
        return rows[0]

    def read(self):
        return self.row()['state']

    def update(self, change):
        # A conditional PATCH prevents stale snapshots from overwriting another device's progress.
        for _ in range(3):
            row = self.row()
            revision = row['revision']
            result, changed = change(row['state'])
            if not changed:
                return result
            updated = self.request('PATCH', f'&revision=eq.{revision}&select=revision',
                                   {'state': row['state'], 'revision': revision + 1})
            if updated == [{'revision': revision + 1}]:
                return result
            if updated != []:
                raise StorageError('Unexpected response while saving Supabase progress.')
        raise StorageError('Progress changed repeatedly while saving. Please try again.')