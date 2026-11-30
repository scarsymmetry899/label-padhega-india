# Task & Spec Schema Reference

All schemas live in [lpi/schemas/](../lpi/schemas/__init__.py) and enforce Pydantic v2 strict validation (`extra="forbid"`), typed `Decimal` arithmetic, and `mypy --strict`.

## `Task` (`lpi/schemas/task.py`)

| Field | Type | Description |
|---|---|---|
| `id` | `str` | Deterministic task ID (e.g. `lpi-food-42-0000`, `lpi-real-890...`) |
| `family` | `Family` | `food_label` \| `gst_bill` \| `prescription` |
| `image_path` / `image_sha256` | `str` | Primary image path and 64-char SHA-256 digest |
| `secondary_image_path` / `sha256` | `str \| None` | Optional Image B for two-pack comparison tasks |
| `question` | `str` | Prompt rendered in `question_lang` (`en`, `hi`, `te`, `en_hi`, `en_te`) |
| `category` | `QuestionCategory` | `lookup`, `arithmetic`, `comparison`, `threshold`, `additive`, `counting`, `multilingual`, `unanswerable` |
| `template_id` | `str` | ID from `lpi/questions/templates.yaml` (or `real_<field>`) |
| `difficulty` | `Difficulty` | `1` (Easy) .. `4` (Adversarial) |
| `perturbations` | `list[PerturbationRecord]` | Applied transforms (`name`, `severity 0..3`, `params`) |
| `answer` | `StrictBool \| Decimal \| str \| list[str]` | Ground truth computed by `lpi/validate/oracle.py` (or verified real record) |
| `answer_type` | `AnswerType` | `number`, `text`, `bool`, `choice`, `list`, `unanswerable` |
| `unit` / `tolerance` | `str \| None` / `Decimal \| None` | Explicit unit (`g`, `mg`, `kJ`, `INR`) and scoring tolerance |
| `derivation` | `str` | Human-readable formula/derivation string |
| `evidence_bboxes` | `list[BBox]` | Pixel bounding boxes (`field, x, y, w, h, visible`) for required regions |
| `source` | `TaskSource` | `synthetic` (+ `spec_id`) or `real` (+ mandatory `Provenance`) |
| `seed` / `version` | `int` / `str` | RNG seed and schema version (`0.1.0`) |

## Document Specs & Provenance

- **`LabelSpec`** (`lpi/schemas/label.py`): Brand, product, category, pack shape, 6 `layout_id`s, colours/fonts, `lang_mode`, 14-digit FSSAI licence (`^[12][0-9]{13}$`), `veg_mark`, `net_qty_value`/`unit`, `serving_size_g`, `mrp_inr` (`Decimal` 2 dp), dates, ingredients with `ins_codes`, allergens, and `NutritionPanel` (`per_100`, `per_serve`, `rda_pct`). Enforces `total_sugars <= carbs`, `added_sugars <= total_sugars`, and `sat_fat + trans_fat <= total_fat` unless `allow_inconsistent=True`.
- **`BillSpec`** (`lpi/schemas/bill.py`): Restaurant, address, 15-char GSTIN (`^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$`), `thermal_58mm`/`thermal_80mm`, itemized `BillItem`s, optional `service_charge_pct`, `discount`, `CGST 2.5%` + `SGST 2.5%`, `round_off`, and `total` (`Decimal` half-up 2 dp).
- **`RxSpec`** (`lpi/schemas/rx.py`): Specimen clinic/doctor (`DEMO` required in `reg_no`), `patient_pseudonym`, `meds` (`dose_pattern` `^\d+-\d+-\d+$`, `food_relation`, `days`), and `"SPECIMEN, NOT A REAL PRESCRIPTION"` watermark.
- **`Provenance`** (`lpi/schemas/common.py`): Mandatory for every real record (`source`, `source_url`, `licence`, tz-aware `retrieved_at`, `sha256`, `fields_verified`, `confidence`, `verifier`).
