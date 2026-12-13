#!/usr/bin/env python3
"""Deterministic HTML -> Markdown conversion for cached chapter pages.

Reads ``logs/raw/{n}.html`` (as written by ``download.py``), pulls the story text
out of the adapter's content container, and writes
``eng-chapters/chapter-{n:04d}.md`` with fixed frontmatter.

The transform is deliberately mechanical — it is a *retrieval* toolkit, not an
editor:

* only the container's paragraphs survive; scripts, styles, ad placeholders and
  navigation chrome are dropped before any text is read
* ``<p>`` is one paragraph and an inner ``<br>`` starts a new one
* whitespace inside a paragraph is collapsed and the paragraph is stripped, but
  lines are never re-joined or re-wrapped
* entities are unescaped, curly quotes are kept verbatim, wording is never
  changed, and nothing is added (no summaries, no notes, no headings)

Because every step is a pure function of the cached bytes, re-running over the
same input reproduces the identical file byte-for-byte. ``logs/raw/`` is strictly
read-only here — it belongs to the concurrent ``demons-diary-bulk`` service.
**No network access happens in this script, not even outside ``--dry-run``.**

Naming modes
------------
Default (no ``--title-map``): files are named by URL number, ``chapter-{url}.md``,
with ``chapter: {url}`` in the frontmatter — unchanged historic behaviour.

With ``--title-map logs/titlenum.json`` (written by ``gapcheck.py``) outputs are
named by the chapter number the page *title* claims, which is what a citation
needs once the two numbering schemes drift apart:

* ``chapter-{actual:04d}.md`` for the lowest URL page carrying that number
* ``chapter-{actual:04d}-part{url:04d}.md`` for further pages sharing it (split
  sub-parts, e.g. "Chapter 17 (Part Two)" living on url-18)
* frontmatter ``chapter:`` holds the actual number and ``url_number:`` the page
  the bytes came from, so a reader can always get back to the source URL
* an existing target is a **hard error** (exit non-zero, file untouched) unless
  ``--force`` — renamed outputs must never clobber content silently
* ``--chapters`` still selects **URL** numbers (that is what the cache is keyed by)

Examples::

    python3 scripts/convert.py --chapters 1,2,3
    python3 scripts/convert.py --dry-run          # preview, write nothing
    python3 scripts/convert.py --title-map logs/titlenum.json --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Optional, Sequence

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import ddcommon as dd
from ddcommon import (STATUS_DOWNLOADED, ExtractedChapter, ProgressFile, get_adapter,
                      load_progress, setup_logging)

#: Frontmatter values are fixed by the project spec (metadata.json stores the
#: full pen name "Wang Yu (忘语)"; the frontmatter uses the ASCII form).
NOVEL_TITLE = "Demon's Diary"
NOVEL_AUTHOR = "Wang Yu"
LANGUAGE = "en"

#: ``{url_line}`` is empty unless --title-map is in use, so default-mode output
#: stays byte-identical to the original spec frontmatter.
FRONTMATTER_TEMPLATE = (
    "---\n"
    'novel: "{novel}"\n'
    'author: "{author}"\n'
    "chapter: {chapter}\n"
    "{url_line}"
    'language: "{language}"\n'
    'source: "{source}"\n'
    "---\n"
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="convert.py",
        description="Convert cached chapter HTML to Markdown (offline, deterministic).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--source", default=None,
                        help="adapter id (default: read from progress.json)")
    parser.add_argument("--url-pattern", default=None, help="override adapter chapter URL pattern")
    parser.add_argument("--progress", type=Path, default=dd.PROGRESS_PATH, help="manifest path")
    parser.add_argument("--raw-dir", type=Path, default=dd.RAW_DIR, help="cached HTML directory")
    parser.add_argument("--out-dir", type=Path, default=dd.ENG_DIR, help="Markdown output directory")
    parser.add_argument("--chapters", default=None, metavar="SPEC",
                        help="explicit selection, e.g. 1,2,3 or 1-10")
    parser.add_argument("--limit", type=int, default=None, help="max chapters this run")
    parser.add_argument("--all-downloaded", action="store_true",
                        help="convert every downloaded chapter (ignore --limit)")
    parser.add_argument("--include-errors", action="store_true",
                        help="also try rows marked error (raw HTML may still be usable)")
    parser.add_argument("--title-map", type=Path, default=None, metavar="PATH",
                        help="gapcheck titlenum.json: name outputs by ACTUAL chapter number "
                             "(chapter-0017.md), splitting shared numbers as "
                             "chapter-0017-part0018.md and adding a url_number frontmatter field")
    parser.add_argument("--force", action="store_true",
                        help="with --title-map: allow overwriting existing targets "
                             "(default: refuse and exit non-zero)")
    parser.add_argument("--stdout", action="store_true",
                        help="print the Markdown instead of writing files")
    parser.add_argument("--dry-run", action="store_true",
                        help="report what would be written; write nothing")
    parser.add_argument("--verbose", action="store_true", help="console log level INFO")
    return parser


def out_path_for(out_dir: Path, number: int) -> Path:
    return out_dir / f"chapter-{number:04d}.md"


def part_path_for(out_dir: Path, actual: int, url_number: int) -> Path:
    """Second and later pages that share one actual chapter number."""
    return out_dir / f"chapter-{actual:04d}-part{url_number:04d}.md"


def load_title_map(path: Path) -> dict[int, int]:
    """Read ``url_to_title_number`` out of a gapcheck ``titlenum.json``.

    Raises ValueError when the file is unreadable or holds no usable mapping, so
    a typo in --title-map can never silently rename the whole collection.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc.__class__.__name__}") from exc
    except ValueError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from exc
    table = data.get("url_to_title_number") if isinstance(data, dict) else None
    if not isinstance(table, dict) or not table:
        raise ValueError(f"{path} has no non-empty 'url_to_title_number' object "
                         f"(run scripts/gapcheck.py to create it)")
    mapping: dict[int, int] = {}
    for key, value in table.items():
        try:
            url_number, actual = int(key), int(value)
        except (TypeError, ValueError):
            continue
        if url_number > 0 and actual > 0:
            mapping[url_number] = actual
    if not mapping:
        raise ValueError(f"{path} contains no positive integer url->actual pairs")
    return mapping


def plan_output_names(pairs: Sequence[tuple[int, Optional[str]]], title_map: dict[int, int],
                      out_dir: Path, logger: logging.Logger) -> tuple[dict[int, tuple[int, Path]],
                                                                       list[str]]:
    """Name every output by its ACTUAL chapter number, disambiguating sub-parts.

    The lowest URL page carrying an actual number keeps the plain name
    (``chapter-0017.md``); any further page with the same actual number is a split
    sub-part and is written as ``chapter-0017-part0018.md``, the URL number being
    the suffix. Chapters absent from the map fall back to their URL number and are
    reported, never dropped.
    """
    groups: dict[int, list[int]] = defaultdict(list)
    for url_number, _url in pairs:
        actual = title_map.get(url_number)
        if actual is None:
            logger.warning("title map has no entry for url-%d; naming it by its URL number",
                           url_number)
            actual = url_number
        groups[actual].append(url_number)
    plan: dict[int, tuple[int, Path]] = {}
    notes: list[str] = []
    for actual, urls in groups.items():
        urls.sort()
        for position, url_number in enumerate(urls):
            if position == 0:
                target = out_path_for(out_dir, actual)
            else:
                target = part_path_for(out_dir, actual, url_number)
                notes.append(f"url-{url_number} shares Chapter {actual} with url-{urls[0]} "
                             f"-> {target.name}")
            plan[url_number] = (actual, target)
    return plan, notes


def resolve_source_url(number: int, entry_url: Optional[str], adapter: dd.Adapter) -> str:
    """Canonical chapter URL: the manifest value, else the adapter pattern."""
    if entry_url and adapter.looks_like_chapter_url(entry_url):
        return entry_url
    return adapter.chapter_url(number)


def render_markdown(actual: int, title: Optional[str], source_url: str,
                    extracted: ExtractedChapter, url_number: Optional[int] = None) -> str:
    """Compose the final file text from parsed chapter data (pure function).

    ``chapter:`` always carries the number to cite (the actual title number in
    ``--title-map`` mode, the URL number otherwise); ``url_number:`` is added only
    when they differ in meaning, i.e. in ``--title-map`` mode.
    """
    heading = (title or extracted.title or f"Chapter {actual}").strip()
    front = FRONTMATTER_TEMPLATE.format(
        novel=NOVEL_TITLE, author=NOVEL_AUTHOR, chapter=actual,
        url_line="" if url_number is None else f"url_number: {url_number}\n",
        language=LANGUAGE, source=source_url.replace('"', '\\"'))
    body = "\n\n".join(extracted.paragraphs)
    return f"{front}# {heading}\n\n{body}\n"


def select_chapters(manifest: Optional[ProgressFile], args: argparse.Namespace,
                    raw_dir: Path, logger: logging.Logger) -> list[tuple[int, Optional[str]]]:
    """Return ``(chapter_number, manifest_url)`` pairs to convert."""
    wanted = None if not args.chapters else set(dd.parse_int_list(args.chapters))
    pairs: list[tuple[int, Optional[str]]] = []
    seen: set[int] = set()

    if manifest is not None:
        accepted = {STATUS_DOWNLOADED} | ({"error"} if args.include_errors else set())
        for entry in manifest.entries():
            if entry.status not in accepted:
                continue
            if wanted is not None and entry.n not in wanted:
                continue
            if not (raw_dir / f"{entry.n}.html").exists():
                logger.warning("chapter-%d marked %s but %s/%d.html is absent",
                               entry.n, entry.status, raw_dir.name, entry.n)
                continue
            pairs.append((entry.n, entry.url))
            seen.add(entry.n)

    # Raw files that the manifest does not know about (e.g. a manual curl).
    for path in sorted(raw_dir.glob("*.html")):
        if not path.stem.isdigit():
            continue
        number = int(path.stem)
        if number in seen or (wanted is not None and number not in wanted):
            continue
        if manifest is not None:
            logger.info("chapter-%d has cached HTML but no manifest row; converting from pattern",
                        number)
        pairs.append((number, None))

    pairs.sort(key=lambda item: item[0])
    if args.limit is not None and not args.all_downloaded:
        pairs = pairs[: max(args.limit, 0)]
    return pairs


def convert_one(url_number: int, url: Optional[str], actual: int, target: Path,
                by_actual: bool, raw_dir: Path, adapter: dd.Adapter,
                args: argparse.Namespace,
                logger: logging.Logger) -> tuple[str, int, str, list[str]]:
    """Convert one cached page. Returns ``(status, words, title, notes)``.

    ``by_actual`` marks ``--title-map`` mode, where an existing target is a hard
    error unless ``--force``: renamed outputs must never clobber a file that may
    already carry different content.
    """
    path = raw_dir / f"{url_number}.html"
    try:
        html = path.read_text(encoding="utf-8")
    except OSError as exc:
        return "error", 0, "", [f"cannot read raw file: {exc.__class__.__name__}"]
    except UnicodeDecodeError:
        return "error", 0, "", ["raw file is not valid UTF-8 (re-download it)"]

    extracted = adapter.extract(html)
    notes = list(extracted.notes)
    if not extracted.container_found:
        return "error", 0, extracted.title or "", notes
    if not extracted.paragraphs:
        return "error", 0, extracted.title or "", notes or ["no paragraphs"]

    source_url = resolve_source_url(url_number, url, adapter)
    title = extracted.title
    if not title:
        notes.append("title missing; used numeric fallback")
    text = render_markdown(actual, title, source_url, extracted,
                           url_number=url_number if by_actual else None)
    words = sum(dd.word_count(p) for p in extracted.paragraphs)

    if args.stdout:
        sys.stdout.write(text)
        return "ok", words, title or "", notes
    if by_actual and target.exists() and not args.force:
        return ("collision", words, title or "",
                [f"{target.name} already exists; refusing to overwrite (use --force)"])
    if args.dry_run:
        logger.info("would write %s (%d words)", target.name, words)
        return "dry-run", words, title or "", notes
    dd.atomic_write_text(target, text)
    logger.info("wrote %s (%d words, %d paragraphs) from url-%d", target.name, words,
                len(extracted.paragraphs), url_number)
    return "ok", words, title or "", notes


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logger = setup_logging("convert",
                           level=logging.DEBUG if args.verbose else logging.INFO,
                           console_level=logging.INFO if args.verbose else logging.WARNING)

    manifest = load_progress(args.progress, logger=logger)
    source = args.source or (manifest.source if manifest else "wuxiadreams")
    try:
        adapter = get_adapter(source, chapter_url_pattern=args.url_pattern)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    title_map: Optional[dict[int, int]] = None
    if args.title_map is not None:
        try:
            title_map = load_title_map(args.title_map)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            logger.error("title map unusable: %s", exc)
            return 2
        logger.info("title map loaded from %s: %d url->actual pair(s)", args.title_map,
                    len(title_map))

    if not args.raw_dir.exists():
        print(f"error: raw cache {args.raw_dir} does not exist — run scripts/download.py first",
              file=sys.stderr)
        return 2

    pairs = select_chapters(manifest, args, args.raw_dir, logger)
    if not pairs:
        print("nothing to convert: no cached chapter HTML matched the selection")
        return 0

    by_actual = title_map is not None
    if by_actual:
        plan, split_notes = plan_output_names(pairs, title_map or {}, args.out_dir, logger)
    else:
        plan = {url_number: (url_number, out_path_for(args.out_dir, url_number))
                for url_number, _url in pairs}
        split_notes = []

    if not (args.dry_run or args.stdout):
        dd.ensure_dirs(args.out_dir)

    rows: list[tuple[object, ...]] = []
    tally = {"ok": 0, "dry-run": 0, "error": 0, "collision": 0}
    for url_number, url in pairs:
        actual, target = plan[url_number]
        status, words, title, notes = convert_one(url_number, url, actual, target, by_actual,
                                               args.raw_dir, adapter, args, logger)
        tally[status] = tally.get(status, 0) + 1
        rows.append((url_number, actual, target.name, status, words,
                     (title[:40] + "…") if len(title) > 41 else title, "; ".join(notes)))
        for note in notes:
            logger.warning("url-%d: %s", url_number, note)

    if not args.stdout:
        print(f"\nconvert.py ({'dry run' if args.dry_run else 'written'}) -> {args.out_dir}"
              + (f"  [named by actual chapter number via {args.title_map}]" if by_actual else ""))
        print(dd.format_table(["url", "actual", "file", "status", "words", "title", "notes"], rows))
        if split_notes:
            print(f"sub-part splits: {len(split_notes)} page(s) share an actual number")
            for note in split_notes[:10]:
                print(f"  - {note}")
            if len(split_notes) > 10:
                print(f"  … (+{len(split_notes) - 10} more)")
        blocked = tally["error"] + tally["collision"]
        print(f"converted {sum(v for k, v in tally.items() if k not in ('error', 'collision'))}"
              f" chapter(s); errors: {tally['error']}; refused overwrites: {tally['collision']}")
        if tally["collision"]:
            print("hint: pass --force to overwrite, or remove the stale targets first",
                  file=sys.stderr)
        return 0 if blocked == 0 else 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\ninterrupted; each Markdown file is written atomically, so completed "
              "chapters are intact", file=sys.stderr)
        raise SystemExit(130)
