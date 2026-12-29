"""A search request from query to results: interpret, embed, execute.

The planner and the embedding call run between two short database connections,
never inside one. If either model call fails, search goes on without it and
says so in `notices`: rules instead of the model's reading, no meaning without
the embedding.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from paperlark.core.config import Settings
from paperlark.core.embeddings import query_vector
from paperlark.core.models import ModelClient
from paperlark.db.tenancy import TenantPool
from paperlark.search import execute, planner, rules, vocabulary
from paperlark.search.conditions import Scope
from paperlark.search.plan import InLibrary, SearchPlan

logger = logging.getLogger(__name__)

Mode = Literal["auto", "rules", "plan"]
MODEL_ERRORS = (OSError, ValueError)


@dataclass(frozen=True)
class Query:
    # Ignored in mode "plan", which runs `plan` as given, such as after the user removed a filter.
    text: str
    scope: Scope
    # "auto" asks the model when the rules cannot read the query; "rules" never does, and the
    # response says whether the model would read the query (`refine`), so a client can show
    # these results at once and ask again with "auto".
    mode: Mode = "auto"
    plan: SearchPlan | None = None
    limit: int = 20
    offset: int = 0


def interpret(
    pool: TenantPool, models: ModelClient, settings: Settings, query: Query, today: date,
) -> tuple[SearchPlan, str, list[str], list[str]]:
    """The plan, who read it (client, rules, or model), dropped conditions, and notices."""
    if query.mode == "plan":
        if query.plan is None:
            raise ValueError("Mode plan needs a plan")
        return query.plan, "client", [], []
    parsed = rules.parse(query.text)
    if query.mode == "rules" or not parsed.needs_model():
        return parsed.plan(), "rules", [], []
    with pool.connection(timeout=5) as connection:
        words = vocabulary.load(connection, query.scope.library)
    try:
        reading = planner.interpret(models, settings.search_model, parsed.natural, words, today)
    except MODEL_ERRORS as exc:
        logger.warning("Search planner failed (%s); using the rules", type(exc).__name__)
        return parsed.plan(), "rules", [], ["planner_failed"]
    return planner.combine(parsed, reading), "model", reading.dropped, []


def within_scope(plan: SearchPlan, scope: Scope) -> SearchPlan:
    """A request that names its library searches only there; library conditions are left out silently."""
    if scope.library is None:
        return plan
    return plan.model_copy(update={
        "filters": [item for item in plan.filters if not isinstance(item, InLibrary)],
        "suggested": [item for item in plan.suggested if not isinstance(item, InLibrary)],
    })


def search(
    pool: TenantPool, models: ModelClient, settings: Settings, query: Query, today: date | None = None,
) -> dict[str, Any]:
    plan, interpreted_by, dropped, notices = interpret(
        pool, models, settings, query, today or date.today(),
    )
    plan = within_scope(plan, query.scope)
    vector = None
    if plan.semantic.strip():
        try:
            vector = query_vector(models, settings, plan.semantic)
        except MODEL_ERRORS as exc:
            logger.warning("Search embedding failed (%s); searching without meaning", type(exc).__name__)
            notices.append("embedding_failed")
    with pool.connection(timeout=5) as connection:
        page = execute.run(
            connection, plan, query.scope, vector, settings.embedding_model, query.limit, query.offset,
        )
    following = query.offset + query.limit
    return {
        "plan": plan.model_dump(mode="json"),
        "interpreted_by": interpreted_by,
        "refine": query.mode == "rules" and rules.parse(query.text).needs_model(),
        "dropped": dropped,
        "notices": notices,
        # The plan's suggestions that would narrow these results, with the results each keeps.
        "suggestions": [
            {"filter": item.model_dump(mode="json"), "count": found} for item, found in page.narrowing
        ],
        "results": page.results,
        "total": page.total,
        "next_offset": following if following < page.total else None,
    }
