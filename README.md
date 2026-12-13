# Demon's Diary — English Markdown Collection

Project to build a complete, organized English translation of **Demon's Diary**
(魔天记 / Mo Tian Ji) by **Wang Yu (忘语)** as per-chapter Markdown files for
future AI processing. Original: ~1,552 chapters, completed.

> Coordination: OpenClaw (workflow owner) · Implementation: Qwen Code via acpx ·
> Status: pilot (first 3 chapters) — see progress.json.

## Layout

- `eng-chapters/` — one Markdown file per chapter, `chapter-0001.md` … (UTF-8, frontmatter)
- `scripts/` — `discover.py` (chapter manifest), `download.py` (rate-limited fetch + resume), `convert.py` (deterministic HTML→MD), `validate.py` (QA + checksums)
- `logs/` — `download.log`, `errors.log`, `validation.log`, `manifest.json`, raw HTML cache in `logs/raw/`
- `metadata.json` — novel metadata, source definitions, retrieval policy
- `sources.md` — verified source survey (with live HTTP evidence)
- `source-evaluation.md` — scoring matrix and source selection rationale
- `progress.json` — chapter status manifest (pending/downloaded/missing/error + sha256), resume-safe

## Usage

```bash
python3 scripts/discover.py --dry-run          # plan, no network
python3 scripts/discover.py ...                # build full chapter manifest
python3 scripts/download.py --limit 50         # polite fetch (≥2.5s/chapter)
python3 scripts/convert.py                     # raw HTML -> Markdown
python3 scripts/validate.py                    # QA, manifest, checksums
```

All scripts support `--dry-run`. Downloads resume from `progress.json` and
atomic-write every artifact. No chapter text is sent to any LLM during
retrieval/conversion; processing is deterministic.

## Legal & access notes

- The English translation hosted on the chosen source is an **unofficial fan
  translation**; the official license belongs to Gravity Tales/WebNovel. This
  collection is for personal research use — do not redistribute.
- WuxiaDreams robots.txt sets `Content-Signal: ai-train=no, use=reference`.
  The reference-scale pilot (3 chapters) is complete; **bulk retrieval requires
  an explicit owner decision** acknowledging that signal.
- Sources protected by paywalls or bot challenges (WebNovel, NovelUpdates,
  WTR-LAB) were evaluated but excluded — never bypassed.
