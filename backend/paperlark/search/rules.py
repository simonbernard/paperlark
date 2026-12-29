"""What a query says without a model: exact phrases and identifiers.

- `"exact phrase"` must occur, also when the model reads the rest;
- tokens with digits such as invoice numbers must occur exactly, except dates
  and amounts followed by a currency.

Everything else, dates included, is read by the model; a query with at most
one other word and no date needs none and ranks by full text and meaning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from paperlark.search.plan import SearchPlan

MAX_EXACT = 5
# Straight and typographic quotes, as keyboards and autocorrect type them.
QUOTES = "\"“”„«»"
QUOTED = re.compile(f"[{QUOTES}]([^{QUOTES}]*)[{QUOTES}]")
IDENTIFIER = re.compile(r"[\w./-]*\d[\w./-]*")
# Years, ISO dates, and day.month.year; the model reads them as a date, never as text to find.
DATE = re.compile(
    r"(?:19|20)\d{2}(?:-\d{1,2}(?:-\d{1,2})?)?|\d{1,2}[./]\d{1,2}[./](?:\d{2}|\d{4})|\d{1,2}[./](?:19|20)\d{2}"
)
CURRENCIES = {"€", "eur", "euro", "$", "usd", "chf", "£"}


@dataclass
class Parsed:
    exact: list[str] = field(default_factory=list)
    # The query without exact phrases: what the model interprets.
    natural: str = ""
    # `natural` without identifiers: what ranks if the model does not run.
    words: str = ""
    dated: bool = False

    def plan(self) -> SearchPlan:
        """The plan without a model."""
        return SearchPlan(exact=self.exact[:MAX_EXACT], text=self.words, semantic=self.words)

    def needs_model(self) -> bool:
        """Natural language or a date: two or more words besides identifiers, or any date."""
        return self.dated or len(self.words.split()) >= 2


def parse(query: str) -> Parsed:
    parsed = Parsed()

    def take_quoted(match: re.Match[str]) -> str:
        if phrase := " ".join(match.group(1).split()):
            parsed.exact.append(phrase[:200])
        return " "

    parsed.natural = " ".join(re.sub(f"[{QUOTES}]", " ", QUOTED.sub(take_quoted, query)).split())
    words = []
    tokens = parsed.natural.split()
    for index, token in enumerate(tokens):
        bare = token.strip(".,;:!?()[]{}")
        following = tokens[index + 1].lower() if index + 1 < len(tokens) else ""
        if DATE.fullmatch(bare):
            parsed.dated = True
            words.append(token)
            continue
        # "1000 Euro" and "1000€" are amounts, not numbers to find exactly.
        amount = following in CURRENCIES or bare[-1:] in CURRENCIES
        if len(bare) >= 4 and IDENTIFIER.fullmatch(bare) and not amount:
            parsed.exact.append(bare)
        else:
            words.append(token)
    parsed.words = " ".join(words)
    return parsed
