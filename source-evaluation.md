# Source Evaluation — Demon's Diary (English)

Date: 2026-12-13 · Evaluator: OpenClaw (coordinator) with live HTTP verification.

## Scoring matrix (1 = worst, 5 = best)

| Criterion | wuxiadreams | lnmtl | webnovel | wtr-lab | novelupdates | openreader | GitHub (any) |
|---|---|---|---|---|---|---|---|
| EN translation quality | 4 (reads human-reviewed/polished MT; consistent style) | 2 (pure MT, garbled terms) | 5 (official GGP) | 2 (aggregated MT) | – (no hosting) | n/a (user-keyed MT) | – (no content found) |
| Chapter completeness | 1276 continuous | ~100 | ~82 free (paid beyond) | claims 1623 (unreachable) | – | – | – |
| Consistent numbering | 5 (`chapter-N`, 1–1276, zero gaps spot-checked) | 4 (book-1-chapter-N) | 3 | ? | – | – | – |
| Direct MD/TXT/EPUB/JSON | 1 (HTML only) | 1 | 1 | 1 | 1 | 1 | 1 (org has README repos only) |
| API availability | 2 (sitemap + stable URL pattern + nav JSON) | 2 | 1 (internal, gated) | 0 | 0 | 0 | 0 |
| HTML extraction difficulty | 1 — clean `<article class="chapter-content-container">` | 3 — `<sentence>` + inline `<w data-title>` glossary spans | – | – | – | – | – |
| JS rendering needed | No (static SSR) | No | Yes/anti-bot | Yes (CF) | Yes (CF) | SPA | – |
| Auth required | No | No | Yes beyond free | Cloudflare | Cloudflare | account + API key | – |
| Automated-access permission | robots `Allow: /` for generic agents BUT `Content-Signal: ai-train=no, use=reference`; named AI bots disallowed | robots fully open | paywall — off-limits | robots unreachable (403 challenge) | 403 challenge | `/api/` disallowed | – |
| Rate limits observed | None hit at ≥1 req/2s with generic UA | None hit | 403 block | block | block | – | – |
| Duplicates/missing | Title formats vary slightly (`Chapter 3 -` vs `Chapter 4:`) — normalization needed | – | – | – | – | – | – |
| Human vs MT | Appears post-processed (clean prose) | Machine | Human, official | Machine | – | user-driven | – |
| AI-agent suitability | **High** (deterministic parse) | Medium | Low | Low | Low | Low | n/a |

## Decision

**Selected: wuxiadreams.com** as the single consistent source for the pilot.

Rationale:
- Only source that is simultaneously: statically fetchable, cleanly extractable, continuous, and near-complete (1,276 of ~1,552 ≈ 82%).
- Extraction verified on chapters 1, 2, 500: identical `<article class="chapter-content-container">` container, `<p>` paragraphs, ~1.9k–2.4k words, zero boilerplate inside the article, title available from `<title>`/h1.
- URL scheme `chapter-<n>` gives trivial discovery + resume; chapter pages embed prev/next JSON (`id="chapter-navigation-data"`).

Rejected alternatives:
- **WebNovel/Gravity Tales** (official human translation) — paywalled beyond ~82 chapters; fetching would bypass access restrictions. Not used.
- **LNMTL** — fully robots-open but only ~100 chapters and raw MT with heavy inline glossary markup. Kept as adapter seed for fallback only.
- **WTR-LAB / NovelUpdates** — Cloudflare challenge present; bypassing is out of scope. Metadata reference only.
- **OpenReader** — translation service requiring user API key, not a corpus.
- **GitHub** — `wuxiadreams` org repos contain site code/README, no chapter corpus. No authorized MD/TXT/EPUB dump found anywhere.

## Known limitations

1. ~276 chapters of the original may be absent even from WuxiaDreams (1,276 vs 1,552); fan-group wikis list up to 1,572 on other hosts, so a secondary source may be needed later to fill gaps — mixing translations across sources is discouraged, so gaps will be reported, not filled silently.
2. `ai-train=no` content signal on WuxiaDreams: bulk collection intended for AI downstream processing needs an owner risk-acceptance decision (flagged). Pilot (3 chapters, reference-scale) is within `use=reference`.
3. Chapter title prefixes are inconsistent (`Chapter 1 …`, `Chapter 2: …`, `Chapter 17, …`) — validate.py must normalize.
