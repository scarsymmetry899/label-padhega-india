---
trigger: always_on
---

# DESIGN.md: Label Padhega India 🟢🔴

> The visual system for the **demo UI**, the **deck**, the **demo video**, and the **generated label images**.
> Put this file at the repo root. AGENTS.md tells agents to follow it.

---

## 1. Brand concept

**Label Padhega India, toh Model bhi Padhega.**
India learned to read labels ("*Padhega India toh badhega India*", the old literacy slogan). We turn that into a test: **can AI read an Indian label as well as a careful mummy at a kirana shop?**

**Personality:** the strict-but-fun *tuition teacher* who checks your copy with a red pen. Warm, desi, a little cheeky, and exact. Every number is checked.

**Core metaphor: the "Report Card".** Every model gets graded like a school report card: marks, remarks in red ink, "See me after class" for failures. Tasks are "questions in the exam paper." The leaderboard is the "Merit List."

**Visual hook: the FSSAI veg/non-veg dot.** 🟢 square-with-dot = correct, 🟤/🔴 square-with-triangle = wrong. We repurpose India's most recognised food-label symbol as our pass/fail mark. (Use our own drawn icons, not the official FSSAI logo, in UI chrome.)

### Name lockup
- Primary: **Label Padhega India** in display type, with "Padhega" set in Devanagari-styled Latin weight or paired with **पढ़ेगा** in Tiro Devanagari Hindi.
- Short: **LPI**. Monogram: a nutrition-table outline whose rows form the letters "L P I".
- Track subtitle: *A Visual Task Factory for multimodal AI · Innodata AI Hackathon 2026*.

### Tagline options (pick one for the deck, keep others for the video)
1. **"Label padhega India. Model bhi padhega?"** (hero, recommended)
2. "Every number checked. Every answer earned."
3. "Ground truth, not guess truth."
4. "From kirana shelf to model eval."
5. "Per 100 g, zero hallucination." (cheeky closer)
6. "We don't ask AI if it's right. We know." (judges-facing, validation pitch)

---

## 2. Colour palette

Inspired by **Indian packaging & school stationery**: turmeric, FSSAI green, sindoor red, ruled-notebook blue, newsprint cream.

| Token | Name | Hex | Use |
|---|---|---|---|
| `--haldi` | Haldi Yellow | `#F2B705` | primary accent, highlights, focus rings on dark |
| `--fssai-green` | Veg Green | `#1E8E3E` | correct / pass / veg dot |
| `--sindoor` | Sindoor Red | `#D7263D` | wrong / fail / red-pen remarks |
| `--kattha` | Kattha Brown | `#7A3E1D` | non-veg dot, warnings, "high" sugar/sodium chips |
| `--notebook` | Ruled-Line Blue | `#2F5DA8` | links, info, ruled-line motif |
| `--ink` | Fountain Ink | `#14213D` | primary text, dark surfaces |
| `--chalk` | Blackboard | `#1F2A24` | dark mode bg (blackboard green-black) |
| `--rasoi` | Newsprint Cream | `#FFF8E7` | light bg (paper) |
| `--steel` | Steel Tiffin | `#C9CED6` | borders, dividers |
| `--slate` | Muted Slate | `#5B6573` | secondary text |
| `--mango` | Kesar Mango | `#FF8C42` | medium difficulty, secondary accent |
| `--peacock` | Peacock Teal | `#0F7C8C` | charts series 2, Rx family |

**Difficulty scale:** Easy `--fssai-green`, Medium `--mango`, Hard `--sindoor`, Adversarial `--ink` with a haldi outline.
**Task families:** Food label `--haldi`, GST bill `--notebook`, Prescription `--peacock`.
**Chart series order:** `#2F5DA8, #F2B705, #0F7C8C, #D7263D, #7A3E1D, #1E8E3E`.

Contrast: `--ink` on `--rasoi` = 15.6:1 ✅; white on `--fssai-green` ≈ 4.6:1 ✅ (use bold ≥ 14px); `--ink` on `--haldi` ≈ 9:1 ✅. Never put white text on `--haldi`.

---

## 3. Typography

| Role | Latin | Devanagari | Telugu |
|---|---|---|---|
| Display / headings | **Baloo 2** (ExtraBold 800): round, desi, friendly | **Baloo 2** (it has Devanagari) | **Baloo Tammudu 2** |
| UI / body | **Inter** 400/500/600 | **Noto Sans Devanagari** | **Noto Sans Telugu** |
| Numbers / data / code | **JetBrains Mono** (tabular) | n/a | n/a |
| Red-pen remarks | **Kalam** (handwritten, Latin + Devanagari) | Kalam | **Gurajada** or **Mallanna** |

All are Google Fonts (OFL). Self-host them in `web/static/fonts` and `lpi/render/fonts` so renders are deterministic offline.

Scale (1.25): 12 / 14 / 16 / 20 / 25 / 31 / 39 / 49 px. Body 16/24. Data tables use `font-variant-numeric: tabular-nums`.
Indic text needs line-height ≥ 1.6 (matras clip otherwise). Test conjuncts: "क्षत्रिय", "श्री", "చక్కెర", "ఉప్పు".

### Label renders (synthetic images)
The labels should look like **real Indian packs**, not like our UI:
- Nutrition panels: Arial/Helvetica-like (**Liberation Sans**, **Roboto Condensed**), 6–9 pt equivalent, black on white or on a coloured pack.
- Brand names: random from a pool of display fonts (Baloo, Poppins, Yatra One, Rozha One, Teko, Hind).
- Hindi/Telugu: Noto Sans Devanagari / Telugu; occasionally **Mukta**, **Ramabhadra**.
- Font pool is sampled per task (seeded). This is variation that counts for the "Meaningful Variation" score.

---

## 4. Layout

- **Grid:** 12 columns, 1200 px max width, 24 px gutters, 8 px spacing unit.
- **Notebook motif:** light mode shows a faint ruled-line background (`--notebook` at 6% opacity, 32 px pitch) with a red margin line (`--sindoor` 30%) on the left of the main panel. It must stay subtle.
- **App shell:**
  - Top bar: logo + "Exam Paper / Report Card / Merit List / Factory" tabs + seed/run selector.
  - Left rail (280 px): filters (family, difficulty, perturbation, question category, language, real vs synthetic).
  - Main: task grid, or the label viewer.
  - Right drawer (380 px): answer + derivation + model attempts.
- **Responsive:** ≥ 1024 three-pane; 640–1023 the drawer becomes a bottom sheet; < 640 single column, filters in a sheet.

### Screens
1. **Factory**: pipeline flow (Source → Spec → Render → Perturb → Ask → Oracle → Package), counts on each node, a "Generate 20" button with seed input.
2. **Exam Paper (Task browser)**: grid of task cards.
3. **Task detail / Label viewer**: big image, bbox overlays, question, ground truth, model answers.
4. **Report Card (single model)**: marks by family × difficulty × perturbation heatmap, red-pen remarks.
5. **Merit List (leaderboard)**: ranked models, with filters.
6. **Proof room (validation)**: oracle pass rate, round-trip checks, dedupe stats, provenance table for real labels.

---

## 5. Components

### Task card
- 4:5 card, `--rasoi` bg, 1 px `--steel` border, 12 px radius, slight paper shadow `0 1px 0 #0000000F, 0 6px 16px -8px #14213D33`.
- Top: thumbnail of the label (cover, 60% height) with a family colour strip at the top edge.
- Badges row: **difficulty badge**, **perturbation icons** (max 3 + "+n"), language chip (EN / हि / తె).
- Body: the question (2 lines max, ellipsis), answer type icon (#, ✓/✗, abc, ∅ for unanswerable).
- Footer: model score chips.
- Real-label tasks get a **"Asli Label" stamp** (rubber-stamp style, rotated −6°, `--kattha`).

### Label viewer with bounding-box overlays
- Pan/zoom canvas (wheel + pinch, `+`/`-`/`0` keys).
- Toggle layers: **Evidence** (bboxes the answer needs; `--haldi` 2 px stroke + 12% fill), **All fields** (thin `--notebook` dashed), **Occluded** (hatched `--sindoor`), **Model said** (where the model claims it read, if it returns coords).
- Hover a bbox: tooltip with field name, rendered value, unit.
- "Before/after perturbation" slider (clean render vs perturbed).
- Side panel: the **Derivation** block in mono, for example `sugar_per_serve = 18.4 g/100g × 30 g / 100 = 5.52 g → 5.5 g (±0.1)`.

### Score chips
- Pill, 24 px tall, mono numerals.
- ✅ Correct: veg-dot icon + `--fssai-green` bg 12% + green text.
- ❌ Wrong: non-veg-triangle icon + `--sindoor` 12% bg.
- ≈ Within tolerance: green with a "≈" glyph.
- ⚠ Abstained correctly (said NOT_VISIBLE on unanswerable): `--notebook`.
- 🫥 Hallucinated on unanswerable: `--kattha` with the label "Ratta maara" (answered by rote).
- ⏳ Not run: `--steel` outline.

### Difficulty badges
Shaped like **exam-paper section headers**: "Section A · Easy", "Section B · Medium", "Section C · Hard", "Bonus · Trick question". The shape is a small rectangle with a notched corner, family colour from §2.

### Leaderboard (Merit List)
- Rows ranked 1..n with gold/silver/bronze **medal ribbons** (tricolour-tinged: saffron, white, green ribbon tails).
- Columns: Model · Overall % · Food · Bill · Rx · Easy/Med/Hard sparkbar · Robustness drop (clean→perturbed Δ) · Abstention F1 · Cost/100 tasks · Latency p50.
- A heatmap toggle shows family × perturbation, with cells coloured from `--sindoor` (0%) through `--rasoi` to `--fssai-green` (100%).
- A **"Remarks" column** in Kalam red ink: auto-generated *from scores, not from an LLM*, using rules like "Weak in glare (−23%). Avoid on crumpled packs." and "Good at Hindi. Weak at GST maths."

### Other components
- **Pipeline node** (Factory screen): rounded tile, icon, counter, status dot; animated dashed connectors.
- **Provenance pill**: `OFF · ODbL · 2026-12-02 14:03 IST · ✔ verified` linking to the source.
- **Empty state**: an illustration of a blank answer sheet with the line "Abhi tak koi sawaal nahi. Generate karo!"
- **Toasts**: bottom-left, paper slip style.
- **Buttons**: primary `--ink` bg / `--rasoi` text; accent `--haldi` bg / `--ink` text; destructive `--sindoor`. Radius 10 px, 40 px height, visible focus ring 3 px `--notebook`.

---

## 6. Motion
- Principle: **"checked by hand"**. Motion feels like a teacher's pen, quick and decisive.
- Red-pen tick/cross draws with an SVG stroke animation, 280 ms, ease-out `cubic-bezier(.2,.8,.2,1)`.
- Score chips pop in with a 6% scale overshoot over 180 ms, staggered 40 ms.
- Bboxes fade-and-draw (stroke-dashoffset) in 220 ms when a layer is toggled.
- Leaderboard rows reorder with FLIP, 300 ms.
- Factory connectors show a dashed "marching ants" flow while a run is active.
- Perturbation slider: no easing, it follows the cursor.
- `prefers-reduced-motion`: all of these become instant opacity changes.

---

## 7. Iconography
- Line icons, 1.75 px stroke, rounded caps (**Lucide** as the base), plus a small **custom set**:
  - veg dot ✅ / non-veg triangle ❌ (pass/fail)
  - jeera-packet (food label family), bill-with-₹ (GST family), Rx mortar (prescription family)
  - perturbations: rotate ↻, blur 〰, glare ☀, crumple (crinkled square), low-res (pixel grid), occlusion (thumb over label 👍), perspective (trapezoid), JPEG (blocky square), shadow
  - question categories: lookup 🔍, arithmetic ➗, compare ⚖, threshold 🚦, additive (INS flask), count #, multilingual अ/అ, unanswerable ∅
- Emoji are allowed in the deck and video only, never as UI icons.

---

## 8. Tone of voice
- **Hinglish sprinkle, English backbone.** UI copy is English-first so judges can read it. Add one desi touch per screen, no more.
- Microcopy examples:
  - Generate button: "Paper banao" (tooltip: Generate tasks)
  - Running eval: "Copies check ho rahi hain…"
  - All correct: "Shabash! Full marks."
  - Hallucination: "Ratta maara. The label never said that."
  - Unanswerable done right: "Smart. It said 'not on label'."
  - Validation pass: "Oracle-verified. 0 disputes."
- Never shame users. Only the *models* get cheeky remarks.
- Health language stays factual: "High in sugar by the configured FSSAI/WHO threshold (≥ X g/100 g)". Never "unhealthy" or "dangerous."

---

## 9. Generated label visual style (the synthetic images)
Make them **convincingly Indian**, with these parametric elements (all randomised from a seed):
- **Pack shapes:** chips pouch (pillow with crimp lines), biscuit wrapper (long strip), juice Tetra pack (side panel), masala box, ghee/oil tin label, instant noodles.
- **Mandatory marks:** FSSAI logo *drawn as a generic placeholder mark* (lettering "fssai" in a box, not the trademarked artwork) + "Lic. No. 1XXXXXXXXXXXXX" (14 digits, synthetic); veg (green square + dot) / non-veg (brown square + triangle) mark; MRP "₹ 20.00 (Incl. of all taxes)"; Net Qty; Mfd/Pkd date; "Best before 6 months from manufacture"; batch no.; manufacturer address (synthetic Indian addresses); customer-care line (fake 1800 number).
- **Nutrition panel:** "Nutritional Information (Approx.) per 100 g / per serve (30 g) / %RDA*", rows Energy (kcal), Protein, Carbohydrate, of which Total Sugars, Added Sugars, Total Fat, Saturated Fat, Trans Fat, Cholesterol, Sodium (mg). Layout variants: vertical table, horizontal strip, two-column, rotated 90° on the side seam.
- **Ingredients:** realistic Indian lists with percentages and **INS codes**: "Emulsifier (INS 322), Raising agents (INS 500(ii), 503(ii)), Flavour enhancer (INS 627, 631)", plus "Contains added flavours (Natural & nature identical flavouring substances)".
- **Allergen line:** "Contains: Wheat, Milk, Soy. May contain traces of nuts."
- **Bilingual:** some packs carry Hindi or Telugu translations of the panel headings or the full ingredients.
- **Background:** pack colour from a palette pool (bright snack colours: magenta, chilli red, lime, royal blue), metallic sheen gradient, small product photo region (abstract illustrated shapes, *not* real brand art).
- **Brand names:** fully fictional, punny desi names generated from a pool: "Crunchy Chacha", "Masala Mantra", "Biskoot Bros", "Namkeen Nagar", "Chai Pe Chips". Never real brands.
- **GST bill family:** thermal-receipt look (58/80 mm, monospace, dotted separators), restaurant header, GSTIN (synthetic, valid format checksum), HSN/SAC 996331, CGST 2.5% + SGST 2.5%, service charge (optional, flagged), round-off line.
- **Prescription family:** clinic letterhead, "Rx", drug + strength + frequency (1-0-1), duration, "after food", fake doctor "Dr. A. Demo, MBBS, Reg. No. DEMO-12345", a "SPECIMEN, NOT A REAL PRESCRIPTION" watermark at 8% opacity.

---

## 10. Deck visual style (maps onto the official Innodata PPT template)
- Keep the **template's structure and mandatory slides**; restyle the content areas only.
- Backgrounds: `--rasoi` paper with the ruled-line motif. Section dividers use full-bleed `--ink` with a giant Devanagari word (पढ़ेगा / పఠనం) in 8% opacity.
- Each slide gets one hero visual: a real or generated label with bbox overlays, a heatmap, a pipeline diagram.
- Numbers huge (Baloo 2, 96 px) with a red-pen circle around the key stat.
- Diagrams: rounded rectangles, 2 px `--ink` strokes, haldi highlight on the "oracle" box (that's the USP).
- Footer: "Label Padhega India · Innodata AI Hackathon 2026 · github.com/<user>/label-padhega-india".
- Export: PDF ≤ 5 MB. Images as JPEG q≈80, ≤ 1600 px wide, embedded fonts subset.

---

## 11. Demo video storyboard (≈ 3:00, 1080p, voice-over by Abhi)
| # | Time | Visual | VO / on-screen text |
|---|---|---|---|
| 1 | 0:00–0:12 | Close-up of a hand flipping a chips packet to the back panel; quick zoom on tiny nutrition table | "India has started reading labels. But can AI?" Title: **Label padhega India. Model bhi padhega?** |
| 2 | 0:12–0:30 | Split: real OFF label vs our synthetic label | "Labels are dense, bilingual, crumpled and glossy. That makes them a great test for multimodal AI, and hard to grade. Unless you generate them." |
| 3 | 0:30–0:55 | Factory screen; click "Paper banao", nodes light up | "Our Visual Task Factory samples a label spec, renders it, perturbs it, writes questions, and computes the answers from the spec itself. No model ever writes an answer." |
| 4 | 0:55–1:20 | Before/after slider: clean → glare + crumple + Hindi | "Difficulty and perturbations are controlled: rotation, glare, blur, occlusion, Hindi and Telugu." |
| 5 | 1:20–1:45 | Task detail: question "Sugar in 2 servings?" Derivation shown, bbox evidence glows | "Every task ships with its derivation and the exact pixels you need." |
| 6 | 1:45–2:10 | Run Gemini/GPT/Claude live; chips tick/cross with red-pen animation; "Ratta maara" on an unanswerable | "Then we grade the models. Including trick questions where the honest answer is 'not on the label'." |
| 7 | 2:10–2:35 | Merit List + heatmap; robustness drop column | "Here's where frontier models break: glare drops accuracy by X points; GST maths trips Y." |
| 8 | 2:35–2:50 | Proof room: 0 oracle disputes, provenance table, dedupe stats, pytest green, CI badge | "Validated by tests, deduplicated, with every real label cited and licensed." |
| 9 | 2:50–3:00 | Logo lockup on paper background | "Label Padhega India. Ground truth, not guess truth." GitHub URL. |

Recording tips: 1920×1080, browser zoom 110%, dark-mode off, cursor highlight on, captions burned in (EN), background music low (royalty-free tabla-lofi).

---

## 12. Accessibility
- WCAG 2.2 AA: contrast ≥ 4.5:1 text, ≥ 3:1 UI. **Never colour-only**: pass/fail always has an icon + text (veg dot ≠ just green).
- Colour-blind check: green/red pairs also differ in shape (dot vs triangle) and label. Test with deuteranopia/protanopia filters.
- Keyboard: every action reachable; `j/k` next/prev task, `o` toggle overlays, `r` run model, `?` shortcuts help. Visible focus ring.
- Label images have `alt` text generated *from the spec* (e.g., "Synthetic chips pouch label, nutrition table per 100 g, Hindi headings, glare severity 2").
- Indic text uses `lang="hi"` / `lang="te"` attributes so screen readers switch voices.
- Respect `prefers-reduced-motion` and `prefers-color-scheme` (blackboard dark mode with `--chalk` bg, `--rasoi` text, haldi accents).
- Minimum tap target 44×44 px. Charts have data tables beneath them (toggle).
