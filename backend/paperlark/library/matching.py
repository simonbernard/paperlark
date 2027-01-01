"""Matching documents with the user's folders: one model call sees every folder.

The document pipeline (step 7) and the library job both use `load_input`,
`ask`, and `apply`, so every match follows the same rules:

- A document from the inbox goes into the folder that clearly fits, the
  deepest, and the one the model names first if folders in several branches
  do; otherwise into the root. Paperlark places nothing else.
- Folders that might fit become suggestions, shown for open documents.
  Photos are never matched.
- If nothing clearly fits, the model may propose a new folder.
- Never a folder the user moved the document out of.
- An answer is stored only if the document's content and the folder knowledge
  are still those it was computed for; otherwise the document stays stale and
  the library job matches it again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any, Literal
from uuid import UUID

from psycopg import Connection
from pydantic import BaseModel, ConfigDict, Field

from paperlark.core.config import Settings
from paperlark.core.languages import LANGUAGE_NAMES
from paperlark.core.models import ModelClient
from paperlark.library import changes, documents, knowledge, suggestions
from paperlark.library.documents import Library
from paperlark.library.folders import all_folders, related, valid_path, valid_segment
from paperlark.library.knowledge import Knowledge

Row = dict[str, Any]
PROMPT = Template((Path(__file__).parent / "prompts" / "folders.md").read_text(encoding="utf-8"))
MAX_TEXT_CHARACTERS = 4000
MAX_SUGGESTIONS = 5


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
    analysis_id: UUID
    library: Library
    knowledge: Knowledge
    language: str
    # Only a document in the inbox is placed; any other gets suggestions at most.
    inbox: bool
    # Where the document is now, if in a folder; Paperlark does not move it, but
    # suggests nothing in that branch.
    current: UUID | None
    rejected: frozenset[UUID]
    summary: str
    # New folders proposed for other open documents, so one topic gets one name.
    proposed: tuple[str, ...] = ()
    dismissed: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Choice:
    # The folder an inbox document goes into, with why.
    filed: tuple[UUID, str] | None = None
    suggested: dict[UUID, str] = field(default_factory=dict)
    # (path, reason) of a folder that does not exist yet.
    new_folder: tuple[str, str] | None = None


def summarize(connection: Connection[Row], document: documents.Document) -> str:
    """The document's name and its current analysis: attributes, tags, and text."""
    attributes = connection.execute(
        "SELECT key, value FROM analysis_attributes WHERE analysis_id = %s ORDER BY key",
        (document.analysis_id,),
    ).fetchall()
    tags = connection.execute(
        "SELECT tag FROM analysis_tags WHERE analysis_id = %s ORDER BY tag", (document.analysis_id,),
    ).fetchall()
    pages = connection.execute(
        "SELECT text, description FROM analysis_pages WHERE analysis_id = %s ORDER BY page",
        (document.analysis_id,),
    ).fetchall()
    text = "\n\n".join(
        "\n".join(part for part in (page["text"].strip(), page["description"] or "") if part)
        for page in pages
    ).strip() or "(no readable text)"
    if len(text) > MAX_TEXT_CHARACTERS:
        text = text[:MAX_TEXT_CHARACTERS] + "\n[... text truncated]"
    lines = [
        f"File name: {document.filename}",
        *(f"{row['key']}: {row['value']}" for row in attributes),
        "Tags: " + (", ".join(row["tag"] for row in tags) or "(none)"),
        "",
        text,
    ]
    return "\n".join(lines)


def load_input(
    connection: Connection[Row], document_id: UUID, folder_knowledge: Knowledge | None = None,
) -> MatchInput:
    """What a match of the document needs; pass `folder_knowledge` to match many with one load."""
    document = documents.get(connection, document_id)
    if document.analysis_id is None:
        raise ValueError("A document is matched once its analysis is done")
    settings = connection.execute("SELECT language FROM settings").fetchone()
    return MatchInput(
        document_id=document_id,
        analysis_id=document.analysis_id,
        library=document.library,
        knowledge=folder_knowledge or knowledge.load(connection),
        language=settings["language"] if settings else "de",
        inbox=document.inbox,
        current=document.folder_id,
        rejected=frozenset(documents.rejected_folders(connection, document_id)),
        summary=summarize(connection, document),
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
    """Turn the model's answer into one folder and suggestions by one set of rules."""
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
    if answer.new_folder is not None and not clear and input.current is None:
        new_folder = proposed_folder(input, answer.new_folder, by_path)
        if isinstance(new_folder, UUID):
            possible.setdefault(new_folder, " ".join(answer.new_folder.reason.split()))
            new_folder = None
    # Rejected folders are left out before choosing the deepest, so a rejected
    # subfolder does not hide its clearly fitting parent. Of several branches, the
    # one the model named first wins; dicts keep the answer's order.
    allowed = {
        folder_id: reason for folder_id, reason in clear.items() if folder_id not in input.rejected
    }
    deepest_clear = deepest(allowed, set(), paths)
    filed = next(iter(deepest_clear.items()), None) if input.inbox else None
    placed = {item for item in (input.current, filed[0] if filed else None) if item is not None}
    candidates = {
        folder_id: reason for folder_id, reason in {**possible, **deepest_clear}.items()
        if folder_id not in input.rejected and folder_id not in placed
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

    A document in the inbox goes into the chosen folder, or the root; the
    suggestions are replaced; the fingerprints the match saw are stored. An
    unusable answer only takes the document out of the inbox.
    """
    changes.lock(connection)
    document = documents.get(connection, input.document_id)
    current = knowledge.load(connection)
    if (
        document.analysis_id != input.analysis_id or document.library != input.library
        or current.fingerprint != input.knowledge.fingerprint
    ):
        return result(connection, document.id, outdated=True)
    placed = False
    if choice is not None:
        suggestions.replace(connection, document.id, choice.suggested, choice.new_folder)
    if document.inbox:
        if choice is not None and choice.filed is not None:
            folder_id, reason = choice.filed
            documents.place(connection, document.id, folder_id, "paperlark", reason)
            placed = True
        else:
            documents.leave_inbox(connection, document.id)
    documents.stamp_match(
        connection, document.id, input.knowledge.definitions, input.knowledge.fingerprint,
    )
    return result(connection, document.id, placed=placed)


def result(
    connection: Connection[Row], document_id: UUID, *, placed: bool = False, outdated: bool = False,
) -> dict[str, Any]:
    """Where the document is and what is suggested, after a match that placed it or not."""
    document = documents.get(connection, document_id)
    visible = suggestions.visible(connection, [document_id]).get(document_id, [])
    return {
        "folder": folder_path(connection, document.folder_id),
        "suggested": [item["path"] for item in visible if not item["new"]],
        "new_folder": next((item["path"] for item in visible if item["new"]), None),
        "placed": placed,
        "outdated": outdated,
    }


def folder_path(connection: Connection[Row], folder_id: UUID | None) -> str | None:
    paths = {folder.id: folder.path for folder in all_folders(connection)}
    return paths.get(folder_id) if folder_id is not None else None
