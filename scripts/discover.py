#!/usr/bin/env python3
"""Build and resume ``progress.json``, the chapter manifest for one source.

Discovery is a bounded probe of the adapter's ``chapter-{n}`` URL pattern. For
wuxiadreams the numbering is contiguous, so the probe walks upward from
``--start-at`` and stops after ``--stop-after-misses`` consecutive misses, which
keeps the tail of the probe cheap instead of hammering the host for 300 phantom
chapters.

Network cost, per the retrieval policy: one robots.txt request per host per run
plus one HEAD per probed chapter, spaced by >= 2.5s + jitter. ``--dry-run`` and
``--seed`` perform **zero** network calls; ``--seed`` is the documented way to
initialise a small pilot manifest offline.

Examples::

    python3 scripts/discover.py --dry-run
    python3 scripts/discover.py --only 1,2,3 --seed
    python3 scripts/discover.py --max-probe 1310 --stop-after-misses 40 --confirm-bulk
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Optional, Sequence

if __package__ in (None, ""):  # allow "python3 scripts/discover.py" and "import discover"
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import ddcommon as dd
from ddcommon import (STATUS_DOWNLOADED, STATUS_ERROR, STATUS_MISSING, STATUS_PENDING,
                      ProgressEntry, ProgressFile, Fetcher, get_adapter, load_policy,
                      load_progress, merge_progress, new_progress, parse_int_list,
                      setup_logging, utc_now_iso, write_progress)

#: A real probe run larger than this needs --confirm-bulk. Bulk collection is an
#: owner decision (wuxiadreams publishes Content-Signal ai-train=no/use=reference),
#: so an accidental 1300-request run must not happen from a typo'd flag.
BULK_REQUEST_THRESHOLD = 200


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="discover.py",
        description="Discover chapters and write/resume progress.json.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--source", default="wuxiadreams",
                        help="adapter id: wuxiadreams | lnmtl")
    parser.add_argument("--url-pattern", default=None,
                        help="override the adapter chapter URL pattern (must contain {n})")
    parser.add_argument("--series-url", default=None, help="override the adapter series URL")
    parser.add_argument("--start-at", type=int, default=1, help="first chapter number to probe")
    parser.add_argument("--max-probe", type=int, default=1600,
                        help="highest chapter number to probe")
    parser.add_argument("--stop-after-misses", type=int, default=25,
                        help="stop probing after this many consecutive misses")
    parser.add_argument("--only", default=None, metavar="SPEC",
                        help="restrict to chapter numbers, e.g. 1,2,3 or 1-10,25")
    parser.add_argument("--method", choices=("head", "get"), default="head",
                        help="probe method; HEAD sends no body")
    parser.add_argument("--titles", action="store_true",
                        help="GET each hit and record its chapter title (implies --method get)")
    parser.add_argument("--seed", action="store_true",
                        help="offline: write the selected numbers as pending, no probing")
    parser.add_argument("--progress", type=Path, default=dd.PROGRESS_PATH,
                        help="manifest path")
    parser.add_argument("--checkpoint-every", type=int, default=25,
                        help="chapters between manifest flushes")
    parser.add_argument("--min-interval", type=float, default=None, metavar="SECONDS",
                        help="override request spacing (never below the polite floor)")
    parser.add_argument("--limit", type=int, default=None,
                        help="cap the number of probes in this run")
    parser.add_argument("--confirm-bulk", action="store_true",
                        help="allow a real probe run above the bulk threshold")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the plan and write nothing; performs no network calls")
    parser.add_argument("--verbose", action="store_true", help="console log level INFO")
    return parser


def resolve_numbers(args: argparse.Namespace) -> list[int]:
    """Chapter numbers this run should consider."""
    if args.only:
        numbers = [n for n in parse_int_list(args.only) if n >= args.start_at]
    else:
        numbers = list(range(args.start_at, args.max_probe + 1))
    if args.limit is not None:
        numbers = numbers[: max(args.limit, 0)]
    return numbers


def planned_requests(numbers: Sequence[int], policy: dd.RetrievalPolicy) -> dict[str, object]:
    """Dry-run report: what this run *would* do, with no network involved."""
    return {
        "chapters": len(numbers),
        "first": numbers[0] if numbers else None,
        "last": numbers[-1] if numbers else None,
        "probes": len(numbers),
        "robots_requests": 1,
        "approx_seconds": round(len(numbers) * (policy.min_interval + policy.jitter / 2), 1),
        "approx_minutes": round(len(numbers) * (policy.min_interval + policy.jitter / 2) / 60, 1),
    }


def seed_manifest(numbers: Sequence[int], adapter: dd.Adapter, source: str,
                  logger: logging.Logger) -> ProgressFile:
    """Offline manifest: every selected chapter starts life as ``pending``."""
    entries = [ProgressEntry(n=n, url=adapter.chapter_url(n), status=STATUS_PENDING,
                             updated_utc=utc_now_iso()) for n in numbers]
    logger.info("seeding %d chapter row(s) for source %s", len(entries), source)
    return new_progress(source, entries)


def probe(numbers: Sequence[int], adapter: dd.Adapter, existing: Optional[ProgressFile],
          source: str, args: argparse.Namespace, policy: dd.RetrievalPolicy,
          logger: logging.Logger) -> ProgressFile:
    """HEAD/GET each chapter URL and classify hit/miss into a fresh manifest."""
    limiter = dd.RateLimiter(dd.normalize_interval(args.min_interval or policy.min_interval,
                                                  policy, logger), policy.jitter)
    incoming = new_progress(source)
    consecutive_misses = 0
    hits = misses = failures = 0
    interrupted = False
    with Fetcher(policy, logger=logger, limiter=limiter) as fetcher:
        try:
            for index, number in enumerate(numbers, start=1):
                url = adapter.chapter_url(number)
                entry = ProgressEntry(n=number, url=url, status=STATUS_PENDING,
                                      updated_utc=utc_now_iso())
                if args.method == "head":
                    result = fetcher.head(url, missing_markers=adapter.missing_markers)
                else:
                    result = fetcher.get(url, missing_markers=adapter.missing_markers)
                if result.reason == dd.REASON_MISSING:
                    entry.status = STATUS_MISSING
                    entry.error = None
                    misses += 1
                    consecutive_misses += 1
                elif result.ok:
                    hits += 1
                    consecutive_misses = 0
                    if args.titles and result.text:
                        parsed = adapter.extract(result.text)
                        entry.title = parsed.title
                else:
                    entry.status = STATUS_ERROR
                    entry.error = result.error or result.reason
                    failures += 1
                    consecutive_misses = 0  # an error is not evidence of absence
                incoming.discovered[number] = entry
                logger.info("probe %d/%d chapter-%s -> %s%s", index, len(numbers), number,
                            entry.status, f" ({entry.error})" if entry.error else "")
                if args.stop_after_misses and consecutive_misses >= args.stop_after_misses:
                    logger.info("stopping early: %d consecutive misses at chapter-%d",
                                consecutive_misses, number)
                    break
                if index % max(args.checkpoint_every, 1) == 0:
                    write_progress(merge_manifest(existing, incoming, source, logger), args.progress)
        except KeyboardInterrupt:
            interrupted = True
            logger.warning("interrupted during probing; %d result(s) will be flushed",
                           len(incoming.discovered))
        stats = dict(fetcher.stats)
    logger.info("probe finished: %d hit(s), %d missing, %d error(s); requests=%d retries=%d%s",
                hits, misses, failures, stats.get("requests", 0), stats.get("retries", 0),
                " [interrupted]" if interrupted else "")
    return incoming


def merge_manifest(existing: Optional[ProgressFile], incoming: ProgressFile, source: str,
                   logger: logging.Logger) -> ProgressFile:
    if existing is None:
        return incoming
    return merge_progress(existing, incoming, logger=logger)


def print_report(before: Optional[ProgressFile], after: ProgressFile, path: Path) -> None:
    rows = []
    for status in (STATUS_PENDING, STATUS_DOWNLOADED, STATUS_MISSING, STATUS_ERROR):
        old = before.counts().get(status, 0) if before else 0
        rows.append((status, old, after.counts().get(status, 0)))
    print(f"\nprogress.json: {path}")
    print(dd.format_table(["status", "before", "after"], rows))
    print(f"total chapters tracked: {after.counts()['total']}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logger = setup_logging("discover",
                           level=logging.DEBUG if args.verbose else logging.INFO,
                           console_level=logging.INFO if args.verbose else logging.WARNING)
    policy = load_policy()
    try:
        adapter = get_adapter(args.source, chapter_url_pattern=args.url_pattern,
                              series_url=args.series_url)
    except ValueError as exc:
        logger.error("%s", exc)
        print(f"error: {exc}", file=sys.stderr)
        return 2

    numbers = resolve_numbers(args)
    existing = load_progress(args.progress, logger=logger)

    if args.dry_run:
        plan = planned_requests(numbers, policy)
        print("discover.py --dry-run (no network, no writes)")
        print(f"  source        : {args.source} ({adapter.site})")
        print(f"  url pattern   : {adapter.chapter_url_pattern}")
        print(f"  manifest      : {args.progress} "
              f"({'exists, will merge' if existing else 'will be created'})")
        print(f"  method        : {'seed (offline)' if args.seed else args.method.upper()}"
              + (" + titles" if args.titles else ""))
        print(f"  chapters      : {plan['chapters']} "
              f"(first={plan['first']}, last={plan['last']})")
        print(f"  stop rule     : {args.stop_after_misses} consecutive misses")
        print(f"  rate limit    : >= {policy.min_interval}s + {policy.jitter}s jitter, "
              f"UA '{policy.user_agent[:38]}…'")
        print(f"  robots.txt    : fetched once per host, disallowed paths refused")
        print(f"  would send    : {plan['probes']} probe(s) + {plan['robots_requests']} "
              f"robots request(s) ≈ {plan['approx_seconds']}s ({plan['approx_minutes']} min)")
        print("  nothing fetched, nothing written.")
        return 0

    if not numbers:
        print("nothing to do: chapter selection is empty", file=sys.stderr)
        return 2

    if not args.seed:
        if len(numbers) > BULK_REQUEST_THRESHOLD and not args.confirm_bulk:
            print(f"refusing {len(numbers)} live probes without --confirm-bulk "
                  f"(threshold {BULK_REQUEST_THRESHOLD}). Bulk retrieval of this source needs an "
                  f"explicit owner decision — see sources.md. Use --dry-run to preview.",
                  file=sys.stderr)
            return 2
        if args.titles:
            args.method = "get"
        manifest = probe(numbers, adapter, existing, args.source, args, policy, logger)
    else:
        print("seed mode: writing pending rows offline, no chapters were fetched")
        manifest = seed_manifest(numbers, adapter, args.source, logger)

    merged = merge_manifest(existing, manifest, args.source, logger)
    write_progress(merged, args.progress)
    print_report(existing, merged, args.progress)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\ninterrupted; progress.json keeps every chapter completed so far", file=sys.stderr)
        raise SystemExit(130)
