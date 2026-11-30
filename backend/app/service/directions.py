import re
from collections.abc import Iterable

NORTH_WORDS = re.compile(r"\b(uptown|northbound)\b", re.I)
SOUTH_WORDS = re.compile(r"\b(downtown|southbound)\b", re.I)
BOUND = re.compile(r"-\s?bound\b", re.I)


def _names(labels: Iterable[str | None]) -> set[str]:
    """Split labels such as "Uptown & The Bronx" into the names riders see."""
    result = set()
    for label in labels:
        for part in re.split(r"\s*(?:&|/|,| and )\s*", label or ""):
            for name in (part, part.split("-")[0]):
                name = name.strip().casefold()
                if len(name) > 2:
                    result.add(name)
    return result


def directions_in(
    text: str, north: Iterable[str | None], south: Iterable[str | None]
) -> set[str]:
    """Read which directions MTA text names, given each direction's destinations.

    Returns "N" and "S"; a "-bound" destination that matches neither adds nothing.
    """
    found = set()
    if NORTH_WORDS.search(text):
        found.add("N")
    if SOUTH_WORDS.search(text):
        found.add("S")
    lowered = text.casefold()
    for direction, names in (("N", _names(north)), ("S", _names(south))):
        if any(
            re.search(
                rf"\b{re.escape(name)}(?:\s*(?:and|or|/|&)\s*[\w. ]+?)?-\s?bound", lowered
            )
            for name in names
        ):
            found.add(direction)
    return found
