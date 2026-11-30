"""Coordinate account writes and look up the existing contributor records."""

import re
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from django.conf import settings
from django.db import connection
from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import URL, make_url

from disa_app import settings_app
from disa_app.lib.ra_identity import AccountProblem, Person
from disa_app.models import UserProfile

BUSY = 'Another account update is in progress. Please try again.'


@contextmanager
def account_lock():
    """
    Holds one lock across all commits for this installation, including separate database writes.
    Called by: ra_workflow password and Shibboleth operations
    """
    if connection.vendor == 'mysql':
        with connection.cursor() as cursor:
            cursor.execute("SELECT GET_LOCK('stolen_relations_ra_accounts', 5)")
            if cursor.fetchone()[0] != 1:
                raise AccountProblem(BUSY)
            try:
                yield
            finally:
                cursor.execute("SELECT RELEASE_LOCK('stolen_relations_ra_accounts')")
    elif connection.vendor == 'sqlite':
        name = str(connection.settings_dict['NAME'])
        if name == ':memory:' or name.startswith('file:memory'):
            path = Path(tempfile.gettempdir()) / 'stolen-relations-test-ra.lock'
        else:
            path = Path(name).resolve().with_suffix('.ra.lock')
        ## A separate file lets this lock span commits in both application databases.
        with closing(sqlite3.connect(str(path), timeout=0)) as lock:
            try:
                lock.execute('BEGIN EXCLUSIVE')
            except sqlite3.OperationalError as exc:
                if 'locked' in str(exc).lower():
                    raise AccountProblem(BUSY) from None
                raise
            yield
    else:
        raise AccountProblem('Ask a developer to configure account creation for this database.')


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


def verify_new_id(value) -> int:
    """
    Rejects an allocated ID already claimed by a profile or earlier edit before committing the contributor.
    Called by: insert_contributor()
    """
    candidate = int(value)
    with legacy_engine(settings_app.DB_URL).connect() as conn:
        earlier_edit = conn.execute(
            text('SELECT 1 FROM `5_reference_edits` WHERE user_id = :candidate LIMIT 1'), candidate=candidate
        ).scalar()
    if earlier_edit or UserProfile.objects.filter(old_db_id=candidate).exists():
        raise AccountProblem(
            'The newly allocated contributor ID already appears in a profile or edit. Ask a developer to review it.'
        )
    return candidate


def insert_contributor(person: Person) -> int:
    """
    Inserts only the full name, email and creation time and returns the ID allocated by this insert.
    Called by: create_account()
    """
    fields = '(name, email, created)'
    values = {
        'name': f'{person.first_name} {person.last_name}',
        'email': person.email,
        'created': datetime.now(timezone.utc).replace(tzinfo=None),
    }
    table = shared_table()
    if table:
        with connection.cursor() as cursor:
            cursor.execute(f'INSERT INTO {table} {fields} VALUES (%s, %s, %s)', list(values.values()))
            return verify_new_id(cursor.lastrowid)
    with legacy_engine(settings_app.DB_URL).begin() as conn:
        result = conn.execute(text(f'INSERT INTO `1_users` {fields} VALUES (:name, :email, :created)'), values)
        return verify_new_id(result.lastrowid)
