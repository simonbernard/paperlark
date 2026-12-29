"""Manage users: python -m paperlark.users create TENANT EMAIL | reset-password EMAIL"""

import argparse
import getpass

from psycopg.errors import UniqueViolation

from paperlark.accounts import NotFound, reset_password
from paperlark.auth import create_user
from paperlark.core.config import Settings
from paperlark.db.pool import create_pool


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m paperlark.users")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a user in an existing tenant")
    create.add_argument("tenant", help="tenant slug")
    create.add_argument("email", help="the email address the user signs in with")
    reset = commands.add_parser("reset-password", help="set a new password and sign the user out")
    reset.add_argument("email")
    args = parser.parse_args(argv)

    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Confirm password: "):
        parser.error("Passwords do not match")
    pool = create_pool(Settings.from_env())
    pool.open(wait=True, timeout=10)
    try:
        if args.command == "reset-password":
            try:
                reset_password(pool, args.email, password)
            except (NotFound, ValueError) as exc:
                parser.error(str(exc))
            return
        with pool.connection(timeout=5) as conn:
            tenant = conn.execute("SELECT id FROM tenants WHERE slug = %s", (args.tenant,)).fetchone()
        if tenant is None:
            parser.error("Tenant does not exist")
        try:
            user_id = create_user(pool, tenant["id"], args.email, password)
        except ValueError as exc:
            parser.error(str(exc))
        except UniqueViolation:
            parser.error("A user with this email already exists")
        print(user_id)
    finally:
        pool.close()


if __name__ == "__main__":
    main()
