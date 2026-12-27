"""Manage tenants: python -m paperlark.tenants create SLUG [--name NAME] | list"""

from __future__ import annotations

import argparse

from paperlark.core.config import Settings
from paperlark.db import tenancy
from paperlark.db.pool import create_pool


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m paperlark.tenants")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a tenant unless it exists; prints its ID")
    create.add_argument("slug", help="lowercase letters, digits, and hyphens")
    create.add_argument("--name", help="display name; defaults to the slug")
    commands.add_parser("list", help="list all tenants")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    pool = create_pool(settings)
    pool.open(wait=True, timeout=10)
    try:
        if args.command == "create":
            try:
                print(tenancy.ensure(pool, args.slug, settings.data_dir, args.name))
            except ValueError as exc:
                parser.error(str(exc))
        else:
            for tenant in tenancy.all_tenants(pool):
                print(f"{tenant['id']}  {tenant['slug']}  {tenant['name']}")
    finally:
        pool.close()


if __name__ == "__main__":
    main()
