"""Embed documents again after a change of the embedding model.

    python -m paperlark.embeddings refresh [--tenant SLUG]

Vectors of different models cannot be compared, and search uses only chunks of
the configured EMBEDDING_MODEL; documents embedded with another model are found
by words alone until this runs. It repeats the last pipeline step for every
current analysis whose embeddings come from another model, tenant by tenant,
and can be interrupted and started again.
"""

from __future__ import annotations

import argparse
import sys
from uuid import UUID

from paperlark.core.config import Settings
from paperlark.core.models import OllamaClient
from paperlark.db import tenancy
from paperlark.db.pool import create_pool
from paperlark.db.tenancy import TenantPool
from paperlark.pipeline.runner import Runner
from paperlark.pipeline.types import StepError

STEP = "create_embeddings"


def outdated(pool: TenantPool, model: str) -> list[UUID]:
    """Runs whose analysis is a document's current one and was embedded with another model."""
    with pool.connection(timeout=5) as connection:
        rows = connection.execute(
            """
            SELECT a.id FROM analyses AS a
            JOIN documents AS d ON d.analysis_id = a.id
            WHERE a.embedding_model IS DISTINCT FROM %s
            ORDER BY a.created_at
            """,
            (model,),
        ).fetchall()
    return [row["id"] for row in rows]


def refresh(pool: TenantPool, settings: Settings, runner: Runner) -> tuple[int, int]:
    """(embedded, failed) runs of the tenant."""
    embedded = failed = 0
    for run_id in outdated(pool, settings.embedding_model):
        try:
            runner.run(run_id, STEP)
            embedded += 1
        except StepError as exc:
            failed += 1
            print(f"  {run_id}: {exc}", file=sys.stderr)
    return embedded, failed


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m paperlark.embeddings")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("refresh", help="embed documents embedded with another model again")
    command.add_argument("--tenant", help="only this tenant's slug")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    raw = create_pool(settings)
    raw.open(wait=True, timeout=10)
    models = OllamaClient(settings.model_url)
    try:
        tenants = [t for t in tenancy.all_tenants(raw) if args.tenant in (None, t["slug"])]
        if args.tenant and not tenants:
            parser.error(f"No tenant {args.tenant}")
        for tenant in tenants:
            pool = TenantPool(raw, tenant["id"])
            embedded, failed = refresh(pool, settings, Runner(pool, settings, models))
            print(f"{tenant['slug']}: {embedded} embedded with {settings.embedding_model}, {failed} failed")
    finally:
        raw.close()


if __name__ == "__main__":
    main()
