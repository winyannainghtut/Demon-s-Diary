#!/usr/bin/env python3
"""Report the drift between WuxiaDreams *URL* numbers and real *title* numbers.

Chapter URLs are numbered 1..1276 contiguously, but the titles printed on the
pages drift ahead: ``chapter-1276`` renders "Chapter 1284" and ``chapter-1200``
renders "Chapter 1208". The cause is sub-part chapters — a story chapter split
across pages ("Awakening (Part One/Two/3)") — plus occasional extra or renumbered
entries, so a URL index is not a stable citation for a chapter. This script reads
the already-cached HTML and quantifies the relationship so gap analysis and
downstream citation can use real title numbers instead of URL ones.

For every ``logs/raw/{n}.html`` it takes the page title, pulls the integer out of
patterns like ``Chapter <k>``, and records which titles are sub-parts. Then it
answers:

* **(a)** the current offset ``real - url`` at the highest cached URL number
* **(b)** which real numbers are *skipped* (consecutive pages whose real numbers
  jump by more than one), plus the opposite effect — one real number claimed by
  several URL pages (sub-parts sharing a number)
* **(c)** cached count, first/last real title number, and how many real numbers in
  ``1..max_real`` never appear on any cached page

**No network access happens in this script, not even outside ``--dry-run``**: it is
a pure analysis of the local cache, so it is safe to run while ``bulk_run.sh`` is
downloading. Each file is read once and unreadable or numberless pages are
reported rather than fatal. ``progress.json`` is read **only**, never written.

Two optional artefacts feed the rest of the pipeline:

* ``--emit-mapping PATH`` — CSV with header
  ``url_number,actual_chapter_number,chapter_title,source_url,validation_status``,
  one row per URL known from the cache or the manifest. ``validation_status``
  mirrors progress.json (``downloaded`` -> ``ok``, plus ``pending``/``error``/
  ``missing``); a URL above ``--last-known-url`` can never become ok, so it is
  reported ``missing`` (absent_from_source).
* ``--emit-missing PATH`` — JSON for every actual number in ``1..expected`` that no
  cached page carries, each with a reason: ``merged_subpart_covered``,
  ``absent_from_source`` or ``not_yet_cached``. **Merge is asserted only from titles
  that carry part labels**; numbering drift on its own is never classed as a merge
  and is reported separately as offset steps and skipped-number jumps.

Example::

    python3 scripts/gapcheck.py                 # analyse cache, write titlenum.json
    python3 scripts/gapcheck.py --dry-run       # print the summary only
    python3 scripts/gapcheck.py --show-all      # full url -> real table
    python3 scripts/gapcheck.py --emit-mapping --emit-missing
"""

from __future__ import annotations

import argparse
import bisect
import csv
import io
import json
import logging
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from html import unescape
from pathlib import Path
from typing import Optional, Sequence

if __package__ in (None, ""):  # allow "python3 scripts/gapcheck.py" and "import gapcheck"
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import ddcommon as dd
from ddcommon import (METADATA_PATH, PROGRESS_PATH, RAW_DIR, Adapter, atomic_write_json,
                      atomic_write_text, ensure_dirs, format_ranges, format_table,
                      get_adapter, load_progress, setup_logging, utc_now_iso)

#: Output of this script: url_n -> real title number, sub-part list, analysis.
TITLENUM_PATH: Path = dd.LOGS_DIR / "titlenum.json"
#: Default destinations for --emit-mapping / --emit-missing.
MAPPING_CSV_PATH: Path = dd.LOGS_DIR / "url_to_actual.csv"
MISSING_JSON_PATH: Path = dd.LOGS_DIR / "missing_chapters.json"

#: Exact CSV header required by the owner spec.
MAPPING_COLUMNS: tuple[str, ...] = ("url_number", "actual_chapter_number", "chapter_title",
                                    "source_url", "validation_status")
#: The only three reasons an actual chapter number may be reported missing.
REASON_MERGED = "merged_subpart_covered"
REASON_ABSENT = "absent_from_source"
REASON_NOT_CACHED = "not_yet_cached"
MISSING_REASONS: tuple[str, ...] = (REASON_MERGED, REASON_ABSENT, REASON_NOT_CACHED)
#: progress.json status -> CSV validation_status.
STATUS_LABELS: dict[str, str] = {"downloaded": "ok", "pending": "pending", "error": "error",
                                 "missing": "missing"}
#: Fallbacks used only if metadata.json cannot be read.
FALLBACK_LAST_KNOWN_URL = 1276
FALLBACK_EXPECTED_CHAPTERS = 1552

TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.DOTALL | re.IGNORECASE)
H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.DOTALL | re.IGNORECASE)
TAG_RE = re.compile(r"<[^>]+>")
#: Title-number patterns, most specific first. The site uses inconsistent
#: separators ("Chapter 2:", "Chapter 3 -", "Chapter 17,"), which all match.
NUMBER_PATTERNS: tuple[re.Pattern, ...] = (
    re.compile(r"\bchapter\s*#?\s*(\d{1,5})", re.IGNORECASE),
    re.compile(r"\bchapter\s+(one|two|three|four|five|six|seven|eight|nine|ten)\b",
               re.IGNORECASE),
    re.compile(r"\bch\.?\s*(\d{1,5})", re.IGNORECASE),
    re.compile(r"^\s*(\d{1,5})\b"),
)
WORD_NUMBERS: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10,
}
#: A title containing the word "part" marks a sub-part chapter. ``Parting`` does
#: not match because of the trailing word boundary.
PART_RE = re.compile(
    r"\bpart\s*[:\-]?\s*(one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})?\b",
    re.IGNORECASE)


@dataclass
class TitleReading:
    """What one cached page says about its own chapter number."""

    url_n: int
    real: Optional[int] = None
    title: str = ""
    part_label: Optional[str] = None
    where: str = ""                # "title" | "h1" | ""
    error: Optional[str] = None

    @property
    def offset(self) -> Optional[int]:
        return None if self.real is None else self.real - self.url_n

    @property
    def is_part(self) -> bool:
        return self.part_label is not None


def normalize_text(fragment: str) -> str:
    """Strip tags, unescape entities and collapse whitespace."""
    return dd.normalize_paragraph(unescape(TAG_RE.sub(" ", fragment)))


def extract_real_number(title: str) -> Optional[int]:
    """Pull the chapter number a page's title claims, or None if it has none."""
    for pattern in NUMBER_PATTERNS:
        match = pattern.search(title)
        if match:
            token = match.group(1)
            return WORD_NUMBERS[token.lower()] if not token.isdigit() else int(token)
    return None


def extract_part_label(title: str) -> Optional[str]:
    """Return the sub-part label ("Part One", "Part 3") when the title has one."""
    match = PART_RE.search(title)
    if not match:
        return None
    label = normalize_text(match.group(0))
    return label if match.group(1) else f"{label} (unlabelled)"


def clean_title(raw_html: str, adapter: Adapter) -> tuple[str, str]:
    """Return ``(title_text, where_found)``: ``<title>`` first, then ``<h1>``."""
    for pattern, where in ((TITLE_RE, "title"), (H1_RE, "h1")):
        match = pattern.search(raw_html)
        if not match:
            continue
        text = normalize_text(match.group(1))
        if not text:
            continue
        # Only <title> carries the site suffix; the <h1> is already bare.
        return (adapter.strip_title_suffix(text) if where == "title" else text), where
    return "", ""


def read_cached_titles(raw_dir: Path, adapter: Adapter,
                       logger: logging.Logger) -> list[TitleReading]:
    """Parse every cached ``{n}.html`` once, in URL order."""
    readings: list[TitleReading] = []
    candidates = [p for p in raw_dir.glob("*.html") if p.stem.isdigit()]
    for path in sorted(candidates, key=lambda p: int(p.stem)):
        url_n = int(path.stem)
        try:
            html = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.error("%s cannot be read (%s)", path.name, exc.__class__.__name__)
            readings.append(TitleReading(url_n=url_n,
                                         error=f"unreadable: {exc.__class__.__name__}"))
            continue
        title, where = clean_title(html, adapter)
        reading = TitleReading(url_n=url_n, title=title, where=where)
        if not title:
            reading.error = "no <title> or <h1> text found"
        else:
            reading.real = extract_real_number(title)
            reading.part_label = extract_part_label(title)
            if reading.real is None:
                reading.error = f"title carries no chapter number: {title[:60]!r}"
        readings.append(reading)
        if reading.error:
            logger.warning("url-%d: %s", url_n, reading.error)
    stray = sorted(p.name for p in raw_dir.glob("*.html") if not p.stem.isdigit())
    if stray:
        logger.warning("ignoring %d non-numeric raw file(s): %s", len(stray), stray[:5])
    return readings


def url_holes(highest: int, present_urls: set[int]) -> list[int]:
    """URL numbers inside 1..highest that have no cached page yet."""
    return sorted(set(range(1, highest + 1)) - present_urls)


def analyze(readings: Sequence[TitleReading], *,
            expected_chapters: int = FALLBACK_EXPECTED_CHAPTERS,
            last_known_url: int = FALLBACK_LAST_KNOWN_URL) -> dict[str, object]:
    """Compute the offset, the skipped/shared real numbers and coverage.

    ``expected_chapters`` / ``last_known_url`` only scope the missing-number
    classification (actual numbers ``1..expected``, source pages ending at
    ``last_known_url``); the drift analysis is independent of both.
    """
    good = sorted((r for r in readings if r.real is not None), key=lambda r: r.url_n)
    failed = [r for r in readings if r.real is None]
    reals = sorted({r.real for r in good})
    max_real = reals[-1] if reals else 0
    highest_url = good[-1].url_n if good else 0

    # (b1) real numbers skipped between consecutive cached pages.
    skipped: list[dict[str, object]] = []
    backwards: list[dict[str, object]] = []
    for first, second in zip(good, good[1:]):
        if second.real > first.real + 1:
            gap = list(range(first.real + 1, second.real))
            skipped.append({"between_urls": [first.url_n, second.url_n],
                            "between_reals": [first.real, second.real],
                            "skipped_real_numbers": gap, "count": len(gap),
                            "adjacent_urls": second.url_n == first.url_n + 1})
        elif second.real < first.real:
            backwards.append({"between_urls": [first.url_n, second.url_n],
                              "between_reals": [first.real, second.real]})

    # (b2) the opposite effect: one real number served by several URL pages.
    by_real: dict[int, list[int]] = defaultdict(list)
    for reading in good:
        by_real[reading.real].append(reading.url_n)
    shared = {real: urls for real, urls in sorted(by_real.items()) if len(urls) > 1}

    steps: list[dict[str, object]] = []
    previous_offset: Optional[int] = None
    for reading in good:
        if reading.offset != previous_offset:
            steps.append({"url_n": reading.url_n, "real": reading.real,
                          "offset": reading.offset, "title": reading.title})
            previous_offset = reading.offset

    holes = url_holes(highest_url, {r.url_n for r in good})
    missing_in_range = sorted(set(range(1, max_real + 1)) - set(reals))
    # Only a jump between two *adjacent* cached URLs is a confirmed skip: across a
    # URL hole the uncached page might well carry the number we cannot see.
    confirmed = [e for e in skipped if e["adjacent_urls"]]
    uncertain = [e for e in skipped if not e["adjacent_urls"]]

    # Sub-part split groups: pages that carry part labels AND share one actual
    # number. This title evidence is the ONLY thing allowed to classify a gap as a
    # merge; a bare numbering jump is drift, never a merge.
    part_pages_by_real: dict[int, list[int]] = defaultdict(list)
    for reading in good:
        if reading.is_part:
            part_pages_by_real[reading.real].append(reading.url_n)
    part_shared = {real: sorted(urls) for real, urls in sorted(part_pages_by_real.items())
                   if len(urls) > 1}

    # URLs cached contiguously from 1 up to here: past that front a number cannot
    # be judged at all, before it a number no page carries is really absent.
    present_urls = {r.url_n for r in good}
    contiguous_to = 0
    while (contiguous_to + 1) in present_urls:
        contiguous_to += 1
    covers_source = contiguous_to >= last_known_url
    last_url_of_real = {real: max(urls) for real, urls in by_real.items()}
    sorted_reals = sorted(by_real)

    missing: list[dict[str, object]] = []
    counts = {reason: 0 for reason in MISSING_REASONS}
    for candidate in range(1, expected_chapters + 1):
        if candidate in by_real:
            continue
        position = bisect.bisect_left(sorted_reals, candidate)
        below = sorted_reals[position - 1] if position > 0 else None
        above = sorted_reals[position] if position < len(sorted_reals) else None
        evidence = next(({"side": side, "actual_chapter_number": real,
                          "url_numbers": part_shared[real]}
                         for side, real in (("below", below), ("above", above))
                         if real in part_shared), None)
        if evidence is not None:
            reason, is_confirmed = REASON_MERGED, True
        elif above is not None and last_url_of_real[above] <= contiguous_to:
            reason, is_confirmed = REASON_ABSENT, True
        elif covers_source:
            reason, is_confirmed = REASON_ABSENT, True
        else:
            reason, is_confirmed = REASON_NOT_CACHED, False
        counts[reason] += 1
        missing.append({"actual_chapter_number": candidate, "reason": reason,
                        "confirmed": is_confirmed,
                        "nearest_observed": {"below": below, "above": above},
                        "evidence": evidence})
    return {
        "expected_chapters": expected_chapters,
        "last_known_url": last_known_url,
        "part_shared_title_numbers": part_shared,
        "part_shared_total": sum(len(urls) - 1 for urls in part_shared.values()),
        "contiguous_cache_to": contiguous_to,
        "cache_covers_source": covers_source,
        "missing_chapters": missing,
        "missing_counts_by_reason": counts,
        "missing_confirmed": [m["actual_chapter_number"] for m in missing if m["confirmed"]],
        "cached_pages": len(readings),
        "parsed": len(good),
        "unparsed": len(failed),
        "unparsed_urls": [r.url_n for r in failed],
        "first_url": good[0].url_n if good else None,
        "last_url": highest_url or None,
        "first_real": reals[0] if reals else None,
        "last_real": good[-1].real if good else None,
        "max_real": max_real or None,
        # (a) offset at the highest cached URL number.
        "offset_at_last_url": good[-1].offset if good else None,
        "url_holes": holes,
        "url_hole_count": len(holes),
        # Real numbers inside a URL hole are simply unknown, so when holes exist
        # missing_in_range is only a lower bound.
        "missing_is_lower_bound": bool(holes),
        "skipped_real_numbers": skipped,
        "skipped_total": sum(len(e["skipped_real_numbers"]) for e in confirmed),
        "skipped_confirmed_jumps": len(confirmed),
        "skipped_across_holes": uncertain,
        "skipped_across_holes_total": sum(len(e["skipped_real_numbers"]) for e in uncertain),
        "backwards_pairs": backwards,
        "shared_title_numbers": shared,
        "shared_total": sum(len(urls) - 1 for urls in shared.values()),
        "missing_in_range": missing_in_range,
        "missing_in_range_count": len(missing_in_range),
        "offset_steps": steps,
        "part_pages": [{"url_n": r.url_n, "real": r.real, "part": r.part_label,
                        "title": r.title} for r in good if r.is_part],
        "part_page_count": sum(1 for r in good if r.is_part),
        "unparsed_detail": [{"url_n": r.url_n, "error": r.error, "title": r.title}
                            for r in failed],
    }


def metadata_defaults(metadata_path: Path = METADATA_PATH) -> tuple[int, int]:
    """Return ``(last_known_url, expected_chapters)`` from metadata.json.

    The counts are read, never assumed: ``primary_source.observed_chapters`` is the
    highest URL the source publishes and ``expected_chapters`` is the original
    Chinese chapter total. Falls back to the documented defaults if unreadable.
    """
    try:
        raw = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return FALLBACK_LAST_KNOWN_URL, FALLBACK_EXPECTED_CHAPTERS
    primary = raw.get("primary_source") if isinstance(raw, dict) else None
    observed = primary.get("observed_chapters") if isinstance(primary, dict) else None
    expected = raw.get("expected_original_chapters") if isinstance(raw, dict) else None
    return (int(observed) if isinstance(observed, int) and observed > 0
            else FALLBACK_LAST_KNOWN_URL,
            int(expected) if isinstance(expected, int) and expected > 0
            else FALLBACK_EXPECTED_CHAPTERS)


def load_statuses(progress_path: Path, logger: logging.Logger
                  ) -> tuple[dict[int, str], dict[int, str]]:
    """Read-only view of progress.json: url number -> status and -> chapter URL."""
    manifest = load_progress(progress_path, logger=logger)
    if manifest is None:
        logger.warning("%s not found; validation_status will fall back to 'pending'",
                       progress_path)
        return {}, {}
    return ({entry.n: entry.status for entry in manifest.entries()},
            {entry.n: entry.url for entry in manifest.entries() if entry.url})


def validation_status(url_n: int, progress_status: Optional[str],
                      last_known_url: int) -> str:
    """Map a manifest status onto the CSV vocabulary.

    ``ok`` means downloaded and cached; a URL above ``last_known_url`` has no page
    at the source, so it is reported ``missing`` (absent_from_source) even while the
    manifest still calls it pending, because that row can never become ok.
    """
    if progress_status == "downloaded":
        return "ok"
    if progress_status in ("error", "missing"):
        return STATUS_LABELS[progress_status]
    return "missing" if url_n > last_known_url else "pending"


def build_mapping_rows(readings: Sequence[TitleReading], statuses: dict[int, str],
                       manifest_urls: dict[int, str], adapter: Adapter,
                       last_known_url: int) -> list[list[object]]:
    """One CSV row per known URL: cached pages plus everything progress.json lists."""
    actual: dict[int, Optional[int]] = {r.url_n: r.real for r in readings}
    titles: dict[int, str] = {r.url_n: r.title for r in readings}
    for number in statuses:
        actual.setdefault(number, None)
    rows: list[list[object]] = []
    for url_n in sorted(actual):
        found = actual[url_n]
        rows.append([url_n, "" if found is None else found, titles.get(url_n, ""),
                     manifest_urls.get(url_n) or adapter.chapter_url(url_n),
                     validation_status(url_n, statuses.get(url_n), last_known_url)])
    return rows


def emit_mapping_csv(path: Path, rows: Sequence[Sequence[object]]) -> None:
    """Write the CSV with the exact required header, LF-terminated and stable."""
    ensure_dirs(path.parent)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(MAPPING_COLUMNS)
    writer.writerows(rows)
    atomic_write_text(path, buffer.getvalue())


def build_missing_document(summary: dict[str, object]) -> dict[str, object]:
    """The --emit-missing payload: every actual number 1..expected not covered."""
    entries = summary["missing_chapters"]
    counts = summary["missing_counts_by_reason"]
    return {
        "generated_utc": utc_now_iso(),
        "range": [1, summary["expected_chapters"]],
        "last_known_url": summary["last_known_url"],
        "cached_pages": summary["cached_pages"],
        "contiguous_cache_to": summary["contiguous_cache_to"],
        "cache_covers_source": summary["cache_covers_source"],
        "max_observed_actual_number": summary["max_real"],
        "counts_by_reason": counts,
        "confirmed_missing_count": len(summary["missing_confirmed"]),
        "confirmed_missing_numbers": summary["missing_confirmed"],
        "missing": entries,
    }


def render_report(summary: dict[str, object], args: argparse.Namespace) -> str:
    """Build the console summary for checks (a), (b) and (c)."""
    limit = max(args.show_jumps, 0)
    jumps = summary["skipped_real_numbers"]
    shared = summary["shared_title_numbers"]
    steps = summary["offset_steps"]
    missing = summary["missing_in_range"]
    holes = summary["url_holes"]

    lines: list[str] = [
        f"gapcheck.py — cache {args.raw_dir}: {summary['cached_pages']} page(s), "
        f"{summary['parsed']} parsed, {summary['unparsed']} unparsed",
        f"  url range          : {summary['first_url']} .. {summary['last_url']}",
        f"  real title range   : {summary['first_real']} .. {summary['max_real']} "
        f"(highest cached page claims Chapter {summary['last_real']})",
        f"  (a) offset at last : real - url = {_signed(summary['offset_at_last_url'])} "
        f"(url-{summary['last_url']} -> Chapter {summary['last_real']})",
        f"  sub-part pages     : {summary['part_page_count']}",
        f"  (b) skipped reals  : {summary['skipped_total']} confirmed across "
        f"{summary['skipped_confirmed_jumps']} adjacent-URL jump(s)",
    ]
    confirmed = [e for e in jumps if e["adjacent_urls"]]  # type: ignore[index]
    uncertain = summary["skipped_across_holes"]
    for entry in confirmed[:limit]:
        urls, reals, gap = entry["between_urls"], entry["between_reals"], entry["skipped_real_numbers"]
        lines.append(f"      url {urls[0]}->{urls[1]}  real {reals[0]}->{reals[1]}  "
                     f"skips {format_ranges(gap)}")
    if len(confirmed) > limit:
        lines.append(f"      … (+{len(confirmed) - limit} more confirmed jump(s); raise --show-jumps)")
    if uncertain:
        lines.append(f"      + {summary['skipped_across_holes_total']} number(s) unseen across "
                     f"{len(uncertain)} url hole(s) — unknown, not proven skipped")
        for entry in uncertain[:limit]:
            urls, reals, gap = entry["between_urls"], entry["between_reals"], entry["skipped_real_numbers"]
            lines.append(f"      url {urls[0]}->{urls[1]}  real {reals[0]}->{reals[1]}  "
                         f"maybe {format_ranges(gap)}")
    lines.append(f"  shared title nums  : {len(shared)} real(s) reused "  # type: ignore[arg-type]
                 f"({summary['shared_total']} extra page(s) — the sub-part effect)")
    for real, urls in list(shared.items())[:limit]:  # type: ignore[union-attr]
        lines.append(f"      Chapter {real} served by url {format_ranges(urls)}")  # type: ignore[arg-type]
    if summary["backwards_pairs"]:
        lines.append(f"  backwards pairs    : {len(summary['backwards_pairs'])} "
                     f"(title number went down — anomaly)")
    bound = (f"  [lower bound: {summary['url_hole_count']} url hole(s) not cached yet]"
             if summary["missing_is_lower_bound"] else "")
    lines.append(f"  (c) missing in 1..{summary['max_real']}: "
                 f"{summary['missing_in_range_count']}{bound}")
    if missing:
        lines.append(f"      missing: {format_ranges(missing)}")
    if holes:
        lines.append(f"  url holes          : {format_ranges(holes)}")
    if summary["unparsed_urls"]:
        lines.append(f"  unparsed urls      : {format_ranges(summary['unparsed_urls'])}")
    part_shared = summary["part_shared_title_numbers"]
    counts = summary["missing_counts_by_reason"]
    lines.append(f"  part split groups  : {len(part_shared)} actual number(s) carried by "
                 f"multiple part-labelled pages")
    for real, urls in list(part_shared.items())[:limit]:
        lines.append(f"      Chapter {real} <- url {format_ranges(urls)} (sub-parts)")
    lines.append(f"  missing 1.."
                 f"{summary['expected_chapters']}     : "
                 f"{REASON_MERGED}={counts[REASON_MERGED]}  "
                 f"{REASON_ABSENT}={counts[REASON_ABSENT]}  "
                 f"{REASON_NOT_CACHED}={counts[REASON_NOT_CACHED]}")
    lines.append(f"      confirmed={len(summary['missing_confirmed'])}; cache is contiguous to "
                 f"url {summary['contiguous_cache_to']} of {summary['last_known_url']}"
                 f"{' (source fully cached)' if summary['cache_covers_source'] else ''}")
    lines.append("      note: drift in the numbering is NEVER classed as a merge — only titles "
                 "carrying part labels are")
    if summary["missing_confirmed"]:
        lines.append(f"      confirmed: {format_ranges(summary['missing_confirmed'])}")
    if steps:
        lines.append("  offset steps (where the drift begins/changes):")
        rows = [(s["url_n"], s["real"], _signed(s["offset"]), str(s["title"])[:46])  # type: ignore[index]
                for s in steps[:limit]]
        lines.append(_indent(format_table(["url", "real", "offset", "title"], rows)))
        if len(steps) > limit:  # type: ignore[arg-type]
            lines.append(f"      … (+{len(steps) - limit} more step(s))")  # type: ignore[arg-type]
    return "\n".join(lines)


def _signed(value: object) -> str:
    """Render a title-number offset as ``+3`` / ``-2`` / ``0`` / ``?``."""
    if value is None:
        return "?"
    if not isinstance(value, int):
        return str(value)
    return f"{value:+d}" if value else "0"


def _indent(text: str, spaces: int = 6) -> str:
    return "\n".join(" " * spaces + line for line in text.splitlines())


def render_full_table(readings: Sequence[TitleReading]) -> str:
    """Every cached page as a row, for --show-all."""
    rows = [(r.url_n, r.real if r.real is not None else "?", _signed(r.offset),
             r.part_label or "", (r.title or r.error or "")[:56])
            for r in sorted(readings, key=lambda x: x.url_n)]
    return format_table(["url", "real", "offset", "sub-part", "title"], rows)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gapcheck.py",
        description="Map cached WuxiaDreams URL numbers to real title numbers and "
                    "report the drift. Never touches the network.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR, help="cached HTML directory")
    parser.add_argument("--out", type=Path, default=TITLENUM_PATH,
                        help="where the url->real mapping JSON is written")
    parser.add_argument("--source", default="wuxiadreams",
                        help="adapter id (supplies the <title> suffix to strip)")
    parser.add_argument("--progress", type=Path, default=PROGRESS_PATH,
                        help="progress.json, read ONLY, source of validation_status")
    parser.add_argument("--emit-mapping", nargs="?", type=Path, const=MAPPING_CSV_PATH,
                        default=None, metavar="PATH",
                        help=f"write a CSV of {','.join(MAPPING_COLUMNS)}; bare flag uses "
                             f"{MAPPING_CSV_PATH.name}")
    parser.add_argument("--emit-missing", nargs="?", type=Path, const=MISSING_JSON_PATH,
                        default=None, metavar="PATH",
                        help="write JSON of actual numbers 1..expected not covered by the cache, "
                             "each with reason merged_subpart_covered | absent_from_source | "
                             f"not_yet_cached; bare flag uses {MISSING_JSON_PATH.name}")
    parser.add_argument("--last-known-url", type=int, default=None, metavar="N",
                        help="highest URL the source publishes "
                             "(default: metadata.json primary_source.observed_chapters)")
    parser.add_argument("--expected-chapters", type=int, default=None, metavar="N",
                        help="actual-number range to audit for gaps "
                             "(default: metadata.json expected_original_chapters)")
    parser.add_argument("--show-jumps", type=int, default=12, metavar="N",
                        help="how many jump / shared / offset-step rows to print")
    parser.add_argument("--show-all", action="store_true", help="print the full url->real table")
    parser.add_argument("--dry-run", action="store_true", help="analyse and print, write no file")
    parser.add_argument("--verbose", action="store_true", help="console log level INFO")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logger = setup_logging("gapcheck",
                           level=logging.DEBUG if args.verbose else logging.INFO,
                           console_level=logging.INFO if args.verbose else logging.WARNING)
    if not args.raw_dir.exists():
        print(f"error: {args.raw_dir} does not exist — nothing cached yet", file=sys.stderr)
        return 2
    adapter = get_adapter(args.source)
    readings = read_cached_titles(args.raw_dir, adapter, logger)
    if not readings:
        print(f"error: no numeric {{n}}.html files under {args.raw_dir}", file=sys.stderr)
        return 2

    default_last_known, default_expected = metadata_defaults()
    last_known_url = (args.last_known_url if args.last_known_url is not None
                      else default_last_known)
    expected_chapters = (args.expected_chapters if args.expected_chapters is not None
                         else default_expected)
    statuses: dict[int, str] = {}
    manifest_urls: dict[int, str] = {}
    if args.emit_mapping is not None:
        statuses, manifest_urls = load_statuses(args.progress, logger)

    summary = analyze(readings, expected_chapters=expected_chapters,
                      last_known_url=last_known_url)
    print(render_report(summary, args))
    if args.show_all:
        print("\nfull mapping")
        print(render_full_table(readings))

    ordered = sorted(readings, key=lambda r: r.url_n)
    payload = {
        "generated_utc": utc_now_iso(),
        "source": args.source,
        "raw_dir": str(args.raw_dir),
        # the two things this script exists to produce:
        "url_to_title_number": {str(r.url_n): r.real for r in ordered if r.real is not None},
        "part_urls": [r.url_n for r in ordered if r.is_part],
        # supporting detail:
        "titles": {str(r.url_n): r.title for r in readings if r.title},
        "part_pages": summary["part_pages"],
        "unparsed_urls": summary["unparsed_urls"],
        "analysis": summary,
    }

    written: list[str] = []
    if args.dry_run:
        written.append(f"{args.out} NOT written ({len(payload['url_to_title_number'])} "
                       f"mapping(s), {len(payload['part_urls'])} sub-part page(s))")
    else:
        ensure_dirs(args.out.parent)
        atomic_write_json(args.out, payload)
        written.append(f"{args.out} ({len(payload['url_to_title_number'])} mapping(s), "
                       f"{len(payload['part_urls'])} sub-part page(s))")

    if args.emit_mapping is not None:
        rows = build_mapping_rows(readings, statuses, manifest_urls, adapter, last_known_url)
        if args.dry_run:
            written.append(f"{args.emit_mapping} NOT written ({len(rows)} CSV row(s))")
        else:
            emit_mapping_csv(args.emit_mapping, rows)
            tally: dict[str, int] = defaultdict(int)
            for row in rows:
                tally[str(row[4])] += 1
            written.append(f"{args.emit_mapping} ({len(rows)} row(s); "
                           + ", ".join(f"{k}={v}" for k, v in sorted(tally.items())) + ")")

    if args.emit_missing is not None:
        document = build_missing_document(summary)
        if args.dry_run:
            written.append(f"{args.emit_missing} NOT written "
                           f"({len(document['missing'])} entr(ies))")
        else:
            atomic_write_json(args.emit_missing, document)
            written.append(f"{args.emit_missing} ({len(document['missing'])} entr(ies); "
                           + ", ".join(f"{k}={v}" for k, v in document["counts_by_reason"].items())
                           + ")")

    verb = "would write" if args.dry_run else "wrote"
    print(f"\n{verb}:")
    for line in written:
        print(f"  - {line}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\ninterrupted; gapcheck.py writes its output only after reading the cache",
              file=sys.stderr)
        raise SystemExit(130)
