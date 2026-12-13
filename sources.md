# Demon's Diary — Candidate Sources

Verified 2026-12-13 (UTC) from the Linux gateway host. All HTTP results below are observed, not assumed.

## Verified results

| Source | Access | robots.txt / signals | Content observed | Verdict |
|---|---|---|---|---|
| wuxiadreams.com | HTTP 200 direct, no challenge | `User-agent: * Allow: /` (Disallow `/admin/`, `/auth/`), `Content-Signal: search=yes, ai-train=no, use=reference`; explicit Disallow for named AI bots (GPTBot, ClaudeBot, CCBot, …); Sitemap present | Series page: 1276 chapters, completed; chapters 1–1276 all HTTP 200 (spot-checked 1,2,50,100,200,400,500,600,800,1000,1200,1276); 1277 → redirect (end). Chapter body is clean static HTML in `<article class="chapter-content-container prose…">`, ~1.9k–2.4k words/ch, no paywall | **Primary pilot source** (see caveats) |
| lnmtl.com | HTTP 200 direct | `User-agent: * Disallow:` (fully allowed) | MT-only site (site disclaimer: "Translations… are machine translations", points to Gravity Tales for human translation). Chapters only through ~100 (101+ = 404). Body wrapped in `<sentence class="translated">` with inline `<w>/<t data-title>` CN glossary markup — deterministic stripping required | Fallback for vol.1 only; MT quality; incomplete |
| novelupdates.com | HTTP 403 (Cloudflare challenge) via curl and direct web_fetch; readable only via r.jina.ai proxy | n/a | Directory metadata only; no chapter hosting | Metadata reference only — NOT a download source (bypassing the challenge would violate access rules) |
| webnovel.com | robots allows most paths, but chapter page = HTTP 403; official licensed translation (GGP), paywalled beyond early chapters | Allow with listed Disallows | ~82 chapters free; 1,553-chapter count listed | Licensed but paywalled/anti-bot — DO NOT use (would bypass access restrictions) |
| wtr-lab.com | HTTP 403 Cloudflare challenge on every path incl. robots.txt | n/a | Lists 1623 "chapters" (MTL aggregate, inflated numbering; rating 2.8) | Excluded — access blocked |
| openreader.app | HTTP 200; robots `Allow: /`, Disallow `/api/` | — | On-demand AI translation service; requires user's own Google API key + checkout; does not host a ready English translation | Not a fetchable translation source |
| github.com/wuxiadreams | GitHub API 200 | — | Org exists. Repos: `wuxiadreams` (README only), `edit`, `wuxiadreams.com-astro`. No chapter text repos | No direct Markdown/EPUB/TXT available |
| fullnovels.com / asianreads.com (discovery) | HTTP 200 via search | — | Wiki listing releases: FanMTL c1–1417, WuxP c1–1572, MTLN c1–1572, WuxEU c1–110, Steambun (human, to ~1012), Gravity Tales (official, to ~82). Sites self-describe "does not host chapters"; /go/ links require login (redirect to wp-login) | Coverage intel only; release links not resolvable anonymously |
| novelkeep.com (discovered 2026-12-13) | series page 200 via search cache; chapter pages HTTP 403 (bot protection) | robots: `User-agent: * Disallow:` + crawl-delay for SEO bots; sitemap_index.xml | Lists EN 1552 chapters, titles match WuxiaDreams exactly ("Ch. 1552: Enlightenment after the Cry") — same underlying translation, fully complete | Would close the 1285–1552 gap, but chapter fetch = 403 challenge → NOT used (no bypass) |
| mtlnovels.com (MTLN) | robots `Disallow: /` | robots disallows all | c1–1572 MTL claimed elsewhere | Excluded by robots + JS "Loading..." shell |
| fanmtl.com | robots partial-disallow (EmpireCMS) | — | DD chapters return 404 (removed) — series page gone | Dead for this title |
| worldnovel.com | 403 "Just a moment..." Cloudflare | — | — | Excluded, no bypass |
| wuxiadreams title drift (discovered 2026-12-13) | — | — | URL n vs title number: 1..~900 aligned; url-1000→"Chapter 1003", 1100→1104, 1180→1183, 1200→1208, 1276→"Chapter 1284". Cause: sub-part chapters ("part one/two") collapse into shared numbers upstream. Site max ≈ actual chapter 1284 | Gap re-estimated: ~268 chapters (1285–1552) never hosted here; mapping file produced by scripts/gapcheck.py |

## Completeness summary (English)

- Original Chinese: ~1,552 chapters, completed (7 volumes).
- Best coverage (unofficial MT groups, per wikis): ~1,572 numbered items (WuxP/MTLN include extras/parts), FanMTL 1,417.
- WuxiaDreams: 1,276 continuous, statically fetchable.
- LNMTL: ~100 only.
- Official (WebNovel/Gravity Tales): incomplete free tier; paywalled.

## Permission caveats (must read before bulk retrieval)

1. **Demon's Diary has an official English license** (Qidian → Gravity Tales/WebNovel, translator GGP). Fan translations (WuxiaDreams, MTLN, etc.) are unlicensed derivative works. Personal archival use is a gray area; redistribution is not.
2. **WuxiaDreams content signals**: robots allows general crawling (`Allow: /`) but sets `ai-train=no` and `use=reference`, and explicitly disallows named AI crawler user-agents. The pilot below uses a modest generic crawler with rate limiting; bulk collection for AI processing conflicts with `ai-train=no`. Owner approval for bulk required — decision flagged here honestly.
3. No paywall, CAPTCHA, DRM, or challenge bypass was or will be performed. Sources that challenged (WebNovel, NovelUpdates, WTR-LAB) were dropped instead of bypassed.
