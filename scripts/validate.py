#!/usr/bin/env python3
"""QA gate for the Markdown collection.

For every ``eng-chapters/chapter-XXXX.md`` this checks that the retrieval
pipeline produced a clean, faithful file:

* the file decodes as UTF-8 (no BOM, no lone CR line endings)
* frontmatter has exactly the five spec keys, in order, with the required
  quoting, and ``chapter:`` agrees with the filename
* the body starts with a single ``# `` heading
* ``source:`` is an https chapter URL for this novel on a host in ``SOURCE_PATTERNS``
  whose path number agrees with ``url_number`` (``chapter`` when absent)
* word count clears the floor (``--min-words``, default 300) and is flagged when
  thin (``--warn-words``, default 800)
* no HTML tags, no JS/ad boilerplate fragments (``queueAdLoad`` et al.; the English
  words ``window``/``document``/``function`` only count inside code shapes), no
  mojibake from a charset mistake, no leftover entities
* dialogue quotes stay balanced within ``--quote-tolerance``

It then cross-checks the produced files against ``progress.json`` so chapters
that were downloaded but never converted, and numbering gaps, are visible rather
than silently absent.

Outputs: ``logs/manifest.json`` (body sha256 per chapter), an appended report
block in ``logs/validation.log``, and a printed summary. Exit code is 0 only when
there are no errors. ``--dry-run`` performs every check but writes nothing and
touches no network.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import ddcommon as dd
from ddcommon import (STATUS_DOWNLOADED, STATUS_ERROR, STATUS_MISSING, STATUS_PENDING,
                      ProgressFile, get_adapter, load_progress, setup_logging, sha256_bytes,
                      utc_now_iso)

ERROR = "error"
WARN = "warn"
NOTE = "note"

#: Frontmatter contract from the project spec: key -> (required, quoted).
FM_KEYS: tuple[tuple[str, bool], ...] = (
    ("novel", True), ("author", True), ("chapter", False), ("language", True), ("source", True),
)
FM_EXPECTED = {"novel": "Demon's Diary", "author": "Wang Yu", "language": "en"}

#: Chapter URLs this collection is legitimately published from, mapped to the path
#: pattern that host's chapter URLs must match. ``n`` is the URL page number and must
#: agree with the frontmatter ``url_number``. This table is the single authority for
#: the ``source-url`` check: a new source host must be added here deliberately (with
#: the series path spelled out) rather than accepted implicitly.
SOURCE_PATTERNS: dict[str, re.Pattern[str]] = {
    "wuxiadreams.com": re.compile(r"^/novel/demon-s-diary/chapter-(?P<n>\d+)/?$"),
    "freewebnovel.net": re.compile(r"^/demons-diary/chapter-(?P<n>\d+)-[a-z0-9][a-z0-9\-]*\.html$"),
    "wuxiaworld.site": re.compile(r"^/novel/demons-diary/chapter-(?P<n>\d+)/?$"),
}

#: Fragments that are unambiguously code and must never survive into a chapter body.
SCRIPT_MARKERS: tuple[str, ...] = (
    "queueAdLoad", "addEventListener", "querySelector", "__adInvokeQueue", "data-ad-slot",
    "setTimeout", "innerHTML", "<script", "onerror=",
)
#: ``window`` and ``document`` are ordinary English words in this translation, so they
#: only count as boilerplate when a DOM member name follows the dot with no space —
#: "she looked out the window. Later…" and "the document. was signed" stay prose.
DOM_MEMBERS: tuple[str, ...] = (
    "addEventListener", "querySelector", "querySelectorAll", "getElementById",
    "getElementsByClassName", "getElementsByTagName", "createElement", "cookie", "writeln",
    "write", "location", "documentElement", "body", "style", "scripts",
)
DOM_MEMBER_RE = re.compile(r"\b(?:window|document)\.(?:" + "|".join(DOM_MEMBERS) + r")\b")
#: Likewise ``function`` — a noun here ("its function was to protect the village") — so it
#: only counts as boilerplate inside a paragraph that also looks like a JS signature.
FUNCTION_WORD_RE = re.compile(r"\bfunction\b")
PARAGRAPH_SPLIT_RE = re.compile(r"\n\s*\n")


def looks_like_js_statement(paragraph: str) -> bool:
    """A paragraph carries a code shape only if it has a call and a body/arrow."""
    return "(" in paragraph and ")" in paragraph and ("{" in paragraph or "=>" in paragraph)


def find_script_fragments(body: str) -> list[str]:
    """Boilerplate markers that fire on ``body``, with English words gated on code context."""
    hits = [marker for marker in SCRIPT_MARKERS if marker in body]
    for match in DOM_MEMBER_RE.finditer(body):
        if match.group(0) not in hits:
            hits.append(match.group(0))
    if any(FUNCTION_WORD_RE.search(paragraph) and looks_like_js_statement(paragraph)
           for paragraph in PARAGRAPH_SPLIT_RE.split(body)):
        hits.append("function ")
    return hits

HTML_TAG_RE = re.compile(r"</?[A-Za-z][A-Za-z0-9:_\-]*(?:\s[^<>]*)?/?>|<!--")
ENTITY_RE = re.compile(r"&(?:[A-Za-z][A-Za-z0-9]{1,9}|#\d{1,6}|#x[0-9A-Fa-f]{1,5});")
#: Signatures of a charset mistake: UTF-8 bytes decoded as ISO-8859-1 turn a curly
#: quote into "â€œ" and a no-break space into "Â "; double encoding yields "Ã¢".
MOJIBAKE_RE = re.compile("â€|Â[ \u00a0]|Ã¢|\u00f0\u0090")
CHAPTER_HEAD_RE = re.compile(r"^\s*#(?!#)\s*(\S.*)$")
LEADING_NUMBER_RE = re.compile(r"^\s*chapter\s+(\d+)", re.IGNORECASE)
#: Default outputs are chapter-NNNN.md; convert.py --title-map may add a
#: "-partUUUU" suffix naming the URL page when two pages share one actual number.
FILENAME_RE = re.compile(r"^chapter-(\d{4})(?:-part(\d{4}))?\.md$")
#: Optional frontmatter key written in --title-map mode; it must be a bare integer.
URL_NUMBER_KEY = "url_number"
INTEGER_KEYS = ("chapter", URL_NUMBER_KEY)


@dataclass
class Finding:
    """One validation message."""

    level: str
    code: str
    message: str


@dataclass
class ChapterReport:
    """Validation outcome for a single chapter file."""

    n: int
    file: str
    words: int = 0
    title: str = ""
    source: str = ""
    url_number: Optional[int] = None
    body_sha256: str = ""
    findings: list[Finding] = field(default_factory=list)

    def add(self, level: str, code: str, message: str) -> None:
        self.findings.append(Finding(level, code, message))

    @property
    def status(self) -> str:
        levels = {f.level for f in self.findings}
        if ERROR in levels:
            return ERROR
        if WARN in levels:
            return WARN
        return "ok"

    def notes_text(self, limit: int = 2) -> str:
        msgs = [f"{f.code}: {f.message}" for f in self.findings if f.level != NOTE]
        if not msgs:
            return ""
        shown = "; ".join(msgs[:limit])
        return shown + (f" (+{len(msgs) - limit} more)" if len(msgs) > limit else "")


def split_frontmatter(text: str, report: ChapterReport) -> tuple[list[str], str]:
    """Return ``(meta_lines, body)``; records errors when the block is malformed."""
    if not text.startswith("---\n"):
        report.add(ERROR, "frontmatter", "file does not start with a '---' frontmatter fence")
        return [], text
    end = text.find("\n---\n", 3)
    if end == -1:
        report.add(ERROR, "frontmatter", "closing '---' fence not found")
        return [], text
    meta_lines = text[4:end].split("\n")
    body = text[end + 5:]
    return meta_lines, body


def check_frontmatter(meta_lines: Sequence[str], filename_n: int, report: ChapterReport) -> None:
    """Validate key set, order, quoting and literal values."""
    keys: list[str] = []
    values: dict[str, str] = {}
    quoted: set[str] = set()
    for line in meta_lines:
        if not line.strip():
            report.add(ERROR, "frontmatter-blank", "blank line inside frontmatter")
            continue
        match = re.match(r"^([A-Za-z_][\w\-]*): (.*)$", line)
        if not match:
            if re.match(r"^[A-Za-z_][\w\-]*:", line):
                report.add(ERROR, "frontmatter-spacing",
                           f"expected exactly one space after the colon: {line!r}")
            else:
                report.add(ERROR, "frontmatter-parse", f"unparseable line: {line!r}")
            continue
        key, raw_value = match.group(1), match.group(2)
        keys.append(key)
        if raw_value.startswith('"'):
            quoted.add(key)
            if len(raw_value) < 2 or not raw_value.endswith('"'):
                report.add(ERROR, "frontmatter-quote", f"{key}: unterminated double quote")
                values[key] = raw_value[1:]
                continue
            values[key] = raw_value[1:-1]
            if '\\"' in raw_value:
                report.add(WARN, "frontmatter-escape", f"{key}: escaped quote in value")
        elif raw_value.startswith("'"):
            quoted.add(key)
            values[key] = raw_value.strip("'")
            report.add(ERROR, "frontmatter-quote",
                       f"{key}: single-quoted, spec requires double quotes")
        else:
            values[key] = raw_value
            if key in {"novel", "author", "language", "source"}:
                report.add(ERROR, "frontmatter-quote",
                           f'{key}: value must be double-quoted as {key}: "…"')

    # url_number is optional and, when present, must sit directly after chapter.
    expected_order = [key for key, _ in FM_KEYS]
    if URL_NUMBER_KEY in keys:
        expected_order.insert(3, URL_NUMBER_KEY)
    if keys != expected_order:
        report.add(ERROR, "frontmatter-order",
                   f"keys {keys} != required order {expected_order}")
    for key, _quoted in FM_KEYS:
        if key not in values:
            report.add(ERROR, "frontmatter-key", f"missing key '{key}'")
    if URL_NUMBER_KEY not in keys:
        report.add(NOTE, "no-url-number", "frontmatter has no url_number field "
                                          "(default naming, actual == url)")
    if "chapter" in values:
        if "chapter" in quoted:
            report.add(ERROR, "frontmatter-quote", "chapter: must be a bare integer, not quoted")
        elif not re.fullmatch(r"\d+", values["chapter"]):
            report.add(ERROR, "frontmatter-chapter",
                       f"chapter must be a bare integer, got {values['chapter']!r}")
        elif int(values["chapter"]) != filename_n:
            report.add(ERROR, "frontmatter-chapter",
                       f"chapter {values['chapter']} != filename {filename_n:04d}")
    if URL_NUMBER_KEY in values:
        if URL_NUMBER_KEY in quoted:
            report.add(ERROR, "frontmatter-quote",
                       "url_number: must be a bare integer, not quoted")
        elif not re.fullmatch(r"\d+", values[URL_NUMBER_KEY]):
            report.add(ERROR, "frontmatter-url-number",
                       f"url_number must be a bare integer, got {values[URL_NUMBER_KEY]!r}")
        else:
            report.url_number = int(values[URL_NUMBER_KEY])
            if report.url_number < 1:
                report.add(ERROR, "frontmatter-url-number", "url_number must be >= 1")
    for key, expected in FM_EXPECTED.items():
        if key in values and values[key] != expected:
            report.add(ERROR, "frontmatter-value",
                       f"{key} is {values[key]!r}, expected {expected!r}")
    report.source = values.get("source", "")
    return None


def check_body(body: str, number: int, args: argparse.Namespace, report: ChapterReport) -> None:
    """Heading, word-count, markup-cleanliness and quote-balance checks."""
    lines = body.split("\n")
    heading_index: Optional[int] = None
    heading: Optional[str] = None
    for index, line in enumerate(lines[:8]):
        if line.strip() == "" and heading_index is None:
            continue
        match = CHAPTER_HEAD_RE.match(line)
        if match and heading_index is None:
            heading_index, heading = index, match.group(1).rstrip()
            continue
        if heading_index is None:
            report.add(ERROR, "heading", f"first body line is not a '# ' heading: {line[:60]!r}")
            break
    if heading is None:
        report.add(ERROR, "heading", "no '# ' heading found in the body")
    else:
        report.title = heading
        if any(CHAPTER_HEAD_RE.match(line) for line in lines[heading_index + 1:]):
            extra = [ln for ln in lines[heading_index + 1:] if CHAPTER_HEAD_RE.match(ln)]
            report.add(ERROR, "heading-extra",
                       f"{len(extra)} additional '# ' heading(s), e.g. {extra[0][:50]!r}")

    prose = "\n".join(lines[heading_index + 1:]) if heading_index is not None else body
    words = dd.word_count(prose)
    report.words = words
    if words < args.min_words:
        report.add(ERROR, "word-count", f"{words} words < required {args.min_words}")
    elif words < args.warn_words:
        report.add(WARN, "word-count", f"only {words} words (< {args.warn_words} expected)")

    tags = HTML_TAG_RE.findall(body)
    if tags:
        report.add(ERROR, "html-tags", f"{len(tags)} HTML tag(s) left, e.g. {tags[0][:40]!r}")
    fragments = find_script_fragments(body)
    if fragments:
        report.add(ERROR, "script-fragment", f"boilerplate fragments: {fragments}")
    if MOJIBAKE_RE.search(body):
        sample = MOJIBAKE_RE.search(body).group(0)
        report.add(ERROR, "mojibake", f"encoding damage (e.g. {sample!r}); raw HTML not decoded as UTF-8")
    entities = sorted(set(ENTITY_RE.findall(body)))
    if entities:
        report.add(WARN, "entity-residue", f"unescaped entities remain: {entities[:5]}")

    open_dq = body.count("\u201c")
    close_dq = body.count("\u201d")
    imbalance = abs(open_dq - close_dq)
    if imbalance > args.quote_tolerance:
        report.add(ERROR, "quote-balance",
                   f"curly double quotes differ by {imbalance} "
                   f"(\u201c={open_dq}, \u201d={close_dq}, tolerance {args.quote_tolerance})")
    straight = body.count('"')
    if straight % 2 or straight > args.quote_tolerance:
        report.add(WARN, "straight-quotes",
                   f"{straight} straight '\"' characters in body (source uses curly quotes)")
    if open_dq == 0 and body.count("'") == 0 and words > args.min_words:
        report.add(NOTE, "no-quotes", "body contains no dialogue quotes")

    match = LEADING_NUMBER_RE.match(heading or "")
    if match and int(match.group(1)) != number:
        report.add(NOTE, "number-mismatch",
                   f'title says "Chapter {match.group(1)}" but the URL index is {number} '
                   f"(source numbering offset)")


def check_source_url(source: str, expected_number: int, report: ChapterReport,
                     adapter: Optional[dd.Adapter] = None) -> None:
    """Accept only an https chapter URL for this novel on an allowed host, numbered right.

    ``SOURCE_PATTERNS`` is the authority for which hosts are allowed; ``adapter`` is used
    only to name the canonical URL in the message, so a rejection says what was expected.
    """
    parts = urlsplit(source)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        report.add(ERROR, "source-url",
                   f"source {source!r} is not an https URL (scheme {parts.scheme!r})")
        return
    if host not in SOURCE_PATTERNS:
        allowed = ", ".join(sorted(SOURCE_PATTERNS))
        canonical = ""
        if adapter is not None and adapter.chapter_url_pattern:
            canonical = f"; expected e.g. {adapter.chapter_url(expected_number)}"
        report.add(ERROR, "source-url",
                   f"host '{host}' from source {source!r} is not an allowed source host "
                   f"(allowed: {allowed}){canonical}")
        return
    path_match = SOURCE_PATTERNS[host].fullmatch(parts.path)
    if path_match is None:
        report.add(ERROR, "source-url",
                   f"source {source!r} does not match the {host} chapter path pattern")
        return
    found = int(path_match.group("n"))
    if found != expected_number:
        report.add(ERROR, "source-url",
                   f"source {source!r} names chapter {found} on {host} but the frontmatter "
                   f"number is {expected_number}")
    return None


def validate_file(path: Path, args: argparse.Namespace, adapter: dd.Adapter) -> ChapterReport:
    """Run every file-level check on one Markdown chapter."""
    match = FILENAME_RE.match(path.name)
    number = int(match.group(1)) if match else -1
    part_url = int(match.group(2)) if match and match.group(2) else None
    report = ChapterReport(n=number, file=path.name)
    if not match:
        report.add(ERROR, "filename",
                   f"'{path.name}' does not match chapter-NNNN.md or chapter-NNNN-partUUUU.md")

    try:
        raw = path.read_bytes()
    except OSError as exc:
        report.add(ERROR, "read", f"cannot read file: {exc.__class__.__name__}")
        return report
    if raw.startswith(b"\xef\xbb\xbf"):
        report.add(ERROR, "bom", "file starts with a UTF-8 BOM")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        report.add(ERROR, "encoding", f"invalid UTF-8 at byte {exc.start}")
        return report
    if "\r" in text:
        report.add(WARN, "crlf", "file contains CR characters; expected LF")

    meta_lines, body = split_frontmatter(text, report)
    if number >= 0:
        check_frontmatter(meta_lines, number, report)
        # The -partUUUU suffix and the url_number field must agree, and the source
        # URL always addresses the URL page, not the actual chapter number.
        if part_url is not None:
            if report.url_number is None:
                report.add(ERROR, "url-number",
                           f"filename declares -part{part_url:04d} but frontmatter has no "
                           f"{URL_NUMBER_KEY} field")
            elif report.url_number != part_url:
                report.add(ERROR, "url-number",
                           f"{URL_NUMBER_KEY} {report.url_number} != filename part suffix "
                           f"{part_url}")
        url_key = report.url_number if report.url_number else number
        if report.source:
            check_source_url(report.source, url_key, report, adapter)
    if not body.strip():
        report.add(ERROR, "empty-body", "no content after the frontmatter")
    else:
        check_body(body, number if number >= 0 else 0, args, report)
    report.body_sha256 = sha256_bytes(body.encode("utf-8"))
    return report


def check_against_manifest(files: dict[str, Path], manifest: Optional[ProgressFile],
                           raw_dir: Path, reports: list[ChapterReport],
                           logger: logging.Logger, *,
                           restricted: bool = False) -> dict[str, object]:
    """Cross-check produced files against progress.json statuses.

    ``restricted`` means the caller selected specific chapters, so chapters that
    exist in the manifest but not in this selection are not reported as missing.
    """
    by_number = {r.n: r for r in reports if r.n >= 0}
    # progress.json is keyed by URL number; in --title-map mode a file's name carries
    # the actual number, so coverage must be judged on url_number, not on the name.
    title_map_mode = any(r.url_number for r in reports)
    covered_urls = {(r.url_number if r.url_number else r.n) for r in reports if r.n >= 0}
    cross: dict[str, object] = {"not_converted": [], "orphan_files": [], "gaps": [],
                                "pending": [], "missing": [], "errors": [],
                                "checksum_mismatch": []}
    if manifest is None:
        logger.warning("no progress.json to cross-check against")
        cross["orphan_files"] = sorted(p.name for p in files.values())
        return cross

    for entry in manifest.entries():
        if (entry.status == STATUS_DOWNLOADED and entry.n not in covered_urls
                and not restricted):
            cross["not_converted"].append(entry.n)
            reports.append(make_synthetic(entry.n, out_path_name(entry.n), "not-converted",
                                          "progress.json says downloaded but the Markdown file "
                                          "is absent (run convert.py)"))
        if entry.status == STATUS_PENDING:
            cross["pending"].append(entry.n)
        if entry.status == STATUS_MISSING:
            cross["missing"].append(entry.n)
        if entry.status == STATUS_ERROR:
            cross["errors"].append(entry.n)
        if entry.sha256 and entry.raw_path:
            raw_path = dd.BASE_DIR / entry.raw_path
            if raw_path.exists() and sha256_bytes(raw_path.read_bytes()) != entry.sha256:
                cross["checksum_mismatch"].append(entry.n)
                reports.append(make_synthetic(entry.n, raw_path.name,
                                              "raw-cache", "cached HTML no longer matches its "
                                                           "recorded sha256"))
    tracked = set(manifest.discovered)
    by_url = {(r.url_number or r.n): r for r in reports if r.n >= 0}
    for url_key in sorted(set(by_url) - tracked):
        report = by_url[url_key]
        reports.append(make_synthetic(url_key, report.file, "orphan",
                                      "Markdown file has no progress.json row"))
        cross["orphan_files"].append(report.file)

    # Actual-number gaps only make sense inside the naming scheme the files use.
    numbers = {r.n for r in reports if r.n >= 0}
    if not title_map_mode:
        numbers |= {entry.n for entry in manifest.entries() if entry.status == STATUS_DOWNLOADED}
    converted = sorted(numbers)
    if converted and not restricted:
        span = set(range(min(converted), max(converted) + 1))
        cross["gaps"] = sorted(span - set(converted) - set(cross["not_converted"]))
    logger.info("cross-check: %d not converted, %d orphans, %d gaps, %d checksum mismatches",
                len(cross["not_converted"]), len(cross["orphan_files"]),
                len(cross["gaps"]), len(cross["checksum_mismatch"]))
    return cross


def out_path_name(number: int) -> str:
    return f"chapter-{number:04d}.md"


def make_synthetic(number: int, filename: str, code: str, message: str) -> ChapterReport:
    report = ChapterReport(n=number, file=filename)
    report.add(ERROR, code, message)
    return report


def build_manifest(reports: Sequence[ChapterReport]) -> dict[str, dict[str, object]]:
    """``{n: {file, sha256, words, title, source}}`` keyed by chapter number."""
    out: dict[str, dict[str, object]] = {}
    for report in sorted(reports, key=lambda r: r.n):
        if report.n < 0 or report.body_sha256 == "":
            continue
        out[str(report.n)] = {
            "file": report.file,
            "sha256": report.body_sha256,
            "words": report.words,
            "title": report.title,
            "source": report.source,
        }
    return out


def write_validation_log(path: Path, reports: Sequence[ChapterReport], counts: dict[str, int],
                         cross: dict[str, object], args: argparse.Namespace) -> None:
    """Append a full human-readable block for this run."""
    dd.ensure_dirs(path.parent)
    lines = [
        "=" * 78,
        f"validation run {utc_now_iso()} — {args.out_dir}",
        f"selection: {args.chapters or 'all chapter-*.md files'}",
        f"chapters: {len(reports)} | ok: {counts.get('ok', 0)} | warn: {counts.get('warn', 0)}"
        f" | error: {counts.get('error', 0)}",
        f"thresholds: min_words={args.min_words} warn_words={args.warn_words} "
        f"quote_tolerance={args.quote_tolerance}",
        "-" * 78,
    ]
    for report in sorted(reports, key=lambda r: r.n):
        lines.append(f"chapter-{report.n:04d}  {report.status.upper():5s}  "
                     f"words={report.words}  sha256={report.body_sha256[:16]}  "
                     f"title={report.title!r}")
        for finding in report.findings:
            lines.append(f"    [{finding.level}] {finding.code}: {finding.message}")
    lines.append("-" * 78)
    lines.append("cross-check against progress.json")
    for key in ("not_converted", "pending", "missing", "errors", "orphan_files",
                "checksum_mismatch", "gaps"):
        values = cross.get(key) or []
        rendered = dd.format_ranges(values) if values and isinstance(values[0], int) \
            else (", ".join(map(str, values)) if values else "(none)")
        lines.append(f"  {key}: {rendered}")
    lines.append("")
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return None


def print_summary(reports: Sequence[ChapterReport], counts: dict[str, int],
                  cross: dict[str, object], args: argparse.Namespace) -> None:
    rows = [(r.n, r.status, r.words, r.file, r.notes_text()) for r in
            sorted(reports, key=lambda x: x.n)]
    print(f"\nvalidate.py — {args.out_dir} ({len(reports)} file(s))")
    if rows:
        print(dd.format_table(["n", "status", "words", "file", "findings"], rows))
    print("\nsummary: " + "  ".join(f"{k}={v}" for k, v in counts.items()))
    print(f"  downloaded-not-converted: {dd.format_ranges(cross['not_converted'])}")
    print(f"  progress missing        : {dd.format_ranges(cross['missing'])}")
    print(f"  progress pending        : {dd.format_ranges(cross['pending'])}")
    print(f"  numbering gaps          : {dd.format_ranges(cross['gaps'])}")
    if cross["errors"]:
        print(f"  manifest error rows     : {dd.format_ranges(cross['errors'])}")
    if cross["checksum_mismatch"]:
        print(f"  raw checksum mismatch   : {dd.format_ranges(cross['checksum_mismatch'])}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logger = setup_logging("validate",
                           level=logging.DEBUG if args.verbose else logging.INFO,
                           console_level=logging.INFO if args.verbose else logging.WARNING)

    if not args.out_dir.exists():
        print(f"error: {args.out_dir} does not exist — run scripts/convert.py first",
              file=sys.stderr)
        return 2
    files = {path.name: path for path in args.out_dir.rglob("chapter-*.md")}
    if args.chapters:
        wanted = set(dd.parse_int_list(args.chapters))
        files = {name: path for name, path in files.items()
                 if FILENAME_RE.match(name) and int(FILENAME_RE.match(name).group(1)) in wanted}
        if not files:
            print(f"error: none of {sorted(wanted)} have Markdown in {args.out_dir}",
                  file=sys.stderr)
            return 2
    if not files:
        print(f"error: no chapter-*.md files under {args.out_dir}", file=sys.stderr)
        return 2

    manifest = load_progress(args.progress, logger=logger)
    source = args.source or (manifest.source if manifest else "wuxiadreams")
    adapter = get_adapter(source)

    reports: list[ChapterReport] = []
    for name, path in files.items():
        report = validate_file(path, args, adapter)
        reports.append(report)
        logger.log(logging.ERROR if report.status == ERROR else logging.INFO,
                   "%s -> %s: %s", name, report.status, report.notes_text() or "clean")

    cross = check_against_manifest(files, manifest, args.raw_dir, reports, logger,
                                   restricted=bool(args.chapters))
    counts = {"ok": 0, "warn": 0, "error": 0, "missing": len(cross["not_converted"])}
    for report in reports:
        counts[report.status] = counts.get(report.status, 0) + 1
    payload = build_manifest(reports)
    restricted = bool(args.chapters)
    manifest_target = args.manifest or dd.MANIFEST_PATH
    # A restricted run only saw part of the collection, so it must not shrink the
    # shared manifest; write it only for a full sweep or an explicit --manifest.
    write_manifest = not restricted or args.manifest is not None
    if args.dry_run:
        print(f"\nvalidate.py --dry-run: checks ran, nothing written (would update "
              f"{manifest_target.name} and append {args.log.name})")
    else:
        if write_manifest:
            dd.atomic_write_json(manifest_target, payload)
            print(f"\nmanifest : {manifest_target} ({len(payload)} entries)")
        else:
            print(f"\nmanifest : {manifest_target} left untouched "
                  f"({len(payload)} entries from a restricted selection)")
        write_validation_log(args.log, reports, counts, cross, args)
        print(f"validation log: {args.log}")
    if args.json:
        dd.atomic_write_json(args.json, {"generated_utc": utc_now_iso(), "counts": counts,
                                         "cross_check": cross,
                                         "chapters": [{"n": r.n, "file": r.file,
                                                       "status": r.status, "words": r.words,
                                                       "title": r.title, "source": r.source,
                                                       "sha256": r.body_sha256,
                                                       "findings": [{"level": f.level,
                                                                     "code": f.code,
                                                                     "message": f.message}
                                                                    for f in r.findings]}
                                                      for r in sorted(reports,
                                                                      key=lambda x: x.n)]})
        print(f"json report : {args.json}")
    print_summary(reports, counts, cross, args)

    has_errors = counts.get("error", 0) > 0
    print(f"\nresult: {'FAIL' if has_errors else 'PASS'} "
          f"({counts.get('ok', 0)} ok / {counts.get('warn', 0)} warn / {counts.get('error', 0)} error)")
    return 1 if has_errors else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="validate.py",
        description="Validate the Markdown collection and emit logs/manifest.json.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--out-dir", type=Path, default=dd.ENG_DIR, help="Markdown directory")
    parser.add_argument("--progress", type=Path, default=dd.PROGRESS_PATH, help="manifest path")
    parser.add_argument("--raw-dir", type=Path, default=dd.RAW_DIR, help="cached HTML directory")
    parser.add_argument("--manifest", type=Path, default=None,
                        help="where the checksum manifest is written "
                             "(default logs/manifest.json; a --chapters run will not overwrite it)")
    parser.add_argument("--log", type=Path, default=dd.VALIDATION_LOG_PATH,
                        help="validation report file (appended)")
    parser.add_argument("--source", default=None,
                        help="adapter id naming the canonical source (used in source-url "
                             "hints only; SOURCE_PATTERNS decides which hosts are accepted)")
    parser.add_argument("--chapters", default=None, metavar="SPEC", help="restrict to numbers")
    parser.add_argument("--min-words", type=int, default=300, help="error below this word count")
    parser.add_argument("--warn-words", type=int, default=800, help="warn below this word count")
    parser.add_argument("--quote-tolerance", type=int, default=2,
                        help="allowed curly-quote count imbalance")
    parser.add_argument("--json", type=Path, default=None, metavar="PATH",
                        help="also write a machine-readable findings report here")
    parser.add_argument("--dry-run", action="store_true",
                        help="run all checks; write no files, no network")
    parser.add_argument("--verbose", action="store_true", help="console log level INFO")
    return parser


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\ninterrupted; no partial manifest was written", file=sys.stderr)
        raise SystemExit(130)
