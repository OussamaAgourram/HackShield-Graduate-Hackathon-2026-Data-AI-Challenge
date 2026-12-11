# Evaluation protocol

Everything below is reproducible with `python -m vericlaim eval` (about 3 minutes on 2 CPUs) followed by
`scripts/supplementary_checks.py`, `scripts/make_results_md.py` and `scripts/make_figures.py`.

## 1. What is evaluated and against what

The supplied pack has only four labelled claims, which is enough to demonstrate behaviour but not to measure it. We therefore built a **seeded
synthetic claim generator** (`vericlaim/evaluation/generator.py`). Each claim is drawn from a **latent scenario**; the label comes from the scenario,
*not* from our detection thresholds:

| Scenario (weight) | Label: decision / route | Required clause |
|---|---|---|
| clean_collision (.34) | covered / automatic (undetermined / human_review if the amount exceeds the 10 000 EUR authority limit) | C-01, C-05 |
| missing_estimate (.07), missing_photo (.06), no_damage_photo (.04) | undetermined / human_review | C-03 |
| mechanical_failure (.08) | not_covered / automatic | C-02 |
| outside_period (.05), no_collision_cover (.04) | not_covered / automatic | C-01 |
| other_peril (.03) (fire, theft, glass...) | undetermined / human_review (contract is silent) | none |
| fraud_amount (.06), fraud_timeline (.06), fraud_composite (.04), fraud_zone_mismatch (.03), fraud_photo_date (.02) | undetermined / fraud_review | C-04 |

Claims are rendered as real files: French/English text estimates, text-layer PDFs (reportlab), scanned PNGs with noise/skew (for OCR), SVG damage
photos with a damage overlay, and a few raster photos with blur/darkness/EXIF dates. Noise deliberately overlaps (honest claimants sometimes declare
amounts that are 10-60 % off; subtle fraud sometimes leaves a weak trace; "hard" claims exist in every scenario) so that errors can happen.

## 2. Splits and the no-tuning rule

| Split | Seed | n | Allowed use |
|---|---|---|---|
| dev | 11 | 150 | debugging, threshold sensitivity grid, robustness debugging |
| test | 2026 | 300 | **final numbers only**; run once on frozen code (fingerprint `provenance.code_sha256` in `metrics.json`) |

Order of work: all development, bug fixing and the perturbation debugging used dev. The test split was generated from its seed, the code was frozen,
and `python -m vericlaim eval` was run once. We made no change to `vericlaim/` after seeing test results. Two things *were* added after the test run and are labelled as such:
the supplementary checks (`scripts/supplementary_checks.py`, which only reads) and one correction to our own metric definition (see 6).

The 26 test misses cluster in scenarios (zone mismatch, composite, amount) where the pipeline needs more than one weak signal to escalate to fraud review. Dev contained
the same scenarios; the gap between dev (fraud recall 0.79) and test (0.62) shows how much the scenario mix and the small n (68 fraud claims) move this number.

### Changes that dev results (or our own tests) caused

For transparency, these code changes were driven by dev failures or by our own robustness tests, before the final test run:

1. scanned estimates saved as PNG/JPG were classified as damage photos (scan extraction scored 0/21 on dev): now classified as documents when declared so or named like an estimate;
2. the generator's severity bands did not match the image agent's geometry (the generator now measures its own overlays through the same code, so labels are consistent);
3. a weak amount gap (10-25 %) made the consistency auditor say "ambiguous", which sent honest claimants to review: weak gaps no longer count as a contradiction;
4. the "no automatic payment on degraded evidence" invariant was applied to every decision, which also blocked legitimate declines: now only to `covered`;
5. a file that could not be processed (missing, unsupported, or an unknown extension declared as a "document") left the claim auto-approved: any attachment-level `invalid_input` now blocks automatic payment (found by the perturbation tests, fixed before the test run).

## 3. Metrics

* **Decision accuracy**: predicted decision equals the label. **Route accuracy**: predicted route equals the label (equals joint accuracy here, because the label route determines the decision).
* **False automatic approval**: label is not an automatic route, prediction is `covered` + `automatic`. **Missed review**: label needs review, system handled it automatically. **Unnecessary review**: label is automatic, system escalated.
* **Fraud, strict**: positive = seeded fraud, predicted positive = `fraud_review`. **Fraud, any review**: predicted positive = any non-automatic route (so precision is low by construction: missing-document claims are also reviewed). **AUC**: fraud score vs seeded-fraud label.
* **Citations that exist**: re-checked by code independent of the validator. **Citations that support the conclusion**: `scripts/supplementary_checks.py::supports`, a semantic check written separately from the validator's L3 (see 6).
* **Required-clause recall**: share of required clauses (per label) present in the record's citations.
* **Extraction exact match**: amount and date read from txt / PDF / OCR'd scans; image presence, severity and zone read from the generated SVG photos. Image extraction is measured on assets the generator draws from templates, so it is near-circular; it tests the geometry code, not a damage detector.
* **Latency**: wall-clock per claim, cold run (no cache), 2 CPUs, no network. **Cost**: the default pipeline makes no API call; the LLM-arbiter figure is an estimate from token counts at placeholder prices.

## 4. Baselines and ablations (test)

* *Always automatic*: approve everything. *Rules only*: all 13 fraud signals disabled (eligibility, evidence gaps, validation remain). *Amount-gap rule only*: only S01 enabled.
* *Leave-one-signal-out*: each signal S01-S13 disabled in turn.
* *Threshold sensitivity* (dev only): fraud_medium in {0.20..0.40} x fraud_high in {0.5..0.8}. The default thresholds (0.30 / 0.60) were set by design before this grid was run and were not changed by it.

## 5. Robustness

13 perturbations of clean claims (20 each, 260 claims): drop estimate / photos, corrupt / empty estimate, estimate without amount, incident before policy start, incident after the estimate date,
declared file missing, unknown policy, malformed date, unsupported attachment (audio), raster photo with no detector, blurred raster photo. Requirement: the **safe route**, the expected error state, and **no crash**.
Result states are asserted per perturbation in `vericlaim/evaluation/perturbations.py`.

## 6. Known weaknesses of the protocol

* **The generator is ours.** Both the data and the detectors come from the same authors, so the results show recovery of our latent model. A real-world claim mix will contain failure modes we did not imagine.
* **Labels for fraud scenarios assume a strict policy** (all five fraud scenarios must go to fraud review). The pipeline escalates a lone weak signal (e.g. zone mismatch only) to *human review* instead; counted as an error here, but it is the safe direction (nothing is paid).
* **Metric correction after the run.** Our first version of the "citations support the conclusion" check scored 290/300: it required a clause on every undetermined record, which wrongly flagged the 10 *explicit abstentions* (the contract has no clause for a fire / theft; the record says so). We corrected the definition (abstention allowed when eligibility is unknown and the reason says no clause applies), kept the 10 listed as "explicit abstentions", and report 300/300 with that qualifier.
* **Validator L3 coverage is partial.** Rationale steps for covered / not-covered decisions carry assertions on evidence attributes; the "contradictions" step of a fraud review cites its evidence but has no assertion.
* **Not measured:** real photos (VehiDE not run, no detector), real scanned PDFs, handwriting, languages other than FR/EN, multi-vehicle claims, adversarial manipulation of documents, calibration of the fraud weights, the LLM arbiter against a live model.
