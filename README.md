# VeriClaim - explainable claim triage (HackShield 2026, challenge E2)

This branch builds the prototype in parts. Each part is pushed only when it installs, passes its tests
and is documented. The organisers' original README is kept unchanged below.

## Status

| Part | Content | State |
| --- | --- | --- |
| 1 | Foundations: settings, data contracts, extra policy record | done |
| 2 | Intake: claim validation and bilingual text parsing | next |
| 3 | Specialist readers: form, policy, estimate (text, PDF, OCR), photos | planned |
| 4 | Contract retrieval (RAG) and eligibility rules | planned |
| 5 | Fraud signals and consistency checks | planned |
| 6 | Blind arbiter, citation validator, orchestrator | planned |
| 7 | Command line, API and web demo | planned |
| 8 | Evaluation: test split, perturbations, metrics | planned |
| 9 | Report and full documentation | planned |

## Install

Python 3.10 or newer. Part 1 tested on Windows (Python 3.12) and Linux (Python 3.11).

Windows (PowerShell):

```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass   # only if activation is blocked; this window only
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Part 1 - foundations

| File | Role |
| --- | --- |
| `pyproject.toml` | makes the project installable (`pip install -e .`) and lists its dependencies |
| `vericlaim/config.py` | every file path and every threshold that can change a decision, in one place (frozen at run time) |
| `vericlaim/schemas.py` | typed data models: claim, evidence, EvidenceStore, error states, decision record |
| `contracts/decision-record.schema.json` | JSON Schema of our final decision, generated from `DecisionRecord` |
| `data/vericlaim/policies-extra.json` | adds policy `POL-SYN-001`, used by the starter demo claim but absent from the starter policies |
| `tests/test_foundations.py` | checks the points below |

Technical choices:

- **The organisers' EvidenceStore contract is kept as is.** Our model validates against
  `contracts/evidence-store.schema.json`; we only *add* fields (`errors`, fraud signal details,
  consistency issues), never change required ones. The test suite loads the organisers' own example
  store and checks it passes their schema.
- **Malformed evidence is rejected at creation**: ids must match `ev-[a-z0-9-]+`, confidence must be
  between 0 and 1, source types are those of the contract, and an id cannot be used twice.
- **Explicit error states** (`invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`,
  `needs_human_review`, plus `stage_failed` when a component crashes). An error that makes a piece of
  evidence unusable blocks automatic payment.
- **All thresholds live in `config.py`** so business rules are visible and documented. They are our
  priors, not calibrated values.

## Tools and external services

No external AI service or API key is needed to install, test or run this part. The team used an AI
coding assistant (Claude, Anthropic) during development for implementation support and code review;
design choices, tests and results were reviewed and validated by the team.

Assumption: the effective dates of `POL-SYN-001` (2026-01-01 to 2026-12-31) are ours, copied from
`POL-SYN-AUTO-001`; the starter kit does not give them.

---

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