# VeriClaim - explainable, traceable motor-insurance claim triage

HackShield Graduate Hackathon 2026, challenge E2 - team **VibeSolve**, branch `BRANCH_VibeSolve`.

VeriClaim receives a motor-insurance claim file (claim form, damage photos, repair estimate as text, PDF or
scan, policy and contract) and returns a decision that can be checked line by line:

- **decision**: `covered` (with the payable amount), `not_covered` or `undetermined`;
- **route**: `automatic`, `human_review` or `fraud_review`;
- **fraud-risk index** built from explainable signals, used to prioritise verification, never as an accusation;
- **rationale** in which every statement cites evidence ids and contract clauses, and a **draft letter**.

Specialist components read the files and record each finding as evidence with an id, a source and a confidence
in a shared **EvidenceStore** (the organisers' contract). The decision is taken by a **blind arbiter** that reads
the EvidenceStore only, never a raw file, and a **validator** rejects any decision that cites missing evidence, a
clause that was not retrieved, or a statement contradicted by the evidence.

## Results

Held-out synthetic test split (n = 300, seed 2026), code frozen before the run. Full details in
`results/evaluation/RESULTS.md`, `docs/EVALUATION_PROTOCOL.md` and `report/VeriClaim_Report.pdf`.

| Measure | Value |
| --- | --- |
| Four supplied cases and starter demo claim | all as expected: covered / human review (missing estimate) / fraud review / not covered, with the required clauses |
| Decision accuracy / route accuracy | 98.7 % / 90.0 % |
| False automatic approvals / missed reviews | 0 / 0 (baseline "always automatic": 193 false approvals) |
| Automatic / human review / fraud review | 52.7 % / 33.3 % / 14.0 % |
| Fraud index AUC; precision and recall of the fraud-review route | 0.992; 1.00 and 0.62 (recall 1.00 if any review route counts) |
| Citations that exist / that support the conclusion | 100 % / 100 % |
| Robustness suite (13 perturbations, 260 cases) | 0 crashes, 0 unsafe automatic payments |
| Latency per claim (2 CPU cores, no network) | mean 25 ms, median 4 ms, p95 230 ms |

**How to read these numbers.** The four supplied cases are the organisers' data. The 450 additional claims
(dev and test splits) are produced by our own seeded generator, because four cases cannot measure accuracy,
false positives or robustness. The results therefore measure how well the pipeline recovers the generator's
scenarios, not performance on real claims. See *Limitations*.

## Installation

Python 3.10 or newer.

Windows (PowerShell):

```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass   # only if activation is blocked; this window only
.venv\Scripts\Activate.ps1
pip install -e ".[api,eval,dev]"
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[api,eval,dev]"
```

Optional: the Tesseract OCR program reads scanned estimates (Windows installer from the UB Mannheim build,
`brew install tesseract`, or `sudo apt-get install tesseract-ocr`). Without it, scanned estimates are reported
as `low_quality` and the claim is sent to human review; nothing crashes.

## Running

| Command | What it does |
| --- | --- |
| `python -m vericlaim demo` | processes the four supplied cases and the starter demo claim; writes `results/official/` and `results/example-decision.json` |
| `python -m vericlaim run data/sample-claim` | processes one claim (a folder, a `claim.json`, or `data/synthetic-dataset/claims.json`); `--out DIR` saves the JSON outputs |
| `python -m vericlaim blind-check results/official/CLM-SYN-003.evidence-store.json` | runs the arbiter alone on a saved EvidenceStore, showing it needs no raw file |
| `python -m vericlaim serve` | web demo at http://127.0.0.1:8000: decision, fraud signals, citations, evidence table, trace, degraded-file selector, upload |
| `pytest` | 169 automated tests, offline |
| `python -m vericlaim eval` | regenerates the seeded dev and test splits and writes `results/evaluation/metrics.json` (a few minutes) |
| `python scripts/build_report.py` | rebuilds `report/VeriClaim_Report.pdf` from the results files |

After installation the `vericlaim` command can be used in place of `python -m vericlaim`.

## Architecture

![Architecture](docs/architecture.svg)

| Stage | Component | Method |
| --- | --- | --- |
| Intake | `ingest.py` | reads the nested demo layout and the flat dataset layout; validates dates, amounts, policy and files |
| Readers | `agents/form_agent.py`, `policy_agent.py` | bilingual (FR/EN) lexicon: negation-aware incident type, damage zones, dates, amounts |
| | `agents/document_agent.py` | estimate from text, PDF text layer, or Tesseract OCR for scans; total, date and zone |
| | `agents/image_agent.py` | SVG: damage area relative to the vehicle gives a severity band; raster: resolution, sharpness, brightness, EXIF date; detector interface for a trained model |
| Contract | `rag/contract.py`, `agents/clause_agent.py` | clause-aware retrieval, BM25 and TF-IDF fused by reciprocal rank fusion, abstention when no clause is relevant |
| Rules | `agents/eligibility_agent.py` | policy period, collision cover, mechanical-failure exclusion (clause C-02) |
| Risk | `agents/fraud_agent.py`, `consistency_agent.py` | 13 signals (amount gap, estimate dated before the incident, zone mismatch, early claim, late report, history...) combined by noisy-OR; cross-modal consistency |
| Decision | `agents/arbiter.py` | ordered rules over the EvidenceStore only; optional LLM backend behind the same validator |
| Control | `validator.py` | ids exist, clauses retrieved, assertions true; decision invariants (no payment with degraded evidence or non-low risk) |
| Output | `orchestrator.py`, `letter.py` | decision record (JSON Schema in `contracts/`), stage trace, draft letter |

The orchestrator is deterministic Python: a fixed graph, with the document and image readers running in
parallel. A component that fails produces a `stage_failed` error instead of stopping the run.

**Error states.** `invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`,
`needs_human_review`, `stage_failed`. Any error that leaves evidence unusable blocks automatic payment.

**Routing.** A contract exclusion gives `not_covered`. High fraud risk or a material contradiction (for example
an estimate dated before the incident) gives `fraud_review`. Missing or degraded evidence, ambiguity, an
amount above 10 000 EUR or low confidence gives `human_review`. Otherwise the claim is `covered` and paid
automatically: estimate minus deductible. All thresholds are in `vericlaim/config.py`.

## Data

| Source | Use |
| --- | --- |
| `data/synthetic-dataset/` (organisers) | four claims, policies, contract, expected results: functional acceptance |
| `data/sample-claim/` (organisers) | demo claim with three photos and an estimate |
| `data/vericlaim/policies-extra.json` | policy `POL-SYN-001`, referenced by the demo claim but absent from the starter policies; its dates (2026-01-01 to 2026-12-31) are our assumption |
| Seeded generator (`vericlaim/evaluation/`) | 150 dev and 300 test claims written as real files (text, PDF, scans, SVG and raster photos) with 13 scenarios and noise; `data/generated/` is not committed and is regenerated by `python -m vericlaim eval --regenerate` |
| VehiDE | recommended by the organisers; not used (not reachable from our development environment) |

## Limitations and next steps

- Evaluation data beyond the four supplied cases is generated by us; real claims will contain cases the
  generator does not cover.
- No trained damage detector is bundled. Real photographs are reported as "not assessed" and the claim goes to
  human review. Next step: train a detector on VehiDE and plug it into the existing `DamageDetector` interface.
- Fraud weights and thresholds are expert priors, not calibrated. Hard fraud patterns reach the fraud-review
  route in a minority of cases; the others are sent to human review with their signals listed.
- Contract retrieval is lexical; a long contract would need embeddings and re-ranking.
- The optional LLM arbiter is tested with scripted responses only, not against a live model.
- The fraud-review "contradictions" rationale step cites its evidence but carries no machine-checked assertion.

## Repository layout

```text
vericlaim/      pipeline: intake, agents, retrieval, arbiter, validator, orchestrator, CLI, API, web demo, evaluation
contracts/      evidence-store.schema.json (organisers) and decision-record.schema.json (ours)
data/vericlaim/ additional policy record
tests/          169 pytest tests
results/        official/ (decision and EvidenceStore per supplied case), evaluation/ (metrics, predictions, errors)
docs/           evaluation protocol, architecture diagram
notebooks/      01_arbiter.ipynb: walkthrough of the arbiter and the validator on the supplied cases
report/         PDF report, figures, team.json
scripts/        figures, results summary, supplementary checks, report builder
```

## Tools and external services

No external AI service or API key is needed to install, test or run the prototype. The team used an AI
coding assistant (Claude, Anthropic) during development for implementation support and code review; design
choices, tests and results were reviewed and validated by the team.

## Development history

| Commit | Content |
| --- | --- |
| Part 1 | foundations: settings, data contracts, extra policy record |
| Part 2 | claim intake and specialist readers |
| Part 3 | contract retrieval, eligibility, fraud and consistency |
| Part 4 | blind arbiter, citation validator, orchestrator, command line |
| Part 5 | evaluation harness, API and web demo |
| Part 6 | documentation, report, figures and walkthrough notebook |

---

# Starter kit (original README)

# VeriClaim Hackathon

VeriClaim est un prototype de tri et d'arbitrage de sinistres d'assurance. Le systeme recoit un dossier de sinistre automobile et produit une decision traceable, un score de risque de fraude et un projet de lettre.

Ce depot est le kit de depart des equipes. Il contient le sujet, le perimetre recommande, les contrats d'echange, un dossier de demonstration et la grille d'evaluation.

## Demarrage rapide

1. Lire [BRIEF.md](BRIEF.md), puis choisir un niveau d'ambition.
2. Prendre connaissance du contrat [contracts/evidence-store.schema.json](contracts/evidence-store.schema.json).
3. Executer la chaine sur [data/sample-claim](data/sample-claim/).
4. Mesurer le resultat avec [EVALUATION.md](EVALUATION.md).
5. Pour noter les equipes, suivre [EVALUATOR_GUIDE.md](EVALUATOR_GUIDE.md).
6. Completer [SUBMISSION.md](SUBMISSION.md) avant la soutenance.
7. Pour le workflow des branches et les acces directs, suivre [COLLABORATION.md](COLLABORATION.md).
8. Pour les resultats et metriques a fournir, suivre [RESULTS_EXPECTATIONS.md](RESULTS_EXPECTATIONS.md).

## Travail demande aux equipes

Construire un prototype qui transforme un dossier de sinistre automobile en decision exploitable et verifiable.

Le prototype doit au minimum :

- recevoir et valider un dossier de sinistre ;
- analyser au moins deux modalites, par exemple formulaire + image ou formulaire + document ;
- produire des conclusions structurees dans l'EvidenceStore ;
- rechercher les clauses pertinentes du contrat et citer les preuves utilisees ;
- calculer un score de risque de fraude avec des signaux explicables ;
- prendre une decision ou orienter le dossier vers une revue humaine ;
- gerer au moins un fichier manquant, une information contradictoire ou une sortie invalide ;
- fournir une demonstration, des tests et des mesures ;
- documenter les choix techniques, les limites, la latence et le cout estime.

Les equipes peuvent choisir le niveau de base, intermediaire ou avance decrit dans [BRIEF.md](BRIEF.md). Elles doivent privilegier une chaine complete et mesuree plutot qu'une couverture superficielle de toutes les modalites.

## Dataset principal recommande

Le projet recommande **VehiDE** pour l'analyse des dommages automobiles. Il contient environ 13 945 photos haute resolution et plus de 32 000 instances annotees. La page du dataset indique une licence Apache 2.0. Les instructions de telechargement reproductibles sont dans [data/vehide/README.md](data/vehide/README.md).

Les images ne sont pas incluses dans GitHub en raison de leur taille ; chaque equipe les telecharge localement.

Le pack de cas synthetiques inclut aussi des declarations, polices, clauses de contrat et resultats attendus pour tester le flux complet : [data/synthetic-dataset/README.md](data/synthetic-dataset/README.md).



## Principes non negociables

- Les donnees de demonstration sont synthetiques : ne jamais deposer de donnees personnelles reelles.
- L'arbitre ne lit que l'EvidenceStore, jamais les pieces brutes.
- Toute affirmation de decision doit citer un `evidence_id` existant.
- Une sortie invalide doit etre rejetee explicitement et rester observable.
- Les secrets restent dans un fichier `.env` local et ne sont jamais commites.

## Structure

```text
BRIEF.md                 Sujet et objectifs
ARCHITECTURE.md          Architecture cible et flux de demo
DATASETS.md              Donnees autorisees et regles de confidentialite
EVALUATION.md            Mesures et grille de notation
SUBMISSION.md            Checklist de rendu des equipes
EVALUATOR_GUIDE.md       Procedure de notation commune
contracts/               Contrats JSON de l'interface entre agents
data/sample-claim/       Dossier synthetique de demonstration
data/synthetic-dataset/  Cas, polices et contrat synthetiques
data/vehide/             Instructions pour le dataset image principal
```

## Services optionnels

Une implementation locale est acceptable. Les services suivants sont facultatifs : un fournisseur LLM, Supabase pour la persistance et Langfuse pour la tracabilite. Les equipes doivent documenter leurs choix et les limites de leur prototype.

## Licence des donnees

Chaque equipe doit verifier la licence des jeux de donnees externes utilises et l'indiquer dans sa presentation. Le dossier `data/sample-claim` est synthetique et fourni uniquement pour la demonstration.