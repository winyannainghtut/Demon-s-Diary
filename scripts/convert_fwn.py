#!/usr/bin/env python3
"""Deterministic HTML -> Markdown conversion for cached freewebnovel.net pages.

Reads ``logs/raw-fwn/{n}.html`` (as written by ``scripts/fetch_fwn.sh``), pulls the
story text out of the ``chapter-content`` container (matched by ``id``, else by
``class``), drops the site's own chrome, and writes
``eng-chapters/chapter-{n:04d}.md`` with the same frontmatter schema the published
tree already uses.

freewebnovel.net carries the **same** translation as wuxiadreams.com, so this is a
fill path for gap chapters only -- it never re-names, re-orders or re-numbers what
``convert.py`` already published. A few pages in that cache were fetched from
wuxiaworld.site, which is why the container is also matched by ``class``; the URL
each file came from is still taken from ``manifest.tsv``, never guessed.

Mechanical transform, same contract as ``convert.py``:

* only ``<p>`` inside the ``chapter-content`` container survives;
  ``<script>``/``<style>`` subtrees are removed before any text is read, and an
  inner ``<br>`` starts a new paragraph
* entities are unescaped, whitespace inside a paragraph is collapsed, the
  paragraph is stripped; wording is never changed and nothing is invented
* the heading is the page's own title text verbatim (``Chapter 1285: Secret Realm
  Opening``); with no title on the page the heading falls back to ``chapter-<n>``
* an existing target file is **skipped and reported**, never overwritten, unless
  ``--force`` is given
* ``logs/raw-fwn/`` is read-only here, and ``logs/raw/``, ``progress.json``,
  ``eng-chapters/`` and the bulk service are otherwise untouched

Because every step is a pure function of the cached bytes, re-running over the same
input reproduces identical files byte-for-byte. **No network access happens in this
script, not even outside ``--dry-run``.**

Examples::

    python3 scripts/convert_fwn.py --dry-run
    python3 scripts/convert_fwn.py --chapters 1285,1286 --out-dir /tmp/fwn-check
    python3 scripts/convert_fwn.py --chapters 1285-1293 --verbose
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from typing import Iterable, Optional, Sequence

if __package__ in (None, ""):  # allow "python3 scripts/convert_fwn.py"
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

#: Paths resolve against the repo root, never the caller's CWD.
SCRIPTS_DIR: Path = Path(__file__).resolve().parent
BASE_DIR: Path = SCRIPTS_DIR.parent
RAW_DIR: Path = BASE_DIR / "logs" / "raw-fwn"
MANIFEST_PATH: Path = RAW_DIR / "manifest.tsv"
ENG_DIR: Path = BASE_DIR / "eng-chapters"

#: Frontmatter values are fixed by the project spec and match every file already
#: in eng-chapters/ (see eng-chapters/chapter-0001.md). Key order is significant.
NOVEL_TITLE = "Demon's Diary"
NOVEL_AUTHOR = "Wang Yu"
LANGUAGE = "en"

#: The element this host puts the story body in.
CONTENT_ID = "chapter-content"

#: A paragraph shorter than this is not story text (empty, or stray punctuation).
MIN_PARAGRAPH_CHARS = 2

#: A paragraph carrying a sponsor mention is chrome only while it stays footer
#: sized; prose is free to mention Patreon inside dialogue, so the bare-word
#: rule below is capped at this length.
SPONSOR_FOOTER_MAX_CHARS = 240

FRONTMATTER_TEMPLATE = (
    "---\n"
    'novel: "{novel}"\n'
    'author: "{author}"\n'
    "chapter: {chapter}\n"
    "url_number: {url_number}\n"
    'language: "{language}"\n'
    'source: "{source}"\n'
    "---\n"
)

_DROP_TAGS = ("script", "style", "noscript", "iframe", "svg", "button", "nav",
              "aside", "footer", "header", "form", "select", "textarea")

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200d\ufeff\u00ad\u2060]")
_SPACE_LIKE_RE = re.compile(r"[\u00a0\u2000-\u200a\u202f\u205f\u3000\t\r\n\f\v]")
_RUN_RE = re.compile(r" {2,}")


# --------------------------------------------------------------------------
# The junk filter, in one auditable tuple.
# --------------------------------------------------------------------------

#: Translator-note prefixes, anchored at the paragraph start. Matched
#: case-sensitively: the host always writes them upper-cased, and a lowercase
#: "an:" / "ed." at the start of a sentence is prose, not a note.
NOTE_PREFIXES: tuple[str, ...] = (
    "TL", "T/L", "TN", "T/N", "N/T", "AN", "A/N", "NT", "ED", "EDITOR",
)

#: Same rule, spelled out, matched case-insensitively (too distinctive to collide).
NOTE_PHRASES: tuple[str, ...] = (
    "translator's note", "translator note", "translator\u2019s note",
    "author's note", "author note", "author\u2019s note", "editor's note",
    "editor\u2019s note", "tl note", "note from the translator",
)

#: Substrings that cannot occur in this novel's prose: the host's own reader UI,
#: its inline scripts/CSS, and its comment widget templates. Matched anywhere in
#: a paragraph at any length.
CHROME_MARKERS: tuple[str, ...] = (
    "Restore scroll position",
    "fwn_ui_theme",
    "document.cookie",
    "document.getelementbyid",
    "localstorage",
    "sessionstorage",
    "adddeventlistener",
    "box-sizing:border-box",
    "font-family:",
    "queueadload",
    "var m =",
    "function ()",
    "function(",
    "=> {",
    "</script",
    "<script",
    "$(",
    "aria-hidden=",
    "class=\"fwn-",
)

#: ``window.`` genuinely collides with prose ("he stepped past the window. It was
#: locked"), so it only counts as chrome when the paragraph also looks like code.
AMBIGUOUS_CHROME_MARKERS: tuple[str, ...] = ("window.",)
CODE_SHAPE_RE = re.compile(r"[=;{}]|\.href|\.setItem|\.getElement|\bfunction\b|\bvar\s")

#: Commercial/early-access vocabulary that is not story vocabulary. Matched
#: anywhere, at any length -- a novel does not advertise a Patreon page.
PROMO_MARKERS: tuple[str, ...] = (
    "discord.gg",
    "discordapp",
    "ko-fi",
    "kofi.com",
    "patreon.com",
    "Patreon page",
    "Patreon link",
    "my Patreon",
    "our Patreon",
    "on Patreon",
    "exclusively on Patreons",
    "become a patron",
    "Buy me a coffee",
    "buymeacoffee",
    "support our translator",
    "support the translator",
    "early access",
    "early-access",
    "premium chapter",
)

#: Paywall/offer words that drop a paragraph **only while it stays footer-sized**
#: (see SPONSOR_FOOTER_MAX_CHARS), so long dialogue is never caught.
#:
#: Deliberately excluded here, because this novel's prose really does use them:
#:   "tier 4" / "tier 3"  -- treasure and realm ranks ("a Tier 4 talisman")
#:   "patron"             -- ordinary English ("a patron of the Qing family")
#:   "discord"            -- ordinary English ("discord between the elders")
#: The bare word "patreon" is what the real footers use, and the site's Tier 4
#: note is already caught by the leading "TL:" rule, so none of them is needed to
#: clear the chrome.
SPONSOR_CUES: tuple[str, ...] = (
    "patreon",
    "patreons",
    "ko-fi",
    "free trial",
    "free-trial",
    "7-day trial",
    "7 days free",
    "click here",
    "audio version",
    "subscribe to",
    "bonus chapter",
    "advanced chapter",
    "ad-free",
)

#: Footer/sign-off lines, anchored at the paragraph start. Kept as prefixes so a
#: slightly reworded footer still matches ("...our novels" vs "...our novel").
FOOTER_LEADS: tuple[str, ...] = (
    "thank you for support",
    "thanks for reading",
    "thanks for the support",
    "find out what happens next",
    "see what happens next",
    "to find out what happens",
    "to see what happens next",
    "what happens next in chapter",
    "great news!",
    "dear readers",
    "if you enjoy this chapter",
    "please support",
    "please check out",
    "click here to access",
)

#: Acronym notes ("TL:", "T/N :", "TN:") -- case-sensitive on purpose, so a
#: sentence opening "An" or "Ed." is not mistaken for a note.
_NOTE_PREFIX_RE = re.compile(
    r"^(?:%s)\s*[:\uff1a.]" % "|".join(re.escape(p)
                                      for p in sorted(NOTE_PREFIXES, key=len,
                                                      reverse=True)))
#: Spelled-out notes ("Translator note", "Author's Note") -- distinctive enough to
#: match either case, and not required to carry a colon.
_NOTE_PHRASE_RE = re.compile(
    r"^(?:%s)\b" % "|".join(re.escape(p) for p in NOTE_PHRASES), re.IGNORECASE)


@dataclass(frozen=True)
class JunkRule:
    """One drop rule, so a removed paragraph can always be explained."""

    kind: str
    description: str


RULE_NOTE = JunkRule("note_prefix", "leading translator note (TL:/T/N:/...)")
RULE_CHROME = JunkRule("chrome_marker", "reader UI / inline script or CSS fragment")
RULE_PROMO = JunkRule("promo_marker", "sponsor / early-access call to action")
RULE_FOOTER = JunkRule("footer_lead", "footer sign-off line")
RULE_SPONSOR_SHORT = JunkRule("short_sponsor", "footer-sized paragraph with a sponsor mention")
RULE_SHORT = JunkRule("too_short", "empty or under the minimum paragraph length")

#: The rules a paragraph can be dropped by, in evaluation order (used for report
#: ordering only -- a paragraph is labelled by the first rule it matches).
JUNK_RULES: tuple[JunkRule, ...] = (
    RULE_NOTE, RULE_CHROME, RULE_PROMO, RULE_FOOTER, RULE_SPONSOR_SHORT, RULE_SHORT,
)


def junk_reason(text: str) -> Optional[JunkRule]:
    """Return the rule that drops ``text``, or None when it is story text.

    Matching is deliberately anchored for notes and footers and substring-based
    only for tokens that carry no plausible narrative meaning, so ordinary prose
    that merely mentions Patreon inside dialogue survives.
    """
    if not text:
        return RULE_SHORT
    stripped = text.strip()
    if len(stripped) < MIN_PARAGRAPH_CHARS:
        return RULE_SHORT
    if _NOTE_PREFIX_RE.match(stripped) or _NOTE_PHRASE_RE.match(stripped):
        return RULE_NOTE
    probe = stripped.lower()
    for marker in CHROME_MARKERS:
        if marker.lower() in probe:
            return RULE_CHROME
    if any(m.lower() in probe for m in AMBIGUOUS_CHROME_MARKERS):
        # "the window. It stuck" is prose; "window.location.href = x" is not.
        compact = CODE_SHAPE_RE.search(stripped)
        if compact and re.search(r"\bwindow\.\w", stripped):
            return RULE_CHROME
    for marker in PROMO_MARKERS:
        if marker.lower() in probe:
            return RULE_PROMO
    head = probe[:40]
    if any(head.startswith(lead.lower()) for lead in FOOTER_LEADS):
        return RULE_FOOTER
    if len(stripped) <= SPONSOR_FOOTER_MAX_CHARS:
        # Footer-sized only: a long paragraph that merely mentions Patreon inside
        # dialogue is story text and must survive.
        if any(cue in probe for cue in SPONSOR_CUES):
            return RULE_SPONSOR_SHORT
    return None


# --------------------------------------------------------------------------
# HTML -> paragraphs
# --------------------------------------------------------------------------


def normalize_paragraph(text: str) -> str:
    """Unescape, collapse whitespace and strip one paragraph (no re-wrapping)."""
    text = unescape(text)
    text = _ZERO_WIDTH_RE.sub("", text)
    text = _SPACE_LIKE_RE.sub(" ", text)
    return _RUN_RE.sub(" ", text).strip()


def _emit_block(node: Tag, out: list[str], dropped: dict[str, int]) -> None:
    """Append ``node``'s text to ``out``, split at every ``<br>``."""
    for br in node.find_all("br"):
        br.replace_with("\ue000")  # sentinel that cannot occur in the source
    for chunk in node.get_text().split("\ue000"):
        cleaned = normalize_paragraph(chunk)
        if len(cleaned) < MIN_PARAGRAPH_CHARS:
            if cleaned:
                dropped[RULE_SHORT.kind] += 1
            continue
        reason = junk_reason(cleaned)
        if reason is not None:
            dropped[reason.kind] += 1
            continue
        out.append(cleaned)


def find_container(soup: BeautifulSoup) -> Optional[Tag]:
    """The story container, matched by ``id`` first and then by ``class``.

    ``wuxiaworld.site`` carries no id on its container and emits an *empty*
    ``article.chapter-content`` skeleton ahead of the populated one, so the class
    match has to be the candidate that actually holds paragraphs rather than the
    first one in document order.
    """
    container = soup.find(id=CONTENT_ID)
    if container is not None:
        return container
    candidates = soup.find_all(class_=CONTENT_ID)
    for candidate in candidates:
        if candidate.find("p") is not None:
            return candidate
    return candidates[0] if candidates else None


def extract_paragraphs(html: str) -> tuple[list[str], dict[str, int]]:
    """Pull the story paragraphs out of the chapter-content container.

    Returns the surviving paragraphs and a per-rule count of what was dropped.
    """
    soup = BeautifulSoup(html, "html.parser")
    dropped: dict[str, int] = {rule.kind: 0 for rule in JUNK_RULES}
    container = find_container(soup)
    if container is None:
        return [], dropped
    for tag in container(_DROP_TAGS):
        tag.decompose()
    # Leaf <p> nodes only, so a malformed nested <p> is never counted twice.
    paragraphs = [p for p in container.find_all("p") if p.find("p") is None]
    out: list[str] = []
    if paragraphs:
        for p in paragraphs:
            _emit_block(p, out, dropped)
    else:
        # Hosts occasionally ship bare text/section runs; keep them in document
        # order rather than losing the chapter.
        for child in container.find_all(recursive=False):
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                cleaned = normalize_paragraph(str(child))
                if len(cleaned) >= MIN_PARAGRAPH_CHARS and junk_reason(cleaned) is None:
                    out.append(cleaned)
            elif isinstance(child, Tag):
                _emit_block(child, out, dropped)
    return out, dropped


def extract_title(html: str) -> Optional[str]:
    """The chapter title the page itself shows, verbatim.

    Prefers the reader ``<h1>``, else ``<title>`` with the site framing removed.
    Returns None when the page carries no title at all -- the caller then falls
    back to ``chapter-<n>`` rather than inventing wording.
    """
    soup = BeautifulSoup(html, "html.parser")
    container = soup.find(id=CONTENT_ID)
    scopes: list[Tag] = []
    if container is not None:
        scopes.append(container)
    scopes.append(soup)
    for scope in scopes:
        for h in scope.find_all(["h1", "h2"]):
            text = normalize_paragraph(h.get_text())
            if text and not _is_site_framing(text):
                return text
    tag = soup.find("title")
    if tag is not None:
        text = normalize_paragraph(tag.get_text())
        for suffix in ("| FreeWebNovel", "- FreeWebNovel", "| Free Web Novel",
                       "- Free Web Novel"):
            index = text.find(suffix)
            if index != -1:
                text = text[:index]
        # "Demon's Diary: Chapter 1285: Secret Realm Opening" -> drop the novel
        # framing only, never the chapter wording.
        if text.lower().startswith("demon") and ":" in text:
            text = text.split(":", 1)[1]
        text = text.strip(" -|:")
        # A bare series name is not a chapter title: report no title and let the
        # caller fall back to chapter-<n>.
        if text and not _is_site_framing(text):
            return text
    return None


def _is_site_framing(text: str) -> bool:
    """Reject headings that are the series name or a widget label, not a title."""
    probe = text.strip().lower()
    if probe in ("demon's diary", "demon\u2019s diary", "chapter comments 0"):
        return True
    if "free web novel" in probe or probe.startswith("welcome to"):
        return True
    return bool(_NOTE_PHRASE_RE.match(probe))


def word_count(paragraphs: Sequence[str]) -> int:
    return sum(len(p.split()) for p in paragraphs)


# --------------------------------------------------------------------------
# Manifest + discovery
# --------------------------------------------------------------------------


class ManifestError(RuntimeError):
    """The manifest is unreadable or malformed -- a real error, exit non-zero."""


@dataclass(frozen=True)
class ManifestRow:
    title_number: int
    slug: str
    url: Optional[str]
    http: str
    sha256: str


def parse_manifest(path: Path) -> dict[int, ManifestRow]:
    """Read ``manifest.tsv`` into title_number -> row.

    A missing file is not an error (the cache may be keyed only by .html names);
    an unreadable or malformed one is, so a typo in --manifest cannot silently
    drop every URL.
    """
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ManifestError(f"cannot read {path}: {exc.__class__.__name__}") from exc
    rows: dict[int, ManifestRow] = {}
    lines = [line for line in raw.splitlines() if line.strip()]
    if not lines:
        return {}
    if not lines[0].lower().startswith("title_number"):
        raise ManifestError(f"{path} has no 'title_number' header row")
    for line in lines[1:]:
        cols = line.split("\t")
        try:
            title_number = int(cols[0].strip())
        except ValueError:
            raise ManifestError(f"{path}: bad title_number {cols[0]!r}") from None
        slug = cols[1].strip() if len(cols) > 1 else ""
        url = cols[2].strip() if len(cols) > 2 else ""
        http = cols[3].strip() if len(cols) > 3 else ""
        sha = cols[5].strip() if len(cols) > 5 else ""
        rows[title_number] = ManifestRow(title_number, slug, url or None, http, sha)
    return rows


def discover_raw(raw_dir: Path) -> dict[int, Path]:
    """Map cached ``<n>.html`` files to their paths.

    ``*.part`` (in-flight fetches) and non-numeric names are ignored, and a
    numeric collision keeps the lowest stem so the run stays deterministic.
    """
    if not raw_dir.is_dir():
        return {}
    found: dict[int, Path] = {}
    for path in sorted(raw_dir.glob("*.html")):
        stem = path.stem
        if not stem.isdigit():
            continue
        number = int(stem)
        found.setdefault(number, path)
    return found


def parse_chapter_spec(spec: str) -> set[int]:
    """Parse ``1,2,3`` / ``10-14`` / ``1,5-7,20`` into an explicit set."""
    numbers: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start, _, end = part.partition("-")
            try:
                first, last = int(start), int(end)
            except ValueError:
                raise ValueError(f"bad chapter range {part!r}") from None
            if first > last:
                first, last = last, first
            numbers.update(range(first, last + 1))
        else:
            try:
                numbers.add(int(part))
            except ValueError:
                raise ValueError(f"bad chapter number {part!r}") from None
    if not numbers:
        raise ValueError(f"chapter spec {spec!r} selects nothing")
    return numbers


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------


def render_markdown(number: int, title: Optional[str], source_url: str,
                    paragraphs: Sequence[str]) -> str:
    """Compose the final file text (pure function of the parsed inputs)."""
    heading = title.strip() if title else f"chapter-{number}"
    front = FRONTMATTER_TEMPLATE.format(
        novel=NOVEL_TITLE, author=NOVEL_AUTHOR, chapter=number, url_number=number,
        language=LANGUAGE, source=source_url.replace('"', '\\"'))
    body = "\n\n".join(paragraphs)
    return f"{front}# {heading}\n\n{body}\n"


def out_path_for(out_dir: Path, number: int) -> Path:
    return out_dir / f"chapter-{number:04d}.md"


# --------------------------------------------------------------------------
# Conversion
# --------------------------------------------------------------------------


@dataclass
class Result:
    number: int
    status: str
    target: Optional[Path] = None
    words: int = 0
    paragraphs: int = 0
    dropped: dict[str, int] = field(default_factory=dict)
    detail: str = ""


STATUS_CONVERTED = "converted"
STATUS_WOULD_WRITE = "would-write"
STATUS_EXISTS = "skipped-existing"
STATUS_MISSING_RAW = "missing-raw"
STATUS_NOT_OK = "skipped-non-200"
STATUS_NO_URL = "skipped-no-source-url"
STATUS_EMPTY = "failed-no-story-text"
STATUS_ERROR = "failed-read-error"


def convert_one(number: int, raw: Path, row: Optional[ManifestRow], out_dir: Path,
                force: bool, dry_run: bool) -> Result:
    """Convert one cached page; never raises for expected outcomes."""
    target = out_path_for(out_dir, number)
    if row is not None and row.http and row.http != "200":
        return Result(number, STATUS_NOT_OK, target=target, detail=f"http={row.http}")
    if target.exists() and not force:
        return Result(number, STATUS_EXISTS, target=target,
                      detail="exists (use --force to overwrite)")
    try:
        html = raw.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return Result(number, STATUS_ERROR, target=target,
                      detail=f"{exc.__class__.__name__}: {exc.filename or raw}")
    url = row.url if row else None
    if not url:
        # The source column is a citation. With no manifest row there is nothing
        # observed to cite, and a constructed URL would be an invented claim.
        return Result(number, STATUS_NO_URL, target=target,
                      detail="no row in manifest.tsv")
    paragraphs, dropped = extract_paragraphs(html)
    dropped = {k: v for k, v in dropped.items() if v}
    if not paragraphs:
        return Result(number, STATUS_EMPTY, target=target, dropped=dropped,
                      detail=f"{CONTENT_ID} container yielded no story paragraphs")
    text = render_markdown(number, extract_title(html), url, paragraphs)
    if not dry_run:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        except OSError as exc:
            return Result(number, STATUS_ERROR, target=target,
                          detail=f"{exc.__class__.__name__}: {exc.filename or target}")
    return Result(number, STATUS_WOULD_WRITE if dry_run else STATUS_CONVERTED,
                  target=target, words=word_count(paragraphs),
                  paragraphs=len(paragraphs), dropped=dropped)


def plan_numbers(cached: Iterable[int], rows: Iterable[int],
                 spec: Optional[set[int]]) -> list[int]:
    """Every number this run knows about, ascending; ``spec`` narrows it."""
    universe = set(cached) | set(rows)
    if spec is not None:
        universe = spec
    return sorted(universe)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="convert_fwn.py",
        description="Convert cached freewebnovel.net HTML to Markdown "
                    "(offline, deterministic).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR,
                        help="directory of cached <n>.html pages")
    parser.add_argument("--out-dir", type=Path, default=ENG_DIR,
                        help="Markdown output directory")
    parser.add_argument("--manifest", type=Path, default=MANIFEST_PATH,
                        help="fetch_fwn.sh manifest providing each chapter's URL")
    parser.add_argument("--chapters", default=None, metavar="SPEC",
                        help="explicit selection, e.g. 1285,1286 or 1285-1293")
    parser.add_argument("--force", action="store_true",
                        help="overwrite an existing target instead of skipping it")
    parser.add_argument("--dry-run", action="store_true",
                        help="report what would be written; write nothing")
    parser.add_argument("--verbose", action="store_true",
                        help="per-chapter rows, drop reasons and skipped details")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    spec: Optional[set[int]] = None
    if args.chapters:
        try:
            spec = parse_chapter_spec(args.chapters)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    try:
        rows = parse_manifest(args.manifest)
    except ManifestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    cached = discover_raw(args.raw_dir)

    numbers = plan_numbers(cached, rows, spec)
    results: list[Result] = []
    for number in numbers:
        raw = cached.get(number)
        row = rows.get(number)
        if raw is None:
            reason = ("listed in manifest but not cached" if row is not None
                      else "not cached")
            results.append(Result(number, STATUS_MISSING_RAW,
                                  target=out_path_for(args.out_dir, number),
                                  detail=reason))
            continue
        results.append(convert_one(number, raw, row, args.out_dir, args.force,
                                   args.dry_run))

    counts: dict[str, int] = {}
    for res in results:
        counts[res.status] = counts.get(res.status, 0) + 1
    totals = {rule.kind: 0 for rule in JUNK_RULES}
    for res in results:
        for kind, n in res.dropped.items():
            totals[kind] = totals.get(kind, 0) + n

    header = f"{'chapter':>8}  {'status':<20} {'paras':>6} {'words':>6}  target"
    print(header)
    print("-" * len(header))
    for res in results:
        if not args.verbose and res.status == STATUS_MISSING_RAW:
            continue
        target = res.target.name if res.target else "-"
        line = (f"{res.number:>8}  {res.status:<20} {res.paragraphs:>6} "
                f"{res.words:>6}  {target}")
        if res.detail:
            line += f"  [{res.detail}]"
        print(line)

    print("-" * len(header))
    print(f"cached-raw={len(cached)} manifest-rows={len(rows)} "
          f"considered={len(numbers)}")
    for status in (STATUS_CONVERTED, STATUS_WOULD_WRITE, STATUS_EXISTS,
                   STATUS_MISSING_RAW, STATUS_NOT_OK, STATUS_NO_URL, STATUS_EMPTY,
                   STATUS_ERROR):
        if counts.get(status):
            print(f"  {status:<20} {counts[status]}")
    if args.dry_run:
        print("dry-run: nothing written")
    else:
        print(f"written to {args.out_dir}")
    if any(totals.values()):
        print("dropped paragraphs: " + ", ".join(
            f"{kind}={totals[kind]}" for kind in sorted(totals) if totals[kind]))

    failures = sum(counts.get(s, 0) for s in (STATUS_EMPTY, STATUS_ERROR))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
