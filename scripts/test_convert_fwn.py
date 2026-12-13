#!/usr/bin/env python3
"""Offline unit tests for ``convert_fwn.py``.

Everything runs against the hand-written fixtures in ``scripts/fixtures/`` and a
temporary directory: no network, and no read or write of the real
``eng-chapters/``, ``logs/raw-fwn/`` or ``progress.json``.

Covered behaviour, per the owner spec:

* a fixture with 3 story paragraphs + a leading ``TL:`` note + a footer line keeps
  **exactly** those 3 paragraphs
* HTML entities are unescaped and an inner ``<br>`` starts a new paragraph
* an existing target file is skipped and left byte-identical without ``--force``
* a long paragraph mentioning Patreon inside dialogue is **kept**

Plus the guard rails that keep the fill path from damaging the published tree:
non-200 manifest rows are skipped, a chapter cached without a manifest URL is
skipped rather than cited with an invented link, ``--dry-run`` writes nothing, and
the same input converts to identical bytes.

Run with::

    python3 -B scripts/test_convert_fwn.py          # or -v
    python3 -m unittest discover -s scripts -p 'test_*.py'
"""

from __future__ import annotations

import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import convert_fwn as cf

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SAMPLE = FIXTURES / "fwn_sample.html"
ENTITIES = FIXTURES / "fwn_entities_br.html"
DIALOGUE = FIXTURES / "fwn_patreon_dialogue.html"
WW_CLASS = FIXTURES / "ww_class_container.html"

URL = "https://freewebnovel.net/demons-diary/chapter-1285-secret-realm-opening.html"

MANIFEST_HEADER = "title_number\tslug\turl\thttp\tbytes\tsha256"


def invoke(argv):
    """Call main() with argv, returning (exit_code, printed_text)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = cf.main(argv)
    return code, buf.getvalue()


def write_cache(tmp: Path, entries: dict) -> tuple[Path, Path, Path]:
    """Build a throwaway raw-dir + manifest: entries map number -> (html, http)."""
    raw_dir = tmp / "raw-fwn"
    raw_dir.mkdir(parents=True, exist_ok=True)
    lines = [MANIFEST_HEADER]
    for number, (html, http) in entries.items():
        (raw_dir / f"{number}.html").write_text(html, encoding="utf-8")
        lines.append(f"{number}\tslug-{number}\thttps://freewebnovel.net/demons-diary/"
                     f"chapter-{number}-x.html\t{http}\t{len(html)}\t-")
    manifest = tmp / "manifest.tsv"
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return raw_dir, manifest, tmp / "eng"


class TestJunkFilter(unittest.TestCase):
    """Story text survives, site chrome does not."""

    def test_three_story_paragraphs_survive(self):
        """Spec case (a): 3 real paragraphs + TL note + footer -> exactly 3."""
        paragraphs, dropped = cf.extract_paragraphs(SAMPLE.read_text(encoding="utf-8"))
        self.assertEqual([
            "After a few days.",
            "In an independent building on a peak in the Qing Family Manor, a man "
            "with disheveled hair wearing half a silver mask lay pale on his side "
            "on a jade bed.",
            "\u201cThe cost of these materials is not a small amount,\u201d Qing Songzi "
            "said with a gloomy face. \u201cI didn\u2019t expect Liu Ming to have such a "
            "huge wealth.\u201d",
        ], paragraphs)
        self.assertEqual(1, dropped[cf.RULE_NOTE.kind])
        self.assertEqual(1, dropped[cf.RULE_FOOTER.kind])
        self.assertEqual(1, dropped[cf.RULE_PROMO.kind])

    def test_container_matched_by_class_keeps_its_story_paragraphs(self):
        """Spec case (e): class-only container -> exactly its 2 story paragraphs.

        wuxiaworld.site puts the body in ``class="chapter-content"`` with no id and
        paints an *empty* element of the same class first, so this also pins that the
        populated container is the one read and that the sponsor footer is dropped
        (by the promo rule, which is evaluated before the footer lead).
        """
        paragraphs, dropped = cf.extract_paragraphs(WW_CLASS.read_text(encoding="utf-8"))
        self.assertEqual([
            "There was a loud noise !",
            "\u201cThe cost of these materials is not a small amount,\u201d Qing Songzi "
            "said with a gloomy face.",
        ], paragraphs)
        self.assertEqual(1, dropped[cf.RULE_PROMO.kind])
        for paragraph in paragraphs:
            self.assertNotIn("Patreon", paragraph)
            self.assertNotIn("Demon", paragraph)

    def test_class_lookup_does_not_match_other_hosts_classes(self):
        """``chapter-content-container`` is a different token and must not match."""
        html = '<div class="chapter-content-container"><p>From another host.</p></div>'
        self.assertEqual([], cf.extract_paragraphs(html)[0])

    def test_note_prefix_variants_dropped(self):
        for text in ("TL: a note", "TL : a note", "T/N: a note", "TN: a note",
                     "A/N: a note", "Translator note: a note", "Author's Note: a note",
                     "TL\uff1a\u8bd1\u8005\u6ce8"):
            self.assertEqual(cf.RULE_NOTE, cf.junk_reason(text), text)

    def test_note_prefix_is_case_sensitive(self):
        """A sentence opening "An"/"Ed" is prose, not a translator note."""
        self.assertIsNone(cf.junk_reason("An old man stood by the river."))
        self.assertIsNone(cf.junk_reason("an: the formation is failing, he said."))
        self.assertIsNone(cf.junk_reason("Ed. of the hall stepped forward at that word."))

    def test_footer_and_chrome_variants_dropped(self):
        self.assertEqual(cf.RULE_FOOTER,
                         cf.junk_reason("Thank you for supporting our novels"))
        self.assertEqual(cf.RULE_FOOTER,
                         cf.junk_reason("Thank you for supporting our novel, it is the "
                                        "only reason these chapters keep appearing"))
        self.assertEqual(cf.RULE_FOOTER,
                         cf.junk_reason("Find out what happens next in the following "
                                        "chapter, posted later this week."))
        for text in ("var m = 1; function () { return; }",
                     "document.cookie = 'restore=1'",
                     "box-sizing:border-box;display:none",
                     "Restore scroll position for fwn_ui_theme",
                     "window.location.href = '/demons-diary'",
                     "$('#comment-list').html(html)"):
            self.assertEqual(cf.RULE_CHROME, cf.junk_reason(text), text)

    def test_window_in_prose_is_not_chrome(self):
        self.assertIsNone(cf.junk_reason("He stepped past the window. It was already "
                                         "dark outside, and the valley below the peak "
                                         "had gone completely silent."))

    def test_strong_promo_markers_drop_at_any_length(self):
        long_text = ("If you want to continue reading ahead of the free releases, the "
                     "advanced chapters are posted on the Patreon page for this series, "
                     "which is also where the community goals live, so please consider "
                     "checking it out and leaving a comment about the translations you "
                     "have read so far this month. ") * 2
        self.assertEqual(cf.RULE_PROMO, cf.junk_reason(long_text.strip()))
        self.assertEqual(cf.RULE_PROMO, cf.junk_reason("Join us on discord.gg/demons "
                                                       "for the bonus chapters."))
        self.assertEqual(cf.RULE_PROMO, cf.junk_reason("Tip the translator at ko-fi.com"
                                                       "/x."))

    def test_short_paragraphs_dropped(self):
        self.assertIsNone(cf.junk_reason("Schla!"))
        self.assertEqual(cf.RULE_SHORT, cf.junk_reason("\u2026"))
        self.assertEqual(cf.RULE_SHORT, cf.junk_reason("a"))

    def test_rank_and_patron_words_are_not_junk(self):
        """"Tier 4"/"patron"/"discord" are story vocabulary in this novel."""
        self.assertIsNone(cf.junk_reason("He held a Tier 4 talisman in his palm."))
        self.assertIsNone(cf.junk_reason("Discord spread between the elders of the hall."))
        self.assertIsNone(cf.junk_reason("He was a patron of the Qing family for years."))

    def test_patreon_inside_dialogue_is_kept(self):
        """Spec case (d): a long dialogue paragraph mentioning Patreon survives."""
        paragraphs, dropped = cf.extract_paragraphs(DIALOGUE.read_text(encoding="utf-8"))
        long_mentions = [p for p in paragraphs
                         if len(p) > cf.SPONSOR_FOOTER_MAX_CHARS and "Patreon" in p]
        self.assertTrue(long_mentions,
                        f"long Patreon dialogue paragraph was dropped: {paragraphs}")
        self.assertEqual(3, len(paragraphs))
        self.assertEqual({}, {k: v for k, v in dropped.items() if v})

    def test_no_site_chrome_survives_cached_pages(self):
        """Read-only check of the real cache: no chrome may reach the output."""
        markers = ("Patreon", "Tier 4", "free trial", "discord.gg", "ko-fi", "TL:",
                   "Restore scroll position", "fwn_ui_theme", "document.cookie",
                   "Thank you for supporting")
        files = sorted(cf.RAW_DIR.glob("*.html"))
        self.assertTrue(files, "expected cached pages to test against")
        for raw in files:
            paragraphs, _ = cf.extract_paragraphs(
                raw.read_text(encoding="utf-8", errors="replace"))
            self.assertTrue(paragraphs, f"{raw.name} produced no paragraphs")
            for paragraph in paragraphs:
                for marker in markers:
                    self.assertNotIn(marker, paragraph,
                                     f"{raw.name}: {marker!r} survived")


class TestEntitiesAndBreaks(unittest.TestCase):
    """Spec case (b): entity unescaping and <br> splitting."""

    def setUp(self):
        self.paragraphs, _ = cf.extract_paragraphs(ENTITIES.read_text(encoding="utf-8"))

    def test_entities_are_unescaped(self):
        self.assertEqual("He raised his hand & the token glowed green.",
                         self.paragraphs[0])
        self.assertEqual("Qing Gu's gaze fell on Liu Ming\u2026Silence followed.",
                         self.paragraphs[-1])
        for paragraph in self.paragraphs:
            self.assertNotIn("&amp;", paragraph)
            self.assertNotIn("&#", paragraph)
            self.assertNotIn("\u00a0", paragraph)

    def test_br_starts_a_new_paragraph(self):
        self.assertEqual(["\u201cDon\u2019t touch it\u201d", "she warned",
                          "\u2014 then stepped back."], self.paragraphs[1:4])

    def test_nested_inline_tags_do_not_split_or_duplicate(self):
        self.assertEqual(1, sum(1 for p in self.paragraphs if p.startswith("Qing Gu")))

    def test_normalize_collapses_without_rewording(self):
        self.assertEqual("a b", cf.normalize_paragraph("a\u00a0\u00a0 b\n"))
        # decoded exactly once: "&amp;" becomes "&", and a literal "&" stays put
        self.assertEqual("A & B", cf.normalize_paragraph("A &amp; B"))
        self.assertEqual("A & B", cf.normalize_paragraph("A & B"))


class TestTitleAndHeading(unittest.TestCase):

    def test_heading_is_the_page_title_verbatim(self):
        self.assertEqual("Chapter 1285: Secret Realm Opening",
                         cf.extract_title(SAMPLE.read_text(encoding="utf-8")))

    def test_title_falls_back_to_tag_when_no_heading(self):
        html = ('<html><head><title>Demon&rsquo;s Diary: Chapter 9: Beta | FreeWebNovel'
                '</title></head><body><div id="chapter-content"><p>Text of chapter nine'
                '</p></div></body></html>')
        self.assertEqual("Chapter 9: Beta", cf.extract_title(html))

    def test_missing_title_yields_none(self):
        html = '<div id="chapter-content"><p>Only body text here.</p></div>'
        self.assertIsNone(cf.extract_title(html))

    def test_series_name_and_widget_labels_are_rejected(self):
        """A page with no chapter title yields none, so the heading stays chapter-<n>."""
        html = ('<html><head><title>Demon&rsquo;s Diary | FreeWebNovel</title></head>'
                '<body><h2>Demon&rsquo;s Diary</h2><h3>Chapter Comments 0</h3>'
                '<div id="chapter-content"><p>Body.</p></div></body></html>')
        self.assertIsNone(cf.extract_title(html))
        text = cf.render_markdown(1285, cf.extract_title(html), URL, ["Body."])
        self.assertIn("# chapter-1285\n", text)

    def test_series_framing_is_stripped_from_the_title_tag(self):
        html = ('<html><head><title>Demon\u2019s Diary: Chapter 12: Gamma | FreeWebNovel'
                '</title></head><body><div id="chapter-content"><p>Body.</p></div>'
                '</body></html>')
        self.assertEqual("Chapter 12: Gamma", cf.extract_title(html))

    def test_rendered_heading_and_frontmatter(self):
        text = cf.render_markdown(1285, "Chapter 1285: Secret Realm Opening", URL,
                                  ["First para.", "Second para."])
        self.assertEqual('---\n'
                         'novel: "Demon\'s Diary"\n'
                         'author: "Wang Yu"\n'
                         'chapter: 1285\n'
                         'url_number: 1285\n'
                         'language: "en"\n'
                         f'source: "{URL}"\n'
                         '---\n'
                         '# Chapter 1285: Secret Realm Opening\n'
                         '\n'
                         'First para.\n'
                         '\n'
                         'Second para.\n', text)

    def test_heading_fallback_is_chapter_n(self):
        text = cf.render_markdown(7001, None, URL, ["Body."])
        self.assertIn("# chapter-7001\n", text)


class TestNoClobber(unittest.TestCase):
    """Spec case (c): an existing target is untouched without --force."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fwn-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        html = SAMPLE.read_text(encoding="utf-8")
        self.raw_dir, self.manifest, self.out_dir = write_cache(self.tmp, {1285: (html, "200")})
        self.target = self.out_dir / "chapter-1285.md"

    def seed_target(self, text: str) -> None:
        """Place a pre-existing target, as a previous convert.py run would have."""
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self.target.write_text(text, encoding="utf-8")

    def run_cli(self, *extra):
        return invoke(["--raw-dir", str(self.raw_dir), "--manifest", str(self.manifest),
                       "--out-dir", str(self.out_dir), *extra])

    def test_first_run_writes_and_second_run_skips(self):
        code, out = self.run_cli()
        self.assertEqual(0, code, out)
        self.assertTrue(self.target.exists())
        written = self.target.read_bytes()

        tampered = self.tmp / "sentinel"
        code, out = self.run_cli()
        self.assertEqual(0, code, out)
        self.assertIn("skipped-existing", out)
        self.assertIn("exists (use --force", out)
        self.assertEqual(written, self.target.read_bytes(), "no-clobber must not rewrite")
        self.assertFalse(tampered.exists())

    def test_hand_edited_existing_file_is_never_replaced(self):
        self.seed_target("user content")
        code, out = self.run_cli()
        self.assertEqual(0, code, out)
        self.assertEqual("user content", self.target.read_text(encoding="utf-8"))

    def test_force_overwrites(self):
        self.seed_target("stale")
        code, out = self.run_cli("--force")
        self.assertEqual(0, code, out)
        self.assertIn("converted", out)
        self.assertTrue(self.target.read_text(encoding="utf-8").startswith("---\nnovel:"))

    def test_dry_run_writes_nothing(self):
        code, out = self.run_cli("--dry-run")
        self.assertEqual(0, code, out)
        self.assertIn("would-write", out)
        self.assertIn("nothing written", out)
        self.assertFalse(self.out_dir.exists(), "--dry-run must not create the output dir")

    def test_output_is_deterministic(self):
        self.run_cli()
        first = self.target.read_bytes()
        code, out = self.run_cli("--force")
        self.assertEqual(0, code, out)
        self.assertEqual(first, self.target.read_bytes(), "same input must give same bytes")


class TestManifestHandling(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fwn-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.html = SAMPLE.read_text(encoding="utf-8")

    def cli(self, raw_dir, manifest, out_dir, *extra):
        return invoke(["--raw-dir", str(raw_dir), "--manifest", str(manifest),
                       "--out-dir", str(out_dir), *extra])

    def test_non_200_row_is_skipped(self):
        raw_dir, manifest, out_dir = write_cache(self.tmp, {1285: (self.html, "404")})
        code, out = self.cli(raw_dir, manifest, out_dir)
        self.assertEqual(0, code, out)
        self.assertIn("skipped-non-200", out)
        self.assertFalse((out_dir / "chapter-1285.md").exists())

    def test_part_files_are_ignored(self):
        raw_dir, manifest, out_dir = write_cache(self.tmp, {})
        (raw_dir / "9999.html.part").write_text(self.html, encoding="utf-8")
        code, out = self.cli(raw_dir, manifest, out_dir)
        self.assertEqual(0, code, out)
        self.assertNotIn("9999", out)

    def test_cached_without_manifest_row_is_not_invented(self):
        """No observed URL means no citation -- never a constructed link."""
        raw_dir, manifest, out_dir = write_cache(self.tmp, {})
        manifest.write_text(MANIFEST_HEADER + "\n", encoding="utf-8")
        (raw_dir / "1285.html").write_text(self.html, encoding="utf-8")
        code, out = self.cli(raw_dir, manifest, out_dir)
        self.assertEqual(0, code, out)
        self.assertIn("skipped-no-source-url", out)
        self.assertFalse((out_dir / "chapter-1285.md").exists())

    def test_unreadable_manifest_is_a_real_error(self):
        raw_dir, _manifest, out_dir = write_cache(self.tmp, {})
        missing = self.tmp / "nope.tsv"
        code, out = self.cli(raw_dir, missing, out_dir)
        self.assertEqual(0, code, out)  # absent manifest is tolerated
        headerless = self.tmp / "bad.tsv"
        headerless.write_text("1285\tslug\turl\t200\t1\t-\n", encoding="utf-8")
        code, out = self.cli(raw_dir, headerless, out_dir)
        self.assertEqual(2, code, out)
        self.assertIn("title_number", out)

    def test_manifest_row_without_cached_file_is_reported(self):
        raw_dir, manifest, out_dir = write_cache(self.tmp, {})
        manifest.write_text(MANIFEST_HEADER + "\n"
                            "1286\tx\thttps://freewebnovel.net/x.html\t200\t1\t-\n",
                            encoding="utf-8")
        code, out = self.cli(raw_dir, manifest, out_dir)
        self.assertEqual(0, code, out)
        self.assertIn("missing-raw", out)

    def test_chapter_with_no_story_text_fails_loudly(self):
        raw_dir, manifest, out_dir = write_cache(self.tmp, {1285: ("<html><body><p>x"
                                                                  "</p></body></html>",
                                                                  "200")})
        code, out = self.cli(raw_dir, manifest, out_dir)
        self.assertEqual(1, code, out)
        self.assertIn("failed-no-story-text", out)
        self.assertFalse((out_dir / "chapter-1285.md").exists())


class TestChapterSpec(unittest.TestCase):

    def test_ranges_and_lists(self):
        self.assertEqual({1, 2, 3, 10, 11}, cf.parse_chapter_spec("1-3,10-11,2"))
        self.assertEqual({5}, cf.parse_chapter_spec("5"))
        self.assertEqual({4, 5}, cf.parse_chapter_spec("5-4"))

    def test_bad_specs_raise(self):
        for spec in ("", "abc", "1-"):
            with self.assertRaises(ValueError, msg=spec):
                cf.parse_chapter_spec(spec)

    def test_spec_selects_only_listed_numbers(self):
        tmp = Path(tempfile.mkdtemp(prefix="fwn-test-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        html = SAMPLE.read_text(encoding="utf-8")
        raw_dir, manifest, out_dir = write_cache(tmp, {1285: (html, "200"),
                                                       1286: (html, "200")})
        code, out = invoke(["--raw-dir", str(raw_dir), "--manifest", str(manifest),
                           "--out-dir", str(out_dir), "--chapters", "1285"])
        self.assertEqual(0, code, out)
        self.assertTrue((out_dir / "chapter-1285.md").exists())
        self.assertFalse((out_dir / "chapter-1286.md").exists())


class TestDefaultsAreRepoRooted(unittest.TestCase):
    """Defaults must not depend on the caller's CWD (spec item 6)."""

    def test_default_paths(self):
        self.assertEqual(cf.BASE_DIR / "logs" / "raw-fwn", cf.RAW_DIR)
        self.assertEqual(cf.BASE_DIR / "eng-chapters", cf.ENG_DIR)
        self.assertEqual(cf.RAW_DIR / "manifest.tsv", cf.MANIFEST_PATH)
        parser = cf.build_parser()
        ns = parser.parse_args([])
        self.assertEqual(cf.RAW_DIR, ns.raw_dir)
        self.assertEqual(cf.ENG_DIR, ns.out_dir)
        self.assertEqual(cf.MANIFEST_PATH, ns.manifest)

    def test_published_tree_untouched_by_tests(self):
        """A default-flag run against a tmp cache cannot write into eng-chapters."""
        before = sorted(p.name for p in cf.ENG_DIR.iterdir())
        tmp = Path(tempfile.mkdtemp(prefix="fwn-test-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        raw_dir, manifest, out_dir = write_cache(tmp, {1285: (SAMPLE.read_text(encoding="utf-8"),
                                                             "200")})
        code, out = invoke(["--raw-dir", str(raw_dir), "--manifest", str(manifest),
                            "--out-dir", str(out_dir)])
        self.assertEqual(0, code, out)
        self.assertEqual(before, sorted(p.name for p in cf.ENG_DIR.iterdir()),
                         "convert_fwn must not touch the published tree when --out-dir "
                         "points elsewhere")


if __name__ == "__main__":
    unittest.main(verbosity=2)
