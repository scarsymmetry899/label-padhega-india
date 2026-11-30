# Demo Video Script — Label Padhega India (~3:00, 1080p)

> Recording checklist: `1920×1080`, browser zoom `110%`, light notebook mode (Blackboard off), cursor highlight on, captions burned in (EN), low royalty-free tabla-lofi backing track.

---

## 3-Minute Full Cut (9 Shots per DESIGN.md §11)

| Shot | Time | Screen / Action | Voice-Over (VO) / On-Screen Text |
|---|---|---|---|
| **1** | `0:00–0:12` | Close-up (or title card) flipping an Indian chips packet to the dense back nutrition table; zoom into tiny per-100g/per-serve text. | **"India has started reading labels. But can AI?"** *(On-screen: Label padhega India. Model bhi padhega?)* |
| **2** | `0:12–0:30` | Open `/review` (`Asli Review`) showing real OFF `Cookies` photo + discrepancy caught (`Sugars 19.5` vs OFF `added_sugars 24.81`), then show synthetic Hindi/Telugu renders. | "Indian packs are dense, bilingual, crumpled, and glossy. Great for testing multimodal AI—and hard to grade cleanly. Unless you generate them from specs and verify every real anchor." |
| **3** | `0:30–0:55` | Switch to **Factory (`/factory`)**; highlight the 6 nodes (`Source -> Spec -> Render -> Perturb -> Oracle -> Package`); click **Paper banao** (`count=20`, `seed=42`). | "Our Visual Task Factory samples a label, GST bill, or specimen Rx spec, renders it in Chromium with self-hosted Indic fonts, perturbs it, writes questions, and computes every answer directly from the spec. No model ever writes an answer." |
| **4** | `0:55–1:20` | Open a perturbed task in **Task Detail**; drag the **Clean / Perturbed** slider back and forth; show `side_seam` rotated Hindi and Telugu labels. | "Difficulty and perturbations are controlled deterministically: rotation, glare, blur, crumple, sticker occlusion, Hindi, and Telugu." |
| **5** | `1:20–1:45` | Toggle **Evidence (`o`)** and **All Fields** SVG bbox overlays; hover a bbox; zoom in on the **Oracle Ground Truth & Derivation** box. | "Every task ships with its exact mathematical derivation and the transformed pixel bounding boxes you need." |
| **6** | `1:45–2:10` | Show an occluded/unanswerable task (`NOT_VISIBLE` / `NOT_ON_LABEL`) and the `"Ratta maara"` badge where the baseline hallucinated instead of abstaining. | "We grade models strictly—including trick questions where a sticker covers the sugar row and the only honest answer is `NOT_VISIBLE`." |
| **7** | `2:10–2:35` | Switch to **Merit List (`/merit`)**; walk through Overall %, Robustness Drop Δ (`+45.1%`), perturbation heatmap (`0%` on crumple/rotation), and red-ink Teacher's Remarks. | "Here is where models break: perturbations slash accuracy by over 45 points, and unanswerable questions trigger rote hallucinations." |
| **8** | `2:35–2:50` | Switch to **Proof Room (`/proof`)**; highlight `351` packaged tasks (`19.88 MB`), `0` oracle failures, `51` verified OFF anchors, and terminal `pytest` green output. | "Every task is revalidated with zero oracle disputes, deduplicated via perceptual hashing, and real labels carry full ODbL and CC BY-SA provenance." |
| **9** | `2:50–3:00` | End card on `--rasoi` paper background with LPI monogram + GitHub URL. | **"Label Padhega India. Ground truth, not guess truth."** |

---

## 60-Second Fallback Cut (Rapid Pitch)

- **`0:00–0:10`:** Title + problem ("Indian packs are bilingual, crumpled, and glossy—manual VQA grading doesn't scale.")
- **`0:10–0:25`:** **Factory (`/factory`)** -> click **Paper banao** ("We sample structured specs across food labels, GST bills, and specimen Rx, render with exact DOM bounding boxes, and compute answers from the specs—zero LLM ground truth.")
- **`0:25–0:40`:** **Task Detail** -> drag **Clean / Perturbed** slider + toggle **Evidence** boxes + highlight `NOT_VISIBLE` `"Ratta maara"` check.
- **`0:40–0:52`:** **Merit List** + **Proof Room** (`351`-task `<= 25 MB` package, `0` oracle failures, `51` OCR-verified Open Food Facts real anchors).
- **`0:52–1:00`:** Closing card: *"Label padhega India. Model bhi padhega? — Ground truth, not guess truth."*
