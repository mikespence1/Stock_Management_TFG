"""Interactive account setup and reset for a deployed server."""
import argparse
from getpass import getpass
import re
import sys

from sqlalchemy import delete, select

from .app import LoginSession, SessionLocal, Staff, password_hash


def read_password():
    while True:
        password = getpass('Password (at least 12 characters): ')
        if len(password) < 12 or not password.strip():
            print('Enter at least 12 characters.')
        elif password != getpass('Confirm password: '):
            print('Passwords did not match.')
        else:
            return password


def read_username():
    while True:
        username = input('Username or email: ').strip().lower()
        if re.fullmatch(r'[a-z0-9][a-z0-9._+@-]{1,119}', username):
            return username
        print('Use 2 to 120 characters: letters, numbers, dots, underscores, +, @, or hyphens.')


def manage_account(command):
    with SessionLocal() as db:
        if command == 'ensure' and db.scalar(select(Staff.id).where(Staff.role == 'admin').limit(1)):
            print('An administrator account already exists.')
            return 0
        if not sys.stdin.isatty():
            print('Run this command in an interactive terminal.', file=sys.stderr)
            return 1
        username = read_username()
        account = db.scalar(select(Staff).where(Staff.email == username))
        if command == 'reset':
            if account is None:
                print('No staff account matches that username.', file=sys.stderr)
                return 1
            account.password = password_hash(read_password())
            db.execute(delete(LoginSession).where(LoginSession.staff_id == account.id))
            db.commit()
            print('Password reset. Existing sessions for this account have been signed out.')
            return 0
        if account:
            print('This username is already in use.', file=sys.stderr)
            return 1
        display_name = input('Name displayed in the app: ').strip() or username
        db.add(Staff(email=username, name=display_name, role='admin', password=password_hash(read_password())))
        db.commit()
        print('Administrator account created.')
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['ensure', 'reset'], help='Create the first administrator, or reset an existing password.')
    try:
        return manage_account(parser.parse_args().command)
    except (EOFError, KeyboardInterrupt):
        print('\nAccount setup cancelled.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
