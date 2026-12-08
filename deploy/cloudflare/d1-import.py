"""Convert a private JSON snapshot of Render's app tables into a D1 import."""
import argparse
from datetime import UTC, datetime
from decimal import Decimal
import json
from pathlib import Path
import sqlite3

TABLE_ORDER = (
    'cases', 'documents', 'events', 'storage_cleanup', 'model_control',
    'model_jobs', 'case_messages', 'inference_allowance', 'review_snapshots', 'review_corrections',
)
JSON_COLUMNS = {'pages', 'result', 'response', 'payload', 'previous_suggestions'}
DATE_COLUMNS = {'created_at', 'updated_at', 'eligible_at', 'started_at', 'ended_at'}


def value_for(column, value):
    if value is None:
        return None
    if column in JSON_COLUMNS:
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False,
                          default=lambda number: float(number) if isinstance(number, Decimal) else str(number))
    if column in DATE_COLUMNS:
        return datetime.fromisoformat(value).astimezone(UTC).isoformat(timespec='microseconds')
    if isinstance(value, Decimal):
        return str(value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    args = parser.parse_args()
    data = json.loads(args.snapshot.read_text(), parse_float=Decimal)
    with sqlite3.connect(':memory:') as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript((Path(__file__).resolve().parents[2] / 'pilot/d1-schema.sql').read_text())
        statements = [
            'INSERT INTO workspace_conflict(id) SELECT 0 WHERE NOT EXISTS '
            '(SELECT 1 FROM workspace_version WHERE id = 1 AND version = 0);',
        ]
        for table in TABLE_ORDER:
            columns = [row[1] for row in db.execute(f'PRAGMA table_info({table})')]
            for entry in data[table]:
                if set(entry) != set(columns):
                    raise ValueError(f'Unexpected columns in {table}')
                quoted = [db.execute('SELECT quote(?)', (value_for(column, entry[column]),)).fetchone()[0]
                          for column in columns]
                statement = f'INSERT INTO {table} ({", ".join(columns)}) VALUES ({", ".join(quoted)});'
                db.execute(statement)
                statements.append(statement)
        statements.append('UPDATE workspace_version SET version = version + 1 WHERE id = 1;')
    print('\n'.join(statements))


if __name__ == '__main__':
    main()
