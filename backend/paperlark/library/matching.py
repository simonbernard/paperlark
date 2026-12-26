"""Matching documents with the user's folders: one model call sees every folder.

The document pipeline (step 8) and the library job both use `load_input`,
`ask`, and `apply`, so every match follows the same rules:

- Folders that clearly fit become automatic memberships, the deepest per
  branch; folders that might fit become suggestions. Only the documents
  library is filed automatically; an image in the media library only gets
  suggestions.
- If nothing clearly fits, the model may propose a new folder.
- The user's manual and rejected memberships are never changed.
- An answer is stored only if the document's content and the folder knowledge
  are still those it was computed for; otherwise the document stays stale and
  the library job matches it again.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any, Literal
from uuid import UUID

from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field

from paperlark.core.config import Settings
from paperlark.core.languages import LANGUAGE_NAMES
from paperlark.library import changes, documents, knowledge, suggestions
from paperlark.library.folders import all_folders, related, valid_path, valid_segment
from paperlark.library.knowledge import Knowledge
from paperlark.pipeline.models import ModelClient
from paperlark.pipeline.types import Library, StaleRun

Row = dict[str, Any]
Fence = Callable[[Connection[Row]], bool]
PROMPT = Template((Path(__file__).parent / "prompts" / "folders.md").read_text(encoding="utf-8"))
MATCHER_VERSION = 3
MAX_TEXT_CHARACTERS = 4000
MAX_SUGGESTIONS = 5
logger = logging.getLogger(__name__)


class FolderChoice(BaseModel):
    # The reason comes before the verdict: the model decides after arguing.
    model_config = ConfigDict(extra="forbid")
    path: str = Field(max_length=1000)
    reason: str = Field(max_length=300)
    # "no" lets the model reject a folder it considered; such entries are ignored.
    fit: Literal["clear", "possible", "no"]


class NewFolder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=255)
    parent_path: str | None = Field(default=None, max_length=1000)
    reason: str = Field(max_length=300)


class MatchAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    folders: list[FolderChoice] = Field(max_length=200)
    new_folder: NewFolder | None = None


@dataclass(frozen=True)
class MatchInput:
    document_id: UUID
    content_id: UUID
    library: Library
    knowledge: Knowledge
    language: str
    manual: frozenset[UUID]
    rejected: frozenset[UUID]
    summary: str
    # New folders proposed for other open documents, so one topic gets one name.
    proposed: tuple[str, ...] = ()
    dismissed: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Choice:
    filed: dict[UUID, str] = field(default_factory=dict)
    suggested: dict[UUID, str] = field(default_factory=dict)
    # (path, reason) of a folder that does not exist yet.
    new_folder: tuple[str, str] | None = None


def summarize(connection: Connection[Row], document_id: UUID) -> str:
    document = connection.execute(
        """
        SELECT d.filename, c.id AS content_id, c.kind, p.name AS partner
        FROM documents AS d JOIN contents AS c ON c.id = d.content_id
        LEFT JOIN partners AS p ON p.id = c.partner_id
        WHERE d.id = %s
        """,
        (document_id,),
    ).fetchone()
    assert document is not None
    attributes = connection.execute(
        "SELECT key, value FROM content_attributes WHERE content_id = %s ORDER BY key",
        (document["content_id"],),
    ).fetchall()
    tags = connection.execute(
        "SELECT tag FROM content_tags WHERE content_id = %s ORDER BY tag", (document["content_id"],),
    ).fetchall()
    pages = connection.execute(
        "SELECT text, description FROM content_pages WHERE content_id = %s ORDER BY page",
        (document["content_id"],),
    ).fetchall()
    text = "\n\n".join(
        "\n".join(part for part in (page["text"].strip(), page["description"] or "") if part)
        for page in pages
    ).strip() or "(no readable text)"
    if len(text) > MAX_TEXT_CHARACTERS:
        text = text[:MAX_TEXT_CHARACTERS] + "\n[... text truncated]"
    lines = [
        f"File name: {document['filename']}",
        f"Kind: {document['kind'] or 'document'}",
        f"Partner: {document['partner'] or '(none)'}",
        *(f"{row['key']}: {row['value']}" for row in attributes),
        "Tags: " + (", ".join(row["tag"] for row in tags) or "(none)"),
        "",
        text,
    ]
    return "\n".join(lines)


def load_input(connection: Connection[Row], document_id: UUID) -> MatchInput:
    document = documents.get(connection, document_id)
    settings = connection.execute("SELECT language FROM settings").fetchone()
    own = connection.execute(
        "SELECT folder_id, kind FROM memberships WHERE document_id = %s AND NOT trashed",
        (document_id,),
    ).fetchall()
    return MatchInput(
        document_id=document_id,
        content_id=document.content_id,
        library=document.library,
        knowledge=knowledge.load(connection),
        language=settings["language"] if settings else "de",
        manual=frozenset(row["folder_id"] for row in own if row["kind"] == "manual"),
        rejected=frozenset(row["folder_id"] for row in own if row["kind"] == "rejected"),
        summary=summarize(connection, document_id),
        proposed=tuple(suggestions.proposed_paths(connection, exclude=document_id)),
        dismissed=frozenset(suggestions.dismissed_paths(connection)),
    )


def render_prompt(input: MatchInput) -> str:
    return PROMPT.substitute(
        language_name=LANGUAGE_NAMES.get(input.language, "English"),
        folders=input.knowledge.render() or "(no folders yet)",
        proposed="\n".join(f"- {path}" for path in input.proposed) or "(none)",
        document=input.summary,
    )


def deepest(candidates: dict[UUID, str], placed: set[UUID], paths: dict[UUID, str]) -> dict[UUID, str]:
    """Keep each candidate unless a candidate or placed folder lies inside it."""
    others = set(candidates) | placed
    return {
        folder_id: reason for folder_id, reason in candidates.items()
        if not any(
            other != folder_id and paths[other].startswith(paths[folder_id] + "/")
            for other in others
        )
    }


def choose(input: MatchInput, answer: MatchAnswer) -> Choice:
    """Turn the model's answer into memberships and suggestions by one set of rules."""
    by_path = {folder.path.lower(): folder.id for folder in input.knowledge.folders}
    paths = {folder.id: folder.path.lower() for folder in input.knowledge.folders}

    def known(fit: str) -> dict[UUID, str]:
        found: dict[UUID, str] = {}
        for choice in answer.folders:
            folder_id = by_path.get(choice.path.strip().strip("\"'`").strip("/").lower())
            if choice.fit == fit and folder_id is not None:
                found.setdefault(folder_id, " ".join(choice.reason.split()))
        return found

    clear = known("clear")
    possible = {key: value for key, value in known("possible").items() if key not in clear}
    new_folder = None
    if answer.new_folder is not None and not clear and not input.manual:
        new_folder = proposed_folder(input, answer.new_folder, by_path)
        if isinstance(new_folder, UUID):
            possible.setdefault(new_folder, " ".join(answer.new_folder.reason.split()))
            new_folder = None
    if input.library == "photos":
        # The media library is never filed automatically; clear matches are suggestions.
        possible = {**clear, **possible}
        clear = {}
    # The user's folders are left out before choosing the deepest, so a rejected
    # subfolder does not hide its clearly fitting parent.
    allowed = {
        folder_id: reason for folder_id, reason in clear.items()
        if folder_id not in input.rejected and folder_id not in input.manual
    }
    filed = deepest(allowed, set(input.manual), paths)
    placed = set(input.manual) | set(filed)
    candidates = {
        folder_id: reason for folder_id, reason in possible.items()
        if folder_id not in input.rejected
        and not any(related(paths[folder_id], paths[other]) for other in placed)
    }
    suggested = dict(list(deepest(candidates, set(), paths).items())[:MAX_SUGGESTIONS])
    return Choice(filed, suggested, new_folder)


def proposed_folder(
    input: MatchInput, proposal: NewFolder, by_path: dict[str, UUID],
) -> tuple[str, str] | UUID | None:
    """A valid new path with its reason; an existing folder's ID if the path exists."""
    name = " ".join(proposal.name.split())
    parent = (proposal.parent_path or "").strip().strip("/")
    if not valid_segment(name) or (parent and parent.lower() not in by_path):
        return None
    path = f"{parent}/{name}" if parent else name
    if path.lower() in by_path:
        return by_path[path.lower()]
    if not valid_path(path) or path.lower() in input.dismissed:
        return None
    return path, " ".join(proposal.reason.split())


def ask(models: ModelClient, settings: Settings, input: MatchInput) -> Choice:
    answer = models.generate_json(settings.text_model, render_prompt(input), MatchAnswer)
    return choose(input, answer)


def apply(connection: Connection[Row], input: MatchInput, choice: Choice | None) -> dict[str, Any]:
    """Store a match if it is still current; `None` means the answer was unusable.

    Automatic memberships become the filed folders, never touching the user's;
    the suggestions are replaced; the fingerprints the match saw are stored.
    An unusable answer only takes the document out of the inbox.
    """
    changes.lock(connection)
    document = documents.get(connection, input.document_id)
    current = knowledge.load(connection)
    if (
        document.content_id != input.content_id or document.library != input.library
        or current.fingerprint != input.knowledge.fingerprint
    ):
        return {**result(connection, document.id), "outdated": True}
    added = removed = 0
    if choice is not None:
        automatic = {
            row["folder_id"] for row in connection.execute(
                """
                SELECT folder_id FROM memberships
                WHERE document_id = %s AND kind = 'automatic' AND NOT trashed
                """,
                (document.id,),
            ).fetchall()
        }
        added = sum(
            documents.add_membership(connection, document.id, folder_id, "automatic", reason)
            for folder_id, reason in choice.filed.items() if folder_id not in automatic
        )
        removed = sum(
            documents.remove_automatic(connection, document.id, folder_id)
            for folder_id in automatic - set(choice.filed)
        )
        suggestions.replace(connection, document.id, choice.suggested, choice.new_folder)
    documents.leave_inbox(connection, document.id)
    documents.settle(connection, document.id)
    documents.stamp_match(
        connection, document.id, input.knowledge.definitions, input.knowledge.fingerprint,
    )
    return {**result(connection, document.id), "added": added, "removed": removed}


def result(connection: Connection[Row], document_id: UUID) -> dict[str, Any]:
    paths = {folder.id: folder.path for folder in all_folders(connection)}
    folder_ids = documents.active_folder_ids(connection, document_id)
    visible = suggestions.visible(connection, [document_id]).get(document_id, [])
    return {
        "folders": sorted(paths[folder_id] for folder_id in folder_ids if folder_id in paths),
        "suggested": [item["path"] for item in visible if not item["new"]],
        "new_folder": next((item["path"] for item in visible if item["new"]), None),
        "added": 0,
        "removed": 0,
        "outdated": False,
        "matcher_version": MATCHER_VERSION,
    }


def match_document(
    pool: ConnectionPool, models: ModelClient, settings: Settings, document_id: UUID,
    fence: Fence | None = None,
) -> dict[str, Any]:
    """Match one document outside the document pipeline; an unusable answer is stored as such."""
    with pool.connection(timeout=5) as connection:
        input = load_input(connection, document_id)
    try:
        choice: Choice | None = ask(models, settings, input)
    except ValueError:
        logger.warning("Could not match document %s with folders", document_id)
        choice = None
    with pool.connection(timeout=5) as connection, connection.transaction():
        # Lock order: library lock, then the job's fence.
        changes.lock(connection)
        if fence is not None and not fence(connection):
            raise StaleRun("The claim on this work was lost; the result is discarded")
        return apply(connection, input, choice)
