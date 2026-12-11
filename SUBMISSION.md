# Checklist de rendu

Equipe **VibeSolve** - branche `BRANCH_VibeSolve` - challenge E2 (VeriClaim).

## A remettre

- [x] depot lisible avec instructions d'installation ; `README.md` (Windows, macOS, Linux) et `pyproject.toml`
- [x] prototype executable sur au moins un dossier complet ; `python -m vericlaim demo` traite les quatre cas de `data/synthetic-dataset/` et le dossier `data/sample-claim/` ; `python -m vericlaim serve` lance la demonstration web
- [x] schema ou contrat de l'EvidenceStore ; `contracts/evidence-store.schema.json` (inchange, extensions additives), modeles Pydantic dans `vericlaim/schemas.py`, schema de la decision dans `contracts/decision-record.schema.json`
- [x] au moins une decision avec citations verifiables ; `results/official/*.decision.json` et `results/example-decision.json`, verifiees par `vericlaim/validator.py` (identifiant existant, clause retrouvee, assertion vraie)
- [x] score de fraude et explication des signaux ; 13 signaux, poids et justification par preuve dans `vericlaim/agents/fraud_agent.py`, signaux retenus dans chaque decision (`fraud_signals`) et detail par signal dans chaque EvidenceStore (`fraud.hits`, `results/official/*.evidence-store.json`)
- [x] cas d'erreur ou de revue humaine ; etats `invalid_input`, `low_quality`, `extraction_failed`, `citation_invalid`, `needs_human_review`, `stage_failed` ; cas `CLM-SYN-002` et 13 perturbations dans `tests/test_robustness.py`
- [x] evaluation avec protocole et chiffres ; `docs/EVALUATION_PROTOCOL.md`, `results/evaluation/metrics.json`, `results/evaluation/RESULTS.md`, rapport `report/VeriClaim_Report.pdf`
- [x] limites, cout, latence et risques ; sections *Limitations and next steps* du `README.md` et sections 11 a 14 du rapport
- [x] presentation de 5 a 8 minutes ; preparee, presentee en direct lors de la soutenance
- [x] aucune donnee personnelle ni secret dans le depot ; aucune cle ni fichier `.env`, donnees synthetiques uniquement (seuls les noms et adresses universitaires de l'equipe figurent dans le rapport)

## Format de demonstration

1. Presenter le dossier entrant.
2. Montrer les sorties des specialistes.
3. Montrer l'EvidenceStore et les identifiants de preuves.
4. Afficher la decision, les citations et le score de fraude.
5. Executer un cas degrade et expliquer le comportement attendu.

Les cinq etapes se font dans la demonstration web (`python -m vericlaim serve`, http://127.0.0.1:8000) : choix du dossier, panneaux des specialistes, tableau de l'EvidenceStore, decision avec citations et score de fraude, menu *Degrade the file* pour les cas degrades.

## Questions de soutenance

- Quelle partie est deterministe et quelle partie est probabiliste ?
  Toute la chaine par defaut est deterministe (regles appliquees aux preuves). Seul l'OCR est statistique, et sa confiance est enregistree. L'arbitre LLM optionnel serait probabiliste, derriere le meme validateur.
- Comment empechez-vous l'arbitre d'utiliser une piece brute ?
  Sa seule entree est l'EvidenceStore. `tests/test_blind_arbiter.py` supprime les pieces brutes et obtient la meme decision ; `python -m vericlaim blind-check` le montre.
- Comment detectez-vous une citation inventee ?
  `vericlaim/validator.py` verifie que chaque identifiant existe, que chaque clause citee a ete retrouvee pour ce dossier et que les assertions sont vraies ; sinon la decision est rejetee (`citation_invalid`) et le dossier part en revue humaine.
- Quels cas doivent obligatoirement etre transmis a un humain ?
  Preuve manquante ou illisible, contrat muet, ambiguite ou risque moyen, montant superieur a 10 000 EUR, confiance inferieure a 0,70 ; les contradictions materielles et le risque eleve vont en revue fraude.
- Qu'avez-vous mesure, et quelles erreurs restent non mesurees ?
  Mesure : exactitude des decisions et des routes, paiements automatiques errones, triage fraude (AUC, precision, rappel), robustesse, citations, latence. Non mesure : photos reelles, fraude reelle, LLM en direct, documents falsifies, equite.
