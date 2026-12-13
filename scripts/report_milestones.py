#!/usr/bin/env python3
"""Milestone reporter for the Demon's Diary collection — snapshot-first, live-safe.

This script is a *reporter*. It never downloads, never talks to the network, never
writes inside ``eng-chapters/`` (except behind ``--promote``), never touches
``progress.json``, and never talks to git beyond read-only status queries. It is
independent of the ``demons-diary-bulk`` service: the service may run while this
reports, because every analysis happens against a private **snapshot** of the live
state, not against the live paths.

Pipeline of one report run
--------------------------
1. a throwaway work tree is created with ``tempfile`` under the ignored
   ``.milestone-work/run-*/`` directory;
2. the helper scripts (``ddcommon``, ``gapcheck``, ``convert``, ``validate``) are
   **copied** into ``<work>/scripts`` so their ``BASE_DIR`` (derived from
   ``__file__``) resolves inside the snapshot instead of the live tree;
3. ``progress.json`` and ``metadata.json`` are copied, and every ``downloaded``
   cache entry is **hash-verified** against its recorded ``sha256`` before being
   hardlinked into ``<work>/logs/raw/{n}.html`` — a corrupt or absent cache file is
   counted and skipped, never silently trusted;
4. the existing CLIs are driven unchanged: ``gapcheck.py --out``, then
   ``convert.py --title-map``, then ``validate.py --json``;
5. only *sanitised metadata* is read back (titles, numbers, statuses, checksums,
   counts). Chapter bodies are never loaded into this process, so no prose can
   reach a report, a log, or an LLM.

Public artefacts (written at the project root, byte-stable: no timestamps, so
re-running on unchanged input produces identical files and empty git diffs)
---------------------------------------------------------------------------
``milestone-progress.json``  status counts of the snapshot + its checksum
``chapter-mapping.csv``      url -> title number -> file, with the **actual**
                             validation status observed in the snapshot
``validation-report.json``   per file: file, url_number, title_number, status, sha
``missing-chapters.json``    uncovered title numbers; ``confirmation_status`` stays
                             ``provisional`` until the whole 1..last-known-url source
                             range is cached *and* parsed. Merges are never inferred
                             from numbering drift or nearby split pages — only an
                             explicit part label counts, and duplicates come solely
                             from validation body fingerprints.
``duplicates.json``          groups of files sharing one body sha256

Reporting rules
---------------
* every crossed milestone boundary (100, 200, 300 …) is reported, not just the highest
  one still above the stored counter;
* passing (``ok``) and warn are counted and printed **separately** — a milestone is
  crossed by ``passing + warn``, never by a merged blob;
* QA detail is summarised as **finding codes** (``quote-balance=61, word-count=20``).
  Finding messages are never echoed, because validate.py embeds body samples in them;
* the closing block is labelled ``FINAL`` only when the pipeline is genuinely finished
  (nothing pending, no hash failures, nothing left unconverted, service down, ``DONE``
  logged). While work remains it says ``PROGRESS`` and the corpus line spells out how
  many title numbers are still uncovered and how many sit beyond the observed source
  range — an incomplete corpus is never reported as complete;
* ``--dry-run`` changes nothing at all: no public artefact, no ``state.json``, no
  ``telegram.log``;
* the bulk lock file is reported as *advisory* only — the caller of this script holds an
  external flock of its own, so "service down" is decided by systemd alone, never by a
  lock this script could mistake for the downloader.

Promotion (``--promote --yes``) needs service stopped **and** zero pending rows **and**
zero sha256 failures **and** the ``DONE`` marker. Nothing is promoted when the eligible
set is empty, a recorded promotion is never repeated (needs ``--allow-repromote``), and a
rollback slot is never overwritten: the live ``eng-chapters`` is renamed into a *free*
``.milestone-work/eng-chapters-prev-<UTC>`` slot first, then the staged tree takes its
place, and any failure between those two renames restores the backup and prints the
``mv`` command. The milestone counter is deliberately left intact by a promotion.

Usage::

    python3 scripts/report_milestones.py --dry-run            # report only, zero writes
    python3 scripts/report_milestones.py                      # publish artefacts + state
    python3 scripts/report_milestones.py --skip-convert       # gapcheck-only, fast
    python3 scripts/report_milestones.py --promote --yes      # final promotion pass
    python3 scripts/report_milestones.py --reset-state --milestone-step 100
    python3 scripts/report_milestones.py --root /tmp/fixture --milestone-step 1
"""

from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

BASE_DIR: Path = Path(__file__).resolve().parent.parent
HELPERS: tuple[str, ...] = ("ddcommon.py", "gapcheck.py", "convert.py", "validate.py")
WORK_DIRNAME: str = ".milestone-work"
LOCK_PATH: Path = Path("/tmp/demons-diary-bulk.lock")
DEFAULT_UNIT: str = "demons-diary-bulk.service"

ART_PROGRESS: str = "milestone-progress.json"
ART_MAPPING: str = "chapter-mapping.csv"
ART_VALIDATION: str = "validation-report.json"
ART_MISSING: str = "missing-chapters.json"
ART_DUPLICATES: str = "duplicates.json"
PUBLIC_ARTIFACTS: tuple[str, ...] = (ART_PROGRESS, ART_MAPPING, ART_VALIDATION,
                                     ART_MISSING, ART_DUPLICATES)

MAPPING_COLUMNS: tuple[str, ...] = ("url_number", "title_number", "chapter_title",
                                    "source_url", "validation_status", "file")
STATUS_OK: str = "ok"
STATUS_WARN: str = "warn"
STATUS_ERROR: str = "error"
#: a title number is "validated" for milestone purposes when it reaches the reader
VALIDATED_STATUSES: frozenset[str] = frozenset({STATUS_OK, STATUS_WARN})
URL_TAIL_RE = re.compile(r"(\d+)/?$")
DONE_RE = re.compile(r"\bDONE\b")
TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})Z?$")
#: safety valve so a reset counter cannot flood the channel; the state still records
#: every boundary that was folded into the catch-up report.
MAX_MILESTONE_REPORTS: int = 10


# --------------------------------------------------------------------------- #
# small shared helpers
# --------------------------------------------------------------------------- #
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dump_json(payload: Any) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def parse_ts(value: Optional[str]) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    match = TS_RE.match(value.strip())
    if not match:
        return None
    return datetime.fromisoformat(match.group(1)).replace(tzinfo=timezone.utc)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


#: Only these summary lines may leave a helper's stdout into this process's own
#: output. Per-chapter finding lines embed body samples (`heading: '…first 60 chars'`),
#: so they are dropped by construction rather than filtered later.
SUMMARY_LINE_RE = re.compile(
    r"^(converted \d|sub-part splits|manifest |json report |validation log |result: |summary: "
    r"|chapters: \d|validate\.py |convert\.py |gapcheck\.py |  (?:url range|real title range))")


def safe_tail(text: str, limit: int = 6) -> str:
    """Keep only count/summary lines; never echo chapter text or finding messages."""
    keep = [line.strip()[:120] for line in text.splitlines() if SUMMARY_LINE_RE.match(line.strip())]
    return "\n".join(keep[-limit:]) or "(no summary line)"


def run_cli(name: str, argv: Sequence[object], cwd: Path, out_path: Path,
            timeout: int) -> "StepResult":
    """Run a helper CLI, teeing combined output to a private file. Bodies stay on disk."""
    rc: int
    try:
        proc = subprocess.run([str(item) for item in argv], cwd=str(cwd), capture_output=True,
                              text=True, timeout=timeout)
        rc = proc.returncode
        combined = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    except subprocess.TimeoutExpired:
        rc, combined = 124, f"TIMEOUT after {timeout}s"
    except OSError as exc:
        rc, combined = 125, f"SPAWN ERROR {exc.__class__.__name__}: {exc}"
    write_text(out_path, combined)
    return StepResult(name=name, rc=rc, tail=safe_tail(combined))


# --------------------------------------------------------------------------- #
# snapshot
# --------------------------------------------------------------------------- #
@dataclass
class Snapshot:
    root: Path
    work: Path
    progress_sha: str = ""
    source: str = "wuxiadreams"
    entries: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    hash_ok: int = 0
    hash_mismatch: int = 0
    cache_absent: int = 0
    mismatch_urls: list[int] = field(default_factory=list)
    absent_urls: list[int] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def raw_dir(self) -> Path:
        return self.work / "logs" / "raw"

    @property
    def scripts(self) -> Path:
        return self.work / "scripts"

    @property
    def progress(self) -> Path:
        return self.work / "progress.json"

    @property
    def titlenum(self) -> Path:
        return self.work / "logs" / "titlenum.json"

    @property
    def eng(self) -> Path:
        return self.work / "eng-chapters"

    @property
    def validated(self) -> Path:
        return self.work / "logs" / "validated.json"


def build_snapshot(root: Path, work: Path, limit: Optional[int]) -> Snapshot:
    """Copy scripts/state and hash-verified raw cache into an isolated tree."""
    snap = Snapshot(root=root, work=work)
    snap.scripts.mkdir(parents=True, exist_ok=True)
    snap.raw_dir.mkdir(parents=True, exist_ok=True)
    missing_helpers = [name for name in HELPERS if not (root / "scripts" / name).exists()]
    if missing_helpers:
        raise SystemExit(f"error: helper script(s) absent from {root / 'scripts'}: "
                         f"{', '.join(missing_helpers)}")
    for name in HELPERS:
        shutil.copy2(root / "scripts" / name, snap.scripts / name)
    src_progress = root / "progress.json"
    if not src_progress.exists():
        raise SystemExit(f"error: {src_progress} not found")
    shutil.copy2(src_progress, snap.progress)
    snap.progress_sha = sha256_file(snap.progress)
    if (root / "metadata.json").exists():
        shutil.copy2(root / "metadata.json", snap.work / "metadata.json")
    try:
        snap.metadata = json.loads((snap.work / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        snap.metadata = {}

    payload = json.loads(snap.progress.read_text(encoding="utf-8"))
    entries = [e for e in payload.get("discovered", []) if isinstance(e, dict) and "n" in e]
    snap.source = str(payload.get("source")
                      or (snap.metadata.get("primary_source") or {}).get("id")
                      or "wuxiadreams")
    entries.sort(key=lambda e: int(e["n"]))
    snap.entries = entries
    snap.counts = {}
    for entry in entries:
        status = str(entry.get("status") or "unknown")
        snap.counts[status] = snap.counts.get(status, 0) + 1

    downloaded = [e for e in entries if e.get("status") == "downloaded"]
    if limit is not None:
        downloaded = downloaded[:max(limit, 0)]
    for entry in downloaded:
        number = int(entry["n"])
        rel = entry.get("raw_path") or f"logs/raw/{number}.html"
        src = root / str(rel)
        if not src.exists() or not src.is_file():
            snap.cache_absent += 1
            snap.absent_urls.append(number)
            continue
        expected = str(entry.get("sha256") or "")
        actual = sha256_file(src)
        if expected and actual != expected:
            snap.hash_mismatch += 1
            snap.mismatch_urls.append(number)
            continue
        dest = snap.raw_dir / f"{number}.html"
        try:
            os.link(src, dest)
        except OSError:
            shutil.copyfile(src, dest)
        snap.hash_ok += 1
    return snap


# --------------------------------------------------------------------------- #
# pipeline drivers
# --------------------------------------------------------------------------- #
@dataclass
class StepResult:
    name: str
    rc: int
    tail: str
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.rc == 0


def run_pipeline(snap: Snapshot, expected: int, last_known: int, timeout: int,
                 skip_convert: bool) -> list[StepResult]:
    steps: list[StepResult] = []
    py = sys.executable or "python3"
    logs = snap.work / "logs"
    steps.append(run_cli("gapcheck", [py, snap.scripts / "gapcheck.py", "--raw-dir", snap.raw_dir,
                                      "--out", snap.titlenum, "--progress", snap.progress,
                                      "--expected-chapters", expected,
                                      "--last-known-url", last_known],
                         cwd=snap.work, out_path=logs / "gapcheck.out", timeout=timeout))
    if skip_convert:
        return steps
    if not snap.titlenum.exists():
        return steps + [StepResult("convert", 127, "", "skipped: gapcheck made no title map")]
    steps.append(run_cli("convert", [py, snap.scripts / "convert.py", "--title-map", snap.titlenum,
                                     "--all-downloaded", "--raw-dir", snap.raw_dir,
                                     "--out-dir", snap.eng, "--progress", snap.progress],
                         cwd=snap.work, out_path=logs / "convert.out", timeout=timeout))
    if not snap.eng.exists() or not any(snap.eng.rglob("chapter-*.md")):
        return steps + [StepResult("validate", 127, "", "skipped: no Markdown produced")]
    result = run_cli("validate", [py, snap.scripts / "validate.py", "--out-dir", snap.eng,
                                  "--progress", snap.progress, "--raw-dir", snap.raw_dir,
                                  "--json", snap.validated, "--manifest", logs / "manifest.json",
                                  "--log", logs / "validation.log"],
                     cwd=snap.work, out_path=logs / "validate.out", timeout=timeout)
    # validate exits 1 when a chapter has findings; that is a report, not a crash.
    steps.append(StepResult("validate", 0 if result.rc in (0, 1) else result.rc, result.tail,
                            f"validate rc={result.rc}"))
    return steps


# --------------------------------------------------------------------------- #
# metadata-only reading of the results
# --------------------------------------------------------------------------- #
def load_title_map(path: Path) -> tuple[dict[int, int], dict[int, str], dict[str, Any],
                                        list[int]]:
    """url -> title number, url -> title, gapcheck analysis, and the explicit part URLs."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}, {}, []
    table: dict[int, int] = {}
    for key, value in (data.get("url_to_title_number") or {}).items():
        try:
            table[int(key)] = int(value)
        except (TypeError, ValueError):
            continue
    titles: dict[int, str] = {}
    for key, value in (data.get("titles") or {}).items():
        try:
            titles[int(key)] = str(value)
        except (TypeError, ValueError):
            continue
    analysis = data.get("analysis") if isinstance(data.get("analysis"), dict) else {}
    part_urls = [int(u) for u in (data.get("part_urls") or []) if str(u).lstrip("-").isdigit()]
    return table, titles, analysis, part_urls


def load_validation(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], {}
    rows = [r for r in (data.get("chapters") or []) if isinstance(r, dict)]
    cross = data.get("cross_check") if isinstance(data.get("cross_check"), dict) else {}
    return rows, cross


def url_of(source: str, fallback: Optional[int]) -> Optional[int]:
    match = URL_TAIL_RE.search(source or "")
    if match:
        return int(match.group(1))
    return fallback


# --------------------------------------------------------------------------- #
# cache -> Markdown fidelity review
#
# validate.py's quote heuristic is deliberately broad, so source-authentic prose
# (a page whose “ and ” counts simply differ) comes back as a hard error. This
# review never rewrites and never trusts: it re-derives the Markdown from the
# cached HTML with the project's own adapter and reclassifies a finding **only**
# when the file's prose is byte-identical to what the cache yields, i.e. the
# flagged condition is a property of the source page, not of the conversion.
# --------------------------------------------------------------------------- #
RECLASSIFIABLE: frozenset[str] = frozenset({"quote-balance", "script-fragment"})
CODE_CHARS: frozenset[str] = frozenset("<>{}[];=\\")
#: codes that always stay hard: real corruption can never be cleared by fidelity
ALWAYS_HARD: frozenset[str] = frozenset({"word-count", "html-tags", "mojibake", "empty-body",
                                         "heading", "heading-extra", "encoding", "bom",
                                         "filename", "source-url", "url-number", "frontmatter",
                                         "read"})
_HELPER_CACHE: dict[str, Any] = {}


def load_helpers(snap: Snapshot, source: str) -> Optional[tuple[Any, Any, Any]]:
    """Import the *snapshot's* copies of ddcommon/validate (read-only use)."""
    key = str(snap.work)
    if key in _HELPER_CACHE:
        return _HELPER_CACHE[key]
    sys.path.insert(0, str(snap.scripts))
    try:
        dd = importlib.import_module("ddcommon")
        validate = importlib.import_module("validate")
        adapter = dd.get_adapter(source or "wuxiadreams")
        result = (dd, validate, adapter)
    except Exception:                                     # pragma: no cover - defensive
        result = None
    finally:
        if str(snap.scripts) in sys.path:
            sys.path.remove(str(snap.scripts))
    _HELPER_CACHE[key] = result
    return result


def markdown_prose(text: str) -> Optional[str]:
    """Prose after the frontmatter fence and the single `# ` heading."""
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 3)
    if end == -1:
        return None
    lines = text[end + 5:].split("\n")
    for index, line in enumerate(lines[:8]):
        if not line.strip():
            continue
        if line.startswith("# ") or (line.startswith("#") and not line.startswith("##")):
            return "\n".join(lines[index + 1:]).strip("\n")
        return None
    return None


def prose_only_marker(text: str, marker: str) -> bool:
    """True when every occurrence of `marker` sits in plain prose, not in code."""
    position = 0
    while True:
        index = text.find(marker, position)
        if index == -1:
            return True
        start = text.rfind("\n\n", 0, index) + 2
        stop = text.find("\n\n", index)
        paragraph = text[start:stop if stop != -1 else len(text)]
        after = text[index + len(marker): index + len(marker) + 3].lstrip()
        if CODE_CHARS & set(paragraph) or after.startswith(("(", "=>", "::")):
            return False
        position = index + len(marker)


def fidelity_review(snap: Snapshot, rows: list[dict[str, Any]], source: str,
                    strict: bool) -> dict[str, Any]:
    """Reclassify provably source-authentic hard errors; mutate `rows` in place."""
    out: dict[str, Any] = {"checked": 0, "exact": 0, "mismatched": 0, "unreadable": 0,
                           "strict": bool(strict), "reclassified": [], "kept": []}
    candidates = []
    for row in rows:
        codes = {str(f.get("code") or "") for f in (row.get("findings") or [])
                 if str(f.get("level") or "") == STATUS_ERROR}
        if not codes or not codes <= RECLASSIFIABLE or codes & ALWAYS_HARD:
            continue
        candidates.append((row, codes))
    if not candidates or strict:
        out["kept"] = [{"file": str(r.get("file")), "codes": sorted(c),
                        "reason": "strict-validator" if strict else "non-reclassifiable codes"}
                       for r, c in candidates]
        return out
    helpers = load_helpers(snap, source)
    if helpers is None:
        out["notes"] = "snapshot helpers unavailable — no reclassification attempted"
        return out
    _dd, _validate, adapter = helpers
    for row, codes in candidates:
        filename = str(row.get("file") or "")
        url = url_of(str(row.get("source") or ""), None)
        out["checked"] += 1
        raw_path = snap.raw_dir / f"{url}.html"
        md_path = snap.eng / filename
        try:
            html = raw_path.read_text(encoding="utf-8")
            text = md_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            out["unreadable"] += 1
            out["kept"].append({"file": filename, "codes": sorted(codes),
                               "reason": "cache or Markdown unreadable"})
            continue
        extracted = adapter.extract(html)
        cache_prose = ("\n\n".join(extracted.paragraphs)
                       if getattr(extracted, "container_found", False) and extracted.paragraphs
                       else None)
        prose = markdown_prose(text)
        if cache_prose is None or prose is None:
            out["mismatched"] += 1
            out["kept"].append({"file": filename, "codes": sorted(codes),
                               "reason": "no cache container paragraph set"})
            continue
        faithful = prose == cache_prose.strip("\n")
        out["exact" if faithful else "mismatched"] += 1
        if not faithful:
            out["kept"].append({"file": filename, "codes": sorted(codes),
                               "reason": "Markdown differs from cached HTML"})
            continue
        cleared: list[str] = []
        held: list[str] = []
        for code in sorted(codes):
            if code == "quote-balance":
                imbalance = abs(cache_prose.count("\u201c") - cache_prose.count("\u201d"))
                if imbalance:
                    cleared.append(code)
                else:
                    held.append(code)
            elif code == "script-fragment":
                markers = [m for m in getattr(_validate, "SCRIPT_MARKERS", ()) if m in prose]
                if markers and all(prose_only_marker(prose, m) for m in markers):
                    cleared.append(code)
                else:
                    held.append(code)
        if held:
            out["kept"].append({"file": filename, "codes": sorted(codes),
                               "reason": "not source-authentic: " + ", ".join(held)})
            continue
        row["status"] = STATUS_WARN
        out["reclassified"].append({"file": filename, "codes": cleared,
                                    "basis": "cache-to-Markdown paragraph set is identical",
                                    "markers_checked": [m for m in
                                                        getattr(_validate, "SCRIPT_MARKERS", ())
                                                        if m in prose]})
    return out


@dataclass
class Report:
    mapping_rows: list[list[Any]] = field(default_factory=list)
    validation_rows: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    status_tally: dict[str, int] = field(default_factory=dict)
    duplicates: list[list[str]] = field(default_factory=list)
    missing: dict[str, Any] = field(default_factory=dict)
    #: finding codes with counts — the only QA detail this script ever surfaces,
    #: because a finding *message* can quote chapter text.
    error_codes: dict[str, int] = field(default_factory=dict)
    warn_codes: dict[str, int] = field(default_factory=dict)
    cross_codes: dict[str, int] = field(default_factory=dict)
    part_urls: set[int] = field(default_factory=set)
    #: cache->Markdown fidelity evidence, and file -> codes moved error -> warn
    fidelity: dict[str, Any] = field(default_factory=dict)
    reclassified: dict[str, set[str]] = field(default_factory=dict)


def build_report(snap: Snapshot, expected: int, last_known: int, strict: bool = False) -> Report:
    title_map, titles, analysis, part_urls = load_title_map(snap.titlenum)
    val_rows, cross = load_validation(snap.validated)
    rep = Report()
    # only pages whose own title carries a part label, never drift or nearby numbers
    rep.part_urls = set(part_urls)

    by_url: dict[int, dict[str, Any]] = {}
    # validate.py --json also lists synthetic cross-check rows (not-converted,
    # raw-cache, orphan) that have no produced file behind them: no body sha, no
    # source URL. Those are status, not content, so they must not name a file.
    real_rows = [r for r in val_rows if str(r.get("sha256") or "")
                 and re.match(r"^chapter-\d{4}(?:-part\d{4})?\.md$", str(r.get("file") or ""))]
    rep.fidelity = fidelity_review(snap, real_rows, snap.source, strict)
    for item in rep.fidelity.get("reclassified", []):
        rep.reclassified[str(item["file"])] = set(item["codes"])
    for row in real_rows:
        url = url_of(str(row.get("source") or ""), None)
        if url is None:
            match = re.match(r"^chapter-(\d{4})(?:-part(\d{4}))?\.md$", str(row.get("file") or ""))
            url = int(match.group(2)) if match and match.group(2) else (
                int(match.group(1)) if match else None)
        if url is None:
            continue
        by_url[url] = row

    hash_bad = set(snap.mismatch_urls) | set(snap.absent_urls)
    for entry in snap.entries:
        url = int(entry["n"])
        title_number = title_map.get(url)
        row = by_url.get(url)
        if row is not None:
            status = str(row.get("status") or STATUS_ERROR)
            filename = str(row.get("file") or "")
            title_number = int(row.get("n") or 0) or title_number
        elif entry.get("status") == "downloaded":
            status = ("hash_mismatch" if url in hash_bad else "not_converted")
            filename = ""
        elif url > last_known:
            status = "missing"
            filename = ""
        else:
            status = str(entry.get("status") or "pending")
            filename = ""
        rep.status_tally[status] = rep.status_tally.get(status, 0) + 1
        rep.mapping_rows.append([url, "" if title_number is None else title_number,
                                 titles.get(url, ""), str(entry.get("url") or ""), status, filename])

    seen_sha: dict[str, list[str]] = {}
    for row in sorted(real_rows, key=lambda r: str(r.get("file") or "")):
        sha = str(row.get("sha256") or "")
        filename = str(row.get("file") or "")
        rep.validation_rows.append({
            "file": filename,
            "url_number": url_of(str(row.get("source") or ""), None),
            "title_number": int(row.get("n") or 0) or None,
            "status": str(row.get("status") or ""),
            "sha": sha,
        })
        if sha:
            seen_sha.setdefault(sha, []).append(filename)
    rep.duplicates = sorted(groups for groups in seen_sha.values() if len(groups) > 1)

    validated_titles = {int(r["title_number"]) for r in rep.validation_rows
                        if r["title_number"] and r["status"] in VALIDATED_STATUSES}
    # Every title number any *cached* page claims, and the URL numbers whose page is
    # actually present and hash-verified in the snapshot.
    observed_titles = {int(v) for v in title_map.values()}
    cached_urls = {int(p.stem) for p in snap.raw_dir.glob("*.html") if p.stem.isdigit()}
    coverage_holes = sorted(set(range(1, last_known + 1)) - cached_urls)
    cached_max = max(title_map, default=0)
    max_real = int(analysis.get("max_real") or max(observed_titles, default=0))
    cached_pages = int(analysis.get("cached_pages") or len(cached_urls))
    unparsed = int(analysis.get("unparsed") or 0)
    pending = int(snap.counts.get("pending", 0))
    # The source range is only exhausted when every URL 1..last_known is cached and
    # every cached page yields a title number; until then nothing can be called absent.
    source_exhausted = bool(cached_pages >= last_known and not coverage_holes
                            and not unparsed and not pending)
    missing: list[dict[str, Any]] = []
    for number in range(1, expected + 1):
        if number in validated_titles:
            continue
        if number > max_real:
            reason = "beyond_source_observed"
        elif number in observed_titles:
            reason = "cached_unvalidated"
        elif source_exhausted:
            reason = "confirmed_absent_from_source"
        else:
            reason = "coverage_hole"
        missing.append({"title_number": number, "reason": reason})
    blocking: list[str] = []
    if pending:
        blocking.append(f"{pending} manifest row(s) still pending")
    if cached_max < last_known:
        blocking.append(f"cache reaches url-{cached_max} of {last_known}")
    if coverage_holes:
        blocking.append(f"{len(coverage_holes)} URL hole(s) inside 1..{last_known}")
    if snap.hash_mismatch or snap.cache_absent:
        blocking.append(f"{snap.hash_mismatch + snap.cache_absent} cache row(s) unverifiable")
    if unparsed:
        blocking.append(f"{unparsed} cached page(s) have no parsable title number")

    def numbers_of(*reasons: str) -> list[int]:
        return [m["title_number"] for m in missing if m["reason"] in reasons]

    counts_by_reason: dict[str, int] = {}
    for item in missing:
        key = str(item["reason"])
        counts_by_reason[key] = counts_by_reason.get(key, 0) + 1
    tail_numbers = numbers_of("beyond_source_observed")
    rep.missing = {
        "numbering": "title_number",
        "expected_chapters": expected,
        "range": [1, expected],
        "source_last_url": last_known,
        "source_url_range": [1, last_known],
        "coverage_target": f"full 1..{last_known} source parse",
        "source_range_fully_parsed": source_exhausted,
        "max_observed_title": max_real,
        "observed_title_key_count": len(observed_titles),
        "merge_inference": "disabled — drift and nearby split pages never imply a merge",
        "explicit_part_pages": sorted(rep.part_urls),
        "confirmed": source_exhausted and not blocking,
        "confirmation_status": "confirmed" if (source_exhausted and not blocking) else "provisional",
        "blocking": blocking,
        "counts_by_reason": counts_by_reason,
        # numbers proven absent from the whole source range — empty until then
        "confirmed_missing_numbers": numbers_of("confirmed_absent_from_source"),
        # numbers a cached page claims but no passing/warn file carries
        "unvalidated_numbers": numbers_of("cached_unvalidated"),
        # URL slots with no hash-verified page: no conclusion is possible yet
        "coverage_holes": coverage_holes,
        "coverage_hole_count": len(coverage_holes),
        # above the highest title any page claims: reported, not filled
        "beyond_source_observed_numbers": tail_numbers,
        "beyond_source_observed_count": len(tail_numbers),
        "missing": missing,
        "missing_count": len(missing),
        "snapshot_sha256": snap.progress_sha,
    }
    real_ids = {id(r) for r in real_rows}
    for row in val_rows:
        bucket_target = rep.cross_codes if id(row) not in real_ids else None
        moved = rep.reclassified.get(str(row.get("file") or ""), set())
        for finding in (row.get("findings") or []):
            code = str(finding.get("code") or "unknown")
            level = str(finding.get("level") or "")
            if bucket_target is not None:
                bucket_target[code] = bucket_target.get(code, 0) + 1
            elif level == STATUS_ERROR and code not in moved:
                rep.error_codes[code] = rep.error_codes.get(code, 0) + 1
            elif level in (STATUS_WARN, STATUS_ERROR):
                rep.warn_codes[code] = rep.warn_codes.get(code, 0) + 1

    converted = sum(1 for r in rep.validation_rows if r["status"] in VALIDATED_STATUSES)
    rep.counts = {
        "expected_chapters": expected,
        "source_last_url": last_known,
        "cached_verified": snap.hash_ok,
        "cached_hash_mismatch": snap.hash_mismatch,
        "cached_absent": snap.cache_absent,
        "converted": converted,
        "validated_passing": sum(1 for r in rep.validation_rows if r["status"] == STATUS_OK),
        "validated_warn": sum(1 for r in rep.validation_rows if r["status"] == STATUS_WARN),
        "validated_error": sum(1 for r in rep.validation_rows if r["status"] == STATUS_ERROR),
        "not_converted": rep.status_tally.get("not_converted", 0),
        "duplicate_groups": len(rep.duplicates),
        "missing_titles": len(missing),
        "unreachable_titles": int(rep.missing["counts_by_reason"].get("beyond_source_observed", 0)),
        "confirmed_missing_titles": len(rep.missing["confirmed_missing_numbers"]),
        "coverage_holes": int(rep.missing["coverage_hole_count"]),
        "fidelity_exact": int(rep.fidelity.get("exact", 0)),
        "fidelity_mismatched": int(rep.fidelity.get("mismatched", 0)),
        "reclassified_files": len(rep.fidelity.get("reclassified", [])),
        "reclassification_kept": len(rep.fidelity.get("kept", [])),
        "part_urls": len(rep.part_urls),
        "error_findings": sum(rep.error_codes.values()),
        "warn_findings": sum(rep.warn_codes.values()),
    }
    rep.counts.update({f"progress_{k}": v for k, v in snap.counts.items()})
    return rep


# --------------------------------------------------------------------------- #
# service / git / milestone-log observation (all read-only)
# --------------------------------------------------------------------------- #
def service_running(unit: str, mode: str) -> tuple[str, str]:
    """Return `("running"|"stopped"|"unknown", detail)`.

    A held flock is **never** read as "running": the caller of this reporter holds an
    external lock of its own, so only systemd state can prove the bulk service is
    down. If systemd cannot answer, the state is "unknown" and promotion stays blocked.
    """
    if mode == "assume-stopped":
        return "stopped", "assumed stopped (--service)"
    if mode == "assume-running":
        return "running", "assumed running (--service)"
    try:
        active = subprocess.run(["systemctl", "is-active", unit], capture_output=True,
                                text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown", "systemctl unusable"
    if active == "active":
        return "running", f"{unit} active"
    if active in ("inactive", "failed", "deactivating"):
        return "stopped", f"{unit} {active}"
    return "unknown", f"{unit} state '{active or 'not-found'}' (unit not installed?)"


def lock_state() -> tuple[bool, str]:
    """Advisory only: whether the bulk lock file is currently held by anyone."""
    try:
        handle = os.open(str(LOCK_PATH), os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        return False, "lock file unusable"
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False, "not held"
    except OSError:
        return True, "held"
    finally:
        os.close(handle)


def git_status(root: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"available": False, "branch": "?", "dirty": 0, "untracked": 0,
                           "lines": [], "head": ""}
    try:
        proc = subprocess.run(["git", "-C", str(root), "status", "--porcelain=v1", "-b"],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return out
    if proc.returncode != 0:
        out["error"] = proc.stderr.strip()[:120]
        return out
    out["available"] = True
    for line in proc.stdout.splitlines():
        if line.startswith("## "):
            out["branch"] = line[3:].split("...")[0].strip()
            continue
        out["lines"].append(line)
        out["dirty"] += 1
        if line.startswith("??"):
            out["untracked"] += 1
    head = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%h %s"],
                          capture_output=True, text=True, timeout=10)
    out["head"] = head.stdout.strip()[:120] if head.returncode == 0 else ""
    out["work_ignored"] = subprocess.run(
        ["git", "-C", str(root), "check-ignore", "-q", WORK_DIRNAME]).returncode == 0
    return out


def done_marker(root: Path) -> tuple[bool, str]:
    path = root / "logs" / "milestones.log"
    try:
        lines = [ln for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
                 if ln.strip()]
    except OSError:
        return False, "no logs/milestones.log"
    last_state = max((i for i, ln in enumerate(lines) if " state " in ln), default=-1)
    for index in range(len(lines) - 1, -1, -1):
        if DONE_RE.search(lines[index]) and index >= last_state:
            return True, lines[index][:160]
    return False, (lines[-1][:160] if lines else "empty milestones.log")


def progress_rate(snap: Snapshot) -> tuple[float, Optional[str]]:
    stamps = sorted(t for t in (parse_ts(e.get("updated_utc")) for e in snap.entries
                                if e.get("status") == "downloaded") if t is not None)
    if len(stamps) < 2:
        return 0.0, None
    span = (stamps[-1] - stamps[0]).total_seconds()
    if span <= 0:
        return 0.0, None
    rate = (len(stamps) - 1) / span * 3600.0
    pending = int(snap.counts.get("pending", 0))
    if not rate or pending <= 0:
        return rate, None
    seconds = pending / rate * 3600.0
    eta = datetime.now(timezone.utc).timestamp() + seconds
    return rate, datetime.fromtimestamp(eta, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


# --------------------------------------------------------------------------- #
# public artefacts
# --------------------------------------------------------------------------- #
def publish(root: Path, snap: Snapshot, rep: Report, dry_run: bool) -> list[str]:
    payloads: dict[str, str] = {
        ART_PROGRESS: dump_json({
            "source": snap.metadata.get("primary_source", {}).get("id", "wuxiadreams"),
            "snapshot_sha256": snap.progress_sha,
            "rows": len(snap.entries),
            "counts": snap.counts,
            "verified_cache": snap.hash_ok,
            "unverified_cache": snap.hash_mismatch + snap.cache_absent,
            "validated": rep.counts.get("converted", 0),
            "validated_passing": rep.counts.get("validated_passing", 0),
            "validated_warn": rep.counts.get("validated_warn", 0),
            "validated_error": rep.counts.get("validated_error", 0),
            "expected_chapters": rep.counts.get("expected_chapters", 0),
        }),
        ART_VALIDATION: dump_json({
            "snapshot_sha256": snap.progress_sha,
            "counts": rep.counts,
            "status_tally": rep.status_tally,
            "error_codes": rep.error_codes,
            "warn_codes": rep.warn_codes,
            "cross_check_codes": rep.cross_codes,
            "chapters": rep.validation_rows,
        }),
        ART_MISSING: dump_json(rep.missing),
        ART_DUPLICATES: dump_json({
            "basis": "validation body sha256",
            "snapshot_sha256": snap.progress_sha,
            "group_count": len(rep.duplicates),
            "file_count": sum(len(g) for g in rep.duplicates),
            "groups": [{"sha": next(r["sha"] for r in rep.validation_rows
                                    if r["file"] == g[0]), "files": g}
                       for g in rep.duplicates],
        }),
    }
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(MAPPING_COLUMNS)
    writer.writerows(rep.mapping_rows)
    payloads[ART_MAPPING] = buffer.getvalue()

    written: list[str] = []
    for name in PUBLIC_ARTIFACTS:
        target = root / name
        if dry_run:
            written.append(f"{name} NOT written ({len(payloads[name].splitlines())} line(s))")
        else:
            write_text(target, payloads[name])
            written.append(f"{name}")
    return written


# --------------------------------------------------------------------------- #
# telegram report
# --------------------------------------------------------------------------- #
def pct(part: float, whole: float) -> str:
    return f"{(100.0 * part / whole):.1f}%" if whole else "n/a"


def fmt_codes(codes: dict[str, int], limit: int = 8) -> str:
    """`code=count` pairs, most frequent first. Codes only — never finding messages."""
    if not codes:
        return "(none)"
    ranked = sorted(codes.items(), key=lambda kv: (-kv[1], kv[0]))
    text = ", ".join(f"{code}={count}" for code, count in ranked[:limit])
    return text + (f" (+{len(ranked) - limit} more)" if len(ranked) > limit else "")


def render_report(kind: str, milestone: int, snap: Snapshot, rep: Report,
                  steps: list[StepResult], git: dict[str, Any], service: tuple[str, str],
                  lock: tuple[bool, str], done: tuple[bool, str],
                  readiness: list[tuple[bool, str]], published: list[str], promotion: str,
                  step: int, finished: bool, corpus_complete: bool) -> str:
    c = rep.counts
    expected = c.get("expected_chapters", 0)
    last_known = c.get("source_last_url", 0)
    rate, eta = progress_rate(snap)
    passing = c.get("validated_passing", 0)
    warn = c.get("validated_warn", 0)
    validated = passing + warn
    cached = min(c.get("cached_verified", 0), last_known)
    if corpus_complete:
        corpus = "COMPLETE — every expected title number is validated"
    else:
        corpus = (f"INCOMPLETE{' (pipeline finished)' if finished else ' (pipeline running)'} — "
                  f"{expected - validated} title number(s) uncovered, of which "
                  f"{c.get('unreachable_titles', 0)} lie beyond the observed source range "
                  f"and stay reported, not filled")
    lines = [
        f"DEMON'S DIARY {kind}" + (f" — milestone {milestone}" if milestone else ""),
        f"validated {validated}/{expected} ({pct(validated, expected)}) = passing {passing} "
        f"+ warn {warn} | cached {c.get('cached_verified', 0)}/{last_known} "
        f"({pct(cached, last_known)})",
        f"download : ok {c.get('progress_downloaded', 0)} | missing "
        f"{c.get('progress_missing', 0)} | error {c.get('progress_error', 0)} | pending "
        f"{c.get('progress_pending', 0)}",
        f"cache hash: verified {snap.hash_ok} | mismatch {snap.hash_mismatch} | absent "
        f"{snap.cache_absent}",
        f"convert  : files {len(rep.validation_rows)} | not-converted "
        f"{c.get('not_converted', 0)} | sub-part pages {c.get('part_urls', 0)}",
        f"validate : passing {passing} | warn {warn} | error {c.get('validated_error', 0)} | "
        f"findings {c.get('error_findings', 0)} err / {c.get('warn_findings', 0)} warn",
        f"err codes : {fmt_codes(rep.error_codes)}",
        f"warn codes: {fmt_codes(rep.warn_codes)}",
        f"cross    : {fmt_codes(rep.cross_codes)} | duplicate groups "
        f"{c.get('duplicate_groups', 0)} | missing titles {c.get('missing_titles', 0)}",
        f"corpus   : {corpus}",
        "steps    : " + (", ".join(f"{s.name}=rc{s.rc}" + (f" ({s.note})" if s.note else "")
                                   for s in steps) or "none"),
        f"rate     : {rate:.1f} ch/h | ETA {eta or 'n/a'} | pending "
        f"{pct(c.get('progress_pending', 0), expected)} of target",
        f"git      : {git.get('branch', '?')} | {git.get('dirty', 0)} change(s) | "
        f"{git.get('untracked', 0)} untracked | head {git.get('head') or 'n/a'} | "
        f"{WORK_DIRNAME} ignored: {'yes' if git.get('work_ignored') else 'NO'}",
        "synced   : 0 texts synced (git integration is separate)",
        f"service  : {service[0]} — {service[1]}",
        f"bulk lock: {'held' if lock[0] else 'free'} — {lock[1]} (advisory; caller may hold it)",
        f"bulk DONE: {'yes' if done[0] else 'no'} — {done[1]}",
        "readiness: " + ("READY" if all(ok for ok, _ in readiness) else "NOT READY"),
    ]
    for ok, text in readiness:
        lines.append(f"  [{'x' if ok else ' '}] {text}")
    if published:
        lines.append("artefacts: " + ", ".join(published))
    if promotion:
        lines.append("promotion: " + promotion)
    if step:
        lines.append(f"(milestone step: {step})")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# promotion
# --------------------------------------------------------------------------- #
def promotion_ready(snap: Snapshot, service: tuple[str, str], done: tuple[bool, str],
                    out_warning: Optional[str], coverage_holes: int) -> list[str]:
    blockers: list[str] = []
    if service[0] != "stopped":
        blockers.append(f"service is {service[0]} ({service[1]})")
    if snap.counts.get("pending", 0):
        blockers.append(f"{snap.counts['pending']} pending rows")
    if snap.hash_mismatch or snap.cache_absent:
        blockers.append(f"{snap.hash_mismatch + snap.cache_absent} cache row(s) fail sha256 "
                        f"verification")
    if coverage_holes:
        blockers.append(f"{coverage_holes} URL hole(s) inside the observed source range")
    if out_warning:
        blockers.append(out_warning)
    if not done[0]:
        blockers.append("no DONE marker in logs/milestones.log")
    return blockers


def eligible_files(snap: Snapshot, rep: Report) -> list[tuple[Path, str]]:
    """Validated (passing **or warn**) files whose name carries the page's own title number.

    A warning is a quality note, not corruption — the quote-imbalance cases that the
    fidelity review proved source-authentic are exactly the ones that must stay
    publishable. Hard errors (and anything the review could not vouch for) stay
    quarantined in the snapshot.
    """
    title_map, _titles, _analysis, _parts = load_title_map(snap.titlenum)
    out: list[tuple[Path, str]] = []
    for row in rep.validation_rows:
        if row["status"] not in VALIDATED_STATUSES or not row["file"]:
            continue
        src = snap.eng / row["file"]
        if not src.is_file():
            continue
        url = row.get("url_number")
        name = re.match(r"^chapter-(\d{4})(?:-part(\d{4}))?\.md$", row["file"])
        if not name or not url:
            continue
        if title_map.get(int(url)) != int(name.group(1)):
            continue  # filename must carry the page's own title number
        if int(name.group(2) or url) != int(url):
            continue
        out.append((src, row["file"]))
    return out


def resolve_output_dir(root: Path, metadata: dict[str, Any]) -> tuple[Path, str, Optional[str]]:
    """The live Markdown tree from ``metadata.output.dir``, guarded to stay inside root."""
    rel = str((metadata.get("output") or {}).get("dir") or "eng-chapters")
    candidate = Path(rel)
    if candidate.is_absolute() or ".." in candidate.parts or not rel.strip():
        return root / "eng-chapters", "eng-chapters", (
            f"metadata.output.dir '{rel}' escapes the project root — using eng-chapters")
    target = root / candidate
    if target.is_symlink():
        return target, rel, f"{rel} is a symlink — refusing to swap through it"
    return target, rel, None


def free_backup_name(persistent: Path, stamp: str) -> Optional[Path]:
    """A rollback slot that does not exist yet — an existing backup is never overwritten."""
    for suffix in [""] + [f"-{i:02d}" for i in range(2, 10)]:
        candidate = persistent / f"eng-chapters-prev-{stamp}{suffix}"
        if not candidate.exists():
            return candidate
    return None


def promote(root: Path, snap: Snapshot, files: list[tuple[Path, str]], persistent: Path,
            dry_run: bool) -> str:
    """Backup-then-swap promotion of validated, title-named files into eng-chapters.

    ``persistent`` is the durable ``.milestone-work`` directory — not the temp run dir,
    which is deleted on exit — so the backup outlives the run that created it. Every
    older backup is left alone; a name collision walks a suffix instead of clobbering.
    """
    live = root / "eng-chapters"
    if not files:
        return "REFUSED: no eligible file to promote; live tree untouched"
    stamp = now_iso().replace(":", "").replace("-", "")
    staging = persistent / f"promote-staging-{stamp}"
    staging.mkdir(parents=True)
    try:
        for src, name in files:
            shutil.copy2(src, staging / name)
        staged = sorted(p.name for p in staging.glob("chapter-*.md"))
        copied = {name: src for src, name in files}
        broken = [name for name, src in copied.items()
                  if not (staging / name).is_file()
                  or sha256_file(staging / name) != sha256_file(src)]
        if len(staged) != len(files) or broken:
            return (f"ABORTED: staged {len(staged)}/{len(files)} file(s), "
                    f"{len(broken)} integrity mismatch(es); live tree untouched")
        if dry_run:
            return (f"dry-run: would stage {len(files)} file(s), move live eng-chapters to "
                    f"{WORK_DIRNAME}/eng-chapters-prev-{stamp}, then place the staged tree")
        backup = free_backup_name(persistent, stamp)
        if backup is None:
            return f"ABORTED: no free eng-chapters-prev-{stamp}* slot; backups left untouched"
        moved = live.exists()
        if moved:
            os.replace(live, backup)
        try:
            os.replace(staging, live)
        except OSError as exc:
            if moved:
                try:
                    os.replace(backup, live)
                    return (f"FAILED ({exc.__class__.__name__}); live eng-chapters RESTORED "
                            f"from {WORK_DIRNAME}/{backup.name}")
                except OSError as restore_exc:
                    return (f"FAILED ({exc.__class__.__name__}) and restore failed "
                            f"({restore_exc.__class__.__name__}); recover manually: "
                            f"mv {backup} {live}")
            return f"FAILED ({exc.__class__.__name__}); live eng-chapters untouched"
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    if not moved:
        return f"PROMOTED {len(files)} file(s) into eng-chapters (no previous tree to back up)"
    return (f"PROMOTED {len(files)} file(s); previous tree preserved at "
            f"{WORK_DIRNAME}/{backup.name} — restore with: mv "
            f"{WORK_DIRNAME}/{backup.name} eng-chapters")


# --------------------------------------------------------------------------- #
# state
# --------------------------------------------------------------------------- #
def load_state(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path: Path, state: dict[str, Any]) -> None:
    state["updated_utc"] = now_iso()
    write_text(path, dump_json(state))


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="report_milestones.py",
        description="Snapshot-based milestone reporter for the Demon's Diary pipeline. "
                    "Reads live state, computes everything in an isolated snapshot, "
                    "publishes metadata-only artefacts at the project root.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--root", type=Path, default=BASE_DIR, metavar="PATH",
                        help="project root to report on")
    parser.add_argument("--work-dir", type=Path, default=None, metavar="PATH",
                        help=f"private work tree (default <root>/{WORK_DIRNAME})")
    parser.add_argument("--milestone-step", type=int, default=100, metavar="N",
                        help="emit a Telegram report every N newly validated chapters")
    parser.add_argument("--expected-chapters", type=int, default=None, metavar="N",
                        help="override metadata.expected_original_chapters")
    parser.add_argument("--last-known-url", type=int, default=None, metavar="N",
                        help="override metadata.primary_source.observed_chapters")
    parser.add_argument("--limit-cache", type=int, default=None, metavar="N",
                        help="snapshot only the first N verified cache rows (fixture/testing)")
    parser.add_argument("--skip-convert", action="store_true",
                        help="run gapcheck only; no conversion/validation (fast status pass)")
    parser.add_argument("--timeout", type=int, default=900, metavar="SECONDS",
                        help="per-step subprocess timeout")
    parser.add_argument("--service", choices=("auto", "assume-stopped", "assume-running"),
                        default="auto", help="how to decide whether the bulk service is running")
    parser.add_argument("--unit", default=DEFAULT_UNIT, help="systemd unit name for --service auto")
    parser.add_argument("--no-git", action="store_true", help="skip the read-only git status query")
    parser.add_argument("--promote", action="store_true",
                        help="when the service is down, nothing is pending and the run marked "
                             "DONE, replace eng-chapters with the title-named validated files")
    parser.add_argument("--yes", action="store_true", help="required alongside --promote")
    parser.add_argument("--allow-repromote", action="store_true",
                        help="permit a second promotion even though one is already recorded in "
                             "state.json (a promoted run is otherwise never repeated)")
    parser.add_argument("--reset-state", action="store_true",
                        help="ignore the stored milestone counter and promotion record for this "
                             "run (rewritten afterwards unless --dry-run)")
    parser.add_argument("--keep-work", action="store_true", help="do not delete the snapshot tree")
    parser.add_argument("--dry-run", action="store_true",
                        help="compute and print everything, write no public artefact, never promote")
    parser.add_argument("--quiet", action="store_true", help="suppress the step echo, print reports only")
    parser.add_argument("--telegram-file", type=Path, default=None, metavar="PATH",
                        help="also append every report to this file")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    root: Path = args.root.resolve()
    if not root.is_dir():
        print(f"error: {root} is not a directory", file=sys.stderr)
        return 2
    work_root: Path = (args.work_dir or root / WORK_DIRNAME).resolve()
    work_root.mkdir(parents=True, exist_ok=True)
    state_path = work_root / "state.json"
    state = load_state(state_path)
    if args.reset_state:
        state = {}

    meta_expected = meta_last = None
    try:
        meta = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
        meta_expected = meta.get("expected_original_chapters")
        meta_last = (meta.get("primary_source") or {}).get("observed_chapters")
    except (OSError, ValueError):
        pass
    expected = int(args.expected_chapters or meta_expected or 1552)
    last_known = int(args.last_known_url or meta_last or 1276)

    work = Path(tempfile.mkdtemp(prefix="run-", dir=str(work_root)))
    reports: list[str] = []
    try:
        if not args.quiet:
            print(f"snapshot: {work.relative_to(root) if work.is_relative_to(root) else work}")
        snap = build_snapshot(root, work, args.limit_cache)
        if not args.quiet:
            print(f"snapshot: {len(snap.entries)} row(s), {snap.hash_ok} verified cache file(s), "
                  f"{snap.hash_mismatch} mismatch, {snap.cache_absent} absent")
        steps = run_pipeline(snap, expected, last_known, args.timeout, args.skip_convert)
        for step in steps:
            if not step.ok and not args.quiet:
                print(f"step {step.name} rc={step.rc}\n{step.tail}", file=sys.stderr)
        rep = build_report(snap, expected, last_known)
        published = publish(root, snap, rep, args.dry_run)
        git = ({"available": False, "skipped": True} if args.no_git else git_status(root))
        service = service_running(args.unit, args.service)
        lock = lock_state()
        done = done_marker(root)
        passing = rep.counts.get("validated_passing", 0)
        warn = rep.counts.get("validated_warn", 0)
        validated = passing + warn

        # "FINISHED" = the pipeline has nothing left to do. It is deliberately not the
        # same claim as a complete corpus: the 1285-1552 tail stays reported, not filled.
        finished = (snap.counts.get("pending", 0) == 0 and done[0] and service[0] == "stopped"
                    and snap.hash_mismatch == 0 and snap.cache_absent == 0
                    and rep.counts.get("not_converted", 0) == 0)

        readiness: list[tuple[bool, str]] = [
            (snap.counts.get("pending", 0) == 0, "all manifest rows resolved"),
            (rep.counts.get("cached_verified", 0) >= last_known,
             f"cache covers 1..{last_known} source URLs"),
            (rep.counts.get("cached_hash_mismatch", 0) == 0
             and rep.counts.get("cached_absent", 0) == 0, "every cache hash verifies"),
            (rep.counts.get("not_converted", 0) == 0, "every cached page converted"),
            (rep.counts.get("validated_error", 0) == 0, "no validation errors"),
            (rep.counts.get("converted", 0) >= expected,
             f"all {expected} title numbers validated"),
            (rep.missing.get("confirmation_status") == "confirmed",
             "missing-chapters.json can be marked confirmed"),
            (bool(git.get("work_ignored", True)), f"{WORK_DIRNAME} is git-ignored"),
        ]

        eligible = eligible_files(snap, rep)
        _output, _output_rel, output_warning = resolve_output_dir(root, snap.metadata)
        blockers = promotion_ready(
            snap, service, done, output_warning, rep.counts.get("coverage_holes", 0)
        )
        already = str(state.get("promoted_utc") or "")
        if args.promote and not args.yes:
            promotion_summary = "refused: --promote needs --yes"
        elif args.promote and already and not args.allow_repromote:
            promotion_summary = (f"skipped: already promoted {already} "
                                 f"({state.get('promoted_files', '?')} file(s)); repeating needs "
                                 f"--allow-repromote")
        elif args.promote and blockers:
            promotion_summary = "blocked: " + "; ".join(blockers)
        elif args.promote and not eligible:
            promotion_summary = ("REFUSED: 0 eligible file(s) (validated ok *and* correctly "
                                 "title-named) — nothing promoted")
        elif args.promote:
            promotion_summary = promote(root, snap, eligible, work_root, args.dry_run)
            if not args.dry_run and promotion_summary.startswith("PROMOTED"):
                state["promoted_utc"] = now_iso()
                state["promoted_files"] = len(eligible)
                if "restore with: " in promotion_summary:
                    state["promoted_restore"] = promotion_summary.split("restore with: ")[-1]
        else:
            promotion_summary = (f"{len(eligible)} eligible file(s); blockers: "
                                 + ("; ".join(blockers) if blockers
                                    else (f"already promoted {already}" if already
                                          else "none — pass --promote --yes")))

        step_size = max(args.milestone_step, 1)
        last_reported = int(state.get("last_reported_milestone") or 0)
        first = (last_reported // step_size + 1) * step_size
        crossed = (validated // step_size) * step_size
        boundaries = list(range(first, crossed + 1, step_size))
        overflow = max(len(boundaries) - MAX_MILESTONE_REPORTS, 0)
        boundaries = boundaries[overflow:]

        corpus_complete = (validated >= expected and rep.counts.get("missing_titles", 0) == 0
                           and rep.counts.get("not_converted", 0) == 0
                           and snap.counts.get("pending", 0) == 0)

        def block(kind: str, milestone: int, promotion: str) -> str:
            return render_report(kind, milestone, snap, rep, steps, git, service, lock, done,
                                 readiness, published, promotion, step_size if milestone else 0,
                                 finished, corpus_complete)

        for boundary in boundaries:
            note = (f"catch-up: {overflow} earlier milestone(s) folded in" if overflow else "")
            reports.append(block("MILESTONE", boundary, note))
        reports.append(block("FINAL" if finished else "PROGRESS", 0, promotion_summary))

        for text in reports:
            print("\n" + text)
        if args.dry_run:
            print(f"\n[dry-run] no public artefact written; {WORK_DIRNAME}/state.json and "
                  f"telegram.log untouched")
            return 0 if all(s.ok for s in steps) else 3

        stamp = now_iso()
        with (work_root / "telegram.log").open("a", encoding="utf-8") as handle:
            for text in reports:
                handle.write(f"--- {stamp} ---\n{text}\n")
        if args.telegram_file:
            with args.telegram_file.open("a", encoding="utf-8") as handle:
                for text in reports:
                    handle.write(f"--- {stamp} ---\n{text}\n")
        write_text(work_root / "last-report.txt", reports[-1] + "\n")

        if boundaries:
            state["last_reported_milestone"] = boundaries[-1]
        history = state.get("history")
        history = history if isinstance(history, list) else []
        history.append({"run_utc": stamp, "validated": validated, "passing": passing, "warn": warn,
                        "error": rep.counts.get("validated_error", 0),
                        "milestones_reported": boundaries,
                        "downloaded": snap.counts.get("downloaded", 0),
                        "pending": snap.counts.get("pending", 0),
                        "hash_mismatch": snap.hash_mismatch, "finished": finished,
                        "corpus_complete": corpus_complete,
                        "error_codes": rep.error_codes,
                        "promotion": promotion_summary[:200]})
        state["history"] = history[-50:]
        state["last_counts"] = rep.counts
        state["last_snapshot_sha256"] = snap.progress_sha
        save_state(state_path, state)
        return 0 if all(s.ok for s in steps) else 3
    finally:
        if args.keep_work:
            if not args.quiet:
                print(f"work kept: {work}", file=sys.stderr)
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
