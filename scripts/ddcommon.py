#!/usr/bin/env python3
"""Shared primitives for the Demon's Diary retrieval toolkit.

The four CLI scripts (``discover.py``, ``download.py``, ``convert.py``,
``validate.py``) all import this module. It owns everything that must be
consistent across them:

* project paths and the retrieval policy read from ``metadata.json``
* structured logging (append) to ``logs/download.log`` / ``logs/errors.log``
* atomic writes for every artifact the toolkit produces
* robots.txt enforcement, polite rate limiting and retry/backoff
* ``progress.json`` loading and resume-safe merging
* per-site adapters (``wuxiadreams`` primary, ``lnmtl`` fallback)

Only :class:`Fetcher` touches the network, and it refuses any URL that the
site's robots.txt disallows. Everything else here is pure/deterministic so the
``--dry-run`` code paths can run fully offline.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Iterable, Iterator, Optional, Sequence

import requests
from bs4 import BeautifulSoup, Tag
from bs4.element import Comment, Doctype, NavigableString

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #

SCRIPTS_DIR: Path = Path(__file__).resolve().parent
BASE_DIR: Path = SCRIPTS_DIR.parent
LOGS_DIR: Path = BASE_DIR / "logs"
RAW_DIR: Path = LOGS_DIR / "raw"
ENG_DIR: Path = BASE_DIR / "eng-chapters"
PROGRESS_PATH: Path = BASE_DIR / "progress.json"
METADATA_PATH: Path = BASE_DIR / "metadata.json"
#: Append-only diagnostics. ``DEMONS_DIARY_DIAG_LOG_DIR`` redirects them so an
#: offline orchestration pass (milestone_sync) can run the other scripts without
#: appending a single line into the live service's ``logs/download.log``.
DIAG_LOG_DIR: Path = Path(os.environ.get("DEMONS_DIARY_DIAG_LOG_DIR") or LOGS_DIR)
DOWNLOAD_LOG_PATH: Path = DIAG_LOG_DIR / "download.log"
ERRORS_LOG_PATH: Path = DIAG_LOG_DIR / "errors.log"
VALIDATION_LOG_PATH: Path = LOGS_DIR / "validation.log"
MANIFEST_PATH: Path = LOGS_DIR / "manifest.json"

#: Below this request gap the toolkit refuses to go, whatever the caller asks
#: for (``metadata.json`` documents the same floor).
POLITE_INTERVAL_FLOOR_SECONDS: float = 2.5

__all__ = [
    "SCRIPTS_DIR",
    "BASE_DIR",
    "LOGS_DIR",
    "RAW_DIR",
    "ENG_DIR",
    "PROGRESS_PATH",
    "METADATA_PATH",
    "DIAG_LOG_DIR",
    "DOWNLOAD_LOG_PATH",
    "ERRORS_LOG_PATH",
    "VALIDATION_LOG_PATH",
    "MANIFEST_PATH",
    "POLITE_INTERVAL_FLOOR_SECONDS",
    "RetrievalPolicy",
    "load_policy",
    "setup_logging",
    "utc_now_iso",
    "atomic_write_bytes",
    "atomic_write_text",
    "atomic_write_json",
    "sha256_bytes",
    "sha256_file",
    "RateLimiter",
    "RobotsRules",
    "RobotsPolicy",
    "FetchResult",
    "Fetcher",
    "decode_html_bytes",
    "decode_robots_bytes",
    "normalize_interval",
    "ExtractedChapter",
    "Adapter",
    "WuxiaDreamsAdapter",
    "LnmtlAdapter",
    "ADAPTERS",
    "get_adapter",
    "STATUS_PENDING",
    "STATUS_DOWNLOADED",
    "STATUS_MISSING",
    "STATUS_ERROR",
    "ProgressEntry",
    "ProgressFile",
    "load_progress",
    "new_progress",
    "write_progress",
    "merge_progress",
    "parse_int_list",
    "format_ranges",
    "normalize_paragraph",
    "word_count",
    "format_table",
    "log_paths",
    "ensure_dirs",
]


def ensure_dirs(*paths: Path) -> None:
    """Create the given directories (idempotent)."""
    for path in paths:
        path.mkdir(parents=True, exist_ok=True)


def log_paths() -> tuple[Path, Path]:
    """Return ``(download_log, error_log)`` for CLI help text and reports."""
    return DOWNLOAD_LOG_PATH, ERRORS_LOG_PATH


# --------------------------------------------------------------------------- #
# Time / hashing / atomic IO
# --------------------------------------------------------------------------- #


def utc_now_iso() -> str:
    """Current UTC timestamp, second resolution, ``Z`` suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    """Hex sha256 of ``data``."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Hex sha256 of a file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _tmp_sibling(path: Path) -> Path:
    return path.with_name(f".{path.name}.tmp.{os.getpid()}")


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` atomically (tmp file in the same dir + fsync).

    ``os.replace`` is atomic within a filesystem, so a crash mid-write can
    never leave a truncated ``progress.json``/chapter file behind.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_sibling(path)
    try:
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Text convenience wrapper around :func:`atomic_write_bytes`."""
    atomic_write_bytes(path, text.encode(encoding))


def atomic_write_json(path: Path, payload: object, *, indent: int = 2) -> None:
    """Serialize ``payload`` as JSON (trailing newline) and write atomically."""
    text = json.dumps(payload, indent=indent, ensure_ascii=False, sort_keys=False)
    atomic_write_text(path, text + "\n")


# --------------------------------------------------------------------------- #
# Policy
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class RetrievalPolicy:
    """Politeness settings, normally read from ``metadata.json``."""

    min_interval: float = 2.5
    jitter: float = 1.0
    max_retries: int = 5
    backoff_base: float = 2.0
    backoff_cap: float = 60.0
    user_agent: str = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120 Safari/537.36"
    )
    respect_robots: bool = True
    timeout: float = 45.0


_DEFAULT_POLICY = RetrievalPolicy()


def load_policy(metadata_path: Path = METADATA_PATH) -> RetrievalPolicy:
    """Read ``retrieval_policy`` from metadata.json, falling back to defaults.

    The file is advisory configuration: a missing key or unreadable file must
    not stop retrieval, so unknown/invalid values fall back to the default.
    """
    try:
        raw = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _DEFAULT_POLICY
    block = raw.get("retrieval_policy") if isinstance(raw, dict) else None
    if not isinstance(block, dict):
        return _DEFAULT_POLICY

    def number(key: str, default: float) -> float:
        value = block.get(key)
        return float(value) if isinstance(value, (int, float)) else float(default)

    ua = block.get("user_agent")
    return RetrievalPolicy(
        min_interval=max(number("min_request_interval_seconds", _DEFAULT_POLICY.min_interval),
                         POLITE_INTERVAL_FLOOR_SECONDS),
        jitter=max(number("jitter_seconds", _DEFAULT_POLICY.jitter), 0.0),
        max_retries=max(int(number("max_retries", _DEFAULT_POLICY.max_retries)), 1),
        backoff_base=max(number("backoff_base_seconds", _DEFAULT_POLICY.backoff_base), 1.1),
        backoff_cap=min(max(number("backoff_cap_seconds", _DEFAULT_POLICY.backoff_cap), 1.0), 600.0),
        user_agent=ua if isinstance(ua, str) and ua else _DEFAULT_POLICY.user_agent,
        respect_robots=bool(block.get("respect_robots", True)),
        timeout=number("timeout_seconds", _DEFAULT_POLICY.timeout),
    )


def normalize_interval(requested: float, policy: RetrievalPolicy,
                       logger: Optional[logging.Logger] = None) -> float:
    """Clamp a requested request interval to the polite floor."""
    floor = max(policy.min_interval, POLITE_INTERVAL_FLOOR_SECONDS)
    if requested < floor:
        if logger:
            logger.warning("min-interval %.2fs raised to polite floor %.2fs", requested, floor)
        return floor
    return requested


# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #


class _UTCFormatter(logging.Formatter):
    """Log formatter that renders timestamps in UTC."""

    def formatTime(self, record: logging.LogRecord, datefmt: Optional[str] = None) -> str:  # noqa: N802
        dt = datetime.fromtimestamp(record.created, timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def setup_logging(name: str, *, level: int = logging.INFO,
                  console_level: int = logging.WARNING) -> logging.Logger:
    """Return a logger that appends to ``logs/download.log`` + ``logs/errors.log``.

    ``name`` becomes the ``dd.<name>`` logger beneath the shared ``dd`` parent,
    which carries the handlers, so repeated calls never duplicate them. Console
    output stays quiet (WARNING+) because the scripts print their own progress.
    """
    root = logging.getLogger("dd")
    root.setLevel(logging.DEBUG)
    if not root.handlers:
        ensure_dirs(LOGS_DIR)
        formatter = _UTCFormatter("%(asctime)s %(levelname)-7s %(name)s :: %(message)s")
        all_handler = logging.FileHandler(DOWNLOAD_LOG_PATH, mode="a", encoding="utf-8")
        all_handler.setLevel(logging.DEBUG)
        all_handler.setFormatter(formatter)
        error_handler = logging.FileHandler(ERRORS_LOG_PATH, mode="a", encoding="utf-8")
        error_handler.setLevel(logging.ERROR)
        error_handler.setFormatter(formatter)
        console = logging.StreamHandler(sys.stderr)
        console.setLevel(console_level)
        console.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        for handler in (all_handler, error_handler, console):
            root.addHandler(handler)
    root.setLevel(level)
    return root.getChild(name)


# --------------------------------------------------------------------------- #
# Rate limiting / robots / fetching
# --------------------------------------------------------------------------- #


class RateLimiter:
    """Per-host minimum request spacing with additive uniform jitter.

    ``sleep`` seconds = ``min_interval + uniform(0, jitter)`` so the gap is
    always at least the polite floor while still looking non-metronomic.
    First request to a host does not wait. All pacing is per host, which also
    guarantees we never exceed one in-flight request per host.
    """

    def __init__(self, min_interval: float, jitter: float = 0.0,
                 rng: Optional[random.Random] = None) -> None:
        self.min_interval = float(min_interval)
        self.jitter = max(float(jitter), 0.0)
        self._rng = rng or random.Random()
        self._last: dict[str, float] = {}

    def wait(self, host: str) -> float:
        """Sleep until this host may be hit again; return seconds slept."""
        now = time.monotonic()
        last = self._last.get(host)
        slept = 0.0
        if last is not None:
            target = last + self.min_interval + self._rng.uniform(0.0, self.jitter)
            if target > now:
                slept = target - now
                time.sleep(slept)
        self._last[host] = time.monotonic()
        return slept

    def seconds_since(self, host: str) -> Optional[float]:
        last = self._last.get(host)
        return None if last is None else time.monotonic() - last


REASON_OK = "ok"
REASON_MISSING = "missing"
REASON_BLOCKED = "blocked_by_robots"
REASON_ERROR = "error"
REASON_REDIRECT = "redirect"

#: How many non-missing redirect hops a single logical fetch may follow.
MAX_REDIRECT_HOPS = 3

_RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


@dataclass
class FetchResult:
    """Outcome of one logical fetch (after retries)."""

    url: str
    method: str
    status: Optional[int]
    reason: str = REASON_OK
    content: Optional[bytes] = None
    text: Optional[str] = None
    final_url: Optional[str] = None
    location: Optional[str] = None
    attempts: int = 0
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.reason == REASON_OK and self.status == 200

    @property
    def host(self) -> str:
        return requests.utils.urlparse(self.url).netloc


@dataclass(frozen=True)
class RobotRule:
    """One Allow/Disallow path pattern."""

    path: str
    allow: bool
    regex: re.Pattern

    def matches(self, target: str) -> bool:
        return bool(self.regex.match(target))


def _rule_regex(path: str) -> re.Pattern:
    """Compile a robots path pattern into a *prefix* matcher.

    RFC 9309 wildcards are supported: ``*`` matches any run of characters and a
    trailing ``$`` anchors the match instead of prefix-matching.
    """
    anchored = path.endswith("$")
    body = path[:-1] if anchored else path
    parts = [".*" if char == "*" else re.escape(char) for char in body]
    return re.compile("".join(parts) + ("$" if anchored else ""))


class RobotsRules:
    """RFC 9309 robots.txt matcher.

    ``urllib.robotparser`` is deliberately *not* used: it keeps only the first
    ``User-agent: *`` group and stops at the first matching line in file order.
    wuxiadreams lists a second wildcard group with ``Disallow: /admin/`` after
    ``Allow: /``, which that parser silently ignores — i.e. the gate would have
    been a no-op. Here every group that applies to our user agent is merged and
    the longest matching pattern wins, with ``Allow`` preferred on a tie.
    """

    def __init__(self, lines: Iterable[str], user_agent: str) -> None:
        self.rules: list[RobotRule] = []
        self.crawl_delay: Optional[float] = None
        self.sitemaps: list[str] = []
        self._parse(list(lines), user_agent)

    def _parse(self, lines: list[str], user_agent: str) -> None:
        agents: list[str] = []
        saw_rule = False
        ua = user_agent.lower()
        for raw in lines:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            field, sep, value = line.partition(":")
            if not sep:
                continue
            field, value = field.strip().lower(), value.strip()
            if field == "user-agent":
                if saw_rule:
                    agents, saw_rule = [], False  # a new group begins
                agents.append(value.lower())
            elif field in ("allow", "disallow"):
                if not value:
                    # An empty Disallow means "allow everything" (RFC 9309).
                    saw_rule = saw_rule or field == "allow"
                    continue
                # Rules that appear before any user-agent line are invalid
                # robots.txt; apply them anyway (fail closed) rather than ignore.
                if any("*" in a or (a and a in ua) for a in agents) or not agents:
                    self.rules.append(RobotRule(value, field == "allow", _rule_regex(value)))
                    saw_rule = True
            elif field == "crawl-delay" and any("*" in a or (a and a in ua) for a in agents):
                try:
                    self.crawl_delay = float(value)
                except ValueError:
                    pass
            elif field == "sitemap":
                self.sitemaps.append(value)

    def allowed(self, url: str) -> bool:
        target = self._target(url)
        best: Optional[RobotRule] = None
        for rule in self.rules:
            if not rule.matches(target):
                continue
            if best is None or len(rule.path) > len(best.path) or \
                    (len(rule.path) == len(best.path) and rule.allow and not best.allow):
                best = rule
        return True if best is None else best.allow

    @staticmethod
    def _target(url: str) -> str:
        parsed = requests.utils.urlparse(url)
        target = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"
        return target

    def disallowed_paths(self) -> list[str]:
        return sorted(r.path for r in self.rules if not r.allow)


class RobotsPolicy:
    """Per-run cached robots.txt gate.

    Fetched once per host through the caller's session/limiter. A readable
    robots.txt is obeyed; 401/403 means "do not crawl this host"; a missing
    (404) or unreachable robots.txt falls back to the site default (allow),
    which is mainstream crawler behaviour and is logged as a warning.
    """

    def __init__(self, session: requests.Session, policy: RetrievalPolicy,
                 limiter: RateLimiter, logger: logging.Logger) -> None:
        self._session = session
        self._policy = policy
        self._limiter = limiter
        self._log = logger
        self._cache: dict[str, Optional[RobotsRules]] = {}

    def _robots_url(self, url: str) -> str:
        parsed = requests.utils.urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}/robots.txt"

    def _rules_for(self, url: str) -> Optional[RobotsRules]:
        host = requests.utils.urlparse(url).netloc
        if host in self._cache:
            return self._cache[host]
        robots_url = self._robots_url(url)
        try:
            self._limiter.wait(host)
            response = self._session.get(robots_url, timeout=self._policy.timeout,
                                         allow_redirects=True)
        except requests.RequestException as exc:
            self._log.warning("robots.txt unreachable for %s (%s): assuming site default",
                              host, exc.__class__.__name__)
            self._cache[host] = None
            return None
        if response.status_code in (401, 403):
            self._log.warning("robots.txt for %s returned %d: refusing the host",
                              host, response.status_code)
            rules = RobotsRules(["User-agent: *", "Disallow: /"], self._policy.user_agent)
            self._cache[host] = rules
            return rules
        if response.status_code >= 400:
            self._log.warning("robots.txt for %s returned %d: assuming site default (allow)",
                              host, response.status_code)
            self._cache[host] = None
            return None
        text = decode_robots_bytes(response.content)
        rules = RobotsRules(text.splitlines(), self._policy.user_agent)
        self._cache[host] = rules
        self._log.info("robots.txt loaded for %s: %d applicable rule(s) %s", host,
                       len(rules.rules), rules.disallowed_paths() or "(allow all)")
        return rules

    def allowed(self, url: str) -> bool:
        """True when robots.txt permits our user agent to fetch ``url``."""
        if not self._policy.respect_robots:
            self._log.warning("respect_robots is disabled; obeying metadata over site policy")
            return True
        rules = self._rules_for(url)
        if rules is None:
            return True
        allowed = rules.allowed(url)
        if not allowed:
            self._log.error("refusing %s: disallowed by robots.txt", url)
        return allowed

    def summary(self) -> dict[str, str]:
        """Human-readable per-host state for dry-run reports."""
        out: dict[str, str] = {}
        for host, rules in self._cache.items():
            if rules is None:
                out[host] = "not available (site default)"
            else:
                blocked = rules.disallowed_paths()
                out[host] = f"{len(rules.rules)} applicable rule(s)" + (
                    f"; blocks {', '.join(blocked)}" if blocked else "; allow all")
        return out


def _retry_after_seconds(response: requests.Response) -> Optional[float]:
    value = response.headers.get("Retry-After")
    if not value:
        return None
    value = value.strip()
    if re.fullmatch(r"\d+(\.\d+)?", value):
        return float(value)
    try:
        from email.utils import parsedate_to_datetime
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max((when - datetime.now(timezone.utc)).total_seconds(), 0.0)


class Fetcher:
    """Robots-aware, rate-limited, retrying HTTP client for one run."""

    def __init__(self, policy: RetrievalPolicy, *, logger: Optional[logging.Logger] = None,
                 limiter: Optional[RateLimiter] = None,
                 session: Optional[requests.Session] = None) -> None:
        self.policy = policy
        self.log = logger or setup_logging("fetch")
        self.limiter = limiter or RateLimiter(policy.min_interval, policy.jitter)
        self.session = session or requests.Session()
        self.headers = {
            "User-Agent": policy.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "keep-alive",
        }
        self.session.headers.update(self.headers)
        self.robots = RobotsPolicy(self.session, policy, self.limiter, self.log)
        self.stats: dict[str, int] = {"requests": 0, "retries": 0, "blocked": 0,
                                      "ok": 0, "missing": 0, "error": 0}

    # -- internals --------------------------------------------------------- #
    def _issue(self, url: str, method: str, *,
               missing_markers: Sequence[str]) -> FetchResult:
        """Fetch one URL with retries, never following redirects here.

        A redirect comes back as :data:`REASON_REDIRECT` (or
        :data:`REASON_MISSING` when its target matches one of the adapter's
        "chapter absent" markers); :meth:`_run` decides whether to hop.
        """
        host = requests.utils.urlparse(url).netloc
        for attempt in range(1, self.policy.max_retries + 1):
            if not self.robots.allowed(url):
                self.stats["blocked"] += 1
                self.stats["error"] += 1
                return FetchResult(url=url, method=method, status=None,
                                   reason=REASON_BLOCKED, attempts=attempt,
                                   error="disallowed by robots.txt")
            self.limiter.wait(host)
            self.stats["requests"] += 1
            try:
                response = self.session.request(method, url,
                                                timeout=self.policy.timeout,
                                                allow_redirects=False)
            except requests.RequestException as exc:
                if attempt >= self.policy.max_retries:
                    self.log.error("%s %s failed after %d attempt(s): %s",
                                   method, url, attempt, exc.__class__.__name__)
                    self.stats["error"] += 1
                    return FetchResult(url=url, method=method, status=None,
                                       reason=REASON_ERROR, attempts=attempt,
                                       error=f"{exc.__class__.__name__}: {exc}")
                delay = self._backoff(attempt)
                self.stats["retries"] += 1
                self.log.warning("%s %s error %s; retry %d/%d in %.1fs",
                                 method, url, exc.__class__.__name__, attempt,
                                 self.policy.max_retries, delay)
                time.sleep(delay)
                continue

            status = response.status_code
            location = response.headers.get("Location")
            if status in _REDIRECT_STATUSES:
                return self._classify_redirect(url, location, missing_markers, attempt, method)

            if status in _RETRY_STATUSES:
                if attempt >= self.policy.max_retries:
                    self.stats["error"] += 1
                    return FetchResult(url=url, method=method, status=status,
                                       reason=REASON_ERROR, attempts=attempt,
                                       error=f"HTTP {status} after {attempt} attempts")
                delay = self._backoff(attempt, _retry_after_seconds(response))
                self.stats["retries"] += 1
                self.log.warning("%s %s -> %d; retry %d/%d in %.1fs",
                                 method, url, status, attempt, self.policy.max_retries, delay)
                time.sleep(delay)
                continue

            if status == 404:
                self.stats["missing"] += 1
                return FetchResult(url=url, method=method, status=status,
                                   reason=REASON_MISSING, attempts=attempt,
                                   final_url=url, location=None)
            if status >= 400:
                self.stats["error"] += 1
                return FetchResult(url=url, method=method, status=status,
                                   reason=REASON_ERROR, attempts=attempt,
                                   error=f"HTTP {status}")

            text = decode_html_bytes(response.content, response.headers.get("Content-Type"))
            self.stats["ok"] += 1
            return FetchResult(url=url, method=method, status=status, reason=REASON_OK,
                               content=response.content, text=text,
                               final_url=str(response.url), location=location,
                               attempts=attempt)
        self.stats["error"] += 1
        return FetchResult(url=url, method=method, status=None, reason=REASON_ERROR,
                           attempts=self.policy.max_retries, error="retry loop exhausted")

    def _backoff(self, attempt: int, retry_after: Optional[float] = None) -> float:
        delay = min(self.policy.backoff_base ** attempt, self.policy.backoff_cap)
        if retry_after is not None:
            delay = max(delay, min(retry_after, self.policy.backoff_cap))
        return delay

    def _classify_redirect(self, url: str, location: Optional[str],
                           missing_markers: Sequence[str], attempt: int,
                           method: str) -> FetchResult:
        """Turn a 3xx into missing / hop / error without issuing another request."""
        if not location:
            self.stats["error"] += 1
            return FetchResult(url=url, method=method, status=302, reason=REASON_ERROR,
                               attempts=attempt, error="redirect without Location")
        absolute = requests.compat.urljoin(url, location)
        if any(marker in absolute for marker in missing_markers):
            self.stats["missing"] += 1
            self.log.info("%s %s -> %s: treated as missing chapter", method, url, absolute)
            return FetchResult(url=url, method=method, status=302, reason=REASON_MISSING,
                               final_url=absolute, location=location, attempts=attempt)
        self.log.info("%s %s -> redirect %s", method, url, absolute)
        return FetchResult(url=url, method=method, status=302, reason=REASON_REDIRECT,
                           final_url=absolute, location=location, attempts=attempt)

    # -- public ------------------------------------------------------------ #
    def get(self, url: str, *, missing_markers: Sequence[str] = ("/novels",)) -> FetchResult:
        """GET ``url`` (redirects classified/hopped by the adapter's markers)."""
        return self._run(url, "GET", missing_markers)

    def head(self, url: str, *, missing_markers: Sequence[str] = ("/novels",)) -> FetchResult:
        """HEAD probe (no body). Falls back to GET when the host rejects HEAD."""
        result = self._run(url, "HEAD", missing_markers)
        if result.status == 405:  # method not allowed -> cheap GET
            self.log.info("HEAD unsupported on %s; using GET", url)
            return self._run(url, "GET", missing_markers)
        return result

    def _run(self, url: str, method: str,
             missing_markers: Sequence[str]) -> FetchResult:
        """Issue :meth:`_issue` for ``url``, following up to MAX_REDIRECT_HOPS."""
        original = url
        attempts = 0
        result = self._issue(url, method, missing_markers=missing_markers)
        attempts += result.attempts
        while result.reason == REASON_REDIRECT and result.final_url:
            url = result.final_url
            result = self._issue(url, method, missing_markers=missing_markers)
            attempts += result.attempts
        if result.reason == REASON_REDIRECT:
            result = FetchResult(url=original, method=method, status=result.status,
                                 reason=REASON_ERROR, attempts=attempts,
                                 error=f"more than {MAX_REDIRECT_HOPS} redirects")
        result.url = original
        result.attempts = attempts
        return result

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> "Fetcher":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


# --------------------------------------------------------------------------- #
# Decoding + text normalisation
# --------------------------------------------------------------------------- #

_HEADER_CHARSET_RE = re.compile(r"charset\s*=\s*['\"]?([A-Za-z0-9_\-]+)", re.IGNORECASE)
_META_CHARSET_RE = re.compile(rb"<meta[^>]+?charset\s*=\s*['\"]?\s*([A-Za-z0-9_\-]+)",
                              re.IGNORECASE)


def decode_robots_bytes(content: bytes) -> str:
    """Decode robots.txt explicitly (requests would guess ISO-8859-1 here)."""
    return content.decode("utf-8", errors="replace")


def decode_html_bytes(content: bytes, content_type: Optional[str] = None) -> str:
    """Decode HTML bytes using header charset -> meta charset -> UTF-8 -> sniffed.

    wuxiadreams answers ``Content-Type: text/html`` with *no* charset while the
    document declares ``<meta charset="UTF-8">``. Letting requests pick its
    ``ISO-8859-1`` default silently mangles every curly quote, hence this
    explicit ordering.
    """
    candidates: list[str] = []
    if content_type:
        match = _HEADER_CHARSET_RE.search(content_type)
        if match:
            candidates.append(match.group(1))
    for match in _META_CHARSET_RE.finditer(content[:4096]):
        candidates.append(match.group(1).decode("ascii", "ignore"))
    candidates.append("utf-8")
    for name in candidates:
        try:
            if name.lower() in ("utf8", "utf-8"):
                return content.decode("utf-8")
            return content.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return content.decode("utf-8", errors="replace")


_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u00ad]")
_SPACE_LIKE_RE = re.compile(r"[\u00a0\u2000-\u200a\u202f\u205f\u3000]")
_RUN_RE = re.compile(r"[ \t\v\f]+")


def normalize_paragraph(text: str) -> str:
    """Normalise whitespace inside one paragraph without touching wording.

    Unbreakable spaces become plain spaces, blank runs collapse, and each line
    is stripped. Line breaks are *not* re-wrapped, so the author's paragraph
    structure survives.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _ZERO_WIDTH_RE.sub("", text)
    text = _SPACE_LIKE_RE.sub(" ", text)
    lines = [_RUN_RE.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def word_count(text: str) -> int:
    """Whitespace-delimited word count of a markdown/plain-text blob."""
    return len(text.split())


def html_to_paragraphs(container: Tag, *, unescape_entities: bool = True) -> list[str]:
    """Extract paragraph strings from an HTML container element.

    Boilerplate subtrees are removed first — notably the ad ``<script>`` and
    ``<div>`` placeholders that wuxiadreams nests *inside* ``<article>``, which
    is what keeps ``function queueAdLoad`` out of the Markdown. Then a ``<p>`` is
    one paragraph, an extra ``<br>`` inside it starts another one (per spec), and
    a wrapper ``<div>`` is walked into rather than emitted, so no text is counted
    twice. The input soup is never mutated (the subtree is re-parsed).
    """
    work = BeautifulSoup(str(container), "html.parser")
    for tag in work(DROP_TAGS):
        tag.decompose()
    paragraphs: list[str] = []
    _walk_paragraphs(work, paragraphs, unescape_entities)
    return paragraphs


def _emit_block(node: Tag, out: list[str], unescape_entities: bool) -> None:
    """Append ``node``'s text to ``out``, split at every ``<br>``."""
    for br in node.find_all("br"):
        br.replace_with(_BREAK_SENTINEL)
    text = node.get_text()
    if unescape_entities:
        text = unescape(text)
    for chunk in text.split(_BREAK_SENTINEL):
        cleaned = normalize_paragraph(chunk)
        if cleaned:
            out.append(cleaned)


def _walk_paragraphs(node: Tag, out: list[str], unescape_entities: bool) -> None:
    for child in node.find_all(recursive=False):
        if isinstance(child, (Comment, Doctype)):
            continue
        if isinstance(child, NavigableString):
            cleaned = normalize_paragraph(str(child))
            if cleaned:
                out.extend(line for line in cleaned.split("\n") if line)
            continue
        if not isinstance(child, Tag) or child.name in DROP_TAGS:
            continue
        if child.name in WRAPPER_TAGS and child.find("p") is not None:
            _walk_paragraphs(child, out, unescape_entities)
        else:
            _emit_block(child, out, unescape_entities)


DROP_TAGS: tuple[str, ...] = (
    "script", "style", "noscript", "ins", "figure", "figcaption", "button",
    "form", "iframe", "nav", "aside", "footer", "header", "svg", "template",
)

#: Block elements that only group paragraphs and must not be emitted wholesale.
WRAPPER_TAGS: frozenset[str] = frozenset({"div", "section", "article", "main", "body"})

#: Stand-in for ``<br>`` while collecting text; NUL cannot occur in decoded HTML.
_BREAK_SENTINEL: str = "\x00"


# --------------------------------------------------------------------------- #
# Adapters
# --------------------------------------------------------------------------- #


@dataclass
class ExtractedChapter:
    """Deterministic result of parsing one chapter page."""

    title: Optional[str] = None
    paragraphs: list[str] = field(default_factory=list)
    container_found: bool = False
    container_selector: Optional[str] = None
    notes: list[str] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        return sum(word_count(p) for p in self.paragraphs)


class Adapter:
    """Base class: URL scheme + HTML parsing rules for one source site."""

    id: str = "base"
    site: str = ""
    series_url: str = ""
    chapter_url_pattern: str = ""
    #: Substrings of a redirect target that mean "this chapter is not here".
    missing_markers: tuple[str, ...] = ("/novels", "/404", "/not-found")
    #: Trailing site chrome to strip from ``<title>``.
    title_suffixes: tuple[str, ...] = ()
    body_selector: str = ""
    language: str = "en"

    def chapter_url(self, number: int) -> str:
        if not self.chapter_url_pattern:
            raise ValueError(f"adapter {self.id} has no chapter_url_pattern")
        return self.chapter_url_pattern.format(n=number)

    def looks_like_chapter_url(self, url: str) -> bool:
        prefix = self.chapter_url_pattern.split("{n}")[0]
        return bool(prefix) and url.startswith(prefix)

    # -- parsing ----------------------------------------------------------- #
    def extract(self, html: str) -> ExtractedChapter:
        soup = BeautifulSoup(html, "html.parser")
        result = ExtractedChapter()
        container = self.find_container(soup)
        if container is None:
            result.notes.append(f"container not found (selector: {self.body_selector})")
            return result
        result.container_found = True
        result.container_selector = self.body_selector
        result.title = self.extract_title(soup, container)
        result.paragraphs = self.extract_paragraphs(soup, container, result)
        if not result.paragraphs:
            result.notes.append("no body paragraphs extracted")
        return result

    def find_container(self, soup: BeautifulSoup) -> Optional[Tag]:
        for selector in self.body_selector.split(","):
            found = soup.select_one(selector.strip())
            if isinstance(found, Tag):
                return found
        return None

    def extract_paragraphs(self, soup: BeautifulSoup, container: Tag,
                           result: ExtractedChapter) -> list[str]:  # pragma: no cover - abstract
        raise NotImplementedError

    def extract_title(self, soup: BeautifulSoup, container: Optional[Tag]) -> Optional[str]:
        """Prefer an ``<h1>`` (inside the article, else the first one above it)."""
        candidates: Iterable[Tag] = ()
        if container is not None:
            candidates = list(container.find_all("h1"))
        candidates = list(candidates) + list(soup.find_all("h1"))
        for h1 in candidates:
            text = normalize_paragraph(unescape(h1.get_text()))
            if text:
                return text
        tag = soup.find("title")
        if tag is not None:
            text = normalize_paragraph(unescape(tag.get_text()))
            return self.strip_title_suffix(text)
        return None

    def strip_title_suffix(self, title: str) -> str:
        for suffix in self.title_suffixes:
            index = title.find(suffix)
            if index != -1:
                title = title[:index]
        return title.strip(" -|:")


class WuxiaDreamsAdapter(Adapter):
    """Primary source: static SSR pages, body in ``article.chapter-content-container``."""

    id = "wuxiadreams"
    site = "https://wuxiadreams.com"
    series_url = "https://wuxiadreams.com/novel/demon-s-diary"
    chapter_url_pattern = "https://wuxiadreams.com/novel/demon-s-diary/chapter-{n}"
    body_selector = "article.chapter-content-container, article"
    title_suffixes = ("- Demon's Diary | Wuxia Dreams",
                      "| Demon's Diary | Wuxia Dreams",
                      "- Demon&#39;s Diary | Wuxia Dreams",
                      "| Wuxia Dreams")

    def extract_paragraphs(self, soup: BeautifulSoup, container: Tag,
                           result: ExtractedChapter) -> list[str]:
        paragraphs = html_to_paragraphs(container)
        joined = "\n".join(paragraphs)
        if "queueAdLoad" in joined:
            result.notes.append("script fragment survived extraction")
        entity_leftovers = re.findall(r"&[A-Za-z#0-9]{2,8};", joined)
        if entity_leftovers:
            result.notes.append(f"entity residue: {sorted(set(entity_leftovers))[:5]}")
        return paragraphs

    def navigation(self, html: str) -> dict[str, Optional[str]]:
        """Parse the ``#chapter-navigation-data`` JSON blob (prev/next URLs)."""
        soup = BeautifulSoup(html, "html.parser")
        node = soup.find(id="chapter-navigation-data")
        if node is None or not node.string:
            return {"prevUrl": None, "nextUrl": None}
        try:
            data = json.loads(node.string)
        except ValueError:
            return {"prevUrl": None, "nextUrl": None}
        return {
            "prevUrl": data.get("prevUrl") if isinstance(data, dict) else None,
            "nextUrl": data.get("nextUrl") if isinstance(data, dict) else None,
        }


class LnmtlAdapter(Adapter):
    """Fallback source (volume 1 only): ``.chapter-body`` with ``<sentence>`` markup.

    Only ``sentence.translated`` text is kept; ``sentence.original`` (Chinese)
    is dropped and the inline ``<w data-title>``/``<t data-title>`` glossary
    spans are unwrapped to their text.
    """

    id = "lnmtl"
    site = "https://lnmtl.com"
    series_url = "https://lnmtl.com/novel/demon-s-diary"
    chapter_url_pattern = "https://lnmtl.com/chapter/demon-s-diary-book-1-chapter-{n}"
    missing_markers = ("/novel", "/404")
    body_selector = "div.chapter-body"
    title_suffixes = ("| LNMTL", "- LNMTL", "· LNMTL", "LNMTL")

    def extract_paragraphs(self, soup: BeautifulSoup, container: Tag,
                           result: ExtractedChapter) -> list[str]:
        for tag in container(DROP_TAGS):
            tag.decompose()
        # Chinese originals are never part of the English output.
        for original in container.select("sentence.original, .original"):
            original.decompose()
        # Unwrap glossary spans, dropping their data-title attributes.
        for span in container.find_all(["w", "t"]):
            span.replace_with(span.get_text())
        paragraphs: list[str] = []
        translated = container.select("sentence.translated")
        if translated:
            for sentence in translated:
                # Same rule as the primary adapter: <br> breaks a paragraph.
                for br in sentence.find_all("br"):
                    br.replace_with(_BREAK_SENTINEL)
                text = unescape(sentence.get_text())
                for chunk in text.split(_BREAK_SENTINEL):
                    cleaned = normalize_paragraph(chunk)
                    if cleaned:
                        paragraphs.append(cleaned)
        else:
            self.log_note(result)
            paragraphs = html_to_paragraphs(container)
        return paragraphs

    @staticmethod
    def log_note(result: ExtractedChapter) -> None:
        result.notes.append("no sentence.translated nodes; fell back to <p> extraction")

    def extract_title(self, soup: BeautifulSoup, container: Optional[Tag]) -> Optional[str]:
        node = soup.select_one("h1.chapter-title, h1")
        if node is not None:
            text = normalize_paragraph(unescape(node.get_text()))
            if text:
                return text
        tag = soup.find("title")
        if tag is not None:
            return self.strip_title_suffix(normalize_paragraph(unescape(tag.get_text())))
        return None


ADAPTERS: dict[str, type[Adapter]] = {
    WuxiaDreamsAdapter.id: WuxiaDreamsAdapter,
    LnmtlAdapter.id: LnmtlAdapter,
}


def get_adapter(source_id: str, *, chapter_url_pattern: Optional[str] = None,
                series_url: Optional[str] = None) -> Adapter:
    """Instantiate a registered adapter, optionally overriding its URL scheme."""
    try:
        adapter = ADAPTERS[source_id]()
    except KeyError:
        known = ", ".join(sorted(ADAPTERS))
        raise ValueError(f"unknown source '{source_id}' (known: {known})") from None
    if chapter_url_pattern:
        adapter.chapter_url_pattern = chapter_url_pattern
    if series_url:
        adapter.series_url = series_url
    if "{n}" not in adapter.chapter_url_pattern:
        raise ValueError("chapter_url_pattern must contain '{n}'")
    return adapter


# --------------------------------------------------------------------------- #
# progress.json
# --------------------------------------------------------------------------- #

STATUS_PENDING = "pending"
STATUS_DOWNLOADED = "downloaded"
STATUS_MISSING = "missing"
STATUS_ERROR = "error"
STATUSES: tuple[str, ...] = (STATUS_PENDING, STATUS_DOWNLOADED, STATUS_MISSING, STATUS_ERROR)

#: Statuses considered "settled" enough that a re-discovery must not weaken them.
_PROTECTED_STATUSES = {STATUS_DOWNLOADED}

_ENTRY_FIELDS: tuple[str, ...] = ("n", "url", "title", "status", "sha256",
                                  "raw_path", "bytes", "error", "updated_utc")


@dataclass
class ProgressEntry:
    """One chapter row in ``progress.json``."""

    n: int
    url: str
    title: Optional[str] = None
    status: str = STATUS_PENDING
    sha256: Optional[str] = None
    raw_path: Optional[str] = None
    bytes: Optional[int] = None
    error: Optional[str] = None
    updated_utc: Optional[str] = None
    extra: dict[str, object] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.n:04d}"

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "n": self.n,
            "url": self.url,
            "title": self.title,
            "status": self.status,
            "sha256": self.sha256,
        }
        for name in ("raw_path", "bytes", "error", "updated_utc"):
            value = getattr(self, name)
            if value is not None:
                data[name] = value
        data.update(self.extra)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "ProgressEntry":
        known = {name: data[name] for name in _ENTRY_FIELDS if name in data}
        extra = {k: v for k, v in data.items() if k not in _ENTRY_FIELDS}
        entry = cls(n=int(known.get("n", 0) or 0), url=str(known.get("url", "")),
                    title=known.get("title"), status=str(known.get("status", STATUS_PENDING)),
                    sha256=known.get("sha256"), raw_path=known.get("raw_path"),
                    bytes=known.get("bytes"), error=known.get("error"),
                    updated_utc=known.get("updated_utc"), extra=extra)
        if entry.status not in STATUSES:
            entry.extra.setdefault("status_seen", entry.status)
            entry.status = STATUS_ERROR
        return entry


@dataclass
class ProgressFile:
    """In-memory view of ``progress.json`` keyed by chapter number."""

    source: str
    discovered: dict[int, ProgressEntry] = field(default_factory=dict)
    last_updated: Optional[str] = None
    extra: dict[str, object] = field(default_factory=dict)

    def entries(self) -> list[ProgressEntry]:
        return [self.discovered[n] for n in sorted(self.discovered)]

    def by_status(self, *statuses: str) -> list[ProgressEntry]:
        return [e for e in self.entries() if e.status in statuses]

    def counts(self) -> dict[str, int]:
        tally = {status: 0 for status in STATUSES}
        for entry in self.discovered.values():
            tally[entry.status] = tally.get(entry.status, 0) + 1
        tally["total"] = len(self.discovered)
        return tally

    def missing_numbers(self) -> list[int]:
        return [e.n for e in self.entries() if e.status == STATUS_MISSING]

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "source": self.source,
            "discovered": [entry.to_dict() for entry in self.entries()],
            "last_updated": self.last_updated or utc_now_iso(),
        }
        payload.update(self.extra)
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "ProgressFile":
        rows = data.get("discovered") or []
        file = cls(source=str(data.get("source", "unknown")),
                   last_updated=data.get("last_updated") if isinstance(data.get("last_updated"), str) else None,
                   extra={k: v for k, v in data.items()
                          if k not in ("source", "discovered", "last_updated")})
        for row in rows:
            if not isinstance(row, dict):
                continue
            entry = ProgressEntry.from_dict(row)
            if entry.n > 0:
                file.discovered[entry.n] = entry
        return file


def load_progress(path: Path = PROGRESS_PATH, *, required: bool = False,
                  logger: Optional[logging.Logger] = None) -> Optional[ProgressFile]:
    """Read ``progress.json``; return ``None`` when absent.

    A corrupt file is reported and treated as empty *only* when ``required`` is
    False, so callers that must not lose state (download) can abort instead.
    """
    if not path.exists():
        if required and logger is not None:
            logger.error("progress.json not found at %s", path)
        return None
    try:
        return ProgressFile.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as exc:
        if logger is not None:
            logger.error("could not parse %s: %s", path, exc)
        if required:
            raise
        return None


def new_progress(source: str, entries: Iterable[ProgressEntry] = ()) -> ProgressFile:
    file = ProgressFile(source=source, last_updated=utc_now_iso())
    for entry in entries:
        file.discovered[entry.n] = entry
    return file


def write_progress(file: ProgressFile, path: Path = PROGRESS_PATH) -> None:
    """Atomically persist ``progress.json`` and stamp ``last_updated``."""
    file.last_updated = utc_now_iso()
    atomic_write_json(path, file.to_dict())


def merge_progress(base: ProgressFile, incoming: ProgressFile, *,
                   logger: Optional[logging.Logger] = None) -> ProgressFile:
    """Merge ``incoming`` into ``base`` without ever downgrading progress.

    Rules (the resume contract):
      * a ``downloaded`` row is never replaced by pending/missing/error;
      * ``sha256``/``raw_path``/``bytes``/``title`` are only ever filled in,
        never cleared, unless the row is genuinely re-fetched;
      * unknown chapter rows are appended.
    """
    merged = ProgressFile(source=incoming.source or base.source,
                          last_updated=utc_now_iso(), extra=base.extra)
    numbers = sorted(set(base.discovered) | set(incoming.discovered))
    downgrades = 0
    for number in numbers:
        old = base.discovered.get(number)
        new = incoming.discovered.get(number)
        if old is None:
            merged.discovered[number] = new  # type: ignore[assignment]
            continue
        if new is None:
            merged.discovered[number] = old
            continue
        keep = ProgressEntry.from_dict(old.to_dict())
        keep.url = new.url or old.url
        if old.status in _PROTECTED_STATUSES:
            if new.status != old.status:
                downgrades += 1
            keep.status = old.status
            keep.error = old.error
        else:
            keep.status = new.status
            keep.error = new.error if new.status == STATUS_ERROR else None
        keep.title = new.title or old.title
        keep.sha256 = new.sha256 or old.sha256
        keep.raw_path = new.raw_path or old.raw_path
        keep.bytes = new.bytes if new.bytes is not None else old.bytes
        keep.updated_utc = utc_now_iso() if (keep.status != old.status
                                            or keep.sha256 != old.sha256
                                            or keep.title != old.title) else old.updated_utc
        keep.extra = {**old.extra, **new.extra}
        merged.discovered[number] = keep
    if downgrades and logger is not None:
        logger.info("preserved %d downloaded row(s) that a re-run wanted to downgrade",
                    downgrades)
    return merged


# --------------------------------------------------------------------------- #
# CLI helpers
# --------------------------------------------------------------------------- #


def parse_int_list(spec: str) -> list[int]:
    """Parse ``"1,3,5-8"`` into ``[1, 3, 5, 6, 7, 8]`` (sorted, unique)."""
    numbers: set[int] = set()
    for token in spec.split(","):
        token = token.strip()
        if not token:
            continue
        if "-" in token.strip("-"):
            start_text, _, end_text = token.partition("-")
            start, end = int(start_text), int(end_text)
            if end < start:
                start, end = end, start
            numbers.update(range(start, end + 1))
        else:
            numbers.add(int(token))
    return sorted(numbers)


def format_ranges(numbers: Sequence[int], *, preview: int = 8) -> str:
    """Render ``[1,2,3,7]`` as ``"1-3, 7 (+4 more)"`` style summary."""
    if not numbers:
        return "(none)"
    ordered = sorted(set(numbers))
    chunks: list[str] = []
    start = previous = ordered[0]
    for value in ordered[1:]:
        if value == previous + 1:
            previous = value
            continue
        chunks.append(f"{start}-{previous}" if start != previous else str(start))
        start = previous = value
    chunks.append(f"{start}-{previous}" if start != previous else str(start))
    head = chunks[:preview]
    text = ", ".join(head)
    if len(chunks) > preview:
        text += f", … (+{len(chunks) - preview} more ranges)"
    return text


def format_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    """Fixed-width text table (used for pilot/validation summaries)."""
    cells = [[str(c) for c in row] for row in rows]
    widths = [max(len(str(h)), *(len(r[i]) for r in cells)) if cells else len(str(h))
              for i, h in enumerate(headers)]
    def line(values: Sequence[str]) -> str:
        return "  ".join(v.ljust(w) for v, w in zip(values, widths)).rstrip()
    out = [line([str(h) for h in headers]), line(["-" * w for w in widths])]
    out += [line(row) for row in cells]
    return "\n".join(out)


def chunked(iterable: Sequence[ProgressEntry], size: int) -> Iterator[list[ProgressEntry]]:
    """Yield successive ``size``-length lists (used for periodic checkpointing)."""
    for index in range(0, len(iterable), size):
        yield list(iterable[index:index + size])
