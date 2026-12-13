#!/usr/bin/env python3
"""Download raw chapter HTML into ``logs/raw/`` and record it in progress.json.

Every chapter that is fetched is written atomically to ``logs/raw/{n}.html`` and
checksummed; the sha256 goes into the manifest so ``convert.py`` and
``validate.py`` can prove which bytes produced which Markdown. Resume is the
normal case: only rows whose status is ``pending`` (or ``error`` with
``--retry-errors``) are requested, and a row already ``downloaded`` is kept
unless ``--force`` is given.

Failure taxonomy, per source facts verified in sources.md:

* HTTP 404, or a 302/301 whose target matches the adapter's missing markers
  (wuxiadreams redirects unknown chapters to ``/novels``) -> ``missing``
* robots.txt refusal, exhausted retries, HTTP 4xx/5xx, or a page with no
  extractable body -> ``error`` (never silently skipped)
* two chapters whose raw bytes hash identically -> the later one is an
  ``error`` flagged ``duplicate of chapter N``; the file is not stored twice.

``--dry-run`` prints the work plan and touches neither the network nor disk.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Optional, Sequence

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import ddcommon as dd
from ddcommon import (POLITE_INTERVAL_FLOOR_SECONDS, STATUS_DOWNLOADED, STATUS_ERROR,
                      STATUS_MISSING, STATUS_PENDING, Fetcher, ProgressEntry, ProgressFile,
                      get_adapter, load_policy, load_progress, sha256_bytes, setup_logging,
                      utc_now_iso, write_progress)

#: Live runs above this many chapters require --confirm-bulk (see discover.py).
BULK_REQUEST_THRESHOLD = 200


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="download.py",
        description="Rate-limited, resumable chapter HTML downloader.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--source", default=None,
                        help="adapter id (default: read from progress.json)")
    parser.add_argument("--url-pattern", default=None, help="override adapter chapter URL pattern")
    parser.add_argument("--progress", type=Path, default=dd.PROGRESS_PATH, help="manifest path")
    parser.add_argument("--raw-dir", type=Path, default=dd.RAW_DIR, help="where {n}.html is cached")
    parser.add_argument("--chapters", default=None, metavar="SPEC",
                        help="explicit selection, e.g. 1,2,3 or 1-10")
    parser.add_argument("--limit", type=int, default=None, help="max chapters this run")
    parser.add_argument("--all", action="store_true",
                        help="queue every pending chapter instead of stopping at --limit")
    parser.add_argument("--retry-errors", action="store_true",
                        help="also re-queue rows currently marked error")
    parser.add_argument("--force", action="store_true",
                        help="re-download even rows already marked downloaded")
    parser.add_argument("--min-interval", type=float, default=None, metavar="SECONDS",
                        help=f"request spacing (floor {POLITE_INTERVAL_FLOOR_SECONDS}s)")
    parser.add_argument("--stop-after-errors", type=int, default=10,
                        help="abort the run after this many consecutive hard errors")
    parser.add_argument("--confirm-bulk", action="store_true",
                        help="allow a live run above the bulk threshold")
    parser.add_argument("--dry-run", action="store_true",
                        help="show the queue; no network, no writes")
    parser.add_argument("--verbose", action="store_true", help="console log level INFO")
    return parser


def build_queue(manifest: ProgressFile, args: argparse.Namespace) -> list[ProgressEntry]:
    """Rows to fetch this run, in chapter order."""
    wanted = parse_chapters(args.chapters)
    if args.force:
        candidates = list(manifest.entries())
    else:
        accepted = {STATUS_PENDING} | ({STATUS_ERROR} if args.retry_errors else set())
        candidates = [e for e in manifest.entries() if e.status in accepted]
    if wanted is not None:
        candidates = [e for e in candidates if e.n in wanted]
    candidates.sort(key=lambda e: e.n)
    if args.limit is not None and not args.all:
        candidates = candidates[: max(args.limit, 0)]
    return candidates


def parse_chapters(spec: Optional[str]) -> Optional[set[int]]:
    return None if not spec else set(dd.parse_int_list(spec))


def known_hashes(manifest: ProgressFile, raw_dir: Path,
                 logger: Optional[logging.Logger] = None) -> dict[str, int]:
    """sha256 -> chapter number, from the manifest and any raw files on disk.

    Reading the disk as well as progress.json means a manifest that lost its
    checksums still cannot store the same chapter twice.
    """
    table: dict[str, int] = {}
    for entry in manifest.discovered.values():
        if entry.sha256:
            table.setdefault(entry.sha256, entry.n)
    for path in sorted(raw_dir.glob("*.html")):
        if not path.stem.isdigit():
            continue
        try:
            digest = sha256_bytes(path.read_bytes())
        except OSError as exc:
            if logger:
                logger.warning("cannot read %s (%s)", path, exc.__class__.__name__)
            continue
        table.setdefault(digest, int(path.stem))
    return table


def raw_path_for(raw_dir: Path, number: int) -> Path:
    return raw_dir / f"{number}.html"


def download_queue(queue: Sequence[ProgressEntry], manifest: ProgressFile, adapter: dd.Adapter,
                   raw_dir: Path, policy: dd.RetrievalPolicy, args: argparse.Namespace,
                   logger: logging.Logger) -> dict[str, int]:
    """Fetch every queued chapter, checkpointing the manifest after each one."""
    interval = dd.normalize_interval(args.min_interval or policy.min_interval, policy, logger)
    limiter = dd.RateLimiter(interval, policy.jitter)
    hashes = known_hashes(manifest, raw_dir, logger)
    tally = {"downloaded": 0, "missing": 0, "error": 0, "duplicate": 0}
    consecutive_errors = 0
    dd.ensure_dirs(raw_dir)
    with Fetcher(policy, logger=logger, limiter=limiter) as fetcher:
        try:
            for position, entry in enumerate(queue, start=1):
                url = entry.url or adapter.chapter_url(entry.n)
                entry.url = url
                logger.info("[%d/%d] chapter-%d GET %s", position, len(queue), entry.n, url)
                result = fetcher.get(url, missing_markers=adapter.missing_markers)

                if result.reason == dd.REASON_MISSING:
                    entry.status = STATUS_MISSING
                    entry.error = None
                    entry.sha256 = None
                    tally["missing"] += 1
                    consecutive_errors = 0
                    logger.warning("chapter-%d missing (%s -> %s)", entry.n,
                                   result.status, result.final_url or "-")
                elif result.reason == dd.REASON_BLOCKED:
                    entry.status = STATUS_ERROR
                    entry.error = "blocked by robots.txt"
                    tally["error"] += 1
                    consecutive_errors += 1
                    logger.error("chapter-%d blocked by robots.txt; not fetched", entry.n)
                elif not result.ok or result.content is None:
                    entry.status = STATUS_ERROR
                    entry.error = result.error or f"unexpected {result.reason}"
                    tally["error"] += 1
                    consecutive_errors += 1
                    logger.error("chapter-%d error: %s", entry.n, entry.error)
                else:
                    # Normalise the cached bytes to UTF-8 so conversion and the
                    # checksum never depend on the server's missing charset.
                    payload = result.text.encode("utf-8") if result.text else result.content
                    digest = sha256_bytes(payload)
                    twin = hashes.get(digest)
                    if twin is not None and twin != entry.n:
                        entry.status = STATUS_ERROR
                        entry.error = f"duplicate of chapter {twin}"
                        entry.sha256 = digest
                        tally["duplicate"] += 1
                        tally["error"] += 1
                        consecutive_errors += 1
                        logger.error("chapter-%d raw HTML is byte-identical to chapter-%d",
                                     entry.n, twin)
                    else:
                        path = raw_path_for(raw_dir, entry.n)
                        dd.atomic_write_bytes(path, payload)
                        entry.status = STATUS_DOWNLOADED
                        entry.sha256 = digest
                        entry.raw_path = str(path.relative_to(dd.BASE_DIR))
                        entry.bytes = len(payload)
                        entry.error = None
                        entry.updated_utc = utc_now_iso()
                        hashes[digest] = entry.n
                        tally["downloaded"] += 1
                        consecutive_errors = 0
                        if result.text:
                            parsed = adapter.extract(result.text)
                            if parsed.title:
                                entry.title = parsed.title
                            if not parsed.paragraphs:
                                entry.status = STATUS_ERROR
                                entry.error = "downloaded but no body paragraphs found"
                                entry.title = parsed.title or entry.title
                                tally["downloaded"] -= 1
                                tally["error"] += 1
                                consecutive_errors += 1
                                logger.error("chapter-%d has no extractable body: %s",
                                             entry.n, "; ".join(parsed.notes) or "-")
                        logger.info("chapter-%d stored %s (%d bytes, sha256 %s…)", entry.n,
                                    path.name, entry.bytes or 0, digest[:12])
                write_progress(manifest, args.progress)
                if (args.stop_after_errors and consecutive_errors >= args.stop_after_errors):
                    logger.error("aborting after %d consecutive errors", consecutive_errors)
                    print(f"aborting after {consecutive_errors} consecutive errors; "
                          f"progress.json is saved", file=sys.stderr)
                    break
        except KeyboardInterrupt:
            logger.warning("interrupted; flushing progress.json")
            write_progress(manifest, args.progress)
            print("\ninterrupted; downloaded chapters are recorded in progress.json",
                  file=sys.stderr)
        stats = dict(fetcher.stats)
    logger.info("download run: %s; http requests=%d retries=%d blocked=%d",
                tally, stats.get("requests", 0), stats.get("retries", 0), stats.get("blocked", 0))
    return tally


def print_plan(queue: Sequence[ProgressEntry], raw_dir: Path, args: argparse.Namespace,
               policy: dd.RetrievalPolicy, counts: dict[str, int]) -> None:
    interval = max(args.min_interval or policy.min_interval, POLITE_INTERVAL_FLOOR_SECONDS)
    worst = interval + policy.jitter
    print("download.py --dry-run (no network, no writes)")
    print(f"  manifest      : {args.progress} -> {counts}")
    print(f"  raw dir       : {raw_dir} ({len(list(raw_dir.glob('*.html')))} files cached)")
    print(f"  queue         : {len(queue)} chapter(s): "
          f"{dd.format_ranges([e.n for e in queue]) if queue else '(none)'}")
    print(f"  pacing        : >= {interval}s + up to {policy.jitter}s jitter "
          f"-> ~{round(len(queue) * interval / 60, 1)}-{round(len(queue) * worst / 60, 1)} min")
    print(f"  retries       : {policy.max_retries} attempts, base {policy.backoff_base}s, "
          f"cap {policy.backoff_cap}s, honours Retry-After")
    print(f"  robots.txt    : enforced; disallowed paths are refused")
    if queue:
        print(dd.format_table(["n", "status", "url"],
                              [(e.n, e.status, e.url) for e in queue[:10]]))


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logger = setup_logging("download",
                           level=logging.DEBUG if args.verbose else logging.INFO,
                           console_level=logging.INFO if args.verbose else logging.WARNING)
    policy = load_policy()

    manifest = load_progress(args.progress, logger=logger)
    if manifest is None:
        print(f"error: {args.progress} not found — run scripts/discover.py first "
              f"(e.g. `--only 1,2,3 --seed`)", file=sys.stderr)
        logger.error("progress.json missing at %s", args.progress)
        return 2

    source = args.source or manifest.source
    try:
        adapter = get_adapter(source, chapter_url_pattern=args.url_pattern)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        logger.error("%s", exc)
        return 2

    queue = build_queue(manifest, args)
    if args.dry_run:
        print_plan(queue, args.raw_dir, args, policy, manifest.counts())
        return 0
    if not queue:
        print("nothing to download: no pending chapters in the queue")
        print(f"  manifest counts: {manifest.counts()}")
        return 0
    if len(queue) > BULK_REQUEST_THRESHOLD and not args.confirm_bulk:
        print(f"refusing {len(queue)} live downloads without --confirm-bulk (threshold "
              f"{BULK_REQUEST_THRESHOLD}); see sources.md permission caveats.", file=sys.stderr)
        return 2

    tally = download_queue(queue, manifest, adapter, args.raw_dir, policy, args, logger)
    write_progress(manifest, args.progress)
    print("\ndownload run summary")
    print(dd.format_table(["result", "chapters"], [(k, v) for k, v in tally.items()]))
    print(f"manifest counts: {manifest.counts()}")
    print(f"progress.json  : {args.progress}")
    print(f"logs           : {dd.DOWNLOAD_LOG_PATH.name}, {dd.ERRORS_LOG_PATH.name}")
    return 0 if tally["error"] == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\ninterrupted before the run could finish", file=sys.stderr)
        raise SystemExit(130)
