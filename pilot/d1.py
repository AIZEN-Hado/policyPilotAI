"""Execute pilot database operations through the private Cloudflare binding."""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import re
from threading import RLock
from uuid import UUID

import httpx
from psycopg.types.json import Jsonb


ORIGIN = 'http://policy-pilot.internal'
_lock = RLock()
_json_columns = {'pages', 'result', 'response', 'payload', 'previous_suggestions'}
_time_columns = {'created_at', 'updated_at', 'eligible_at', 'window_started', 'expires_at',
                 'started_at', 'ended_at'}
_interval = re.compile(r"now\(\)([+-])interval '(\d+) (hours?|minutes?)'")
_row_lock = re.compile(r' FOR UPDATE(?: SKIP LOCKED)?\b')


class ConcurrentWrite(RuntimeError):
    pass


def timestamp(value):
    return value.astimezone(UTC).isoformat(timespec='microseconds')


def encode(value):
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return timestamp(value)
    if isinstance(value, Jsonb):
        return json.dumps(value.obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return value


def decode(row):
    for name, value in row.items():
        if value is not None:
            if name in _json_columns:
                row[name] = json.loads(value)
            elif name in _time_columns:
                row[name] = datetime.fromisoformat(value)
    return row


class Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class D1Connection:
    def __init__(self, client):
        self.client = client
        self.now = datetime.now(UTC)
        self.pending = []
        self.version = self.request('version')['version']

    def request(self, action, **payload):
        response = self.client.post(f'/database/{action}', json=payload)
        if response.status_code == 409:
            raise ConcurrentWrite('Database changed before the operation completed.')
        response.raise_for_status()
        return response.json()

    def execute(self, statement, parameters=()):
        if statement == 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY':
            return
        statement = _row_lock.sub('', statement).replace('%s', '?')
        statement = statement.replace('ORDER BY expires_at DESC OFFSET 19', 'ORDER BY expires_at DESC LIMIT -1 OFFSET 19')

        def replace_interval(match):
            sign, n, unit = match.groups()
            duration = timedelta(**{unit.rstrip('s') + 's': int(n)})
            return "'" + timestamp(self.now + duration if sign == '+' else self.now - duration) + "'"

        statement = _interval.sub(replace_interval, statement).replace('now()', "'" + timestamp(self.now) + "'")
        params = [encode(value) for value in parameters]
        if statement.startswith('SELECT '):
            if self.pending:
                raise RuntimeError('Reads must precede writes in a D1 operation.')
            result = self.request('query', sql=statement, params=params)
            return Result([decode(row) for row in result['rows']])
        self.pending.append({'sql': statement, 'params': params})

    def finish(self):
        if self.pending:
            self.request('apply', version=self.version, statements=self.pending)
        elif self.request('version')['version'] != self.version:
            raise ConcurrentWrite('Database changed before the operation completed.')


@contextmanager
def connect():
    # Keep operations that touch R2 serialized within this process. The D1
    # revision check also guards every commit against a competing container.
    with _lock, httpx.Client(base_url=ORIGIN, trust_env=False, timeout=30) as client:
        conn = D1Connection(client)
        yield conn
        conn.finish()
