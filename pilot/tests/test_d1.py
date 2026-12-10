import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb

from pilot import auth
from pilot.d1 import ConcurrentWrite, D1Connection


SCHEMA = Path(__file__).resolve().parents[1] / 'd1-schema.sql'


class D1Database:
    def setUp(self):
        # The API runs handlers in worker threads.
        self.db = sqlite3.connect(':memory:', check_same_thread=False)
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

    def connect(self):
        from contextlib import contextmanager

        @contextmanager
        def connect():
            conn = D1Connection(self.client)
            yield conn
            conn.finish()
        return connect()


class D1Tests(D1Database, unittest.TestCase):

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

    def test_signup_login_and_per_account_lockout(self):
        reviewer_hash = auth.password_hash('reviewer-password-synthetic')
        auth.signup('alice', 'alice-password-synthetic', self.connect, 'reviewer')
        for taken in ('alice', 'reviewer'):
            with self.assertRaisesRegex(ValueError, 'taken'):
                auth.signup(taken, 'another-password-synthetic', self.connect, 'reviewer')
        with self.assertRaises(ValueError):
            auth.signup('Bad Name', 'another-password-synthetic', self.connect, 'reviewer')
        with self.assertRaises(ValueError):
            auth.signup('bob', 'short', self.connect, 'reviewer')
        login = lambda user, password: auth.login(user, password, self.connect, 'reviewer', reviewer_hash)
        alice, error = login('alice', 'alice-password-synthetic')
        self.assertIsNone(error)
        self.assertEqual(auth.current_user(alice, self.connect, 'reviewer', reviewer_hash), 'alice')
        self.assertEqual(login('nobody', 'alice-password-synthetic'), (None, 'invalid'))
        # Locking out one account must not block another.
        for _ in range(5):
            self.assertEqual(login('alice', 'wrong-password-synthetic'), (None, 'invalid'))
        self.assertEqual(login('alice', 'alice-password-synthetic'), (None, 'throttled'))
        reviewer, error = login('reviewer', 'reviewer-password-synthetic')
        self.assertIsNone(error)
        self.assertEqual(auth.current_user(reviewer, self.connect, 'reviewer', reviewer_hash), 'reviewer')
        # The reviewer signing in keeps other accounts' sessions.
        self.assertEqual(auth.current_user(alice, self.connect, 'reviewer', reviewer_hash), 'alice')
        self.assertIsNone(auth.current_user(reviewer, self.connect, 'reviewer', auth.password_hash('rotated-password-synthetic')))


@unittest.skipUnless(importlib.util.find_spec('fastapi'), 'Requires API dependencies')
class CaseOwnershipTests(D1Database, unittest.TestCase):
    """Two accounts through the real routes, D1 adapter and schema."""

    def setUp(self):
        super().setUp()
        self.db.execute('PRAGMA foreign_keys=ON')  # D1 enforces foreign keys
        env = patch.dict(os.environ, {'DATABASE_URL': 'postgresql://unused', 'PROXY_TOKEN': 't' * 64,
                                      'APP_ORIGIN': 'https://pilot.example.invalid'})
        env.start()
        self.addCleanup(env.stop)
        from fastapi.testclient import TestClient
        from pilot import api
        for patcher in (patch.multiple(api.config, AUTH_MODE='session', PILOT_USER='reviewer',
                                       PILOT_PASSWORD_HASH=auth.password_hash('reviewer-password-synthetic')),
                        patch.object(api, 'connect', self.connect), patch.object(api, 'cleanup_tick')):
            patcher.start()
            self.addCleanup(patcher.stop)
        auth.signup('alice', 'alice-password-synthetic', self.connect, 'reviewer')
        self.clients = {}
        for user in ('alice', 'reviewer'):
            client = TestClient(api.app, base_url=api.config.APP_ORIGIN, headers={'Origin': api.config.APP_ORIGIN})
            self.addCleanup(client.close)
            self.assertEqual(client.post('/api/auth/login', json={
                'username': user, 'password': f'{user}-password-synthetic'}).status_code, 200)
            self.clients[user] = client

    def test_each_account_sees_and_opens_only_its_own_cases(self):
        alice, reviewer = self.clients['alice'], self.clients['reviewer']
        legacy = str(uuid4())  # created before accounts existed: no owner row
        with self.db:
            self.db.execute("INSERT INTO cases(id,title,description,updated_at) VALUES(?,?,?,?)",
                            (legacy, 'Legacy case', 'Created before accounts', '2026-01-01T00:00:00.000000+00:00'))
        cid = alice.post('/api/cases', json={'title': 'Alice case', 'description': 'Synthetic description long enough'}).json()['id']
        self.assertEqual([c['id'] for c in alice.get('/api/cases').json()], [cid])
        self.assertEqual([c['id'] for c in reviewer.get('/api/cases').json()], [legacy])
        self.assertEqual(alice.get(f'/api/cases/{cid}').status_code, 200)
        self.assertEqual(reviewer.get(f'/api/cases/{legacy}').status_code, 200)
        # Other spellings FastAPI would parse as the same UUID are gated too.
        for path in (cid, cid.upper(), cid.replace('-', ''), '{' + cid + '}', f'urn:uuid:{cid}',
                     f'{cid}/documents/{uuid4()}', f'{cid}/tools', f'{cid}/report'):
            self.assertEqual(reviewer.get(f'/api/cases/{path}').status_code, 404, path)
        self.assertEqual(reviewer.delete(f'/api/cases/{cid}').status_code, 404)
        self.assertEqual(alice.get(f'/api/cases/{legacy}').status_code, 404)
        self.assertEqual(alice.delete(f'/api/cases/{cid}').status_code, 204)
        self.assertIsNone(self.db.execute('SELECT 1 FROM case_owners').fetchone())

    def test_recovery_code_rotates_and_password_reset_revokes_sessions(self):
        alice, reviewer = self.clients['alice'], self.clients['reviewer']
        self.assertEqual(reviewer.post('/api/auth/recovery-code', json={'password':'reviewer-password-synthetic'}).status_code,403)
        self.assertEqual(alice.post('/api/auth/recovery-code', json={'password':'wrong-password'}).status_code,422)
        password = {'password':'alice-password-synthetic'}
        old = alice.post('/api/auth/recovery-code', json=password).json()['recovery_code']
        active = alice.post('/api/auth/recovery-code', json=password).json()['recovery_code']
        self.assertNotEqual(old, active)
        session = alice.cookies.get(auth.COOKIE)
        change = {'username':'alice', 'password':'alice-new-password-synthetic', 'recovery_code':old}
        self.assertEqual(alice.post('/api/auth/reset-password', json=change).status_code,400)
        change['recovery_code'] = active
        updated = alice.post('/api/auth/reset-password', json=change)
        self.assertEqual(updated.status_code,200)
        replacement = updated.json()['recovery_code']
        stored = self.db.execute('SELECT code_hash FROM pilot_recovery_codes WHERE username=?', ('alice',)).fetchone()
        self.assertEqual(stored['code_hash'], auth.fingerprint(replacement))
        self.assertIsNone(self.db.execute('SELECT 1 FROM pilot_sessions WHERE token_hash=?',(auth.session_hash(session),)).fetchone())
        self.assertEqual(alice.post('/api/auth/reset-password', json=change).status_code,400)
        self.assertEqual(alice.post('/api/auth/login', json={'username':'alice', **password}).status_code,401)
        self.assertEqual(alice.post('/api/auth/login', json={'username':'alice', 'password':change['password']}).status_code,200)
        self.assertEqual(reviewer.get('/api/auth/me').status_code,200)

    def test_case_queue_counts_only_acknowledgements_of_current_revision(self):
        alice, reviewer = self.clients['alice'], self.clients['reviewer']
        cid = alice.post('/api/cases', json={'title':'Queue status', 'description':'A synthetic case to review in the queue'}).json()['id']
        with self.db:
            self.db.execute("UPDATE cases SET state='ready',result='{\"review_fields\":{}}' WHERE id=?", (cid,))
        case_path = f'/api/cases/{cid}'
        revision = alice.get(case_path).json()['review_revision']
        self.assertFalse(alice.get('/api/cases').json()[0]['review_acknowledged'])
        self.assertEqual(alice.post(case_path+'/review', json={'review_revision':revision}).status_code,200)
        self.assertTrue(alice.get('/api/cases').json()[0]['review_acknowledged'])
        self.assertEqual(reviewer.get('/api/cases').json(),[])
        with self.db:
            self.db.execute("UPDATE cases SET updated_at='2028-01-01T00:00:00+00:00' WHERE id=?", (cid,))
        self.assertFalse(alice.get('/api/cases').json()[0]['review_acknowledged'])
