"""Translations, without a build step.

Our own strings: ``.po`` files in ``nautilus_versions_lib/po/``, read at runtime
(no ``msgfmt``, no binary ``.mo`` files in the repo). Date labels: Nautilus's
own translated date patterns, looked up through a ``dgettext`` function that
the loader passes in, so labels match Nautilus's Modified column.
"""

from __future__ import annotations

import ast
import os
from typing import Callable, Iterable, Mapping, Optional

from . import log
from .labels import DateFormats

PO_DIR = os.path.join(os.path.dirname(__file__), "po")
ENV_VARS = ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG")


# Kept in English in every language, also inside translated sentences.
UNTRANSLATED_TERMS = ("Snapshot", "Git commit", "Backup")


def parse_po(text: str) -> dict[str, str]:
    """msgid -> msgstr for translated, non-fuzzy entries. No plurals or contexts."""
    catalog: dict[str, str] = {}
    entry: dict[str, str] = {}
    key: Optional[str] = None
    fuzzy = False

    def flush():
        nonlocal entry, key, fuzzy
        msgid, msgstr = entry.get("msgid"), entry.get("msgstr")
        if msgid and msgstr and not fuzzy:
            catalog[msgid] = msgstr
        entry, key, fuzzy = {}, None, False

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
        elif line.startswith("#,"):
            fuzzy = fuzzy or "fuzzy" in line
        elif line.startswith("#"):
            continue
        elif line.startswith('"') and key is not None:
            entry[key] += ast.literal_eval(line)
        else:
            keyword, _, rest = line.partition(" ")
            if keyword == "msgid" and "msgid" in entry:
                flush()
            key = keyword if keyword in ("msgid", "msgstr") else None
            if key is not None:
                entry[key] = ast.literal_eval(rest)
    flush()
    return catalog


def languages(env: Mapping[str, str] = os.environ) -> list[str]:
    """Candidate catalog names in order, like gettext: "de_AT.UTF-8" -> de_AT, de."""
    value = next((env[v] for v in ENV_VARS if env.get(v)), "")
    result: list[str] = []
    for entry in value.split(":"):
        name = entry.split(".")[0].split("@")[0]
        if name in ("", "C", "POSIX"):
            continue
        for candidate in (name, name.split("_")[0]):
            if candidate not in result:
                result.append(candidate)
    return result


def load_catalog(langs: Iterable[str], po_dir: str = PO_DIR) -> dict[str, str]:
    """The catalog of the first language that has a .po file, or {} (English)."""
    for lang in langs:
        path = os.path.join(po_dir, f"{lang}.po")
        try:
            with open(path, encoding="utf-8") as f:
                return parse_po(f.read())
        except FileNotFoundError:
            continue
        except (OSError, ValueError, SyntaxError) as e:
            log.warning("ignoring translation %s: %s", path, e)
    return {}


_catalog: Optional[dict[str, str]] = None


def _(msgid: str) -> str:
    """Translate one of our own strings into the user's language."""
    global _catalog
    if _catalog is None:
        _catalog = load_catalog(languages())
    return _catalog.get(msgid, msgid)


def nautilus_date_formats(dgettext: Callable[[str, str], str], clock_12h: bool) -> DateFormats:
    """Nautilus's date patterns, translated by Nautilus's own catalog.

    msgids from Nautilus's src/nautilus-date-utilities.c (checked in 46). An
    unknown msgid comes back unchanged, i.e. in English."""

    def tr(msgid: str) -> str:
        return dgettext("nautilus", msgid)

    if clock_12h:
        return DateFormats(
            today=tr("Today %-I:%M %p"),
            yesterday=tr("Yesterday %-I:%M %p"),
            date=tr("%-e %b %Y"),
            time="%-I:%M %p",
        )
    return DateFormats(
        today=tr("Today %-H:%M"),
        yesterday=tr("Yesterday %-H:%M"),
        date=tr("%-e %b %Y"),
        time="%-H:%M",
    )
