# Demon's Diary Novel Reader

Static web reader for the markdown chapters in:

- `eng/`
- `burmese/`

Designed mobile-first (Chrome and Safari on iPhone), and works on desktop too.

## Features

- **Calm reading surface**: Literata (English) and Noto Serif Myanmar (Burmese), with six themes: Auto, Paper, Sepia, E‑Ink, Dusk and Night.
- **Settings (Aa)**: text size, serif or sans, line spacing, justify, page width (wide screens), auto‑scroll speed. Changing these keeps your place in the text.
- **Language switch**: open the same chapter in English or မြန်မာ at the same position.
- **Contents**: search by title or chapter number, filter by Reading, Bookmarked or Downloaded, and see per‑chapter progress.
- **Immersive mode**: the bars hide while you scroll and come back when you tap the text. Swipe left or right to change chapter.
- **Offline**: download 100 chapters at a time from settings and read them without a connection. You can also add the reader to your Home Screen.
- **Deep links**: the URL hash points at the current chapter, e.g. `reader/#eng/0001-0100/0012.md`.
- **Keyboard**: `←`/`→` change chapter, `B` toggles a bookmark, `/` opens the contents with search focused.

Reading progress, bookmarks and settings are stored in `localStorage` under the same keys as earlier versions, so existing readers keep their place.

## Run Locally

From the repo root:

```powershell
powershell -ExecutionPolicy Bypass -File .\reader\run_reader.ps1
```

Then open `http://localhost:8000/reader/`.

## Refresh Index Only

```powershell
python .\reader\generate_manifest.py
```

Run this whenever new chapters are added or modified.

## Releasing

When `app.js`, `styles.css` or `index.html` change, bump `SW_VERSION` in `sw.js` and the matching `?v=` numbers on `styles.css` and `app.js` in `index.html`. The new URLs stop browsers from pairing a fresh page with an old cached script. Downloaded chapters live in a separate, unversioned cache, so they survive releases.

## Icons

`icons/*.svg` are the sources. The PNGs (`apple-touch-icon.png`, `icon-192.png`, `icon-512.png`, `maskable-512.png`) are rendered from them. iOS needs a PNG Home Screen icon.
