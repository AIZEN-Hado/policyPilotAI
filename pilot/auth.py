"""Pilot accounts: opaque revocable sessions and bounded password hashing."""
import hashlib
import hmac
import re
import secrets

COOKIE = '__Host-policypilot-session'
SESSION_SECONDS = 8 * 60 * 60
HASH_ITERATIONS = 600_000


def password_hash(password):
    if not 16 <= len(password) <= 1024:
        raise ValueError('Use a password between 16 and 1024 characters')
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), HASH_ITERATIONS)
    return f'pbkdf2_sha256${HASH_ITERATIONS}${salt}${digest.hex()}'


def valid_hash(encoded):
    return isinstance(encoded, str) and re.fullmatch(
        r'pbkdf2_sha256\$600000\$[0-9a-f]{32}\$[0-9a-f]{64}', encoded) is not None


def verify_password(password, encoded):
    if not isinstance(password, str) or len(password) > 1024 or not valid_hash(encoded):
        return False
    _, iterations, salt, expected = encoded.split('$')
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(digest.hex(), expected)


def session_hash(token):
    if not isinstance(token, str) or re.fullmatch(r'[A-Za-z0-9_-]{43}', token) is None:
        return None
    return hashlib.sha256(token.encode()).hexdigest()


USERNAME = re.compile(r'[a-z0-9._-]{3,80}')
# Valid format, matches no password: unknown usernames cost the same hashing work.
UNKNOWN_HASH = f'pbkdf2_sha256${HASH_ITERATIONS}${"0" * 32}${"0" * 64}'


def fingerprint(credential_hash):
    return hashlib.sha256(credential_hash.encode()).hexdigest()


def current_user(token, connect, expected_user, credential_hash):
    digest = session_hash(token)
    if digest is None:
        return None
    with connect() as conn:
        row = conn.execute(
            'SELECT s.username,s.credential_hash AS fingerprint,u.password_hash FROM pilot_sessions s '
            'LEFT JOIN pilot_users u ON u.username=s.username WHERE s.token_hash=%s AND s.expires_at>now()',
            (digest,)).fetchone()
    if not row:
        return None
    # A changed password (env hash or stored hash) revokes that account's sessions.
    current = credential_hash if row['username'] == expected_user else row['password_hash']
    return row['username'] if current and hmac.compare_digest(row['fingerprint'], fingerprint(current)) else None


def signup(username, password, connect, expected_user):
    if not isinstance(username, str) or USERNAME.fullmatch(username) is None:
        raise ValueError('Use 3-80 lowercase letters, digits, dots, dashes or underscores for the username')
    encoded = password_hash(password)
    with connect() as conn:
        if username == expected_user or conn.execute(
                'SELECT username FROM pilot_users WHERE username=%s', (username,)).fetchone():
            raise ValueError('That username is taken')
        conn.execute('INSERT INTO pilot_users(username,password_hash,attempts,window_started) '
                     'VALUES(%s,%s,0,now())', (username, encoded))
        return replace_recovery_code(conn, username)


def replace_recovery_code(conn, username):
    code = secrets.token_urlsafe(24)
    conn.execute('INSERT INTO pilot_recovery_codes(username,code_hash) VALUES(%s,%s) '
                 'ON CONFLICT(username) DO UPDATE SET code_hash=excluded.code_hash',
                 (username, fingerprint(code)))
    return code


def issue_recovery_code(username, password, connect):
    with connect() as conn:
        user = conn.execute(
            "SELECT password_hash,attempts,window_started <= now()-interval '15 minutes' AS expired "
            'FROM pilot_users WHERE username=%s FOR UPDATE', (username,),
        ).fetchone()
        if not user:
            return None, 'invalid'
        if not user['expired'] and user['attempts'] >= 5:
            return None, 'throttled'
        if not verify_password(password, user['password_hash']):
            if user['expired']:
                conn.execute('UPDATE pilot_users SET attempts=1,window_started=now() WHERE username=%s', (username,))
            else:
                conn.execute('UPDATE pilot_users SET attempts=attempts+1 WHERE username=%s', (username,))
            return None, 'invalid'
        conn.execute('UPDATE pilot_users SET attempts=0,window_started=now() WHERE username=%s', (username,))
        return replace_recovery_code(conn, username), None


def recover_password(username, password, code, connect):
    if not isinstance(code, str) or re.fullmatch(r'[A-Za-z0-9_-]{32}', code) is None:
        return None
    with connect() as conn:
        account = conn.execute('SELECT username FROM pilot_users WHERE username=%s FOR UPDATE', (username,)).fetchone()
        if not account:
            return None
        recovery = conn.execute('SELECT code_hash FROM pilot_recovery_codes WHERE username=%s', (username,)).fetchone()
        if not recovery or not hmac.compare_digest(recovery['code_hash'], fingerprint(code)):
            return None
        conn.execute('UPDATE pilot_users SET password_hash=%s,attempts=0,window_started=now() WHERE username=%s',
                     (password_hash(password), username))
        conn.execute('DELETE FROM pilot_sessions WHERE username=%s', (username,))
        return replace_recovery_code(conn, username)


def login(username, password, connect, expected_user, credential_hash):
    # One durable bucket per account; do not trust forwarded IP headers for limits.
    # The configured reviewer keeps the original guard row; signed-up users keep
    # theirs on pilot_users. A row lock serializes attempts across processes.
    # After five failures, wait until the 15-minute window ends.
    reviewer = hmac.compare_digest(username.encode(), expected_user.encode())
    table, column, key = ('pilot_login_guard', 'id', 1) if reviewer else ('pilot_users', 'username', username)
    with connect() as conn:
        guard = conn.execute(
            f'SELECT *,window_started <= now()-interval \'15 minutes\' AS expired '
            f'FROM {table} WHERE {column}=%s FOR UPDATE', (key,)).fetchone()
        if not guard:
            if reviewer:
                raise RuntimeError('Authentication migration missing')
            verify_password(password, UNKNOWN_HASH)
            return None, 'invalid'
        if guard['expired']:
            conn.execute(f'UPDATE {table} SET attempts=0,window_started=now() WHERE {column}=%s', (key,))
        elif guard['attempts'] >= 5:
            return None, 'throttled'
        stored = credential_hash if reviewer else guard['password_hash']
        if not verify_password(password, stored):
            conn.execute(f'UPDATE {table} SET attempts=attempts+1 WHERE {column}=%s', (key,))
            return None, 'invalid'
        conn.execute(f'UPDATE {table} SET attempts=0,window_started=now() WHERE {column}=%s', (key,))
        conn.execute('DELETE FROM pilot_sessions WHERE expires_at<=now() OR (username=%s AND credential_hash<>%s)',
                     (username, fingerprint(stored)))
        # Bound concurrent sessions per account.
        conn.execute('DELETE FROM pilot_sessions WHERE token_hash IN (SELECT token_hash FROM pilot_sessions '
                     'WHERE username=%s ORDER BY expires_at DESC OFFSET 19)', (username,))
        token = secrets.token_urlsafe(32)
        conn.execute('INSERT INTO pilot_sessions(token_hash,username,credential_hash,expires_at) '
                     "VALUES(%s,%s,%s,now()+interval '8 hours')",
                     (session_hash(token), username, fingerprint(stored)))
    return token, None


def logout(token, connect):
    digest = session_hash(token)
    if digest is not None:
        with connect() as conn:
            conn.execute('DELETE FROM pilot_sessions WHERE token_hash=%s', (digest,))
