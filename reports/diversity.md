# Dataset Deduplication & Diversity Report

- **Tasks in dataset:** 657
- **Unanswerable rate:** 10.96% (`NOT_VISIBLE`: 51, `NOT_ON_LABEL`: 21)
- **Deduplication:** input=1000, exact_dropped=80, near_dropped=263, kept=657

## Shannon Entropy by Axis

| Axis | Unique Values | Entropy (bits) |
|---|---|---|
| Family | 3 | 1.391 |
| Layout | 10 | 3.249 |
| Category | 8 | 2.709 |
| Template | 24 | 4.440 |
| Language | 4 | 0.459 |
| Difficulty | 4 | 1.927 |
| Perturbation | 11 | 3.415 |

## Coverage Matrix (Category x Difficulty)

| Category | Easy (1) | Medium (2) | Hard (3) | Adversarial (4) | Total |
|---|---|---|---|---|---|
| `lookup` | 32 | 25 | 49 | 38 | 144 |
| `arithmetic` | 44 | 38 | 38 | 61 | 181 |
| `comparison` | 2 | 1 | 14 | 6 | 23 |
| `threshold` | 8 | 2 | 7 | 12 | 29 |
| `additive` | 8 | 11 | 25 | 13 | 57 |
| `counting` | 16 | 9 | 13 | 48 | 86 |
| `multilingual` | 5 | 12 | 19 | 7 | 43 |
| `unanswerable` | 7 | 14 | 13 | 60 | 94 |

- **Empty `category x difficulty` cells:** 0

## Numeric Answer Distribution

- N=365, Min=0.00, P10=1.00, Median=14.00, P90=1374.98, Max=3710.40

## Pairwise Image pHash Hamming Distance Histogram

| Hamming Distance Bucket | Pairs |
|---|---|
| `0-4` | 18 |
| `5-10` | 128 |
| `11-20` | 1300 |
| `21+` | 5694 |

## Counts by Perturbation

| Perturbation | Count |
|---|---|
| `rotation` | 139 |
| `perspective` | 138 |
| `crumple` | 135 |
| `shadow` | 128 |
| `clean` | 125 |
| `colour_cast` | 124 |
| `low_res` | 122 |
| `jpeg` | 117 |
| `glare` | 115 |
| `blur` | 114 |
| `occlusion` | 40 |
