(function () {
  "use strict";

  /* ═════════════════════════════════════════════════════════════
     STORAGE KEYS
     Unchanged from the previous reader so existing progress,
     bookmarks, settings and offline lists carry over.
  ═════════════════════════════════════════════════════════════ */
  const repoScope = (() => {
    const first = window.location.pathname.split("/").filter(Boolean)[0];
    return first || "local";
  })();

  const SETTINGS_KEY = `novel_reader_settings_${repoScope}_v2`;
  const LAST_CHAPTER_KEY = `novel_reader_last_chapter_${repoScope}_v2`;
  const PROGRESS_KEY = `novel_reader_scroll_progress_${repoScope}_v2`;
  const BOOKMARKS_KEY = `novel_reader_bookmarks_${repoScope}_v2`;
  const OFFLINE_CHAPTERS_KEY = `novel_reader_offline_chapters_${repoScope}_v2`;
  const SW_RELOAD_KEY = `novel_reader_sw_reload_once_${repoScope}_v1`;

  const LEGACY_SETTINGS_KEY = "novel_reader_settings_v1";
  const LEGACY_LAST_KEY = "novel_reader_last_chapter_v1";
  const LEGACY_PROGRESS_KEY = "novel_reader_scroll_progress_v1";

  /* ═════════════════════════════════════════════════════════════
     CONFIG
  ═════════════════════════════════════════════════════════════ */
  const FONT_SIZES = [15, 16, 17, 18, 19, 20, 22, 24, 26, 28, 30, 32];
  const LINE_HEIGHTS = [1.5, 1.7, 1.9, 2.1];
  const WIDTH_MIN = 520;
  const WIDTH_MAX = 1000;
  const SPEED_MIN = 8;
  const SPEED_MAX = 160;
  const SPEED_STEP = 4;
  const DONE_RATIO = 0.9;
  const SEARCH_DEBOUNCE_MS = 120;
  const OFFLINE_WINDOW = 100;
  const OFFLINE_SW_URL = "./sw.js";
  const OFFLINE_SHELL_URLS = [
    "./",
    "./index.html",
    "./styles.css",
    "./app.js",
    "./manifest.json",
    "./app-manifest.json",
    "./vendor/marked.min.js",
    "./vendor/purify.min.js",
    "./icons/icon.svg",
    "./icons/favicon.svg",
    "./icons/maskable.svg",
    "./icons/apple-touch-icon.png",
    "./icons/icon-192.png",
    "./icons/icon-512.png",
    "./icons/maskable-512.png",
    OFFLINE_SW_URL,
  ];

  const THEMES = ["system", "light", "sepia", "eink", "dark", "night"];
  const LEGACY_THEMES = { "eink-warm": "sepia", "eink-contrast": "eink", "eink-night": "night" };
  const THEME_BG = {
    light: "#fbf8f1",
    sepia: "#f4ecd8",
    eink: "#ffffff",
    dark: "#1b1916",
    night: "#000000",
  };

  const FILTERS = [
    { id: "all", label: "All" },
    { id: "reading", label: "Reading" },
    { id: "bookmarks", label: "Bookmarked" },
    { id: "offline", label: "Downloaded" },
  ];

  const LANG_CODES = { English: "en", Burmese: "my" };
  const LANG_NAMES = { English: "English", Burmese: "မြန်မာ" };

  const defaultSettings = {
    theme: "system",
    fontSize: 20,
    lineHeight: 1.7,
    width: 680,
    autoScrollSpeed: 32,
    fontFamily: "serif",
    justify: false,
    language: "",
    filter: "all",
  };

  const MQ_AUTOHIDE = window.matchMedia("(max-width: 899px), (pointer: coarse)");
  const MQ_DARK = window.matchMedia("(prefers-color-scheme: dark)");
  const MQ_REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)");

  /* ═════════════════════════════════════════════════════════════
     STATE
  ═════════════════════════════════════════════════════════════ */
  const state = {
    entries: [],
    byId: new Map(),
    bySource: new Map(),
    sources: [],
    currentId: null,
    libraryLanguage: "",

    settings: loadSettings(),
    progress: readProgress(),
    bookmarks: loadIdSet(BOOKMARKS_KEY),
    offlineChapters: loadIdSet(OFFLINE_CHAPTERS_KEY),

    loading: false,
    positionReady: false,
    userScrolled: false,
    chromeVisible: true,
    lastY: 0,
    scrollAcc: 0,
    ignoreChromeScrollUntil: 0,
    scrollRaf: null,
    lastPct: -1,
    scrubbing: false,
    lastWidth: window.innerWidth,

    auto: { active: false, raf: null, lastTs: 0, top: 0, wakeLock: null, wakeLockPending: false },

    saveTimer: null,
    searchTimer: null,
    toastTimer: null,
    requestSeq: 0,
    fetchController: null,

    swipe: null,
    ignoreTapUntil: 0,
    returnFocus: new Map(),
    sheetGen: new Map() /* bumps on every open, so stale close timers do nothing */,

    offline: {
      supported: false,
      caching: false,
      ready: false,
      done: 0,
      total: 0,
      targetIds: [],
      targetCount: 0,
      error: "",
      reg: null,
    },
    deferredInstall: null,
  };

  /* ═════════════════════════════════════════════════════════════
     ELEMENTS
  ═════════════════════════════════════════════════════════════ */
  const $ = (id) => document.getElementById(id);
  const els = {
    topbar: $("topbar"),
    openLibraryBtn: $("openLibraryBtn"),
    topbarEyebrow: $("topbarEyebrow"),
    topbarName: $("topbarName"),
    bookmarkBtn: $("bookmarkBtn"),
    openSettingsBtn: $("openSettingsBtn"),
    progressLineFill: $("progressLineFill"),

    reader: $("reader"),
    chapter: $("chapter"),
    chapterEyebrow: $("chapterEyebrow"),
    chapterTitle: $("chapterTitle"),
    chapterSub: $("chapterSub"),
    chapterBody: $("chapterBody"),
    chapterEnd: $("chapterEnd"),

    bottombar: $("bottombar"),
    prevBtn: $("prevBtn"),
    nextBtn: $("nextBtn"),
    scrubber: $("scrubber"),
    chapterPercent: $("chapterPercent"),
    chapterPosition: $("chapterPosition"),
    autoScrollBtn: $("autoScrollBtn"),

    autoScrollPill: $("autoScrollPill"),
    autoSlowerBtn: $("autoSlowerBtn"),
    autoPauseBtn: $("autoPauseBtn"),
    autoFasterBtn: $("autoFasterBtn"),
    autoSpeedPill: $("autoSpeedPill"),

    libraryDialog: $("libraryDialog"),
    closeLibraryBtn: $("closeLibraryBtn"),
    statRead: $("statRead"),
    statTotal: $("statTotal"),
    statReading: $("statReading"),
    statBar: $("statBar"),
    libraryLanguage: $("libraryLanguage"),
    searchInput: $("searchInput"),
    filterChips: $("filterChips"),
    libraryScroll: $("libraryScroll"),
    chapterList: $("chapterList"),

    settingsDialog: $("settingsDialog"),
    closeSettingsBtn: $("closeSettingsBtn"),
    themeSwatches: $("themeSwatches"),
    fontSmallerBtn: $("fontSmallerBtn"),
    fontLargerBtn: $("fontLargerBtn"),
    fontSizeValue: $("fontSizeValue"),
    justifyToggle: $("justifyToggle"),
    widthRange: $("widthRange"),
    widthValue: $("widthValue"),
    languageSetting: $("languageSetting"),
    chapterLanguage: $("chapterLanguage"),
    speedDownBtn: $("speedDownBtn"),
    speedUpBtn: $("speedUpBtn"),
    speedValue: $("speedValue"),
    offlineStatus: $("offlineStatus"),
    offlineBtn: $("offlineBtn"),
    offlineBtnLabel: $("offlineBtnLabel"),
    installCard: $("installCard"),
    installNote: $("installNote"),
    installBtn: $("installBtn"),

    toast: $("toast"),
    toastLabel: $("toastLabel"),
    toastClose: $("toastClose"),
    toastBarWrap: $("toastBarWrap"),
    toastBar: $("toastBar"),
    toastDetail: $("toastDetail"),

    themeColorMeta: $("themeColorMeta"),
  };

  /* ═════════════════════════════════════════════════════════════
     INIT
  ═════════════════════════════════════════════════════════════ */
  init();

  function init() {
    if ("scrollRestoration" in history) history.scrollRestoration = "manual";
    bindEvents();
    initOfflineMode();
    applyTheme();
    applyTypography();
    syncSettingsUI();
    updateAutoScrollUI();
    updateInstallUI();
    loadManifest();
  }

  /* ═════════════════════════════════════════════════════════════
     EVENTS
  ═════════════════════════════════════════════════════════════ */
  function bindEvents() {
    /* Bars */
    els.openLibraryBtn.addEventListener("click", openLibrary);
    els.openSettingsBtn.addEventListener("click", () => openSheet(els.settingsDialog));
    els.bookmarkBtn.addEventListener("click", () => toggleBookmark(state.currentId));
    els.prevBtn.addEventListener("click", () => goSibling(-1));
    els.nextBtn.addEventListener("click", () => goSibling(1));
    els.autoScrollBtn.addEventListener("click", () => toggleAutoScroll());

    /* Scrubber */
    els.scrubber.addEventListener("input", onScrub);
    els.scrubber.addEventListener("pointerdown", () => {
      state.scrubbing = true;
      stopAutoScroll();
    });
    const endScrub = () => {
      state.scrubbing = false;
    };
    els.scrubber.addEventListener("pointerup", endScrub);
    els.scrubber.addEventListener("pointercancel", endScrub);
    els.scrubber.addEventListener("change", endScrub);

    /* Auto-scroll pill */
    els.autoPauseBtn.addEventListener("click", () => {
      stopAutoScroll();
      setChromeVisible(true);
    });
    els.autoSlowerBtn.addEventListener("click", () => changeSpeed(-1));
    els.autoFasterBtn.addEventListener("click", () => changeSpeed(1));

    /* Sheets */
    for (const dlg of [els.libraryDialog, els.settingsDialog]) {
      dlg.addEventListener("cancel", (e) => {
        e.preventDefault();
        closeSheet(dlg);
      });
      /* Chrome may close natively (repeated Esc / Android back make "cancel"
         non-cancelable), so reset animation state on every close. */
      dlg.addEventListener("close", () => {
        dlg.classList.remove("is-open", "is-closing");
        const panel = dlg.querySelector(".sheet-panel");
        if (panel) {
          panel.style.removeProperty("transform");
          panel.style.removeProperty("transition");
        }
        state.returnFocus.delete(dlg);
      });
      dlg.addEventListener("click", (e) => {
        if (e.target === dlg) closeSheet(dlg);
      });
      bindSheetDrag(dlg);
    }
    els.closeLibraryBtn.addEventListener("click", () => closeSheet(els.libraryDialog));
    els.closeSettingsBtn.addEventListener("click", () => closeSheet(els.settingsDialog));

    /* Library */
    els.searchInput.addEventListener("input", () => {
      clearTimeout(state.searchTimer);
      state.searchTimer = setTimeout(renderChapterList, SEARCH_DEBOUNCE_MS);
    });
    els.searchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        renderChapterList();
        els.searchInput.blur(); /* dismiss the on-screen keyboard */
      }
    });
    els.chapterList.addEventListener("click", (e) => {
      const btn = e.target instanceof Element ? e.target.closest("button[data-id]") : null;
      if (!btn) return;
      const id = btn.dataset.id;
      closeSheet(els.libraryDialog);
      if (id !== state.currentId) openChapter(id);
    });
    els.libraryLanguage.addEventListener("change", (e) => {
      if (!(e.target instanceof HTMLInputElement)) return;
      state.libraryLanguage = e.target.value;
      renderLibrary({ scrollToCurrent: true });
    });

    /* Settings */
    els.themeSwatches.addEventListener("change", (e) => {
      if (!(e.target instanceof HTMLInputElement)) return;
      state.settings.theme = normalizeTheme(e.target.value);
      saveSettings();
      applyTheme();
    });
    els.fontSmallerBtn.addEventListener("click", () => stepFontSize(-1));
    els.fontLargerBtn.addEventListener("click", () => stepFontSize(1));
    document.querySelectorAll('input[name="fontFamily"]').forEach((input) =>
      input.addEventListener("change", () => {
        updateTypography({ fontFamily: input.value === "sans" ? "sans" : "serif" });
      }),
    );
    document.querySelectorAll('input[name="lineHeight"]').forEach((input) =>
      input.addEventListener("change", () => {
        updateTypography({ lineHeight: Number(input.value) });
      }),
    );
    els.justifyToggle.addEventListener("change", () => {
      updateTypography({ justify: els.justifyToggle.checked });
    });
    els.widthRange.addEventListener("input", () => {
      updateTypography({ width: Number(els.widthRange.value) });
    });
    els.chapterLanguage.addEventListener("change", (e) => {
      if (!(e.target instanceof HTMLInputElement)) return;
      switchLanguage(e.target.value);
    });
    els.speedDownBtn.addEventListener("click", () => changeSpeed(-1));
    els.speedUpBtn.addEventListener("click", () => changeSpeed(1));
    els.offlineBtn.addEventListener("click", startOfflineDownload);
    els.installBtn.addEventListener("click", promptInstall);
    els.toastClose.addEventListener("click", hideToast);

    /* Chapter body links + end card */
    els.chapterBody.addEventListener("click", handleContentLinkClick);
    els.chapterEnd.addEventListener("click", handleEndCardClick);

    /* Reading surface: tap toggles bars, swipe changes chapter */
    els.reader.addEventListener("click", handleReaderTap);
    bindSwipeNavigation();

    /* Scroll */
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onResize, { passive: true });
    for (const type of ["touchstart", "wheel", "keydown"]) {
      window.addEventListener(type, onUserInput, { passive: true, capture: true });
    }
    els.reader.addEventListener("mousedown", () => {
      if (state.auto.active) stopAutoScroll();
    });

    /* Keyboard */
    document.addEventListener("keydown", handleKeydown);

    /* Persist reliably on iOS (beforeunload often never fires there) */
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") {
        persistProgressNow();
        flushProgressSave();
      } else if (state.auto.active) {
        requestWakeLock();
      }
    });
    window.addEventListener("pagehide", () => {
      persistProgressNow();
      flushProgressSave();
    });

    /* Deep links */
    window.addEventListener("hashchange", () => {
      const id = idFromHash();
      if (id && id !== state.currentId) openChapter(id);
    });

    /* Theme & connectivity */
    addMediaListener(MQ_DARK, () => {
      if (state.settings.theme === "system") applyTheme();
    });
    addMediaListener(MQ_AUTOHIDE, () => setChromeVisible(true));
    window.addEventListener("online", updateOfflineUI);
    window.addEventListener("offline", updateOfflineUI);

    /* Install */
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      state.deferredInstall = e;
      updateInstallUI();
    });
    window.addEventListener("appinstalled", () => {
      state.deferredInstall = null;
      updateInstallUI();
    });
  }

  function onUserInput(e) {
    state.userScrolled = true;
    if (!state.auto.active) return;
    if (e.type === "keydown") {
      const keys = [" ", "PageDown", "PageUp", "Home", "End", "ArrowUp", "ArrowDown"];
      if (!keys.includes(e.key)) return;
    }
    if (e.target instanceof Element && e.target.closest("#autoScrollPill")) return;
    stopAutoScroll();
  }

  function handleKeydown(e) {
    if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
    if (isSheetOpen()) return;
    if (isTypingTarget(e.target)) return;

    if (e.key === "ArrowLeft") goSibling(-1);
    else if (e.key === "ArrowRight") goSibling(1);
    else if (e.key === "b" || e.key === "B") toggleBookmark(state.currentId);
    else if (e.key === "/") {
      e.preventDefault();
      openLibrary({ focusSearch: true });
    }
  }

  function isTypingTarget(target) {
    return target instanceof Element && Boolean(target.closest("input, textarea, select, [contenteditable='true']"));
  }

  /* ═════════════════════════════════════════════════════════════
     MANIFEST
  ═════════════════════════════════════════════════════════════ */
  async function loadManifest() {
    try {
      const res = await fetch("./manifest.json", { cache: "default" });
      if (!res.ok) throw new Error(`Unable to load the chapter index (${res.status}).`);
      const payload = await res.json();
      const raw = extractManifestEntries(payload);
      if (!raw) throw new Error("Chapter index format is invalid. Regenerate manifest.json.");

      state.entries = normalizeEntries(raw);
      buildDisplayTitles(state.entries);
      state.byId = new Map(state.entries.map((e) => [e.id, e]));
      state.bySource = new Map();
      for (const entry of state.entries) {
        const list = state.bySource.get(entry.sourceLabel);
        if (list) list.push(entry);
        else state.bySource.set(entry.sourceLabel, [entry]);
      }
      state.sources = [...state.bySource.keys()];
      state.bySource.forEach((list) => list.forEach((entry, i) => (entry.index = i)));

      if (!state.entries.length) {
        renderNotice("No chapters yet", "The chapter index is empty.");
        return;
      }

      const fromHash = idFromHash();
      const last = getStorageItem(LAST_CHAPTER_KEY) || getStorageItem(LEGACY_LAST_KEY);
      const preferredList = state.bySource.get(state.settings.language);
      const initial =
        (fromHash && state.byId.has(fromHash) && fromHash) ||
        (last && state.byId.has(last) && last) ||
        (preferredList && preferredList[0].id) ||
        state.entries[0].id;

      updateOfflineUI();
      await openChapter(initial, { restore: true });
      verifyOfflineChapters();
    } catch (err) {
      renderNotice(
        "Couldn’t load the library",
        String((err && err.message) || err),
        "Run <code>python reader/generate_manifest.py</code>, then reload.",
      );
      updateTopbar(null);
    }
  }

  function extractManifestEntries(payload) {
    if (Array.isArray(payload)) return payload;
    if (!payload || typeof payload !== "object") return null;
    for (const key of ["entries", "chapters", "items"]) {
      if (Array.isArray(payload[key])) return payload[key];
    }
    return null;
  }

  function normalizeEntries(raw) {
    const result = [];
    for (const entry of raw) {
      if (!entry || typeof entry !== "object") continue;
      const id = asNonEmpty(entry.id) || asNonEmpty(entry.path) || asNonEmpty(entry.file);
      const path = asNonEmpty(entry.path) || asNonEmpty(entry.file) || asNonEmpty(entry.url) || id;
      if (!id || !path) continue;
      const sourceLabel = asNonEmpty(entry.sourceLabel) || asNonEmpty(entry.source) || "Library";
      const title = asNonEmpty(entry.title) || asNonEmpty(entry.name) || titleFromPath(path);
      const episode = Number.isFinite(entry.episode) ? entry.episode : numberFromPath(path);
      result.push({
        id,
        path,
        sourceLabel,
        group: asNonEmpty(entry.group) || asNonEmpty(entry.folder) || "",
        title,
        episode,
        lang: LANG_CODES[sourceLabel] || "",
        parsed: parseTitle(title),
        index: 0,
        display: null,
        searchText: "",
      });
    }
    return result;
  }

  /* Trailing "( … )" group, matched with nesting so
     "(Chapter 15 - Awakening (Part One) / 苏醒)" stays whole. */
  function splitTrailingParen(text) {
    if (!text.endsWith(")")) return null;
    let depth = 0;
    for (let i = text.length - 1; i >= 0; i--) {
      if (text[i] === ")") depth++;
      else if (text[i] === "(" && --depth === 0) {
        const head = text.slice(0, i).trim();
        return head ? { head, inner: text.slice(i + 1, -1).trim() } : null;
      }
    }
    return null;
  }

  /* "Chapter 1 Escapee from Savage Island"   "Chapter 2: Desperate Teenager"
     "Chapter 3 - Practitioner"   "Chapter 17, Awakening (Part 3)"
     "အခန်း ၁ - … (Chapter 1 - Escapee from Savage Island / …)"   "နိဒါန်း (Prologue / 序章)" */
  function parseTitle(title) {
    let rest = title.trim();
    let sub = "";
    /* Only a bilingual subtitle counts as "sub"; "(Part One)" belongs to the name. */
    const paren = splitTrailingParen(rest);
    if (paren && (/ \/ |[㐀-鿿]/.test(paren.inner) || /^chapter\s+\d+/i.test(paren.inner))) {
      rest = paren.head;
      sub = paren.inner;
    }
    let eyebrow = "";
    let name = rest;
    const numbered = rest.match(/^((?:chapter|ch\.?|အခန်း)\s*[\d၀-၉]+)(?:\s*[-–—:,.]\s*|\s+)(.+)$/i);
    const dash = numbered || rest.match(/^(.+?)\s+[-–—]\s+(.+)$/);
    if (dash) {
      eyebrow = dash[1].trim();
      name = dash[2].trim();
    } else if (/^(chapter|ch\.?|အခန်း)\s*[\d၀-၉]+$/i.test(rest)) {
      eyebrow = rest;
      name = "";
    }
    let subEn = "";
    let subZh = "";
    if (sub) {
      const slash = sub.lastIndexOf(" / ");
      if (slash >= 0) {
        subEn = sub.slice(0, slash).trim();
        subZh = sub.slice(slash + 3).trim();
      } else if (/[㐀-鿿]/.test(sub)) {
        subZh = sub;
      } else {
        subEn = sub;
      }
      subEn = subEn.replace(/^chapter\s+\d+(?:\s*[-–—:,.]\s*|\s+)/i, "").trim();
    }
    return { eyebrow, name, subEn, subZh };
  }

  /* Cross-reference translations by episode number so every chapter gets
     a name and its original Chinese title (from the bilingual Burmese titles). */
  function buildDisplayTitles(entries) {
    const ref = new Map();
    for (const e of entries) {
      if (e.episode == null) continue;
      const known = ref.get(e.episode) || {};
      if (e.parsed.subEn && !known.en) known.en = e.parsed.subEn;
      if (e.parsed.subZh && !known.zh) known.zh = e.parsed.subZh;
      if (e.lang === "en" && e.parsed.name && !known.en) known.en = e.parsed.name;
      ref.set(e.episode, known);
    }

    for (const e of entries) {
      const r = (e.episode != null && ref.get(e.episode)) || {};
      let eyebrow = e.parsed.eyebrow;
      let name = e.parsed.name;
      let subEn = e.parsed.subEn;
      let subZh = e.parsed.subZh || r.zh || "";
      if (!name && r.en && e.lang !== "my") name = r.en;
      if (!name) {
        name = eyebrow || e.title;
        eyebrow = "";
      }
      if (e.lang === "my" && !subEn && r.en) subEn = r.en;
      if (e.lang !== "my") subEn = "";
      if (e.episode === 0 && /^chapter\s*0$/i.test(eyebrow)) eyebrow = "";

      e.display = { eyebrow, name, subEn, subZh };
      e.searchText = asciiDigits(
        [e.title, name, eyebrow, subEn, subZh, e.episode]
          .filter((v) => v !== "" && v != null)
          .join(" ")
          .toLowerCase(),
      );
    }
  }

  function titleFromPath(path) {
    const stem = path.split("/").pop() || path;
    return stem.replace(/\.md$/i, "").replace(/[_-]+/g, " ").trim() || path;
  }

  function numberFromPath(path) {
    const m = (path.split("/").pop() || "").match(/(\d+)/);
    return m ? Number(m[1]) : null;
  }

  /* ═════════════════════════════════════════════════════════════
     OPEN CHAPTER
  ═════════════════════════════════════════════════════════════ */
  async function openChapter(id, opts = {}) {
    const entry = state.byId.get(id);
    if (!entry) return;

    stopAutoScroll();
    if (state.currentId && !state.loading) persistProgressNow();
    flushProgressSave();

    state.currentId = id;
    state.loading = true;
    state.positionReady = false;
    state.userScrolled = false;
    state.settings.language = entry.sourceLabel;
    saveSettings();
    setStorageItem(LAST_CHAPTER_KEY, id);
    updateUrl(entry);

    renderChapterHeader(entry);
    updateTopbar(entry);
    updateBookmarkUI();
    updateNavButtons();
    renderChapterLanguageOptions();
    showSkeleton(entry);
    scrollToY(0);
    setChromeVisible(true);
    updateProgressUI(0);

    if (state.fetchController) state.fetchController.abort();
    const requestId = ++state.requestSeq;
    const controller = new AbortController();
    state.fetchController = controller;

    try {
      const markdown = await fetchChapterText(entry, controller.signal);
      if (!isActiveRequest(requestId, id)) return;

      const fragment = renderMarkdown(markdown, entry.path);
      els.chapterBody.replaceChildren(fragment);
      els.chapterBody.lang = entry.lang || "";
      renderChapterEnd(entry);
      playEnterAnimation();

      state.loading = false;
      restorePosition(entry, opts);
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (!isActiveRequest(requestId, id)) return;
      state.loading = false;
      renderNotice("Couldn’t open this chapter", String((err && err.message) || err), null, () =>
        openChapter(id, opts),
      );
    } finally {
      if (requestId === state.requestSeq) {
        state.fetchController = null;
        updateNavButtons();
        updateAutoScrollUI();
      }
    }
  }

  async function fetchChapterText(entry, signal) {
    const url = toReaderPath(entry.path);
    let res = null;
    try {
      res = await fetch(url, { cache: "default", signal });
    } catch (err) {
      if (err && err.name === "AbortError") throw err;
      res = null;
    }
    if (res && res.ok) return res.text();

    /* Chapters live outside the service-worker scope on GitHub Pages,
       so read them straight from Cache Storage when the network fails. */
    const cached = await readCachedMarkdown(url);
    if (cached !== null) return cached;
    const offlineHint = "It isn’t downloaded yet. Reconnect, or use “Offline reading” in settings while online.";
    /* 503 is what the service worker returns when the network is unreachable. */
    if (!navigator.onLine || !res || res.status === 503) throw new Error(`You appear to be offline. ${offlineHint}`);
    throw new Error(`The server returned an error (${res.status}). Please try again.`);
  }

  function isActiveRequest(requestId, id) {
    return requestId === state.requestSeq && id === state.currentId;
  }

  function restorePosition(entry, opts) {
    const id = entry.id;
    const snap = getChapterProgress(id);
    const resolveTarget = () => {
      const max = maxScroll();
      if (typeof opts.startRatio === "number") return opts.startRatio * max;
      if (opts.restore === false) return 0;
      if (snap.done && snap.ratio >= 0.98) return 0; /* finished: re-read from the top */
      if (snap.ratio > 0) return snap.ratio * max;
      return Math.min(snap.scroll, max);
    };

    const requestId = state.requestSeq;
    requestAnimationFrame(() => {
      if (!isActiveRequest(requestId, id)) return;
      scrollToY(resolveTarget());
      const landedY = getScrollY();
      state.positionReady = true;
      updateProgressUI(currentRatio());

      /* Web fonts can change the page height after first layout. Re-apply only
         if nothing has moved the page since (a status-bar tap, a text-size
         change or auto-scroll leave no touch event behind). */
      if (document.fonts && document.fonts.status !== "loaded") {
        document.fonts.ready.then(() => {
          if (!isActiveRequest(requestId, id) || state.userScrolled || state.auto.active) return;
          if (Math.abs(getScrollY() - landedY) > 2) return;
          scrollToY(resolveTarget());
          updateProgressUI(currentRatio());
        });
      }
    });
  }

  function goSibling(direction) {
    const entry = state.byId.get(state.currentId);
    if (!entry || state.loading) return;
    const list = state.bySource.get(entry.sourceLabel) || [];
    const next = list[entry.index + direction];
    if (next) openChapter(next.id, { restore: true });
  }

  function switchLanguage(sourceLabel) {
    const entry = state.byId.get(state.currentId);
    if (!entry || sourceLabel === entry.sourceLabel) return;
    const target = findCounterpart(entry, sourceLabel);
    if (!target) {
      showToast("This chapter isn’t available in that language yet.", { duration: 2600 });
      renderChapterLanguageOptions();
      return;
    }
    const ratio = currentRatio();
    closeSheet(els.settingsDialog);
    openChapter(target.id, { startRatio: ratio });
  }

  function findCounterpart(entry, sourceLabel) {
    const list = state.bySource.get(sourceLabel) || [];
    if (entry.episode == null) return list[entry.index] || null;
    return list.find((e) => e.episode === entry.episode) || null;
  }

  /* ═════════════════════════════════════════════════════════════
     RENDERING
  ═════════════════════════════════════════════════════════════ */
  function renderChapterHeader(entry) {
    const d = entry.display;
    const lang = entry.lang || "";
    els.chapterEyebrow.textContent = d.eyebrow;
    els.chapterEyebrow.lang = lang;
    els.chapterTitle.textContent = d.name;
    els.chapterTitle.lang = lang;

    els.chapterSub.replaceChildren();
    els.chapterSub.removeAttribute("lang");
    if (d.subEn) {
      const en = document.createElement("span");
      en.lang = "en";
      en.textContent = d.subEn;
      els.chapterSub.appendChild(en);
    }
    if (d.subZh) {
      if (d.subEn) els.chapterSub.appendChild(document.createTextNode("  ·  "));
      const zh = document.createElement("span");
      zh.className = "zh";
      zh.lang = "zh";
      zh.textContent = d.subZh;
      els.chapterSub.appendChild(zh);
    }

    document.title = `${d.name} · Demon's Diary`;
  }

  function updateTopbar(entry) {
    if (!entry) {
      els.topbarEyebrow.textContent = "Demon's Diary";
      els.topbarName.textContent = "魔天记";
      return;
    }
    const d = entry.display;
    els.topbarEyebrow.textContent = d.eyebrow || "Demon's Diary";
    els.topbarEyebrow.lang = d.eyebrow ? entry.lang : "en";
    els.topbarName.textContent = d.name;
    els.topbarName.lang = entry.lang || "";

    const list = state.bySource.get(entry.sourceLabel) || [];
    const lastEpisode = list.length ? list[list.length - 1].episode : null;
    els.chapterPosition.textContent =
      entry.episode === 0
        ? "Prologue"
        : entry.episode != null && lastEpisode != null
          ? `Ch. ${entry.episode} / ${lastEpisode}`
          : `${entry.index + 1} / ${list.length}`;
  }

  function showSkeleton(entry) {
    const sk = document.createElement("div");
    sk.className = "skeleton";
    sk.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 9; i++) sk.appendChild(document.createElement("span"));
    const status = document.createElement("p");
    status.className = "sr-only";
    status.setAttribute("role", "status");
    status.textContent = `Loading ${entry.display.name}…`;
    els.chapterBody.replaceChildren(sk, status);
    els.chapterEnd.hidden = true;
  }

  function renderNotice(title, detail, hintHtml, onRetry) {
    const box = document.createElement("div");
    box.className = "notice";
    const t = document.createElement("p");
    t.className = "notice-title";
    t.textContent = title;
    const d = document.createElement("p");
    d.className = "notice-detail";
    d.textContent = detail || "";
    box.append(t, d);
    if (hintHtml) {
      const h = document.createElement("p");
      h.className = "notice-detail";
      h.innerHTML = hintHtml; /* static, trusted string */
      box.appendChild(h);
    }
    if (onRetry) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn";
      b.textContent = "Try again";
      b.addEventListener("click", onRetry);
      box.appendChild(b);
    }
    els.chapterBody.replaceChildren(box);
    els.chapterBody.removeAttribute("lang");
    els.chapterEnd.hidden = true;
  }

  function renderChapterEnd(entry) {
    const list = state.bySource.get(entry.sourceLabel) || [];
    const next = list[entry.index + 1];
    const frag = document.createDocumentFragment();

    const mark = document.createElement("p");
    mark.className = "end-mark";
    mark.textContent = entry.display.eyebrow && entry.lang !== "my" ? `End of ${entry.display.eyebrow}` : "End of chapter";
    frag.appendChild(mark);

    if (next) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "end-next";
      btn.dataset.action = "next";
      const text = document.createElement("span");
      text.className = "end-next-text";
      const kicker = document.createElement("span");
      kicker.className = "end-next-kicker";
      kicker.textContent = next.display.eyebrow && next.lang !== "my" ? `Next · ${next.display.eyebrow}` : "Next chapter";
      const title = document.createElement("span");
      title.className = "end-next-title";
      title.lang = next.lang || "";
      title.textContent = next.display.name;
      text.append(kicker, title);
      btn.append(text, iconEl("arrow-right"));
      frag.appendChild(btn);
    } else {
      const done = document.createElement("p");
      done.className = "end-finished";
      done.textContent = "You’ve reached the end of Demon’s Diary.";
      frag.appendChild(done);
    }

    const links = document.createElement("div");
    links.className = "end-links";
    links.append(linkButton("Contents", "contents"), linkButton("Back to top", "top"));
    frag.appendChild(links);

    els.chapterEnd.replaceChildren(frag);
    els.chapterEnd.hidden = false;
  }

  function linkButton(label, action) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "link-btn";
    b.dataset.action = action;
    b.textContent = label;
    return b;
  }

  function handleEndCardClick(e) {
    const btn = e.target instanceof Element ? e.target.closest("button[data-action]") : null;
    if (!btn) return;
    const action = btn.dataset.action;
    if (action === "next") goSibling(1);
    else if (action === "contents") openLibrary();
    else if (action === "top") {
      smoothScrollTo(0);
      setChromeVisible(true);
    }
  }

  function playEnterAnimation() {
    if (MQ_REDUCED.matches) return;
    els.chapter.classList.remove("is-entering");
    void els.chapter.offsetWidth;
    els.chapter.classList.add("is-entering");
    els.chapter.addEventListener("animationend", () => els.chapter.classList.remove("is-entering"), {
      once: true,
    });
  }

  /* Markdown → sanitized DOM fragment */
  function renderMarkdown(markdown, chapterPath) {
    /* Chapter files open with a YAML frontmatter block (source provenance); never show it. */
    markdown = markdown.replace(/^\uFEFF?---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/, "");
    let html;
    try {
      html =
        window.marked && typeof window.marked.parse === "function"
          ? window.marked.parse(markdown, { mangle: false, headerIds: false })
          : `<pre>${escapeHtml(markdown)}</pre>`;
    } catch (_) {
      html = `<pre>${escapeHtml(markdown)}</pre>`;
    }
    if (window.DOMPurify && typeof window.DOMPurify.sanitize === "function") {
      html = window.DOMPurify.sanitize(html);
    }

    const tpl = document.createElement("template");
    tpl.innerHTML = html;
    const root = tpl.content;

    /* The chapter header is rendered separately; drop the duplicate H1. */
    const first = root.firstElementChild;
    if (first && first.tagName === "H1") first.remove();

    /* Scene breaks written as ※※※, * * *, ~~~ etc. become one ornament. */
    for (const p of root.querySelectorAll("p")) {
      const text = p.textContent.trim();
      if (text.length > 80 || !/^[※*＊·•◇◆~\-–—_\s]+$/.test(text)) continue;
      if ((text.match(/[※*＊·•◇◆~\-–—_]/g) || []).length < 3) continue;
      const hr = document.createElement("hr");
      hr.className = "scene-break";
      p.replaceWith(hr);
    }
    for (const hr of root.querySelectorAll("hr")) hr.setAttribute("aria-hidden", "true");

    rewriteChapterLinks(root, chapterPath);
    return root;
  }

  function rewriteChapterLinks(root, chapterPath) {
    const targets = [
      ["a[href]", "href"],
      ["img[src]", "src"],
      ["source[src]", "src"],
      ["video[src]", "src"],
      ["audio[src]", "src"],
    ];
    for (const [selector, attribute] of targets) {
      for (const el of root.querySelectorAll(selector)) {
        const resolved = resolveRelativeAssetUrl(chapterPath, el.getAttribute(attribute));
        if (!resolved) continue;
        el.setAttribute(attribute, resolved.href);
        if (el.tagName === "A" && resolved.chapterId) el.dataset.chapterId = resolved.chapterId;
      }
    }
    for (const a of root.querySelectorAll("a[href]")) {
      const href = a.getAttribute("href") || "";
      if (/^https?:\/\//i.test(href) && !a.dataset.chapterId) {
        a.setAttribute("target", "_blank");
        a.setAttribute("rel", "noopener noreferrer");
      }
    }
    for (const img of root.querySelectorAll("img")) {
      img.loading = "lazy";
      img.decoding = "async";
    }
  }

  function resolveRelativeAssetUrl(chapterPath, rawValue) {
    if (typeof rawValue !== "string") return null;
    const value = rawValue.trim();
    if (!value || value.startsWith("#") || value.startsWith("/")) return null;
    if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(value)) return null;
    const resolved = resolveRelativePath(chapterPath, value);
    if (!resolved || !resolved.path) return null;
    const href = `${toReaderPath(resolved.path)}${resolved.suffix}`;
    const chapterId = /\.md$/i.test(resolved.path) && state.byId.has(resolved.path) ? resolved.path : null;
    return { href, chapterId };
  }

  function resolveRelativePath(baseFilePath, relativePath) {
    try {
      const parts = baseFilePath.split("/");
      parts.pop();
      const baseDir = parts.join("/");
      const baseUrl = new URL(`https://reader.local/${baseDir ? `${baseDir}/` : ""}`);
      const resUrl = new URL(relativePath, baseUrl);
      const normPath = resUrl.pathname
        .replace(/^\/+/, "")
        .split("/")
        .map((s) => {
          try {
            return decodeURIComponent(s);
          } catch (_) {
            return s;
          }
        })
        .join("/");
      return { path: normPath, suffix: `${resUrl.search}${resUrl.hash}` };
    } catch (_) {
      return null;
    }
  }

  function handleContentLinkClick(e) {
    const anchor = e.target instanceof Element ? e.target.closest("a[data-chapter-id]") : null;
    if (!anchor || e.defaultPrevented || e.button !== 0) return;
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    openChapter(anchor.dataset.chapterId);
  }

  /* ═════════════════════════════════════════════════════════════
     SCROLL, PROGRESS & IMMERSIVE CHROME
  ═════════════════════════════════════════════════════════════ */
  function getScrollY() {
    return window.scrollY || document.documentElement.scrollTop || 0;
  }

  function maxScroll() {
    return Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
  }

  function currentRatio() {
    const max = maxScroll();
    return max > 0 ? clamp(getScrollY() / max, 0, 1) : 0;
  }

  function scrollToY(y) {
    state.ignoreChromeScrollUntil = performance.now() + 250;
    window.scrollTo(0, Math.max(0, y));
  }

  function smoothScrollTo(y) {
    state.ignoreChromeScrollUntil = performance.now() + 900;
    try {
      window.scrollTo({ top: y, behavior: MQ_REDUCED.matches ? "auto" : "smooth" });
    } catch (_) {
      window.scrollTo(0, y);
    }
  }

  function onScroll() {
    if (state.scrollRaf !== null) return;
    state.scrollRaf = requestAnimationFrame(() => {
      state.scrollRaf = null;
      const y = getScrollY();
      const max = maxScroll();
      const ratio = max > 0 ? clamp(y / max, 0, 1) : 0;
      /* While a sheet is open the reader can't scroll; any movement (e.g. iOS
         panning for the search keyboard) isn't reading progress. */
      if (state.currentId && !state.loading && state.positionReady && !isSheetOpen()) {
        setChapterProgress(state.currentId, y, ratio);
        scheduleProgressSave();
      }
      updateProgressUI(ratio);
      updateChromeOnScroll(y, max);
    });
  }

  function onResize() {
    const width = window.innerWidth;
    if (width === state.lastWidth) return;
    state.lastWidth = width;
    /* Re-flowed text: keep the reader at the same relative place. */
    if (!state.currentId || state.loading) return;
    const ratio = getChapterProgress(state.currentId).ratio;
    requestAnimationFrame(() => scrollToY(ratio * maxScroll()));
  }

  function updateProgressUI(ratio) {
    const r = clamp(ratio, 0, 1);
    els.progressLineFill.style.transform = `scaleX(${r})`;
    if (!state.scrubbing) els.scrubber.value = String(Math.round(r * 1000));
    els.scrubber.style.setProperty("--fill", `${r * 100}%`);
    const pct = Math.round(r * 100);
    if (pct !== state.lastPct) {
      state.lastPct = pct;
      els.chapterPercent.textContent = `${pct}%`;
      els.scrubber.setAttribute("aria-valuetext", `${pct}% of chapter`);
    }
  }

  function onScrub() {
    state.scrubbing = true;
    const r = clamp(Number(els.scrubber.value) / 1000, 0, 1);
    els.scrubber.style.setProperty("--fill", `${r * 100}%`);
    state.userScrolled = true;
    scrollToY(r * maxScroll());
    setChromeVisible(true);
  }

  function updateChromeOnScroll(y, max) {
    const prev = state.lastY;
    state.lastY = y;
    if (!MQ_AUTOHIDE.matches || isSheetOpen() || state.scrubbing) return;

    if (state.auto.active) {
      if (state.chromeVisible) setChromeVisible(false);
      return;
    }
    if (y < 48 || max - y < 120) {
      if (!state.chromeVisible) setChromeVisible(true);
      state.scrollAcc = 0;
      return;
    }
    if (performance.now() < state.ignoreChromeScrollUntil) return;

    const delta = y - prev;
    if (!delta) return;
    if (Math.sign(delta) !== Math.sign(state.scrollAcc)) state.scrollAcc = 0;
    state.scrollAcc += delta;
    if (state.scrollAcc > 28 && state.chromeVisible) setChromeVisible(false);
    else if (state.scrollAcc < -64 && !state.chromeVisible) setChromeVisible(true);
  }

  function setChromeVisible(visible) {
    state.chromeVisible = Boolean(visible);
    state.scrollAcc = 0;
    document.body.classList.toggle("chrome-hidden", !state.chromeVisible);
  }

  function handleReaderTap(e) {
    if (!MQ_AUTOHIDE.matches) return;
    if (performance.now() < state.ignoreTapUntil) return;
    if (!(e.target instanceof Element)) return;
    if (e.target.closest("a, button, input, textarea, select, label, summary, [role='button']")) return;
    const selection = window.getSelection ? String(window.getSelection() || "").trim() : "";
    if (selection) return;
    setChromeVisible(!state.chromeVisible);
  }

  function bindSwipeNavigation() {
    const target = els.reader;
    target.addEventListener(
      "touchstart",
      (e) => {
        if (e.touches.length !== 1 || isSheetOpen()) {
          state.swipe = null;
          return;
        }
        const t = e.touches[0];
        /* Leave screen edges to the browser's own back/forward swipe. */
        if (t.clientX < 28 || t.clientX > window.innerWidth - 28) {
          state.swipe = null;
          return;
        }
        state.swipe = { x: t.clientX, y: t.clientY, t: performance.now() };
      },
      { passive: true },
    );
    target.addEventListener(
      "touchmove",
      (e) => {
        const s = state.swipe;
        if (!s) return;
        const t = e.touches[0];
        if (Math.abs(t.clientY - s.y) > 36) state.swipe = null;
      },
      { passive: true },
    );
    target.addEventListener(
      "touchend",
      (e) => {
        const s = state.swipe;
        state.swipe = null;
        if (!s || !e.changedTouches.length) return;
        const t = e.changedTouches[0];
        const dx = t.clientX - s.x;
        const dy = t.clientY - s.y;
        const zoomed = window.visualViewport && window.visualViewport.scale > 1.01;
        const fast = performance.now() - s.t < 650;
        if (
          !zoomed &&
          fast &&
          Math.abs(dx) > Math.max(90, window.innerWidth * 0.3) &&
          Math.abs(dy) < 36 &&
          Math.abs(dx) > Math.abs(dy) * 3
        ) {
          state.ignoreTapUntil = performance.now() + 450;
          goSibling(dx < 0 ? 1 : -1);
        }
      },
      { passive: true },
    );
    target.addEventListener("touchcancel", () => (state.swipe = null), { passive: true });
  }

  /* Keep the paragraph you're reading in place when text re-flows. */
  function preserveReadingPosition(mutate) {
    const anchor = captureAnchor();
    mutate();
    if (!anchor) return;
    const r = anchor.el.getBoundingClientRect();
    scrollToY(getScrollY() + r.top + anchor.frac * r.height - anchor.offset);
    /* Usually runs with the settings sheet open, where scrolls aren't saved. */
    setChapterProgress(state.currentId, getScrollY(), currentRatio());
    scheduleProgressSave();
  }

  function captureAnchor() {
    if (!state.currentId || state.loading || !state.positionReady) return null;
    const offset = state.chromeVisible ? els.topbar.getBoundingClientRect().bottom + 8 : 8;
    for (const el of els.chapterBody.children) {
      const r = el.getBoundingClientRect();
      if (r.bottom > offset) {
        return { el, offset, frac: r.height ? clamp((offset - r.top) / r.height, 0, 1) : 0 };
      }
    }
    return null;
  }

  /* ═════════════════════════════════════════════════════════════
     PROGRESS STORAGE
     { [id]: { scroll, ratio, percent, done? } } — same shape as before,
     plus a sticky `done` flag so finished chapters stay finished.
  ═════════════════════════════════════════════════════════════ */
  function setChapterProgress(id, scroll, ratio) {
    const r = clamp(Number(ratio) || 0, 0, 1);
    const prev = state.progress[id];
    const wasDone =
      prev && typeof prev === "object" && (prev.done === true || Number(prev.percent) >= DONE_RATIO * 100);
    state.progress[id] = {
      scroll: Math.max(0, Math.round(Number(scroll) || 0)),
      ratio: Math.round(r * 10000) / 10000,
      percent: Math.round(r * 1000) / 10,
      done: Boolean(wasDone || r >= DONE_RATIO),
    };
  }

  function getChapterProgress(id) {
    const raw = state.progress[id];
    if (raw && typeof raw === "object") {
      const percent = clamp(Number(raw.percent) || 0, 0, 100);
      return {
        scroll: Math.max(0, Number(raw.scroll) || 0),
        ratio: clamp(Number(raw.ratio) || percent / 100 || 0, 0, 1),
        percent,
        done: raw.done === true || percent >= DONE_RATIO * 100,
      };
    }
    return { scroll: Math.max(0, Number(raw) || 0), ratio: 0, percent: 0, done: false };
  }

  function getReadStatus(id) {
    const p = getChapterProgress(id);
    if (p.done) return "done";
    if (p.percent > 2) return "reading";
    return "unread";
  }

  function persistProgressNow() {
    if (!state.currentId || state.loading || !state.positionReady || isSheetOpen()) return;
    setChapterProgress(state.currentId, getScrollY(), currentRatio());
  }

  function scheduleProgressSave() {
    if (state.saveTimer) return;
    state.saveTimer = setTimeout(() => {
      state.saveTimer = null;
      setStorageItem(PROGRESS_KEY, JSON.stringify(state.progress));
    }, 400);
  }

  function flushProgressSave() {
    if (state.saveTimer) {
      clearTimeout(state.saveTimer);
      state.saveTimer = null;
    }
    setStorageItem(PROGRESS_KEY, JSON.stringify(state.progress));
  }

  function readProgress() {
    const raw = readJSONWithLegacy(PROGRESS_KEY, LEGACY_PROGRESS_KEY);
    return raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  }

  /* ═════════════════════════════════════════════════════════════
     AUTO-SCROLL
  ═════════════════════════════════════════════════════════════ */
  function toggleAutoScroll() {
    if (state.auto.active) {
      stopAutoScroll();
      setChromeVisible(true);
    } else startAutoScroll();
  }

  function startAutoScroll() {
    if (!state.currentId || state.loading) return;
    const max = maxScroll();
    if (max <= 0 || getScrollY() >= max - 2) {
      showToast("You’re at the end of this chapter.", { duration: 2000 });
      return;
    }
    state.auto.active = true;
    state.auto.lastTs = 0;
    state.auto.top = getScrollY();
    setChromeVisible(false);
    updateAutoScrollUI();
    requestWakeLock();
    state.auto.raf = requestAnimationFrame(stepAutoScroll);
  }

  function stopAutoScroll() {
    if (!state.auto.active && state.auto.raf === null) return;
    state.auto.active = false;
    if (state.auto.raf !== null) cancelAnimationFrame(state.auto.raf);
    state.auto.raf = null;
    releaseWakeLock();
    updateAutoScrollUI();
    /* Desktop has no tap-to-show gesture, so bring the bars straight back. */
    if (!MQ_AUTOHIDE.matches) setChromeVisible(true);
  }

  function stepAutoScroll(ts) {
    if (!state.auto.active) {
      state.auto.raf = null;
      return;
    }
    const max = maxScroll();
    const current = getScrollY();
    if (Math.abs(current - state.auto.top) > 6) state.auto.top = current;
    if (current >= max - 1) {
      stopAutoScroll();
      setChromeVisible(true);
      return;
    }
    const dt = state.auto.lastTs ? Math.min(64, Math.max(0, ts - state.auto.lastTs)) : 16;
    state.auto.lastTs = ts;
    state.auto.top = Math.min(max, state.auto.top + (state.settings.autoScrollSpeed * dt) / 1000);
    window.scrollTo(0, state.auto.top);
    state.auto.raf = requestAnimationFrame(stepAutoScroll);
  }

  function changeSpeed(direction) {
    state.settings.autoScrollSpeed = normalizeSpeed(state.settings.autoScrollSpeed + direction * SPEED_STEP);
    saveSettings();
    updateAutoScrollUI();
  }

  function updateAutoScrollUI() {
    const active = state.auto.active;
    const label = active ? "Pause auto-scroll" : "Start auto-scroll";
    els.autoScrollBtn.setAttribute("aria-pressed", active ? "true" : "false");
    els.autoScrollBtn.setAttribute("aria-label", label);
    els.autoScrollBtn.title = label;
    els.autoScrollBtn.disabled = !state.currentId || state.loading;
    els.autoScrollPill.hidden = !active;

    const speed = state.settings.autoScrollSpeed;
    els.autoSpeedPill.textContent = String(speed);
    els.speedValue.textContent = String(speed);
    els.speedDownBtn.disabled = speed <= SPEED_MIN;
    els.speedUpBtn.disabled = speed >= SPEED_MAX;
    els.autoSlowerBtn.disabled = speed <= SPEED_MIN;
    els.autoFasterBtn.disabled = speed >= SPEED_MAX;
  }

  async function requestWakeLock() {
    if (!("wakeLock" in navigator) || state.auto.wakeLock || state.auto.wakeLockPending) return;
    state.auto.wakeLockPending = true;
    try {
      const lock = await navigator.wakeLock.request("screen");
      /* Auto-scroll may have stopped while the request was pending. */
      if (!state.auto.active) {
        lock.release().catch(() => { });
        return;
      }
      state.auto.wakeLock = lock;
      lock.addEventListener("release", () => {
        if (state.auto.wakeLock === lock) state.auto.wakeLock = null;
      });
    } catch (_) {
      state.auto.wakeLock = null;
    } finally {
      state.auto.wakeLockPending = false;
    }
  }

  function releaseWakeLock() {
    const lock = state.auto.wakeLock;
    state.auto.wakeLock = null;
    if (lock) lock.release().catch(() => { });
  }

  /* ═════════════════════════════════════════════════════════════
     SHEETS (native <dialog> with slide animation)
  ═════════════════════════════════════════════════════════════ */
  function isSheetOpen() {
    return els.libraryDialog.open || els.settingsDialog.open;
  }

  function openSheet(dlg) {
    if (!dlg || dlg.open) return;
    for (const other of [els.libraryDialog, els.settingsDialog]) {
      if (other !== dlg && other.open) closeSheet(other, { instant: true });
    }
    stopAutoScroll();
    const gen = (state.sheetGen.get(dlg) || 0) + 1;
    state.sheetGen.set(dlg, gen);
    state.returnFocus.set(dlg, document.activeElement);
    if (dlg === els.settingsDialog) syncSettingsUI();
    dlg.classList.remove("is-closing");
    try {
      dlg.showModal();
    } catch (_) {
      dlg.setAttribute("open", "");
    }
    const panel = dlg.querySelector(".sheet-panel");
    if (panel) panel.style.removeProperty("transform");
    dlg.scrollTop = 0; /* older engines without overflow:clip may have scrolled to the autofocused button */
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        /* Closed (e.g. Esc) before the first frames: don't mark it open. */
        if (!dlg.open || state.sheetGen.get(dlg) !== gen || dlg.classList.contains("is-closing")) return;
        dlg.scrollTop = 0;
        dlg.classList.add("is-open");
      }),
    );
  }

  function closeSheet(dlg, opts = {}) {
    if (!dlg || !dlg.open || dlg.classList.contains("is-closing")) return;
    const gen = state.sheetGen.get(dlg);
    const panel = dlg.querySelector(".sheet-panel");
    dlg.classList.remove("is-open");
    dlg.classList.add("is-closing");
    if (panel) panel.style.removeProperty("transform");

    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      if (panel) panel.removeEventListener("transitionend", onEnd);
      if (state.sheetGen.get(dlg) !== gen) return; /* reopened meanwhile */
      dlg.classList.remove("is-closing");
      if (typeof dlg.close === "function") dlg.close();
      else dlg.removeAttribute("open");
      const back = state.returnFocus.get(dlg);
      state.returnFocus.delete(dlg);
      if (back && document.contains(back)) focusNoScroll(back);
    };
    const onEnd = (e) => {
      if (e.target === panel) finish();
    };
    const instant =
      opts.instant || MQ_REDUCED.matches || document.documentElement.getAttribute("data-theme") === "eink";
    if (instant || !panel) {
      finish();
      return;
    }
    panel.addEventListener("transitionend", onEnd);
    setTimeout(finish, 420);
  }

  /* Drag the grabber / header down to dismiss (phones). */
  function bindSheetDrag(dlg) {
    const panel = dlg.querySelector(".sheet-panel");
    const handles = dlg.querySelectorAll(".sheet-grabber, .library-head, .settings-head");
    let start = null;
    const isBottomSheet = () => window.matchMedia("(max-width: 899px)").matches;

    handles.forEach((h) => {
      h.addEventListener(
        "touchstart",
        (e) => {
          if (!isBottomSheet() || e.touches.length !== 1) return;
          if (e.target instanceof Element && e.target.closest("button")) return;
          start = { y: e.touches[0].clientY, dy: 0 };
          panel.style.transition = "none";
        },
        { passive: true },
      );
      h.addEventListener(
        "touchmove",
        (e) => {
          if (!start) return;
          start.dy = Math.max(0, e.touches[0].clientY - start.y);
          panel.style.transform = `translateY(${start.dy}px)`;
        },
        { passive: true },
      );
      const end = () => {
        if (!start) return;
        const dy = start.dy;
        start = null;
        panel.style.removeProperty("transition");
        if (dy > 90) closeSheet(dlg);
        else panel.style.removeProperty("transform");
      };
      h.addEventListener("touchend", end, { passive: true });
      h.addEventListener("touchcancel", end, { passive: true });
    });
  }

  /* Rebuilding a group must not drop keyboard or VoiceOver focus. */
  function replaceKeepingFocus(container, content, keyAttr) {
    const active = document.activeElement;
    const key = active && active !== container && container.contains(active) ? active.getAttribute(keyAttr) : null;
    container.replaceChildren(content);
    if (key == null) return;
    const next = [...container.querySelectorAll(`[${keyAttr}]`)].find((el) => el.getAttribute(keyAttr) === key);
    if (next) focusNoScroll(next);
  }

  function focusNoScroll(el) {
    if (!el || typeof el.focus !== "function") return;
    try {
      el.focus({ preventScroll: true });
    } catch (_) {
      el.focus();
    }
  }

  /* ═════════════════════════════════════════════════════════════
     LIBRARY
  ═════════════════════════════════════════════════════════════ */
  function openLibrary(opts = {}) {
    if (!state.entries.length) return;
    const current = state.byId.get(state.currentId);
    state.libraryLanguage = current ? current.sourceLabel : state.sources[0];
    renderLibrary({ scrollToCurrent: true });
    openSheet(els.libraryDialog);
    if (opts.focusSearch) requestAnimationFrame(() => focusNoScroll(els.searchInput));
  }

  function renderLibrary(opts = {}) {
    renderLanguageSegment();
    renderStats();
    renderFilterChips();
    renderChapterList();
    if (opts.scrollToCurrent) {
      requestAnimationFrame(() => {
        const row = els.chapterList.querySelector('[aria-current="true"]');
        const box = els.libraryScroll;
        if (row) box.scrollTop = Math.max(0, row.offsetTop - box.clientHeight / 2 + row.offsetHeight / 2);
        else box.scrollTop = 0;
      });
    }
  }

  function renderLanguageSegment() {
    els.libraryLanguage.hidden = state.sources.length < 2;
    const existing = els.libraryLanguage.querySelectorAll("input");
    if (existing.length === state.sources.length && [...existing].every((el, i) => el.value === state.sources[i])) {
      existing.forEach((el) => (el.checked = el.value === state.libraryLanguage));
      return;
    }
    const frag = document.createDocumentFragment();
    const legend = document.createElement("legend");
    legend.className = "sr-only";
    legend.textContent = "Language";
    frag.appendChild(legend);
    state.sources.forEach((src, i) => {
      const id = `libLang${i}`;
      const input = document.createElement("input");
      input.type = "radio";
      input.name = "libraryLanguage";
      input.id = id;
      input.value = src;
      input.checked = src === state.libraryLanguage;
      const label = document.createElement("label");
      label.htmlFor = id;
      label.textContent = LANG_NAMES[src] || src;
      if (LANG_CODES[src]) label.lang = LANG_CODES[src];
      frag.append(input, label);
    });
    replaceKeepingFocus(els.libraryLanguage, frag, "value");
  }

  function renderStats() {
    const list = state.bySource.get(state.libraryLanguage) || [];
    let done = 0;
    let reading = 0;
    for (const e of list) {
      const s = getReadStatus(e.id);
      if (s === "done") done++;
      else if (s === "reading") reading++;
    }
    els.statRead.textContent = done.toLocaleString();
    els.statTotal.textContent = list.length.toLocaleString();
    els.statReading.textContent = reading ? `${reading.toLocaleString()} in progress` : "";
    els.statBar.style.width = list.length ? `${(done / list.length) * 100}%` : "0";
  }

  function filterEntries(list, filter) {
    if (filter === "reading") return list.filter((e) => getReadStatus(e.id) === "reading");
    if (filter === "bookmarks") return list.filter((e) => state.bookmarks.has(e.id));
    if (filter === "offline") return list.filter((e) => state.offlineChapters.has(e.id));
    return list;
  }

  function renderFilterChips() {
    const list = state.bySource.get(state.libraryLanguage) || [];
    const frag = document.createDocumentFragment();
    for (const f of FILTERS) {
      const count = f.id === "all" ? list.length : filterEntries(list, f.id).length;
      if (f.id === "offline" && !count && !state.offline.supported) continue;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.dataset.filter = f.id;
      btn.setAttribute("aria-pressed", state.settings.filter === f.id ? "true" : "false");
      btn.append(document.createTextNode(f.label));
      if (f.id !== "all") {
        const c = document.createElement("span");
        c.className = "count";
        c.textContent = count.toLocaleString();
        btn.appendChild(c);
      }
      btn.addEventListener("click", () => {
        state.settings.filter = f.id;
        saveSettings();
        for (const chip of els.filterChips.querySelectorAll(".chip")) {
          chip.setAttribute("aria-pressed", chip.dataset.filter === f.id ? "true" : "false");
        }
        renderChapterList();
        els.libraryScroll.scrollTop = 0;
      });
      frag.appendChild(btn);
    }
    replaceKeepingFocus(els.filterChips, frag, "data-filter");
  }

  function normalizeQuery(value) {
    return asciiDigits(String(value || "").trim().toLowerCase());
  }

  /* Myanmar digits (၀–၉) → 0–9, so "အခန်း ၁၂" and "12" both match. */
  function asciiDigits(text) {
    return text.replace(/[၀-၉]/g, (d) => String(d.charCodeAt(0) - 0x1040));
  }

  function renderChapterList() {
    clearTimeout(state.searchTimer);
    const list = state.bySource.get(state.libraryLanguage) || [];
    const query = normalizeQuery(els.searchInput.value);
    let items = filterEntries(list, state.settings.filter);
    if (query) {
      items = /^\d+$/.test(query)
        ? items.filter((e) => e.episode != null && String(e.episode).startsWith(query))
        : items.filter((e) => e.searchText.includes(query));
    }

    const frag = document.createDocumentFragment();
    if (!items.length) {
      const li = document.createElement("li");
      li.className = "list-empty";
      li.textContent = query
        ? "No chapters match your search."
        : state.settings.filter === "bookmarks"
          ? "No bookmarks yet. Tap the bookmark icon while reading to save a chapter."
          : state.settings.filter === "reading"
            ? "Nothing in progress. Chapters you’ve started will appear here."
            : state.settings.filter === "offline"
              ? "Nothing downloaded yet. Use “Offline reading” in settings."
              : "No chapters.";
      frag.appendChild(li);
      replaceKeepingFocus(els.chapterList, frag, "data-id");
      return;
    }

    let lastGroup = null;
    for (const entry of items) {
      if (entry.group !== lastGroup) {
        lastGroup = entry.group;
        const gli = document.createElement("li");
        gli.className = "ch-group";
        gli.setAttribute("aria-hidden", "true");
        gli.textContent = groupLabel(entry.group);
        frag.appendChild(gli);
      }
      frag.appendChild(buildChapterRow(entry));
    }
    replaceKeepingFocus(els.chapterList, frag, "data-id");
  }

  function groupLabel(group) {
    const m = String(group).match(/^(\d+)-(\d+)$/);
    return m ? `Chapters ${Number(m[1])}–${Number(m[2])}` : group || "Chapters";
  }

  function buildChapterRow(entry) {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ch-row";
    btn.dataset.id = entry.id;
    const status = getReadStatus(entry.id);
    if (status === "done") btn.classList.add("is-done");
    if (entry.id === state.currentId) btn.setAttribute("aria-current", "true");

    const num = document.createElement("span");
    num.className = "ch-num";
    num.setAttribute("aria-hidden", "true");
    num.textContent = entry.episode != null ? String(entry.episode) : "·";

    const text = document.createElement("span");
    text.className = "ch-text";
    const title = document.createElement("span");
    title.className = "ch-title";
    title.lang = entry.lang || "";
    title.textContent = entry.display.name;
    const sub = document.createElement("span");
    sub.className = "ch-sub";
    sub.textContent = [entry.display.subEn, entry.display.subZh].filter(Boolean).join(" · ");
    text.append(title, sub);

    const stateBox = document.createElement("span");
    stateBox.className = "ch-state";
    const srBits = [];
    if (state.bookmarks.has(entry.id)) {
      stateBox.appendChild(iconEl("bookmark", "is-bookmark"));
      srBits.push("bookmarked");
    }
    if (state.offlineChapters.has(entry.id)) {
      stateBox.appendChild(iconEl("download"));
      srBits.push("downloaded");
    }
    if (status === "done") {
      stateBox.appendChild(iconEl("check", "is-done"));
      srBits.push("finished");
    } else if (status === "reading") {
      const pct = getChapterProgress(entry.id).percent;
      stateBox.appendChild(progressRing(pct));
      srBits.push(`${Math.round(pct)}% read`);
    }

    const sr = document.createElement("span");
    sr.className = "sr-only";
    const numLabel = entry.display.eyebrow ? `${entry.display.eyebrow}: ` : "";
    sr.textContent = srBits.length ? `, ${srBits.join(", ")}` : "";

    btn.append(num, text, stateBox, sr);
    btn.setAttribute(
      "aria-label",
      `${numLabel}${entry.display.name}${sr.textContent}${entry.id === state.currentId ? ", current chapter" : ""}`,
    );
    li.appendChild(btn);
    return li;
  }

  function progressRing(percent) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "ring");
    svg.setAttribute("viewBox", "0 0 20 20");
    svg.setAttribute("aria-hidden", "true");
    const c = 2 * Math.PI * 8;
    const track = document.createElementNS(ns, "circle");
    track.setAttribute("class", "ring-track");
    track.setAttribute("cx", "10");
    track.setAttribute("cy", "10");
    track.setAttribute("r", "8");
    const fill = document.createElementNS(ns, "circle");
    fill.setAttribute("class", "ring-fill");
    fill.setAttribute("cx", "10");
    fill.setAttribute("cy", "10");
    fill.setAttribute("r", "8");
    fill.setAttribute("stroke-dasharray", `${(c * clamp(percent, 4, 100)) / 100} ${c}`);
    svg.append(track, fill);
    return svg;
  }

  function iconEl(name, extraClass) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", `icon${extraClass ? ` ${extraClass}` : ""}`);
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", `#i-${name}`);
    svg.appendChild(use);
    return svg;
  }

  /* ═════════════════════════════════════════════════════════════
     BOOKMARKS
  ═════════════════════════════════════════════════════════════ */
  function toggleBookmark(id) {
    if (!id || !state.byId.has(id)) return;
    const adding = !state.bookmarks.has(id);
    if (adding) state.bookmarks.add(id);
    else state.bookmarks.delete(id);
    setStorageItem(BOOKMARKS_KEY, JSON.stringify([...state.bookmarks]));
    updateBookmarkUI();
    if (id === state.currentId) {
      els.bookmarkBtn.classList.remove("pop");
      void els.bookmarkBtn.offsetWidth;
      els.bookmarkBtn.classList.add("pop");
    }
    showToast(adding ? "Bookmarked" : "Bookmark removed", { duration: 1400 });
  }

  function updateBookmarkUI() {
    const on = Boolean(state.currentId && state.bookmarks.has(state.currentId));
    els.bookmarkBtn.setAttribute("aria-pressed", on ? "true" : "false");
    const label = on ? "Remove bookmark" : "Bookmark this chapter";
    els.bookmarkBtn.setAttribute("aria-label", label);
    els.bookmarkBtn.title = label;
    els.bookmarkBtn.disabled = !state.currentId;
  }

  function updateNavButtons() {
    const entry = state.byId.get(state.currentId);
    const list = entry ? state.bySource.get(entry.sourceLabel) || [] : [];
    const busy = !entry || state.loading;
    els.prevBtn.disabled = busy || entry.index <= 0;
    els.nextBtn.disabled = busy || entry.index >= list.length - 1;
  }

  /* ═════════════════════════════════════════════════════════════
     SETTINGS
  ═════════════════════════════════════════════════════════════ */
  function loadSettings() {
    let raw = null;
    try {
      const scoped = getStorageItem(SETTINGS_KEY);
      const legacy = scoped === null ? getStorageItem(LEGACY_SETTINGS_KEY) : null;
      raw = JSON.parse(scoped || legacy || "null");
      if (scoped === null && legacy) setStorageItem(SETTINGS_KEY, legacy);
    } catch (_) {
      raw = null;
    }
    return sanitizeSettings(raw);
  }

  function sanitizeSettings(raw) {
    const src = raw && typeof raw === "object" ? raw : {};
    const legacySource = asNonEmpty(src.source);
    let filter = FILTERS.some((f) => f.id === src.filter) ? src.filter : "";
    if (!filter) {
      filter = legacySource === "__bookmarks__" ? "bookmarks" : legacySource === "__offline__" ? "offline" : "all";
    }
    let language = asNonEmpty(src.language);
    if (!language && legacySource && !legacySource.startsWith("__") && legacySource !== "all") {
      language = legacySource;
    }
    /* Settings saved by the previous reader have no fontFamily. Its "eink"
       theme (the old default) shared the "light" colours, not the new stark,
       animation-free E-Ink, so carry it over as Paper. */
    const legacyShape = !("fontFamily" in src);
    const theme = legacyShape && src.theme === "eink" ? "light" : src.theme;
    return {
      theme: normalizeTheme(theme),
      fontSize: normalizeFontSize(src.fontSize),
      lineHeight: nearestLineHeight(num(src.lineHeight, defaultSettings.lineHeight)),
      width: clamp(num(src.width, defaultSettings.width), WIDTH_MIN, WIDTH_MAX),
      autoScrollSpeed: normalizeSpeed(src.autoScrollSpeed),
      fontFamily: src.fontFamily === "sans" ? "sans" : "serif",
      justify: src.justify === true,
      language,
      filter,
    };
  }

  function saveSettings() {
    state.settings = sanitizeSettings(state.settings);
    setStorageItem(SETTINGS_KEY, JSON.stringify(state.settings));
  }

  /* Snap to an offered option so one line-spacing button is always selected. */
  function nearestLineHeight(value) {
    let best = LINE_HEIGHTS[0];
    for (const lh of LINE_HEIGHTS) if (Math.abs(lh - value) < Math.abs(best - value)) best = lh;
    return best;
  }

  function normalizeTheme(value) {
    const v = LEGACY_THEMES[value] || value;
    return THEMES.includes(v) ? v : defaultSettings.theme;
  }

  function normalizeFontSize(value) {
    const n = num(value, defaultSettings.fontSize);
    let best = FONT_SIZES[0];
    for (const size of FONT_SIZES) if (Math.abs(size - n) < Math.abs(best - n)) best = size;
    return best;
  }

  function normalizeSpeed(value) {
    const n = num(value, defaultSettings.autoScrollSpeed);
    return clamp(Math.round(n / SPEED_STEP) * SPEED_STEP, SPEED_MIN, SPEED_MAX);
  }

  function resolveTheme() {
    const t = state.settings.theme;
    if (t === "system") return MQ_DARK.matches ? "dark" : "light";
    return t;
  }

  function applyTheme() {
    const resolved = resolveTheme();
    document.documentElement.setAttribute("data-theme", resolved);
    if (els.themeColorMeta) els.themeColorMeta.content = THEME_BG[resolved] || THEME_BG.light;
    const radio = els.themeSwatches.querySelector(`input[value="${state.settings.theme}"]`);
    if (radio) radio.checked = true;
  }

  function stepFontSize(direction) {
    const i = FONT_SIZES.indexOf(state.settings.fontSize);
    const next = FONT_SIZES[clamp(i + direction, 0, FONT_SIZES.length - 1)];
    if (next !== state.settings.fontSize) updateTypography({ fontSize: next });
  }

  function updateTypography(patch) {
    preserveReadingPosition(() => {
      Object.assign(state.settings, patch);
      saveSettings();
      applyTypography();
    });
    syncSettingsUI();
  }

  function applyTypography() {
    const s = state.settings;
    const root = document.documentElement;
    root.style.setProperty("--reader-font-size", `${s.fontSize}px`);
    root.style.setProperty("--reader-line-height", String(s.lineHeight));
    root.style.setProperty("--reader-width", `${s.width}px`);
    root.style.setProperty("--reader-align", s.justify ? "justify" : "left");
    root.style.setProperty("--reader-hyphens", s.justify ? "auto" : "manual");
    root.setAttribute("data-font", s.fontFamily);
  }

  function syncSettingsUI() {
    const s = state.settings;
    const theme = els.themeSwatches.querySelector(`input[value="${s.theme}"]`);
    if (theme) theme.checked = true;

    els.fontSizeValue.textContent = String(s.fontSize);
    els.fontSmallerBtn.disabled = s.fontSize <= FONT_SIZES[0];
    els.fontLargerBtn.disabled = s.fontSize >= FONT_SIZES[FONT_SIZES.length - 1];

    const ff = document.querySelector(`input[name="fontFamily"][value="${s.fontFamily}"]`);
    if (ff) ff.checked = true;

    let nearest = LINE_HEIGHTS[0];
    for (const lh of LINE_HEIGHTS) if (Math.abs(lh - s.lineHeight) < Math.abs(nearest - s.lineHeight)) nearest = lh;
    const lhInput = document.querySelector(`input[name="lineHeight"][value="${nearest}"]`);
    if (lhInput) lhInput.checked = true;

    els.justifyToggle.checked = s.justify;
    els.widthRange.value = String(s.width);
    els.widthValue.textContent = `${s.width}px`;
    els.widthRange.style.setProperty("--fill", `${((s.width - WIDTH_MIN) / (WIDTH_MAX - WIDTH_MIN)) * 100}%`);

    renderChapterLanguageOptions();
    updateAutoScrollUI();
    updateOfflineUI();
    updateInstallUI();
  }

  function renderChapterLanguageOptions() {
    const entry = state.byId.get(state.currentId);
    if (!entry || state.sources.length < 2) {
      els.languageSetting.hidden = true;
      return;
    }
    els.languageSetting.hidden = false;
    const frag = document.createDocumentFragment();
    state.sources.forEach((src, i) => {
      const id = `chLang${i}`;
      const input = document.createElement("input");
      input.type = "radio";
      input.name = "chapterLanguage";
      input.id = id;
      input.value = src;
      input.checked = src === entry.sourceLabel;
      input.disabled = src !== entry.sourceLabel && !findCounterpart(entry, src);
      const label = document.createElement("label");
      label.htmlFor = id;
      label.textContent = LANG_NAMES[src] || src;
      if (LANG_CODES[src]) label.lang = LANG_CODES[src];
      frag.append(input, label);
    });
    replaceKeepingFocus(els.chapterLanguage, frag, "value");
  }

  /* ═════════════════════════════════════════════════════════════
     OFFLINE (service worker)
  ═════════════════════════════════════════════════════════════ */
  function initOfflineMode() {
    const o = state.offline;
    o.supported =
      "serviceWorker" in navigator &&
      (window.isSecureContext || ["localhost", "127.0.0.1"].includes(window.location.hostname));
    updateOfflineUI();
    if (!o.supported) return;

    clearReloadFlag();
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (hasReloadFlag()) return;
      setReloadFlag();
      persistProgressNow();
      flushProgressSave();
      window.location.reload();
    });
    navigator.serviceWorker.addEventListener("message", handleServiceWorkerMessage);
    navigator.serviceWorker
      .register(OFFLINE_SW_URL, { updateViaCache: "none" })
      .then((reg) => {
        o.reg = reg;
        if (reg.waiting) reg.waiting.postMessage({ type: "SKIP_WAITING" });
        reg.update().catch(() => { });
        reg.addEventListener("updatefound", () => {
          const installing = reg.installing;
          if (!installing) return;
          installing.addEventListener("statechange", () => {
            if (installing.state === "installed" && reg.waiting) reg.waiting.postMessage({ type: "SKIP_WAITING" });
          });
        });
        updateOfflineUI();
      })
      .catch((err) => {
        o.error = String((err && err.message) || err);
        updateOfflineUI();
      });
  }

  function hasReloadFlag() {
    try {
      return sessionStorage.getItem(SW_RELOAD_KEY) === "1";
    } catch (_) {
      return false;
    }
  }
  function setReloadFlag() {
    try {
      sessionStorage.setItem(SW_RELOAD_KEY, "1");
    } catch (_) { }
  }
  function clearReloadFlag() {
    try {
      sessionStorage.removeItem(SW_RELOAD_KEY);
    } catch (_) { }
  }

  function getOfflineTargets() {
    const entry = state.byId.get(state.currentId);
    const list = entry ? state.bySource.get(entry.sourceLabel) || [] : state.entries;
    const start = entry ? entry.index : 0;
    return list.slice(start, start + OFFLINE_WINDOW);
  }

  async function startOfflineDownload() {
    const o = state.offline;
    if (!o.supported || o.caching) return;
    const targets = getOfflineTargets();
    if (!targets.length) {
      o.error = "No chapters indexed yet.";
      updateOfflineUI();
      return;
    }
    const urls = new Set(OFFLINE_SHELL_URLS);
    for (const e of targets) urls.add(toReaderPath(e.path));

    o.caching = true;
    o.ready = false;
    o.error = "";
    o.done = 0;
    o.total = urls.size;
    o.targetIds = targets.map((e) => e.id);
    o.targetCount = targets.length;
    showToast(`Downloading ${targets.length} chapters…`, { progress: 0 });
    updateOfflineUI();

    try {
      const reg = o.reg || (await navigator.serviceWorker.ready);
      o.reg = reg;
      const worker = reg.active || reg.waiting || reg.installing;
      if (!worker) throw new Error("Offline support is still starting. Reload and try again.");
      worker.postMessage({ type: "CACHE_URLS", urls: [...urls] });
    } catch (err) {
      o.caching = false;
      o.error = String((err && err.message) || err);
      hideToast();
      updateOfflineUI();
    }
  }

  function handleServiceWorkerMessage(e) {
    const data = e && e.data && typeof e.data === "object" ? e.data : null;
    if (!data || typeof data.type !== "string") return;
    const o = state.offline;

    if (data.type === "OFFLINE_PROGRESS") {
      o.caching = true;
      o.done = Math.max(0, Number(data.done) || 0);
      o.total = Math.max(0, Number(data.total) || 0);
      const pct = o.total ? Math.round((o.done / o.total) * 100) : 0;
      showToast(`Downloading ${o.targetCount} chapters…`, {
        progress: pct,
        detail: `${o.done} of ${o.total} files · ${pct}%`,
      });
      updateOfflineUI();
      return;
    }

    if (data.type === "OFFLINE_COMPLETE") {
      o.caching = false;
      const failed = Math.max(0, Number(data.failed) || 0);
      const cachedUrls = Array.isArray(data.cachedUrls) ? new Set(data.cachedUrls) : null;
      const cachedIds = o.targetIds.filter((id) => {
        const entry = state.byId.get(id);
        if (!entry) return false;
        return cachedUrls ? cachedUrls.has(toAbsoluteUrl(toReaderPath(entry.path))) : failed === 0;
      });
      for (const id of cachedIds) state.offlineChapters.add(id);
      setStorageItem(OFFLINE_CHAPTERS_KEY, JSON.stringify([...state.offlineChapters]));
      o.ready = cachedIds.length > 0;
      const complete = cachedIds.length === o.targetIds.length && failed === 0;
      o.error = complete ? "" : `Saved ${cachedIds.length} of ${o.targetIds.length} chapters. ${failed} files failed.`;
      showToast(complete ? "Ready for offline reading" : "Download finished with errors", {
        progress: complete ? 100 : null,
        detail: complete ? `${cachedIds.length} chapters saved on this device` : o.error,
        duration: 3200,
      });
      updateOfflineUI();
      if (els.libraryDialog.open) renderLibrary();
      return;
    }

    if (data.type === "OFFLINE_ERROR") {
      o.caching = false;
      o.ready = false;
      o.error = asNonEmpty(data.message) || "Offline download failed.";
      hideToast();
      updateOfflineUI();
    }
  }

  /* The saved list can outlive the cache (an older release deleted it on
     update, or the browser evicted storage). Keep only chapters really stored. */
  async function verifyOfflineChapters() {
    if (!state.offlineChapters.size || typeof caches === "undefined" || !caches.match) return;
    const ids = [...state.offlineChapters];
    let present;
    try {
      present = await Promise.all(
        ids.map((id) => {
          const entry = state.byId.get(id);
          if (!entry) return false;
          return caches.match(toAbsoluteUrl(toReaderPath(entry.path)), { ignoreVary: true }).then(Boolean);
        }),
      );
    } catch (_) {
      return;
    }
    /* A download finished meanwhile; its result is authoritative. */
    if (state.offline.caching || state.offline.ready) return;
    const missing = ids.filter((_, i) => !present[i]);
    if (!missing.length) return;
    for (const id of missing) state.offlineChapters.delete(id);
    setStorageItem(OFFLINE_CHAPTERS_KEY, JSON.stringify([...state.offlineChapters]));
    updateOfflineUI();
    if (els.libraryDialog.open) renderLibrary();
  }

  function updateOfflineUI() {
    const o = state.offline;
    const btn = els.offlineBtn;
    const status = els.offlineStatus;
    const label = els.offlineBtnLabel;
    const savedCount = state.offlineChapters.size;

    if (!o.supported) {
      btn.disabled = true;
      label.textContent = "Unavailable";
      status.textContent = "Offline reading needs HTTPS.";
      return;
    }
    if (o.caching) {
      btn.disabled = true;
      label.textContent = "Saving…";
      status.textContent = o.total ? `${o.done} of ${o.total} files` : "Preparing…";
      return;
    }
    btn.disabled = !state.entries.length;
    if (o.error) {
      label.textContent = "Retry";
      status.textContent = o.error;
      return;
    }
    label.textContent = "Download";
    const offlineNow = navigator.onLine ? "" : " You’re offline right now.";
    status.textContent = savedCount
      ? `${savedCount.toLocaleString()} chapters saved. Download the next ${OFFLINE_WINDOW} from here.${offlineNow}`
      : `Save this chapter and the next ${OFFLINE_WINDOW - 1} to read without a connection.${offlineNow}`;
  }

  /* ═════════════════════════════════════════════════════════════
     INSTALL (Add to Home Screen)
  ═════════════════════════════════════════════════════════════ */
  function isIOS() {
    return (
      /iPad|iPhone|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
    );
  }

  function isStandalone() {
    return window.navigator.standalone === true || window.matchMedia("(display-mode: standalone)").matches;
  }

  function updateInstallUI() {
    if (isStandalone()) {
      els.installCard.hidden = true;
      return;
    }
    if (state.deferredInstall) {
      els.installCard.hidden = false;
      els.installBtn.hidden = false;
      els.installNote.textContent = "Open it like an app — full screen, even offline.";
      return;
    }
    if (isIOS()) {
      els.installCard.hidden = false;
      els.installBtn.hidden = true;
      els.installNote.textContent = "Tap the Share button in Safari or Chrome, then choose “Add to Home Screen”.";
      return;
    }
    els.installCard.hidden = true;
  }

  async function promptInstall() {
    const prompt = state.deferredInstall;
    if (!prompt) return;
    prompt.prompt();
    try {
      await prompt.userChoice;
    } catch (_) { }
    state.deferredInstall = null;
    updateInstallUI();
  }

  /* ═════════════════════════════════════════════════════════════
     TOAST
  ═════════════════════════════════════════════════════════════ */
  function showToast(label, opts = {}) {
    clearTimeout(state.toastTimer);
    els.toastLabel.textContent = label || "";
    els.toastDetail.textContent = opts.detail || "";
    const hasProgress = typeof opts.progress === "number";
    els.toastBarWrap.hidden = !hasProgress;
    if (hasProgress) els.toastBar.style.width = `${clamp(opts.progress, 0, 100)}%`;
    els.toast.hidden = false;
    if (opts.duration) state.toastTimer = setTimeout(hideToast, opts.duration);
  }

  function hideToast() {
    clearTimeout(state.toastTimer);
    els.toast.hidden = true;
  }

  /* ═════════════════════════════════════════════════════════════
     URL / PATH HELPERS
  ═════════════════════════════════════════════════════════════ */
  function idFromHash() {
    const raw = window.location.hash.replace(/^#\/?/, "");
    if (!raw) return null;
    try {
      return decodeURIComponent(raw);
    } catch (_) {
      return raw;
    }
  }

  function updateUrl(entry) {
    try {
      const hash = `#${encodeURI(entry.id)}`;
      if (window.location.hash !== hash) history.replaceState(null, "", hash);
    } catch (_) { }
  }

  function toReaderPath(rootRelativePath) {
    return `../${rootRelativePath
      .split("/")
      .map((seg) => encodeURIComponent(seg))
      .join("/")}`;
  }

  function toAbsoluteUrl(url) {
    try {
      return new URL(url, window.location.href).href;
    } catch (_) {
      return url;
    }
  }

  async function readCachedMarkdown(url) {
    if (typeof caches === "undefined" || !caches.match) return null;
    try {
      const match = await caches.match(url, { ignoreVary: true });
      if (match && match.ok) return await match.text();
    } catch (_) { }
    return null;
  }

  /* ═════════════════════════════════════════════════════════════
     STORAGE & UTILITIES
  ═════════════════════════════════════════════════════════════ */
  function getStorageItem(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (_) {
      return null;
    }
  }

  function setStorageItem(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (_) { }
  }

  function readJSONWithLegacy(key, legacyKey) {
    try {
      const scoped = getStorageItem(key);
      if (scoped !== null) return JSON.parse(scoped);
      const legacy = legacyKey ? getStorageItem(legacyKey) : null;
      if (legacy !== null) {
        setStorageItem(key, legacy);
        return JSON.parse(legacy);
      }
    } catch (_) { }
    return null;
  }

  function loadIdSet(key) {
    try {
      const arr = JSON.parse(getStorageItem(key) || "[]");
      return new Set(Array.isArray(arr) ? arr.filter((v) => typeof v === "string") : []);
    } catch (_) {
      return new Set();
    }
  }

  function num(value, fallback) {
    const n = Number(value);
    return value === null || value === undefined || value === "" || !Number.isFinite(n) ? fallback : n;
  }

  function clamp(value, min, max) {
    if (!Number.isFinite(value)) return min;
    return Math.min(Math.max(value, min), max);
  }

  function asNonEmpty(v) {
    return typeof v === "string" ? v.trim() : "";
  }

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function addMediaListener(query, listener) {
    if (typeof query.addEventListener === "function") query.addEventListener("change", listener);
    else if (typeof query.addListener === "function") query.addListener(listener);
  }
})();
