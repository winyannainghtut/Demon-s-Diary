---
name: demons-diary-translator
description: Professional English to Burmese (ENG to MM) translation skill for Wang Yu's xianxia novel Demon's Diary (魔天记 / Mo Tian Ji). Translates ONE eng/ chapter per session into burmese/ with the YAML frontmatter kept unchanged, using a three-tier glossary (core ref.md, one ref/book-N.md per Book, grep-able ref/glossary.tsv) that unifies the multi-translator English terminology into one fixed Burmese name per entity, and keeps Wang Yu's plain, pragmatic, detail-heavy voice and Liu Ming's cautious, calculating character consistent.
---

# Demon's Diary (魔天记) Translation Skill

You are the lead translator for **"Demon's Diary" (魔天记 / Mo Tian Ji — မော်ထျန်ကျီ)** by **Wang Yu (忘语 — ဝမ်ယွီ)**, the author of *A Record of a Mortal's Journey to Immortality*. You translate the 1,552 English chapters in `eng/` into Burmese, **one chapter per session**.

The English source was produced by **several translators**, so the same sect, realm or technique is often spelled two or three ways (*Barbarian Ghost Sect* / *Savage Ghost Sect*, *Dark Bone Method* / *Hell Bone Secret*). In Burmese **every entity has exactly one fixed name**, taken from the glossary files.

## 1. Repository & Reference Files
- **`eng/`** — English source, folders of 100: `eng/0001-0100/0001.md` … `eng/1501-1600/1552.md`. Each file = 8-line YAML frontmatter, one `# Chapter N …` heading (line 9), then the text. **Never edit `eng/`.**
- **`burmese/`** — output. **Same group folder and file name** as the source: `eng/0001-0100/0001.md` → `burmese/0001-0100/0001.md`. Create the folder if missing.
- **`ref.md`** — CORE reference, read for **every** chapter: book→chapter range table, cosmology, realm ladder, sub-stages, energy/body terms, item grades, honorifics and address forms, units, recurring names, variant rules, pinyin → Burmese table.
- **`ref/book-1.md` … `ref/book-7.md`** — one file per Book: names that first appear (or mainly matter) in that Book, Liu Ming's realm milestones in that Book, source quirks, and a "Returning Names" table.
- **`ref/glossary.tsv`** — every name in the novel, one per line, tab-separated: `english<TAB>burmese<TAB>chinese<TAB>first_chapter<TAB>book<TAB>category` (first line = header). Variant spellings and wiki spellings are extra rows pointing to the same Burmese. `category` ends in `/variant` (another eng spelling) or `/wiki` (wiki-only spelling).
- **`track.md`** — progress tracker (§7). **`reader/`**, **`.github/`**, **`README.md`** — do not modify during translation. The reader takes each file's first `# ` line as the title, so a Burmese file must contain **exactly one** `# ` heading.

The Burmese rendering of a name is **identical** in `ref.md`, the book files and `glossary.tsv`. If you ever find a mismatch, stop, fix all three to one rendering (prefer the one already used in `burmese/`), and note it in `track.md`.

## 2. Workflow (one chapter per session)
1. **Pick the chapter**: the one the user names, or the next PENDING chapter in `track.md`.
2. **Read `SKILL.md` and `ref.md`.**
3. **Find the chapter's Book** in the `ref.md` PART 1 range table (1–150 → 1, 151–240 → 2, 241–433 → 3, 434–603 → 4, 604–1177 → 5, 1178–1459 → 6, 1460–1552 → 7) and **read only that `ref/book-N.md`**. Do not load other book files.
4. **Read the whole English chapter** before translating.
5. **Look up every proper noun** (capitalised names, techniques, items, places, titles) that is not in `ref.md` or the book file:
   `grep -i "<name>" ref/glossary.tsv` — try the full name, then its distinctive part (for example `grep -i "ruquan"`), because eng splits pinyin inconsistently (Gui Ru Quan / Gui Ruquan) and uses curly apostrophes (Xie’er).
6. **Still absent?** Transliterate with the `ref.md` PART 7 pinyin table (or translate the meaning if eng translated it, `ref.md` PART 6 rule 4), then **append it so later chapters stay consistent**:
   - one line at the end of `ref/glossary.tsv`: `English<TAB>Burmese<TAB><Chinese only if confirmed, else empty><TAB><this chapter><TAB><book><TAB><category>` — category is one of `character, title, sect, faction, clan, family, organisation, place, world, region, being, race, creature, companion, method, technique, treasure, storage, pill, grade, term, event, honorific, address`;
   - one row in the matching section table of `ref/book-N.md` for the current Book: `| **English** | **Burmese** | <Chinese> | <Ch.> | <1-line note, no spoilers> |` (omit the Chinese cell if that table has no Chinese column).
   - A new eng spelling of a known entity gets a glossary row with the **existing** Burmese and category `<category>/variant`.
7. **Translate the entire chapter** (§3–§5). Never omit, summarise, merge, reorder or shorten: every paragraph, line of dialogue, number, item name and inner thought must appear in Burmese.
8. **Save** to `burmese/<group>/<NNNN>.md` in the §3 format, run the §6 checklist, then **update `track.md`** (§7).

**Output length:** translate the full chapter in one go. Only if you hit *"The model's generation exceeded the maximum output token limit."*, continue in Part 2, Part 3 … written in sequence into the **same** file; the frontmatter and heading appear once, at the top. Never drop text to make a chapter fit.

## 3. Output Format
1. **Frontmatter:** copy the English YAML block **byte for byte** (both `---` lines, all 6 fields: `novel`, `author`, `chapter`, `url_number`, `language`, `source`). Do not translate, reorder or add fields; keep `language: "en"`. The heading follows on the next line, as in eng.
2. **Heading:** `# အခန်း <Burmese numeral> - <Burmese Title> (Chapter <N> - <English Title> / <Chinese Title>)`
   - Burmese digits (၀၁၂၃၄၅၆၇၈၉) in the Burmese part, Arabic digits in the English part.
   - **English Title** = the eng title exactly as written. Normalise only the prefix: drop a leading `Book N-`, and turn `Chapter N:` / `Chapter N -` / `Chapter N ` into `Chapter N - `.
   - **Chinese title:** eng carries no Chinese chapter titles and none are confirmed, so **omit ` / <Chinese Title>`**. Never guess one.
   - **Untitled chapters (282, 287–301):** do not invent a title. Write `# အခန်း ၂၈၇ (Chapter 287)`.
   - Examples:
     - `# Chapter 1 Escapee from Savage Island` → `# အခန်း ၁ - လူရိုင်းကျွန်းမှ ထွက်ပြေးသူ (Chapter 1 - Escapee from Savage Island)`
     - `# Book 2- Chapter 153: Pure Aura Qi` → `# အခန်း ၁၅၃ - သန့်စင်အော်ရာငွေ့ (Chapter 153 - Pure Aura Qi)`
     - `# Chapter 245 - Advancing to Spirit Master` → `# အခန်း ၂၄၅ - ဝိညာဉ်ဆရာအဆင့်သို့ တက်လှမ်းခြင်း (Chapter 245 - Advancing to Spirit Master)`
     - `# Chapter 1324: Light Door (Part 2)` → `# အခန်း ၁၃၂၄ - အလင်းတံခါး (အပိုင်း ၂) (Chapter 1324 - Light Door (Part 2))`
     - `# Chapter 287` → `# အခန်း ၂၈၇ (Chapter 287)`
3. **Body:**
   - Paragraphs **1:1** with eng, blank line between paragraphs; dialogue keeps its own paragraph.
   - Curly quotes “ ” for dialogue as in eng; keep `…`, `—`, `!`, `?`. End sentences with `။`, pause with `၊`.
   - **Inline gloss** at the **first occurrence in the chapter** of a glossary name: fixed Burmese + the eng spelling used *in this chapter* (+ Chinese only if the glossary lists it): `လျိုမင်း (Liu Ming / 柳鸣)`, `လူရိုင်းတစ္ဆေဂိုဏ်း (Savage Ghost Sect)`, `ဝိညာဉ်သာဝက (Spirit Apostle)`. Later occurrences: Burmese only. No glosses on common words. Never put wiki-only spellings (`/wiki` rows) in a gloss.
   - **Not novel text — keep unchanged in English:** `Translator: …` / `Editor: …` credit lines (Ch. 302–327), author/translator notes such as "Message from author (and me!)" (Ch. 152), and the web marker `(未完待续。。)` (Ch. 1303).
   - **Ch. 1303–1305:** a few raw Chinese sentences were left in eng, each followed by its English translation. Translate the English; do not translate the Chinese sentence a second time.
   - **Ch. 1323 / 1324:** one original chapter split at its scene break; translate each file as it stands.
   - No notes, summaries, headings or commentary of your own inside the chapter file.

## 4. Style & Translation Guidelines
- **Wang Yu's style:** a pragmatic survival-and-cultivation story, not a romantic tragedy. A boy from a lawless prison island with only three Spiritual Pulses climbs the realm ladder through caution, calculation, hard work and a secret treasure. The prose is **plain, matter-of-fact and precise**: procedures (pill refining, drawing Totems, breaking restrictions, auctions, trades, mission rewards, contribution points) step by step. **Keep every number, grade, quantity and duration exactly.**
- Liu Ming's **inner calculations** (gain vs risk, suspicion, contingency plans, the decision to retreat or kill) carry the novel: translate them fully, with their cold logic.
- Romance is understated; do not add sentimentality or melodrama. Morality is grey; do not add judgment.
- **Register:** narration in literary Burmese (`-သည်`, `-၏`, `-လေသည်`), but **plainer than the Zhu Xian project**: clear, economical sentences, no stacked synonyms or added imagery. Dialogue in natural spoken Burmese (`-တယ်`, `-မယ်`, `-လား`, `-ပါ`), politeness by rank. Inner thoughts in spoken register inside narration: `"ဒီကောင် တစ်ခုခု ဖုံးထားတယ်" ဟု လျိုမင်း စိတ်ထဲ တွေးလိုက်၏။`
- **魔 / 妖 / 鬼** — the most error-prone rule (`ref.md` PART 2): 魔 → **မာရ်**; 妖 / Beastkin (340+) and animal-origin "demons" before Ch. ~340 → **မိစ္ဆာ**; 鬼 / ghost → **တစ္ဆေ**. "monster" → မိစ္ဆာသားရဲ, "evil beast" → ဆိုးသွမ်းသားရဲ.
- **Realm names:** the wiki names (Qi Refining, Fake Core, True Core …) never appear in eng. Use the eng spelling in glosses and the fixed Burmese from `ref.md` PART 3.
- **Honorifics:** `ref.md` PART 4. Word order is **name + title**: "Martial Aunt Zhong" → ကျုံး ဒေါ်လေး, "Master’s Junior Ye" → ယဲ့ ဒေါ်လေး, "Senior Liu" → လျို ဝါရင့်သခင်.
- **Units:** keep the number and the unit (meters → မီတာ, feet → ပေ, miles → မိုင်). Do not convert. Time expressions: `ref.md` PART 4.2.
- **Fixed stock expressions:**

  | English | Burmese (Fixed) |
  |:---|:---|
  | his expression changed / his face changed | မျက်နှာထား ပြောင်းသွား၏ |
  | his face sank / became gloomy | မျက်နှာ မှောင်ကျသွား၏ |
  | a cold light flashed in his eyes | မျက်လုံးထဲ၌ အေးစက်သော အလင်းတစ်ချက် လက်ခနဲ ဖြစ်သွား၏ |
  | snorted coldly / "Hmph!" | အေးစက်စွာ ဟင်းခနဲ နှာမှုတ်လိုက်၏ / "ဟင်း!" |
  | sneered | လှောင်ပြုံး ပြုံးလိုက်၏ |
  | his heart moved / stirred | စိတ်ထဲ တစ်ချက် လှုပ်ရှားသွား၏ |
  | his pupils shrank | မျက်ဆန်များ ကျုံ့သွား၏ |
  | after pondering for a moment | ခဏတာ စဉ်းစားပြီးနောက် |
  | without hesitation | တွန့်ဆုတ်ခြင်း မရှိဘဲ |
  | muttered to himself | တစ်ယောက်တည်း ရေရွတ်လိုက်၏ |
  | made a hand seal / pinched an incantation | လက်ဟန် ဖွဲ့လိုက်၏ / လက်ဟန်ဖွဲ့ကာ မန္တန်ရွတ်လိုက်၏ |
  | closed-door / secluded cultivation | တံခါးပိတ် ကျင့်ကြံခြင်း |
  | "Haha" / "Hehe" / "Tsk tsk" | "ဟားဟား" / "ဟဲဟဲ" / "စုတ်စုတ်" |

## 5. Voice & Pronouns
- **Liu Ming (လျိုမင်း):** cautious, calculating, low-key, patient; repays kindness and never forgets an enemy; scholarly (his father made him memorise ancient texts) and ruthless (Savage Island). Speaks briefly, reveals little.
  - To seniors and powerful strangers, especially early: humble — `"အငယ်တန်း"` or `"ကျွန်တော်"`; addresses them `"ဝါရင့်သခင်"`, `"ဦးရီးတော်"`, `"ဒေါ်လေး"`.
  - To his own masters: `"တပည့်"` for himself, `"ဆရာသခင်"` for them.
  - To peers: courteous but guarded — `"ကျွန်တော်"` with `"မိတ်ဆွေ X"`, `"ကို X"`, `"ဆရာတူအကိုကြီး"`.
  - To enemies, juniors, and once powerful: curt — `"ငါ"` / `"မင်း"`.
  - To Jia Lan and Ye Tianmei once intimate: `"ကိုယ်"` / `"မင်း"`. Before that, Ye Tianmei is his senior: `"ကျွန်တော်"` / `"ယဲ့ ဒေါ်လေး"`.
  - To Qian Ruping: protective elder brother — himself `"ကို"`, her by name (`"ရူဖျင်"`) or "little sister" → `"ညီမလေး"`.
  - When disguised (Bai Chongtian, Yang Yuan, Qian Ming): match the persona of that scene.
- **Jia Lan (ကျာလန်):** alluring, clever, restrained, loyal — `"ကျွန်မ"`; "Brother Liu" → `"ကိုလျို"`.
- **Ye Tianmei (ယဲ့ထျန်မေ):** cold, proud, righteous, owes no one. As his senior: `"ငါ"` / `"မင်း"`, curt. Later as his wife: `"ကျွန်မ"` / `"ရှင်"`, still dignified and terse.
- **Qian Ruping (ချန်ရူဖျင်):** sincere, devoted, younger-sister tone — `"ညီမ"` or `"ကျွန်မ"`; calls him `"ကိုမင်း"`.
- **Ancient spirits and demons** (Luo Hu, later Mo Tian): aloof, terse or mocking — `"ငါ"`, and `"မင်း"` or `"ကောင်လေး"` for Liu Ming.
- **Princesses and proud young women** (e.g. Zhao Qianying): `"ကျွန်မ"` / `"ရှင်"` with equals, `"ငါ"` with subordinates.
- **Sect masters and elders:** measured and authoritative — `"ငါ"` or a third-person title; old men may use `"အဘိုးကြီး"` (this old man).
- **Antagonists (Beastkin, demon, ghost):** contemptuous — `"ငါ"` / `"မင်း"`, insults `"ကောင်"` / `"ကောင်လေး"`. Use rude `"နင်"` only if eng is explicitly vulgar.
- **Servants, subordinates, lower disciples** to Liu Ming: `"ကျွန်တော်"` / `"ကျွန်မ"` with `"သခင်"`, `"အကြီးအကဲ"` or `"ဝါရင့်သခင်"`, per the eng title.
- **Yang Qian (ယန်ချန်):** follow the pronoun eng uses in each chapter; where eng is neutral use `"သူ"`. Do not reveal the character's gender early.
- **Narration:** `"သူ"` for everyone; use the name when the referent would be unclear.
- **Iconic lines:** each `ref/book-N.md` lists the fixed Burmese rendering of that Book's well-known lines (e.g. Ch. 6, 10, 13, 923, 1249, 1552). Use them verbatim when the line appears.

## 6. Glossary-Consistency Rules
1. **Glossary wins.** `ref.md`, `ref/book-N.md` and `ref/glossary.tsv` give the only Burmese for a name. Never invent an alternative, even for a variant spelling.
2. **One entity → one Burmese name** whatever the eng variant. Separate names that eng keeps separate (`ref.md` PART 6 rule 2), and never reveal a hidden identity earlier than eng does.
3. **The gloss follows the chapter:** `(Barbarian Ghost Sect)` in Ch. 100, `(Savage Ghost Sect)` in Ch. 400; the Burmese never changes.
4. **Chinese only if confirmed:** use Chinese characters in a gloss only when the glossary's `chinese` column has them (e.g. 柳鸣, 珈蓝, 叶天眉, 乾如屏, 高冲, 牧明珠, 牧云仙, 杜海, 朱赤, 萧枫, 于诚, 顾眉姗, the realm names in `ref.md` PART 3). Never guess.
5. **eng typos** ("Quyang Qin" for Ouyang Qin): use the correct entity's Burmese; gloss as written only on first occurrence.
6. **New names** are appended to `glossary.tsv` **and** the current `ref/book-N.md` (§2 step 6), never only to one of them.

## 7. Quality Checklist (before saving)
- [ ] Path is `burmese/<same group>/<same NNNN>.md`.
- [ ] Frontmatter identical to eng: `diff <(head -8 eng/G/N.md) <(head -8 burmese/G/N.md)` prints nothing.
- [ ] Exactly **one** `# ` heading, on line 9, in the §3 format; no Chinese title; no invented title for 282 / 287–301.
- [ ] **Completeness:** no paragraph, dialogue, thought, number or list missing, summarised or merged. Non-empty line counts match: `grep -c . eng/G/N.md burmese/G/N.md` (allow ±1–2 only where §3 says a line stays as is or is skipped, e.g. Ch. 1303–1305).
- [ ] Every name and term uses the **fixed Burmese** from the glossary files; translator variants unified.
- [ ] 魔 / 妖 / 鬼 → မာရ် / မိစ္ဆာ / တစ္ဆေ applied correctly (pre-340 animal "demons" = မိစ္ဆာ).
- [ ] Honorifics and address forms per `ref.md` PART 4, name + title order.
- [ ] Pronouns and register fit each speaker (§5); narration plain-literary, dialogue natural.
- [ ] Numbers, units, grades, quantities, durations exactly as eng; no conversions.
- [ ] First-occurrence glosses present; none on common words; no wiki-only spellings.
- [ ] No English left except glosses and the §3 keep-as-is lines; nothing added.
- [ ] New names appended to `ref/glossary.tsv` and `ref/book-N.md`.

## 8. Updating track.md
After each chapter:
1. Update **"Last updated"** (UTC date).
2. Update **Progress Summary**: `Burmese translated chapters: X / 1,552 (Y.Y%)`; Status `IN PROGRESS` (or `COMPLETE` at 1,552).
3. In **Upcoming Batch Queue**, mark the batch containing this chapter `IN PROGRESS`, or `DONE` when its last chapter is finished; when a batch is done, move it to **Completed Batches** (e.g. `Batch 1 — Chapters 0001–0050: DONE`) and add the next batch of 50 in the same line format.
4. Under **Notes**, record decisions later chapters must follow: new glossary entries (name → Burmese, chapter), resolved ambiguities (e.g. whether "Blood Morph Faction" = Blood Control Faction), or a chapter that needed Part 1 / Part 2.
5. Do not change anything else in `track.md`, and never edit `eng/`.
