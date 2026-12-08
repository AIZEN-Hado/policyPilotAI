from contextlib import contextmanager
import psycopg
from psycopg.rows import dict_row
from .config import DATABASE_BACKEND, DATABASE_URL

@contextmanager
def connect():
    if DATABASE_BACKEND == 'd1':
        from .d1 import connect as connect_d1
        with connect_d1() as conn:
            yield conn
        return
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=10) as conn:
        yield conn
