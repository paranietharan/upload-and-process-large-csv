import psycopg
from psycopg.rows import dict_row
from app.core.config import get_settings


def connect():
    dsn = get_settings().database_url.replace('postgresql+psycopg://', 'postgresql://', 1)
    return psycopg.connect(dsn, autocommit=True, row_factory=dict_row, connect_timeout=10)
