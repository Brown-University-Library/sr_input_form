"""
Preview or delete one research assistant's login on a development database.
"""

import socket
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection
from sqlalchemy.engine.url import URL, make_url
from sqlalchemy.exc import SQLAlchemyError

from disa_app import settings_app
from disa_app.lib.demo_account_deletion import delete_account, inspect_account
from disa_app.lib.ra_identity import AccountProblem
from run_tests import is_production_hostname


def database_label(engine, name, host, port) -> str:
    """
    Shows which file or server will be used without including database passwords.
    Called by: Command.handle()
    """
    if 'sqlite' in engine:
        if name == ':memory:' or str(name).startswith('file:'):
            return str(name)
        return f'SQLite file {Path(name).resolve()}'
    return f'{engine} at {host or "localhost"}:{port or 3306}/{name}'


class Command(BaseCommand):
    help = 'Preview removal of one development RA login. Use --delete to confirm interactively.'

    def add_arguments(self, parser):
        """
        Accepts one exact Django username and the requested deletion options.
        Called by: Django's BaseCommand.create_parser()
        """
        parser.add_argument('username', help='Exact Django username of the password or Shibboleth account.')
        parser.add_argument('--delete', action='store_true', help='Ask for confirmation, then remove the account.')

    def handle(self, *args, **options):
        """
        Shows both databases and the proposed changes before asking for confirmation.
        Called by: Django's BaseCommand.execute()
        """
        if is_production_hostname(socket.gethostname()):
            raise CommandError('This development command is disabled on production hosts.')
        db = connection.settings_dict
        legacy = make_url(settings_app.DB_URL)
        if not isinstance(legacy, URL) or not legacy.database:
            raise CommandError('Check the historical database URL before previewing an account.')
        self.stdout.write('Django accounts database: ' + database_label(db['ENGINE'], db['NAME'], db['HOST'], db['PORT']))
        self.stdout.write(
            'Historical records database: ' + database_label(legacy.drivername, legacy.database, legacy.host, legacy.port)
        )
        if options['delete'] and not settings.RA_DEMO_DELETE_ENABLED:
            raise CommandError('Deletion is disabled. Verify both development databases before enabling it in the dev .env.')
        try:
            account = inspect_account(options['username'])
            self.stdout.write(f'Username: {account.username} | Email: {account.email}')
            self.stdout.write(
                f'Django user: {account.user_id} | Profile: {account.profile_id} | Contributor: {account.contributor_id}'
            )
            self.stdout.write(f'Recorded edits: {account.edit_count}')
            self.stdout.write(
                'Remove this login, its profile, sessions, group and permission assignments, and Django admin log entries.'
            )
            if account.contributor_removed:
                self.stdout.write('The contributor step already finished. Resume removal of the Django account.')
            elif account.edit_count:
                self.stdout.write(
                    'Keep the DISA contributor entry, including its email and all edits. '
                    'Adding this person again with the same email can reconnect the new login to those edits.'
                )
            else:
                self.stdout.write('Remove the contributor, who has no recorded edits.')
            if not options['delete']:
                self.stdout.write('Preview only. No account or record was changed.')
                return
            try:
                answer = input(
                    f'Type the exact username {account.username!r} to delete it from these development databases: '
                )
            except (EOFError, KeyboardInterrupt):
                raise CommandError('Cancelled before deletion.') from None
            if answer != account.username:
                raise CommandError('Confirmation did not match. Cancelled before deletion.')
            delete_account(account)
        except AccountProblem as exc:
            raise CommandError(str(exc)) from None
        except (DatabaseError, SQLAlchemyError):
            raise CommandError(
                'Database operation failed. Check both connections and run the preview again. '
                'If the preview shows an unfinished deletion, run the command again to resume.'
            ) from None
        self.stdout.write(
            self.style.SUCCESS('Deleted the development account. Its original email is available for onboarding.')
        )
