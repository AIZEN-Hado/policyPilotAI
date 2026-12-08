"""Back up a PolicyPilot database or restore its archive to a fresh database."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import tempfile

import psycopg
from psycopg.conninfo import conninfo_to_dict


@contextmanager
def pg_service(url):
    settings = conninfo_to_dict(url)
    if any('\n' in value or '\r' in value for value in settings.values()):
        raise SystemExit('PostgreSQL connection settings must be single-line.')
    with tempfile.NamedTemporaryFile(mode='w', prefix='policypilot-pg-') as service:
        service.write('[policypilot_migration]\n')
        for key, value in settings.items():
            service.write(f'{key}={value}\n')
        service.flush()
        env = {key: value for key, value in os.environ.items() if not key.startswith('PG')}
        env['PGSERVICEFILE'] = service.name
        env['PGCONNECT_TIMEOUT'] = '10'
        yield env


def backup(source, archive):
    if archive.exists():
        raise SystemExit('Choose an unused archive path.')
    with tempfile.NamedTemporaryFile(dir=archive.parent, prefix='.policypilot-backup-') as output:
        with pg_service(source) as env:
            subprocess.run(
                ['pg_dump', '--dbname=service=policypilot_migration', '--schema=public',
                 '--format=custom', '--exclude-table-data=public.pilot_sessions'],
                env=env, stdout=output, check=True,
            )
        output.flush()
        os.fsync(output.fileno())
        os.link(output.name, archive)
    print(f'Backup saved to {archive}')


def restore(target, archive):
    with psycopg.connect(target, connect_timeout=10) as connection:
        if connection.execute("""
            SELECT EXISTS (
                SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
            )
        """).fetchone()[0]:
            raise SystemExit('The destination public schema must be empty.')
    # Managed PostgreSQL databases already have a public schema. Keep its
    # ownership and settings, and restore only the PolicyPilot objects inside it.
    entries = subprocess.check_output(['pg_restore', '--list', str(archive)], text=True)
    public_schema_entry = re.compile(r'^\d+;\s+\d+\s+\d+\s+(?:SCHEMA - public|COMMENT - SCHEMA public)\s')
    with tempfile.NamedTemporaryFile(mode='w', prefix='policypilot-restore-') as selection, pg_service(target) as env:
        for line in entries.splitlines():
            if not public_schema_entry.match(line):
                selection.write(line + '\n')
        selection.flush()
        subprocess.run(
            ['pg_restore', '--dbname=service=policypilot_migration', '--no-owner',
             '--no-privileges', '--single-transaction', '--exit-on-error',
             '--use-list', selection.name, str(archive)],
            env=env, check=True,
        )
    with psycopg.connect(target, connect_timeout=10) as connection:
        cases, documents = connection.execute(
            'SELECT (SELECT count(*) FROM public.cases), (SELECT count(*) FROM public.documents)'
        ).fetchone()
    print(f'Restored {cases} case(s) and {documents} document record(s).')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('backup', 'restore'))
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    variable = ('POLICYPILOT_SOURCE_DATABASE_URL' if args.operation == 'backup'
                else 'POLICYPILOT_TARGET_DATABASE_URL')
    if not (url := os.environ.get(variable)):
        parser.error(f'Set {variable} through your secret store.')
    if args.operation == 'backup':
        backup(url, args.archive.resolve())
    else:
        restore(url, args.archive.resolve())


if __name__ == '__main__':
    main()
