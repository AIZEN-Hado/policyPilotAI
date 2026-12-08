import json
from pathlib import Path
import sqlite3
import unittest
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb

from pilot import auth
from pilot.d1 import ConcurrentWrite, D1Connection


SCHEMA = Path(__file__).resolve().parents[1] / 'd1-schema.sql'


class D1Tests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA.read_text())
        self.client = httpx.Client(base_url='http://test', transport=httpx.MockTransport(self.request))
        self.addCleanup(self.client.close)

    def request(self, request):
        version, = self.db.execute('SELECT version FROM workspace_version').fetchone()
        data = json.loads(request.content)
        action = request.url.path.rsplit('/', 1)[-1]
        if action == 'version':
            return httpx.Response(200, json={'version': version})
        if action == 'query':
            return httpx.Response(200, json={'rows': [dict(row) for row in self.db.execute(data['sql'], data['params'])]})
        if data['version'] != version:
            return httpx.Response(409)
        with self.db:
            for item in data['statements']:
                self.db.execute(item['sql'], item['params'])
            self.db.execute('UPDATE workspace_version SET version = version + 1')
        return httpx.Response(200, json={'ok': True})

    def test_database_adapter_round_trips_document_state(self):
        cid = uuid4()
        conn = D1Connection(self.client)
        conn.execute(
            "INSERT INTO cases(id,title,description,result,updated_at) VALUES(%s,%s,%s,%s,now())",
            (cid, 'Synthetic case', 'Source document test', Jsonb({'summary': 'Review ready'})),
        )
        conn.finish()
        loaded = D1Connection(self.client).execute('SELECT * FROM cases WHERE id=%s FOR UPDATE', (cid,)).fetchone()
        self.assertEqual(loaded['id'], str(cid))
        self.assertEqual(loaded['updated_at'], conn.now)
        self.assertEqual(loaded['result'], {'summary': 'Review ready'})

    def test_stale_writes_and_read_snapshots_are_rejected(self):
        stale, current = D1Connection(self.client), D1Connection(self.client)
        read = D1Connection(self.client)
        for connection in (stale, current):
            connection.execute("UPDATE pilot_login_guard SET attempts=attempts+1 WHERE id=1")
        current.finish()
        with self.assertRaises(ConcurrentWrite):
            stale.finish()
        with self.assertRaises(ConcurrentWrite):
            read.finish()
        self.assertEqual(self.db.execute('SELECT attempts FROM pilot_login_guard').fetchone()[0], 1)

    def test_session_sql_preserves_expiry_and_the_session_limit(self):
        conn = D1Connection(self.client)
        conn.execute("INSERT INTO pilot_sessions VALUES(%s,%s,%s,now()+interval '8 hours')",
                     (auth.session_hash('a' * 43), 'reviewer', 'digest'))
        conn.execute('DELETE FROM pilot_sessions WHERE token_hash IN '
                     '(SELECT token_hash FROM pilot_sessions ORDER BY expires_at DESC OFFSET 19)')
        conn.finish()
        conn = D1Connection(self.client)
        self.assertIsNotNone(conn.execute("SELECT 1 FROM pilot_sessions WHERE expires_at>now()").fetchone())
        self.assertIn(conn.execute(
            "SELECT window_started <= now()-interval '15 minutes' AS expired FROM pilot_login_guard"
        ).fetchone()['expired'], (0, 1))
