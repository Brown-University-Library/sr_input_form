"""Coordinate account writes and look up the existing contributor records."""

import re
from functools import lru_cache
from typing import List, Optional

from django.conf import settings
from django.db import connection
from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import URL, make_url

from disa_app import settings_app
from disa_app.lib.ra_identity import AccountProblem

@lru_cache(maxsize=1)
def legacy_engine(database_url):
    """
    Opens a pool for contributor lookups without printing directory fields in SQL logs.
    Called by: contributor_ids(), insert_contributor()
    """
    return create_engine(database_url, hide_parameters=True)


def shared_table() -> Optional[str]:
    """
    Qualifies the existing contributor table only for an explicitly verified shared MySQL connection.
    Called by: contributor_ids(), insert_contributor(), create_account()
    """
    if not settings.RA_SHARED_MYSQL:
        return None
    url = make_url(settings_app.DB_URL)
    if not isinstance(url, URL):
        raise AccountProblem('Ask a developer to verify the contributor database URL.')
    name = url.database
    if (
        connection.vendor != 'mysql'
        or not url.drivername.startswith('mysql')
        or not name
        or not re.fullmatch(r'[a-zA-Z0-9_]+', name)
        or url.host != connection.settings_dict['HOST']
        or int(url.port or 3306) != int(connection.settings_dict.get('PORT') or 3306)
    ):
        raise AccountProblem('Ask a developer to verify the shared database settings.')
    return f'`{name}`.`1_users`'


def contributor_ids(
    *, email: Optional[str] = None, contributor_id: Optional[int] = None, ordinary_only: bool = False
) -> List[int]:
    """
    Reads at most two matching IDs so duplicate or missing records can be distinguished.
    Called by: inspect_account(), editor_contributor()
    """
    condition = 'LOWER(TRIM(email)) = ' if email is not None else 'id = '
    role_check = " AND (role IS NULL OR LOWER(TRIM(role)) IN ('', 'user'))" if ordinary_only else ''
    value = email.strip().lower() if email is not None else contributor_id
    table = shared_table()
    if table:
        with connection.cursor() as cursor:
            cursor.execute(f'SELECT id, email FROM {table} WHERE {condition}%s{role_check} LIMIT 2', [value])
            rows = cursor.fetchall()
    else:
        with legacy_engine(settings_app.DB_URL).connect() as conn:
            rows = conn.execute(
                text(f'SELECT id, email FROM `1_users` WHERE {condition}:value{role_check} LIMIT 2'), value=value
            ).fetchall()
    if email is not None and any(row[1].strip().lower() != value for row in rows):
        raise AccountProblem('A similar contributor email needs review. Ask a developer to verify the records.')
    return [int(row[0]) for row in rows]
