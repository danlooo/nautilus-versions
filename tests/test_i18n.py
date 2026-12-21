import glob
import os
import re
import unittest

from nautilus_versions_lib import i18n
from nautilus_versions_lib.labels import DateFormats

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODE = [os.path.join(ROOT, "nautilus_versions.py")] + glob.glob(os.path.join(ROOT, "nautilus_versions_lib", "*.py"))
PO_FILES = sorted(glob.glob(os.path.join(i18n.PO_DIR, "*.po")))


def msgids_in_code():
    found = set()
    for path in CODE:
        with open(path, encoding="utf-8") as f:
            found |= set(re.findall(r'\b_\("((?:[^"\\]|\\.)*)"\)', f.read()))
    return found


class ParsePoTest(unittest.TestCase):
    def test_entries_header_fuzzy_and_escapes(self):
        text = r'''
msgid ""
msgstr ""
"Language: de\n"

# comment
msgid "Plain"
msgstr "Einfach"

#, fuzzy
msgid "Unsure"
msgstr "Unsicher"

msgid "Long "
"text"
msgstr "Langer "
"Text \"quoted\""

msgid "Untranslated"
msgstr ""
'''
        self.assertEqual(i18n.parse_po(text), {"Plain": "Einfach", "Long text": 'Langer Text "quoted"'})


class LanguagesTest(unittest.TestCase):
    def test_order_and_expansion(self):
        env = {"LANG": "de_AT.UTF-8", "LC_MESSAGES": "", "LANGUAGE": "pt_BR:fr"}
        self.assertEqual(i18n.languages(env), ["pt_BR", "pt", "fr"])

    def test_lang_only(self):
        self.assertEqual(i18n.languages({"LANG": "zh_TW.UTF-8"}), ["zh_TW", "zh"])

    def test_c_locale_is_english(self):
        self.assertEqual(i18n.languages({"LC_ALL": "C.UTF-8"}), [])
        self.assertEqual(i18n.languages({}), [])


class CatalogTest(unittest.TestCase):
    def test_load_falls_back_to_language(self):
        self.assertEqual(i18n.load_catalog(["de_AT", "de"])["Versions"], "Versionen")

    def test_unknown_language_is_english(self):
        self.assertEqual(i18n.load_catalog(["xx_YY", "xx"]), {})


class CompletenessTest(unittest.TestCase):
    """Every string marked with _() is translated in every language."""

    def test_code_has_strings(self):
        self.assertEqual(msgids_in_code(), {
            "Versions", "Versions: not available", "All versions…", "and {count} more",
            "Compare…", "Compare Versions", "Pick two versions to compare.", "Current version", "Compare",
            "No diff tool found. Install Meld or Visual Studio Code.",
            "No diff tool for folders found. Install Meld or KDiff3.",
            "Could not start {tool}.",
            "A selected version is {size}. Comparing it can make {tool} slow or unresponsive.",
            "Compare Anyway",
            "Could not read the selected version.",
            "Restore", "Copy back to where it came from, without replacing anything", "Could not restore {name}",
            "Restore…", "Restore Version",
            "Pick the version to copy back. It is placed next to the current one, which stays as it is.",
            "A selected version holds many files ({count}). Comparing it can make {tool} slow or unresponsive.",
            "The selection is {size}. Copying it back can take a while.",
            "The selection holds many files ({count}). Copying it back can take a while.",
            "Restore Anyway", "Cancel",
            "Older: {version}", "Newer: {version}",
        })

    def test_every_po_translates_every_string(self):
        self.assertGreaterEqual(len(PO_FILES), 20)
        wanted = msgids_in_code()
        for path in PO_FILES:
            with self.subTest(os.path.basename(path)):
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                catalog = i18n.parse_po(text)
                self.assertEqual(set(catalog), wanted)
                for msgid, msgstr in catalog.items():
                    # .format() placeholders must survive translation
                    self.assertEqual(re.findall(r"{\w+}", msgstr), re.findall(r"{\w+}", msgid), msgid)
                lang = os.path.basename(path)[:-3]
                self.assertIn(f'"Language: {lang}\\n"', text)

    def test_terms_stay_english(self):
        """"Snapshot", "git commit" and "backup" are never translated."""
        for path in PO_FILES:
            with open(path, encoding="utf-8") as f:
                catalog = i18n.parse_po(f.read())
            for msgid, msgstr in catalog.items():
                for term in i18n.UNTRANSLATED_TERMS:
                    if term.lower() in msgid.lower():
                        with self.subTest(os.path.basename(path), msgid=msgid):
                            self.assertIn(term.lower(), msgstr.lower())

    def test_template_lists_every_string(self):
        with open(os.path.join(i18n.PO_DIR, "nautilus-versions.pot"), encoding="utf-8") as f:
            ids = set(re.findall(r'^msgid "(.+)"$', f.read(), re.M))
        self.assertEqual(ids, msgids_in_code())


class NautilusDateFormatsTest(unittest.TestCase):
    GERMAN = {"Today %-H:%M": "Heute %-H:%M", "Yesterday %-H:%M": "Gestern %-H:%M", "%-e %b %Y": "%-e. %b %Y"}

    def dgettext(self, domain, msgid):
        self.assertEqual(domain, "nautilus")
        return self.GERMAN.get(msgid, msgid)

    def test_translated_24h(self):
        self.assertEqual(
            i18n.nautilus_date_formats(self.dgettext, clock_12h=False),
            DateFormats("Heute %-H:%M", "Gestern %-H:%M", "%-e. %b %Y", "%-H:%M"),
        )

    def test_untranslated_12h_falls_back_to_english(self):
        self.assertEqual(
            i18n.nautilus_date_formats(self.dgettext, clock_12h=True),
            DateFormats("Today %-I:%M %p", "Yesterday %-I:%M %p", "%-e. %b %Y", "%-I:%M %p"),
        )
