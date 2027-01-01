---
name: demons-diary-translator
description: Professional English to Burmese (ENG to MM) translation skill for Wang Yu's xianxia novel Demon's Diary (魔天记 / Mo Tian Ji). Translates ONE eng/ chapter per session into burmese/ with the YAML frontmatter kept unchanged, using a three-tier glossary (core ref.md, one ref/book-N.md per Book, grep-able ref/glossary.tsv) that unifies the multi-translator English terminology into one fixed Burmese name per entity, and keeps Wang Yu's plain, pragmatic, detail-heavy voice and Liu Ming's cautious, calculating character consistent. Also carries the merged sagar-xianxia v3 xianxia genre defaults (§9, fallback only — the book glossary always wins).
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
   - **Editor-supplied titles (282, 287–301):** the English source had no title; these chapters carry invented titles in the files. Keep them exactly as they are; only write `# အခန်း NNN (Chapter NNN)` for a chapter that has no title.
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
- **魔 / 妖 / 鬼** — the most error-prone rule (`ref.md` PART 2): 魔 → **မိစ္ဆာ** (default). **Exceptions, never change:** 心魔 (heart/inner demon) → **စိတ်မာရ်**; 魔神 (demon god) → **မာရ်နတ်**; 天魔 (heavenly demon) → **ကောင်းကင်မာရ်နတ်**; phonetically transliterated names such as 元魔 → **ယွမ်မော်**. 魔帝 (demon emperor) is NOT an exception → **မိစ္ဆာဧကရာဇ်** (follows the 魔 → မိစ္ဆာ default). 妖兽 / "Demonic Beast" → **မိစ္ဆာသားရဲ** (existing convention). Other 妖 / Beastkin (340+) and animal-origin "demons" before Ch. ~340 → **မိစ္ဆာ** — write **မိစ္ဆာသားရဲ** to keep 妖 distinct when it appears in the same sentence as 魔. 鬼 / ghost → **တစ္ဆေ**. "monster" → မိစ္ဆာသားရဲ, "evil beast" → ဆိုးသွမ်းသားရဲ.
- **Realm names:** the wiki names (Qi Refining, Fake Core, True Core …) never appear in eng. Use the eng spelling in glosses and the fixed Burmese from `ref.md` PART 3.
- **Kept in English:** Heavy Water item names are never translated: First/Second/Third Yuan Heavy Water, Heavy Water Droplet, Heavy Water Bead, Heavy Water Drops, Heavy Water Pearl, hell river heavy water.
- **Honorifics:** `ref.md` PART 4. Word order is **name + title**: "Martial Aunt Zhong" → ကျုံး ဒေါ်လေး, "Master’s Junior Ye" → ယဲ့ ဒေါ်လေး, "Senior Liu" → လျို ဝါရင့်သခင်. **Noble titles:** Marquis → **နယ်စား** (Third Marquis = တတိယ နယ်စား, Marquis Liu = လျို နယ်စား, Demon Marquis = မိစ္ဆာနယ်စား); never transliterate as မာကွစ်.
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
  | "Haha" / "Hehe" / "Tsk tsk" | "ဟားဟား" / "ဟဲဟဲ" / "ကျွတ်ကျွတ်" |

## 5. Voice & Pronouns
- **Liu Ming (လျိုမင်း):** cautious, calculating, low-key, patient; repays kindness and never forgets an enemy; scholarly (his father made him memorise ancient texts) and ruthless (Savage Island). Speaks briefly, reveals little.
  - To seniors and powerful strangers, especially early: humble — `"အငယ်တန်း"` or `"ကျွန်တော်"`; addresses them `"ဝါရင့်သခင်"`, `"ဦးရီးတော်"`, `"ဒေါ်လေး"`.
  - To his own masters: `"တပည့်"` for himself, `"ဆရာသခင်"` for them.
  - To peers: courteous but guarded — `"ကျွန်တော်"` with `"မိတ်ဆွေ X"`, `"အကို X"`, `"ဆရာတူအကိုကြီး"`.
  - To enemies, juniors, and once powerful: curt — `"ငါ"` / `"မင်း"`.
  - To Jia Lan and Ye Tianmei once intimate: `"ကိုယ်"` / `"မင်း"`. Before that, Ye Tianmei is his senior: `"ကျွန်တော်"` / `"ယဲ့ ဒေါ်လေး"`.
  - To Qian Ruping: protective elder brother — himself `"ကို"`, her by name (`"ရူဖျင်"`) or "little sister" → `"ညီမလေး"`.
  - When disguised (Bai Chongtian, Yang Yuan, Qian Ming): match the persona of that scene.
- **Jia Lan (ကျာလန်):** alluring, clever, restrained, loyal — `"ကျွန်မ"`; "Brother Liu" → `"အကိုလျို"`.
- **Ye Tianmei (ယဲ့ထျန်မေ):** cold, proud, righteous, owes no one. As his senior: `"ငါ"` / `"မင်း"`, curt. Later as his wife: `"ကျွန်မ"` / `"ရှင်"`, still dignified and terse.
- **Qian Ruping (ချန်ရူဖျင်):** sincere, devoted, younger-sister tone — `"ညီမ"` or `"ကျွန်မ"`; calls him `"အကိုမင်း"`.
- **Ancient spirits and demons** (Luo Hu, later Mo Tian): aloof, terse or mocking — `"ငါ"`, and `"မင်း"` or `"ကောင်လေး"` for Liu Ming.
- **Princesses and proud young women** (e.g. Zhao Qianying): `"ကျွန်မ"` / `"ရှင်"` with equals, `"ငါ"` with subordinates.
- **Sect masters and elders:** measured and authoritative — `"ငါ"` or a third-person title; old men may use `"အဘိုးကြီး"` (this old man).
- **Antagonists (Beastkin, demon, ghost):** contemptuous — `"ငါ"` / `"မင်း"`, insults `"ကောင်"` / `"ကောင်လေး"`. Use rude `"နင်"` only if eng is explicitly vulgar.
- **Servants, subordinates, lower disciples** to Liu Ming: `"ကျွန်တော်"` / `"ကျွန်မ"` with `"သခင်"`, `"အကြီးအကဲ"` or `"ဝါရင့်သခင်"`, per the eng title.
- **Yang Qian (ယန်ချန်):** follow the pronoun eng uses in each chapter; where eng is neutral use `"သူ"`. Do not reveal the character's gender early.
- **Narration:** `"သူ"` for everyone; use the name when the referent would be unclear.
- **English `Brother X`** (address): **`အကို X`**, attached — `အကိုလျို`, `အကိုယန်`, `အကိုမင်း`. Never the bare `ကို X` (`ကိုလျို`); this applies to every name (fixed 2026-12-21). "Senior Brother X" stays `ဆရာတူအကိုကြီး X`; "Big Brother X" stays `အစ်ကိုကြီး X`; "Younger Brother" stays `ညီလေး`.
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
- [ ] Exactly **one** `# ` heading, on line 9, in the §3 format; no Chinese title; 282 and 287–301 keep their editor-supplied titles.
- [ ] **Completeness:** no paragraph, dialogue, thought, number or list missing, summarised or merged. Non-empty line counts match: `grep -c . eng/G/N.md burmese/G/N.md` (allow ±1–2 only where §3 says a line stays as is or is skipped, e.g. Ch. 1303–1305).
- [ ] Every name and term uses the **fixed Burmese** from the glossary files; translator variants unified.
- [ ] 魔 / 妖 / 鬼 → မိစ္ဆာ / မိစ္ဆာ / တစ္ဆေ applied correctly. 魔 default = မိစ္ဆာ; exceptions စိတ်မာရ် (心魔), မာရ်နတ် (魔神), ကောင်းကင်မာရ်နတ် (天魔), transliterated names (ယွမ်မော်) left untouched; 魔帝 = မိစ္ဆာဧကရာဇ်; 妖兽/Demonic Beast = မိစ္ဆာသားရဲ; other 妖 = မိစ္ဆာ, or မိစ္ဆာသားရဲ when contrasting with 魔 in the same sentence.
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

## 9. Xianxia genre defaults — merged from `sagar-xianxia` v3 (2026-12-20)

Genre-level guidance for this novel, merged at Win Yan's request from the `sagar-xianxia`
skill (`metadata: sagar-kind: genre`, `sagar-label: Xianxia 仙侠`, `sagar-version: "3"`).
**Precedence is unchanged (§1, §6):** `ref.md`, this chapter's `ref/book-N.md` and
`ref/glossary.tsv` are authoritative and override anything here. Use this section only for a
term the book glossary does not cover, and as a style reminder for xianxia prose.

Known conflicts, resolved in favour of the book glossary:

- `tribulation` → **ဘေးဒဏ်**, `Heavenly Tribulation` → **ကောင်းကင်ဘေးဒဏ်** (ref.md), not
  `ကောင်းကင်ဘေး` / `မိုးကြိုးဘေး`.
- `Talisman` → **အင်းစာ** (glossary), not `အင်းစာရွက်`.
- `Grand Elder` / `Great Elder` / `Elder` → **မဟာအကြီးအကဲ** / **အကြီးအကဲချုပ်** / **အကြီးအကဲ**
  (ref.md PART 4); do not flatten all three to `အကြီးအကဲ`.
- `practitioner` has two senses: the rank **ယွမ်လီကျင့်သူ** and any cultivator **ကျင့်ကြံသူ**
  (intentional; see §6).
- `Flying Sword Techniques` (technique name) is **ပျံသန်းဓားသိုင်း** in the glossary; the
  ordinary item 飞剑 → **ဓားပျံ** follows this appendix where the glossary is silent.

# Xianxia (仙侠) translation

Xianxia stories follow cultivators who refine qi and climb realms toward immortality, among
sects, secret realms, treasures and heavenly tribulations. Daoist and Buddhist ideas are part
of the world. The reader must always know who is stronger, who is senior and what a
breakthrough means. The prose should still read as if a native writer told it.

## Cultivation realms
- **The ladder.** Realms form a strict ladder, for example 炼气 (Qi Refining) → 筑基
  (Foundation Establishment) → 金丹 (Golden Core) → 元婴 (Nascent Soul) → 化神 (Spirit
  Transformation) → … The exact ladder differs per book. Follow the book and the glossary.
- **One rendering each.** Translate each realm one fixed way, and keep the order unmistakable.
  Two realms must never share a word.
- **Stage words stay fixed:** 初期 / 中期 / 后期 / 巅峰 / 大圆满 (early / middle / late / peak /
  great perfection), 突破 (breakthrough), 瓶颈 (bottleneck), 境界 (realm), 修为 (cultivation base).
- **Realm level shown by a word.** When a realm name works as a title or a threat ("a mere
  Foundation Establishment brat"), keep the contempt in the wording, not by explaining it.

## Daoist and cultivation terms
- **Body and mind:** 灵气 (spiritual qi), 丹田 (dantian), 经脉 (meridians), 道心 (Dao heart),
  神识 (divine sense), 心魔 (heart demon), 闭关 (secluded cultivation), 顿悟 (sudden enlightenment).
- **Heaven:** 天劫 / 雷劫 (heavenly/lightning tribulation), 飞升 (ascension), 天道 (the Heavenly
  Dao), 因果 (karma).
- **Items:** 丹药 (pills/elixirs), 法宝 (magic treasures), 灵石 (spirit stones), 储物袋 / 储物戒
  (storage pouch/ring), 阵法 (formations), 符箓 (talismans), 飞剑 (flying sword), 傀儡 (puppet).
- **Item grades.** Grades such as 下品 / 中品 / 上品 / 极品 or 一阶 … 九阶 keep one clear order.
  Never let two grades share a word.

## Sects and address
- **Sect ranks:** 宗门 (sect), 宗主 / 掌门 (sect master), 太上长老 (grand elder), 长老 (elder),
  内门 / 外门弟子 (inner / outer disciples), 真传弟子 (true disciple), 圣子 / 圣女 (holy son /
  holy maiden).
- **Master and disciple:** 师尊 (honoured master), 师父 (master), 师兄 / 师姐 / 师弟 / 师妹
  (senior / junior martial siblings), 道友 (fellow Daoist). Keep the master–disciple and
  seniority relationships clear and respectful.
- **Voices.** Immortals and old monsters speak in a lofty, calm, unhurried register. Arrogant
  young masters sneer and threaten. Disciples speak to elders with care. Keep these contrasts
  in word choice and sentence ending.

## Xianxia into Myanmar
Follow the book glossary first. If it is silent, these are good defaults. Pick one per term and
keep it.
- **Cultivation.**
  - 修炼 / 修仙 → ကျင့်ကြံသည်
  - 修士 → ကျင့်ကြံသူ
  - 境界 → အဆင့် / နယ်ပယ်
  - 突破 → အဆင့်ကျော်သည်
  - 瓶颈 → အဆင့် တစ်ဆို့နေသည်
  - 闭关 → တံခါးပိတ် ကျင့်ကြံသည်
  - 顿悟 → ရုတ်တရက် သဘောပေါက်သည်
- **Realm stages.** 初期 → အစောပိုင်း၊ 中期 → အလယ်ပိုင်း၊ 后期 → နောက်ပိုင်း၊ 巅峰 →
  အထွတ်အထိပ်၊ 大圆满 → အပြည့်အဝ ပြီးမြောက်. Put the stage after the realm:
  ချီ သန့်စင်အဆင့် အလယ်ပိုင်း.
- **Realm names** are short noun phrases ending in အဆင့်, translated by meaning unless the
  glossary uses sound. Keep the same ending for every rung so the ladder reads as one system.
- **Body and mind.**
  - 灵气 → ဝိညာဉ်ချီ
  - 丹田 → ဒန်ထျန်
  - 经脉 → အကြောများ
  - 神识 → ဝိညာဉ်အာရုံ
  - 心魔 → စိတ်မာရ်
  - 道心 → ဓမ္မစိတ် / တာအိုစိတ်
  - 天劫 → ကောင်းကင်ဘေး (book glossary: ကောင်းကင်ဘေးဒဏ်)
  - 雷劫 → မိုးကြိုးဘေး
  - 飞升 → ကောင်းကင်ဘုံသို့ တက်သည်
  - 因果 → ကံကြမ္မာ / အကြောင်းနှင့် အကျိုး
- **Items.**
  - 丹药 → ဆေးလုံး
  - 灵石 → ဝိညာဉ်ကျောက်
  - 法宝 → ရတနာလက်နက်
  - 储物袋 → သိုလှောင်အိတ်
  - 储物戒 → သိုလှောင်လက်စွပ်
  - 符箓 → အင်း / အင်းစာရွက် (book glossary: အင်းစာ)
  - 阵法 → စီရင်ချက် / အင်းအကွက်
- **Sect and address.**
  - 宗门 → ဂိုဏ်း
  - 宗主 → ဂိုဏ်းချုပ်
  - 长老 → အကြီးအကဲ
  - 弟子 → တပည့်
  - 内门 / 外门弟子 → အတွင်းတပည့် / အပြင်တပည့်
  - 师尊 → ဆရာသခင်
  - 师父 → ဆရာ
  - 师兄 → အစ်ကိုကြီး (in speech)
  - 师姐 → အစ်မကြီး (in speech)
  - 道友 → မိတ်ဆွေ / ကျင့်ဖော်
- **Compounds and counting.**
  - 飞剑 → ဓားပျံ (not ပျံသန်းဓား); 一柄飞剑 → ဓားပျံတစ်လက်
  - 飞舟 → လှေပျံ; 一艘飞舟 → လှေပျံတစ်စင်း
  - 一颗丹药 → ဆေးလုံးတစ်လုံး
  - 一块灵石 → ဝိညာဉ်ကျောက်တစ်တုံး
  - 一张符箓 → အင်းစာရွက်တစ်ရွက်
  - The thing comes first, then the short describing word (ဓား + ပျံ). The number and
    classifier come after the noun.
- **Voices in speech.**
  - An old master: ကျုပ် / သင် or ငါ / မင်း, calm and short: “ငါ့တပည့်ကို ထိရဲတယ်ပေါ့”
  - A young master's sneer: “ချီ သန့်စင်အဆင့်လောက်နဲ့ ငါ့ရှေ့မှာ မာန်တက်ရဲတယ်ပေါ့”
  - A disciple to an elder: polite ပါ, and the elder's title: “ဆရာသခင်၊ တပည့် နားလည်ပါပြီ”

## Chinese web-novel habits that make a translation sound machine-made
Chinese web novels reuse a small set of stock phrases for faces, reactions and fights.
Translated word by word, they are the clearest sign of a machine translation. Translate the
feeling the stock phrase carries, the way a native writer of the target language would say it.

- **Chinese grammar words.** 了 does not mean past tense, so do not add a past-tense marker to
  every verb. 便 / 就 / 又 / 然后 do not each need a "then". 只见 ("only saw") and 开口道
  ("opened his mouth and said") usually disappear. 说道 is just "said", or no tag at all.
- **Measure-word phrases.** Phrases such as 一丝 / 一抹 / 一股 / 一道 / 一阵 + a feeling or
  light mean "a trace", "a flash" or "a wave". Do not count them ("one strand of surprise").
  Say "a little surprised", "a flicker of", or use a verb.
- **Repeated stock phrases.** When the source repeats the same stock phrase every few lines,
  keep the meaning each time. Use the target language's natural words, and keep fixed only what
  is a fixed term.
- **Expressions.** 嘴角微微上扬, 冷哼一声, 倒吸一口凉气, 眼中闪过一丝寒光, 脸色一变, 心中暗道,
  愣住了 are reactions: smile, scoff, gasp, a cold look, turn pale, think to oneself, freeze.
  Render them as reactions, not as anatomy.
- **Four-character idioms (成语) and set phrases.** Translate the meaning and image, not each
  character. Keep them short and vivid. Use a matching target-language idiom when one exists.
- **Sound words.** For 砰, 轰, 嗖, 啪, 咔嚓 and 叮, use the target language's own sound word,
  not a spelling of the Chinese sound.

## Shared Chinese web-novel rules
- **Chapter headings** such as 第十二章 + title: translate the number and title naturally,
  keeping the same heading element. Use one heading format for the whole book.
- **Fixed compound terms** (飞剑, 飞舟, 灵石, 长剑) each name one thing. Render each as one short,
  natural compound noun in the target language's own word order, the way a native writer would
  name it. Never use a word-by-word phrase or a describing clause.
- **Measure words** on real objects (一柄, 一把, 一口, 一枚, 一颗, 一艘): use the target
  language's own counting word for that kind of thing, or leave it out where none is needed.
  Never translate the measure word's literal meaning.
- **Layout.** Keep the short paragraphs, one-line reactions, line breaks and cliffhanger chapter
  endings. Do not merge or split lines.
- **Author notes** and chapter-end messages are part of the source. Translate them as notes,
  separate from the story, in the author's chatty voice.
- **Consistency.** Each name, title, realm, technique, sect, artifact and place is translated
  exactly the same way every time. Follow the book glossary first; it overrides everything here.
- **One rule per term type.** For each type of term (people, places, sects, techniques, items),
  use one rule for the whole book: either write it by its Mandarin sound in the target script,
  or translate its meaning. Do not mix the two for the same type.
- **People's names** are written by Mandarin sound (not translated by meaning) unless the
  glossary says otherwise. Keep the family name first. Courtesy names (字) and nicknames follow
  the same rule, the same way every time.
- **No additions.** Do not add footnotes, pinyin in brackets or explanations inside the text.

## Chinese web novels into Myanmar
When the target language is Myanmar, follow the book glossary first.

### Stock phrases
| Chinese | Do not write | Write |
|---|---|---|
| 倒吸一口凉气 | အေးသောလေ တစ်ချက် ရှုသွင်းလိုက်သည် | ထိတ်ခနဲ ဖြစ်သွားသည် / အသက်ရှူပင် မှားသွားသည် |
| 冷哼一声 | အေးစက်စွာ ဟမ့်ခနဲ အသံပြုလိုက်သည် | ဟင်း ခနဲ နှာမှုတ်လိုက်သည် |
| 嘴角微微上扬 | နှုတ်ခမ်းထောင့်များ အနည်းငယ် အပေါ်သို့ ကော့တက်သွားသည် | နှုတ်ခမ်းဖျားတွင် အပြုံးရိပ် သန်းလာသည် |
| 微微一笑 | အနည်းငယ် တစ်ချက် ပြုံးသည် | ခပ်ဖွဖွ ပြုံးလိုက်သည် |
| 眼中闪过一丝寒光 | မျက်လုံးထဲတွင် အေးသော အလင်းတစ်စ ဖြတ်သွားသည် | မျက်ဝန်းထဲ သတ်လိုစိတ် အရိပ်အယောင် လက်ခနဲ ပေါ်သွားသည် |
| 脸色一变 / 脸色大变 | မျက်နှာအရောင် တစ်ချက် ပြောင်းသွားသည် | မျက်နှာ ပျက်သွားသည် / မျက်နှာ ဖြူဖတ်ဖြူရော် ဖြစ်သွားသည် |
| 愣住了 | ငေးကြောင် ရပ်တန့်သွားသည် | ကြောင်သွားသည် / ကြက်သေ သေသွားသည် |
| 心中暗道 | နှလုံးသားထဲတွင် တိတ်တဆိတ် ပြောသည် | စိတ်ထဲက တွေးလိုက်သည် |
| 淡淡地说 | ပေါ့ပေါ့ပါးပါး ပြောသည် | ခပ်အေးအေး ပြောသည် |
| 点了点头 | ခေါင်းကို ညိတ်ညိတ်ပြသည် | ခေါင်းညိတ်လိုက်သည် |
| 不由得 / 忍不住 + verb | မထိန်းနိုင်ဘဲ … | …မိသည် (ပြုံးမိသည်၊ ရယ်မိသည်) |
| 竟然 / 居然 | အံ့ဩစရာကောင်းစွာပင် | မထင်ထားဘဲ … / …ပါကလား (in a thought) |
| 顿时 / 一时间 | တစ်ခဏ အချိန်အတွင်း | ချက်ချင်း / ဗြုန်းခနဲ |
| 喷出一口鲜血 | လတ်ဆတ်သော သွေး တစ်ပါးစပ် ပန်းထွက်သည် | သွေးတစ်ကျိုက် အန်ထွက်လာသည် |
| 不知天高地厚 | ကောင်းကင်၏ အမြင့်နှင့် မြေကြီး၏ အထုကို မသိ | မိုးမမြင် လေမမြင် / ကိုယ့်အတိုင်းအတာ ကိုယ်မသိ |
| 有眼不识泰山 | မျက်စိရှိလျက် ထိုက်ရှန်တောင်ကို မသိ | မျက်စိရှိပေမဲ့ လူမှန်းမသိခဲ့ပါဘူး |

### Insults and threats in speech
Keep them short, rough and spoken:
- 找死 → သေချင်လို့လား
- 废物 → အသုံးမကျတဲ့ကောင်
- 蝼蚁 → ပုရွက်ဆိတ်လောက်ပဲ ရှိတဲ့ကောင်
- 放肆 → ရဲတင်းလှချည်လား / မိုက်ရိုင်းလှချည်လား
- 滚 → ထွက်သွားစမ်း / လစ်စမ်း

### Sound words
- 轰 → ဝုန်း / ဒိုင်း
- 砰 → ဘုန်း / ဒုန်း
- 嗖 → ဝှီး
- 啪 (a slap) → ဖြန်း
- 咔嚓 → ဂျွတ် / ကျွတ်
- 叮 → တင်
- Use them as Burmese does, with ခနဲ: ဝုန်းခနဲ ပေါက်ကွဲသွားသည်။

### Headings and names
- **Chapter headings:** 第十二章 + title → အခန်း (၁၂) + the translated title, the same format in
  every chapter.
- **Names by Mandarin sound.** Keep one spelling per syllable across the book. A common way to
  write the initials:
  - zh / j → ကျ
  - ch / q → ချ
  - x / sh → ရှ
  - z → ဇ
  - c → ဆ
  - r → ရ
  - h → ဟ
  - y → ယ
  - w → ဝ
  - For example: 萧炎 → ရှောင်ယန်, 张 → ကျန်း, 陈 → ချန်, 林 → လင်, 叶 → ယဲ့.
  - When a name already has a common Myanmar spelling in the glossary or earlier chapters, keep it.
- **Narration voice.** Do not copy the Chinese chain of short clauses joined by commas. Make
  complete Burmese sentences, and chain one person's actions with …၍ / …ကာ / …ပြီး. Never put
  ထို့နောက် in front of each action.
