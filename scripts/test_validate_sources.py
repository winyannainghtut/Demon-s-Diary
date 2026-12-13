#!/usr/bin/env python3
"""Offline unit tests for ``validate.py``'s source-url and script-fragment checks.

The QA gate used to compare every ``source:`` against a single adapter pattern and
substring-match generic English words as JS markers, which reported ~676 chapters as
errors that were validator artifacts rather than text problems. These tests pin the
corrected behaviour:

* the three hosts this collection actually publishes from are accepted when the path
  number agrees with the frontmatter;
* any other host, a non-https scheme, a foreign path shape, or a number mismatch is
  still an error under the same ``source-url`` code;
* story prose that merely contains "window." / "document." / "function" passes;
* real injected JS still fails.

No network, no reads or writes to the real ``eng-chapters/``, ``progress.json`` or
``logs/``. Run with::

    python3 scripts/test_validate_sources.py          # or -v
    python3 -m unittest discover -s scripts -p 'test_*.py'
"""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import ddcommon as dd
import validate


def source_findings(source: str, expected_number: int) -> list[str]:
    """Messages ``check_source_url`` records for ``source`` as error code ``source-url``."""
    report = validate.ChapterReport(n=expected_number, file="chapter-test.md")
    validate.check_source_url(source, expected_number, report, dd.get_adapter("wuxiadreams"))
    return [f.message for f in report.findings if f.code == "source-url"]


class AcceptedHosts(unittest.TestCase):
    """Each allowed host is accepted when its own path shape carries the right number."""

    def test_wuxiadreams(self):
        self.assertEqual(
            source_findings("https://wuxiadreams.com/novel/demon-s-diary/chapter-17", 17), [])

    def test_freewebnovel_slug(self):
        self.assertEqual(
            source_findings(
                "https://freewebnovel.net/demons-diary/chapter-1185-a-deal.html", 1185), [])

    def test_wuxiaworld_site(self):
        self.assertEqual(
            source_findings("https://wuxiaworld.site/novel/demons-diary/chapter-1185", 1185), [])

    def test_trailing_slash_allowed(self):
        self.assertEqual(
            source_findings("https://wuxiadreams.com/novel/demon-s-diary/chapter-3/", 3), [])


class RejectedSources(unittest.TestCase):
    """Everything outside the table stays a ``source-url`` error and names the host."""

    def test_unknown_host(self):
        messages = source_findings("https://example.com/novel/demons-diary/chapter-9", 9)
        self.assertEqual(len(messages), 1)
        self.assertIn("example.com", messages[0])
        self.assertIn("not an allowed source host", messages[0])

    def test_number_mismatch(self):
        messages = source_findings(
            "https://freewebnovel.net/demons-diary/chapter-1186-a-deal.html", 1185)
        self.assertEqual(len(messages), 1)
        self.assertIn("1186", messages[0])
        self.assertIn("1185", messages[0])

    def test_http_scheme(self):
        messages = source_findings(
            "http://wuxiadreams.com/novel/demon-s-diary/chapter-9", 9)
        self.assertEqual(len(messages), 1)
        self.assertIn("https", messages[0])

    def test_host_suffix_trick(self):
        self.assertTrue(source_findings(
            "https://wuxiadreams.com.evil.test/novel/demon-s-diary/chapter-9", 9))

    def test_credentials_trick(self):
        # urlsplit resolves the real host here, so the allowlist still rejects it.
        self.assertTrue(source_findings(
            "https://wuxiadreams.com@evil.test/novel/demon-s-diary/chapter-9", 9))

    def test_foreign_series_path(self):
        self.assertTrue(source_findings(
            "https://wuxiadreams.com/novel/another-novel/chapter-9", 9))

    def test_freewebnovel_without_slug(self):
        # The host's real URLs always carry a slug; a bare number is not that shape.
        self.assertTrue(source_findings(
            "https://freewebnovel.net/demons-diary/chapter-9.html", 9))

    def test_wrong_host_for_pattern_family(self):
        self.assertTrue(source_findings(
            "https://wuxiadreams.com/demons-diary/chapter-9-slug.html", 9))


class PathNumberBeatsLaterDigits(unittest.TestCase):
    """A slug containing digits must not be read as the chapter number."""

    def test_part_slug(self):
        self.assertEqual(
            source_findings(
                "https://freewebnovel.net/demons-diary/chapter-930-battle-with-demon-part-1.html",
                930), [])

    def test_part_slug_wrong_number(self):
        self.assertTrue(source_findings(
            "https://freewebnovel.net/demons-diary/chapter-930-battle-with-demon-part-1.html",
            1))


class ScriptFragments(unittest.TestCase):
    """Context rules: prose never trips the markers, injected JS always does."""

    def assert_clean(self, body: str, subTest_name: str) -> None:
        with self.subTest(subTest_name):
            self.assertEqual(validate.find_script_fragments(body), [])

    def test_window_prose(self):
        self.assert_clean("She looked out the window. The street was busy below.", "window.")
        self.assert_clean(
            "There was no window. Only a few holes were opened above the walls.", "no window.")
        self.assert_clean(
            "He lept out of the carriage window. Afterwards, black gas rose up.", "carriage.")

    def test_document_prose(self):
        self.assert_clean("The document. was signed the next morning.", "document.")
        self.assert_clean("He produced a scroll; it was the only document.", "document no dot.")

    def test_function_prose(self):
        self.assert_clean(
            "Its function was to protect the entire village from the ghost creatures.", "noun.")
        self.assert_clean(
            "The array needed two people to function normally, but there was no enemy.", "verb.")
        # Parentheses alone are not a code shape; a body/arrow is required too.
        self.assert_clean("Its function (rarely seen) was protection.", "parenthesised noun.")

    def test_mixed_prose_paragraphs(self):
        body = ("Liu Ming sat by the window.\n\n"
                "He studied the ring and its function (a curiosity) for a while.\n\n"
                "The document. was never mentioned again.")
        self.assert_clean(body, "multi-paragraph prose")

    def test_real_js_window(self):
        self.assertIn("window.addEventListener", validate.find_script_fragments(
            "window.addEventListener('load', function () { queueAdLoad(); });"))

    def test_real_js_function(self):
        self.assertIn("function ", validate.find_script_fragments(
            "function () { document.write('ad'); }"))

    def test_real_js_document_member(self):
        self.assertIn("document.cookie", validate.find_script_fragments(
            "var v = document.cookie.split(';');"))

    def test_real_js_window_location(self):
        self.assertIn("window.location", validate.find_script_fragments(
            "if (window.location.href.indexOf('novel') !== -1) { return; }"))

    def test_unambiguous_markers_still_substring(self):
        for marker in ("queueAdLoad", "__adInvokeQueue", "data-ad-slot", "<script", "onerror="):
            with self.subTest(marker):
                self.assertIn(marker, validate.find_script_fragments(f"padding {marker} padding"))

    def test_js_on_a_later_paragraph(self):
        body = ("He looked out the window.\n\n"
                "function setup() { document.body.appendChild(node); }")
        self.assertIn("function ", validate.find_script_fragments(body))


class FileLevelIntegration(unittest.TestCase):
    """The rewritten checks are actually wired into validate_file()."""

    def write_chapter(self, directory: Path, *, source: str, url_number: int,
                      body_line: str) -> Path:
        path = directory / f"chapter-{url_number:04d}.md"
        text = (
            "---\n"
            'novel: "Demon\'s Diary"\n'
            'author: "Wang Yu"\n'
            f"chapter: {url_number}\n"
            f"url_number: {url_number}\n"
            'language: "en"\n'
            f'source: "{source}"\n'
            "---\n"
            f"# Chapter {url_number} Test\n\n"
            f"{body_line}\n"
        )
        path.write_text(text, encoding="utf-8")
        return path

    def codes(self, path: Path) -> set:
        args = validate.build_parser().parse_args(["--min-words", "1", "--warn-words", "1"])
        report = validate.validate_file(path, args, dd.get_adapter("wuxiadreams"))
        return {finding.code for finding in report.findings if finding.level == validate.ERROR}

    def test_allowed_host_and_prose_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write_chapter(
                Path(tmp),
                source="https://freewebnovel.net/demons-diary/chapter-1185-a-deal.html",
                url_number=1185,
                body_line="She looked out the window. Its function was only decoration.")
            self.assertNotIn("source-url", self.codes(path))
            self.assertNotIn("script-fragment", self.codes(path))

    def test_disallowed_host_reports_source_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write_chapter(
                Path(tmp), source="https://example.com/demons-diary/chapter-5.html",
                url_number=5, body_line="Plain prose paragraph with enough words to pass.")
            self.assertIn("source-url", self.codes(path))

    def test_injected_js_reports_script_fragment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write_chapter(
                Path(tmp),
                source="https://wuxiadreams.com/novel/demon-s-diary/chapter-6",
                url_number=6,
                body_line="function init() { window.addEventListener('load', queueAdLoad); }")
            self.assertIn("script-fragment", self.codes(path))


class TreeShape(unittest.TestCase):
    """The published URLs in eng-chapters/ are exactly what the table describes.

    Read-only: this asserts the allowlist matches reality so a passing gate cannot mean
    the check quietly stopped applying to the real collection.
    """

    def test_every_published_source_is_allowed(self):
        chapters = sorted(dd.ENG_DIR.glob("chapter-*.md"))
        if not chapters:
            self.skipTest(f"no Markdown under {dd.ENG_DIR}")
        hosts: dict[str, int] = {}
        for path in chapters:
            text = path.read_text(encoding="utf-8")
            source = re.search(r'^source: "(.*)"$', text, re.M)
            number = re.search(r"^chapter: (\d+)$", text, re.M)
            url_number = re.search(r"^url_number: (\d+)$", text, re.M)
            self.assertIsNotNone(source, f"{path.name} has no source: line")
            host = urlsplit(source.group(1)).hostname
            hosts[host or "?"] = hosts.get(host or "?", 0) + 1
            expected = int(url_number.group(1)) if url_number else int(number.group(1))
            report = validate.ChapterReport(n=int(number.group(1)), file=path.name)
            validate.check_source_url(source.group(1), expected, report)
            bad = [f for f in report.findings if f.code == "source-url"]
            self.assertFalse(bad, f"{path.name}: {bad[0].message if bad else ''}")
        self.assertEqual(set(hosts), set(validate.SOURCE_PATTERNS),
                         f"published hosts {sorted(hosts)} != allowlist "
                         f"{sorted(validate.SOURCE_PATTERNS)}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
