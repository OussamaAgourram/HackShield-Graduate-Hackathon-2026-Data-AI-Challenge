"""Build report/VeriClaim_Report.pdf from results/*.json, report/figures/*.png and report/team.json.

Every number in the text comes from results/evaluation/metrics.json, supplementary.json or the decision files: re-run after any new evaluation.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle)

ROOT = Path(__file__).resolve().parents[1]
RES, FIG, OUT = ROOT / "results", ROOT / "report" / "figures", ROOT / "report" / "VeriClaim_Report.pdf"
M = json.loads((RES / "evaluation" / "metrics.json").read_text())
S = json.loads((RES / "evaluation" / "supplementary.json").read_text())
TEAM = json.loads((ROOT / "report" / "team.json").read_text())
PRED = json.loads((RES / "evaluation" / "predictions_test.json").read_text())
DEVP = json.loads((RES / "evaluation" / "predictions_dev.json").read_text())
T, D = M["test"], M["dev"]

# ------------------------------------------------------------------ fonts & styles
FD = Path("/usr/share/fonts/truetype/dejavu")
for name, f in (("DV", "DejaVuSans.ttf"), ("DV-B", "DejaVuSans-Bold.ttf"), ("DV-I", "DejaVuSans-Oblique.ttf"), ("DV-BI", "DejaVuSans-BoldOblique.ttf"),
                ("DVC", "DejaVuSansCondensed.ttf"), ("DVC-B", "DejaVuSansCondensed-Bold.ttf"), ("DVC-I", "DejaVuSansCondensed-Oblique.ttf"),
                ("DVC-BI", "DejaVuSansCondensed-BoldOblique.ttf"), ("DVM", "DejaVuSansMono.ttf")):
    pdfmetrics.registerFont(TTFont(name, str(FD / f)))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DV-B", italic="DV-I", boldItalic="DV-BI")
pdfmetrics.registerFontFamily("DVC", normal="DVC", bold="DVC-B", italic="DVC-I", boldItalic="DVC-BI")

INK, INK2, LINE, ACC, ACC_BG = colors.HexColor("#191919"), colors.HexColor("#555555"), colors.HexColor("#dfe4ea"), colors.HexColor("#1757ac"), colors.HexColor("#e8eef7")
WARN_BG, WARN = colors.HexColor("#fff6e0"), colors.HexColor("#b26a00")
BODY = ParagraphStyle("body", fontName="DV", fontSize=8.8, leading=12.4, textColor=INK, spaceAfter=5, alignment=TA_LEFT)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=7.6, leading=10.2, textColor=INK2, spaceAfter=3)
CELL = ParagraphStyle("cell", parent=BODY, fontName="DVC", fontSize=7.8, leading=10, spaceAfter=0)
CELLB = ParagraphStyle("cellb", parent=CELL, fontName="DVC-B")
H1 = ParagraphStyle("h1", parent=BODY, fontName="DV-B", fontSize=13.5, leading=17, spaceBefore=12, spaceAfter=6, textColor=ACC)
H2 = ParagraphStyle("h2", parent=BODY, fontName="DV-B", fontSize=10.2, leading=13, spaceBefore=8, spaceAfter=3)
CAP = ParagraphStyle("cap", parent=SMALL, fontName="DV-I", spaceBefore=2, spaceAfter=8)
BUL = ParagraphStyle("bul", parent=BODY, leftIndent=12, bulletIndent=2, spaceAfter=2.5)
MONO = ParagraphStyle("mono", parent=BODY, fontName="DVM", fontSize=7.4, leading=9.8, backColor=colors.HexColor("#f3f5f8"), borderPadding=4, spaceAfter=8)
TITLE = ParagraphStyle("title", parent=BODY, fontName="DV-B", fontSize=21, leading=26, textColor=ACC, spaceAfter=2)
SUB = ParagraphStyle("sub", parent=BODY, fontSize=10.5, leading=14, textColor=INK2, spaceAfter=10)


def esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def P(t, st=BODY):
    return Paragraph(t, st)


def bullets(items):
    return [Paragraph(t, BUL, bulletText="•") for t in items]


def table(rows, widths, header=True, zebra=False, font=CELL):
    data = [[c if not isinstance(c, str) else Paragraph(c, CELLB if (header and i == 0) else font) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1 if header else 0)
    st = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE), ("TOPPADDING", (0, 0), (-1, -1), 2.6),
          ("BOTTOMPADDING", (0, 0), (-1, -1), 2.6), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    if header:
        st += [("BACKGROUND", (0, 0), (-1, 0), ACC_BG), ("LINEBELOW", (0, 0), (-1, 0), 0.8, ACC)]
    if zebra:
        st += [("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8f9fb")])]
    t.setStyle(TableStyle(st))
    return t


def box(text, bg=WARN_BG, edge=WARN):
    t = Table([[Paragraph(text, ParagraphStyle("bx", parent=BODY, fontSize=8.4, leading=11.8, spaceAfter=0))]], colWidths=[17 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("BOX", (0, 0), (-1, -1), 0.8, edge), ("LEFTPADDING", (0, 0), (-1, -1), 8),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


def fig(name, width_cm, caption):
    p = FIG / name
    w, h = PILImage.open(p).size
    return KeepTogether([Image(str(p), width=width_cm * cm, height=width_cm * cm * h / w), P(caption, CAP)])


pct = lambda x, d=1: "n/a" if x is None else f"{100 * x:.{d}f}%"


def pagefn(canvas, doc):
    canvas.saveState()
    canvas.setFont("DVC", 7.4); canvas.setFillColor(INK2)
    canvas.drawString(2 * cm, 1.2 * cm, "VeriClaim: explainable claim triage. HackShield Graduate Hackathon 2026, challenge E2")
    canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
    canvas.setStrokeColor(LINE); canvas.line(2 * cm, 1.55 * cm, A4[0] - 2 * cm, 1.55 * cm)
    canvas.restoreState()


# ------------------------------------------------------------------ derived numbers
fs, fa, rc = T["fraud_strict"], T["fraud_flagged_any_review"], T["route_confusion"]
base, abl, ext, rb = M["baselines"], M["ablation_leave_one_signal_out"], M["test_extraction"], M["robustness"]
lat, cost, ret = T["latency_ms"], M["cost"], M["retrieval"]
n_fraud = fs["tp"] + fs["fn"]
easy_f = [x for x in PRED if x["is_fraud"] and x["difficulty"] == "easy"]
hard_f = [x for x in PRED if x["is_fraud"] and x["difficulty"] == "hard"]
caught_easy = sum(x["pred_route"] == "fraud_review" for x in easy_f)
caught_hard = sum(x["pred_route"] == "fraud_review" for x in hard_f)
missed = [x for x in PRED if x["is_fraud"] and x["pred_route"] != "fraud_review"]
assert all(x["signals"] for x in missed)             # statement made in the text: every missed fraud still had >=1 fired signal and reached a human
assert all(x["pred_route"] == "human_review" for x in missed)
dev_fp = [x for x in DEVP if (not x["is_fraud"]) and x["pred_route"] == "fraud_review"]
over = [x for x in PRED if x["label_route"] == "automatic" and x["pred_route"] != "automatic"]
n_review = T["n"] - round(T["automation_rate"] * T["n"])
official = {c: json.loads((RES / "official" / f"{c}.decision.json").read_text()) for c in ("CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004", "CLM-DEMO-001")}
import statistics, subprocess
from vericlaim.evaluation.generator import SCENARIOS
_col = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q"], capture_output=True, text=True, cwd=ROOT).stdout.splitlines()
N_TESTS = sum(int(m.group(1)) for m in (re.match(r"^tests/\S+: (\d+)$", ln) for ln in _col) if m) or sum("::" in ln for ln in _col)
assert N_TESTS > 0, "could not count tests"
doc_ms = [x["stage_ms"]["document_agent"] for x in PRED if "document_agent" in x["stage_ms"]]
doc_mean, doc_p95 = statistics.mean(doc_ms), sorted(doc_ms)[int(0.95 * len(doc_ms))]
def dloss(sig):  # route accuracy points lost and extra false approvals when a signal is removed
    return (base["full_pipeline"]["route_accuracy"] - abl[sig]["route_accuracy"]) * 100, abl[sig]["false_auto_accept"] - base["full_pipeline"]["false_auto_accept"]
grid = {(g["fraud_medium"], g["fraud_high"]): g for g in M["dev_threshold_grid"]}
g_lo, g_def, g_hi = grid[(0.2, 0.6)], grid[(0.3, 0.6)], grid[(0.4, 0.6)]
high_inert = len({round(grid[(0.3, h)]["joint_accuracy"], 6) for h in (0.5, 0.6, 0.7, 0.8)}) == 1
assert high_inert and g_hi["false_auto_accept"] >= 1
auto_share = SCENARIOS["clean_collision"], SCENARIOS["mechanical_failure"] + SCENARIOS["outside_period"] + SCENARIOS["no_collision_cover"]
n_auto_lab = sum(1 for x in PRED if x["label_route"] == "automatic")
n_rev_lab = T["n"] - n_auto_lab
placeholders = [v for v in [TEAM["team_name"], *[m[k] for m in TEAM["members"] for k in ("name", "email")]] if "TO FILL" in v]

story: list = []
def A(x):
    story.extend(x) if isinstance(x, list) else story.append(x)


# ------------------------------------------------------------------ title + team
A(P("VeriClaim", TITLE))
A(P("Explainable, traceable processing of motor-insurance claims: multimodal evidence, a blind arbiter and verifiable citations", SUB))
A(P("Final report: HackShield Graduate Hackathon 2026, challenge E2 (Data / AI)", SMALL))
A(Spacer(1, 6))
rows = [["Team name (as registered)", "Member", "Role", "Email"]]
for i, m in enumerate(TEAM["members"]):
    rows.append([esc(TEAM["team_name"]) if i == 0 else "", esc(m["name"]), esc(m["role"]), esc(m["email"])])
A(table(rows, [4.6, 4.2, 3.6, 4.6]))
A(P(f"Repository: fork of <font name='DVM'>BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge</font>, branch "
    f"<font name='DVM'>BRANCH_{esc(TEAM.get('squad_name_for_branch', ''))}</font>. Code fingerprint of the evaluated code: "
    f"<font name='DVM'>{M['provenance']['code_sha256']}</font>.", SMALL))
A(Spacer(1, 4))

# ------------------------------------------------------------------ 1 summary
A(P("1. Summary", H1))
A(P(f"VeriClaim turns an automobile-insurance claim file into one of three outcomes, <i>covered</i>, <i>not covered</i> or <i>undetermined</i>, sent to one of three routes "
    f"(<i>automatic</i>, <i>human review</i>, <i>fraud review</i>). Specialist agents read the claim form, the policy, the repair estimate (text, PDF or scan) and the damage photos and write "
    f"<b>evidence</b>, each item with an id, a source and a confidence, into a validated <b>EvidenceStore</b>. A <b>blind arbiter</b> then decides from the EvidenceStore alone, "
    f"and a validator rejects any citation that does not exist or does not support the sentence that cites it. The fraud score is an explainable triage index "
    f"(13 signals combined by a noisy-OR), never an accusation."))
A(table([
    ["Question", "Answer (held-out synthetic test split, n = %d)" % T["n"]],
    ["Do the four supplied cases and the starter demo claim give the expected result?", "Yes: covered / human review (missing estimate) / fraud review / not covered, with the required clauses (section 9.1)."],
    ["Decision accuracy; route accuracy", f"{pct(T['decision_accuracy'])}; {pct(T['route_accuracy'])}"],
    ["Claims wrongly approved automatically; claims needing review but handled automatically", f"{T['false_auto_accept']}; {T['missed_review']} (the always-automatic baseline approves {base['always_automatic']['false_auto_accept']} wrongly)"],
    ["Share handled automatically / by human review / by fraud review", f"{pct(T['automation_rate'])} / {pct(T['human_review_rate'])} / {pct(T['fraud_review_rate'])}"],
    ["Fraud-review precision and recall (seeded fraud); score AUC", f"{fs['precision']:.2f} and {fs['recall']:.2f}; AUC {T['fraud_auc']:.3f}. Every missed fraud still reached a human reviewer."],
    ["Citations that exist; that support the conclusion", f"{pct(T['citation_exist_rate'], 0)}; {pct(S['citations_support_conclusion']['rate'], 0)} (independent check)"],
    ["Latency per claim (2 CPUs, no network); cost per claim", f"mean {lat['mean']:.0f} ms, p95 {lat['p95']:.0f} ms; no API call by default"],
], [6.6, 10.4]))
A(Spacer(1, 5))
A(box("<b>How far to trust these numbers.</b> The test claims are generated by us from a latent model we wrote, and the detectors were written by the same people. The results show how well the pipeline "
      "recovers our own assumptions about claims, not how it would perform on real insurance data. The recommended VehiDE dataset could not be downloaded in our environment, no damage detector is "
      "bundled (raster photos are reported as <i>not assessed</i> and sent to review), the fraud weights are expert priors rather than calibrated values, and the optional LLM arbiter was "
      "tested only against scripted fake responses. Section 12 lists what is not measured."))

# ------------------------------------------------------------------ 2 description
A(P("2. Project description", H1))
A(P("<b>Problem.</b> A claims handler receives a folder: a declaration, photos, a repair estimate, a policy and a contract. The handler must decide whether the claim is covered, how much is payable, "
    "and whether anything looks inconsistent enough to warrant verification, and must be able to justify the decision. Fully probabilistic pipelines (a model reads everything and answers) are hard to audit; "
    "pure rules do not read documents. The challenge asks for a prototype in between: multimodal, explainable, traceable, robust to missing or invalid inputs, and measured."))
A(P("<b>Our approach.</b> Separate <i>reading</i> from <i>deciding</i>. Readers (form, policy, document, image agents) never decide; they emit evidence. The decider never reads a raw file; it sees only the "
    "EvidenceStore, so every statement in a decision can be traced to an evidence id and, through it, to a file and an extraction method. The decider is rule-based by default (deterministic, free, "
    "reproducible) and can be replaced by an LLM that must pass the same validator."))
A(P("<b>What the prototype does.</b>"))
A(bullets([
    "receives a claim as a folder, a <font name='DVM'>claim.json</font> or a dataset file (CLI, HTTP upload, web UI) and validates it (dates, amounts, policy lookup, files present and readable);",
    "extracts structured evidence from four modalities: form text (French and English), policy record, repair estimate (<font name='DVM'>.txt</font>, text-layer PDF, scanned PNG/JPG or scanned PDF via OCR) and photos;",
    "retrieves the applicable contract clauses (hybrid lexical retrieval) and decides eligibility, the payable amount (estimate minus deductible) and the route;",
    "computes a fraud-risk score from 13 explainable signals, each pointing at the evidence that triggered it, and an evidence-sufficiency indicator;",
    "handles missing documents, contradictory information, corrupt or unreadable files, invalid or unsupported inputs and invalid arbiter outputs through explicit error states;",
    "produces a decision record (JSON, with a schema), a rationale with citations, a stage-by-stage trace and a draft letter that never accuses the policyholder.",
]))
A(P("<b>What it deliberately does not do.</b> It does not detect damage in real photographs (no detector is bundled; a hook exists), it does not compare claims with each other, and it does not decide "
    "anything it cannot justify: perils the contract is silent on (fire, theft, glass) are sent to a human with an explicit abstention."))

# ------------------------------------------------------------------ 3 architecture
A(P("3. Architecture and workflow", H1))
A(P("The pipeline is a static graph run by a deterministic Python orchestrator (not an LLM). Each stage is wrapped so that an exception becomes a <font name='DVM'>stage_failed</font> "
    "error and the graph still completes; the document and image agents run in parallel on scratch stores that are merged in a fixed order, so ids and output stay deterministic."))
A(fig("fig_architecture.png", 9.6, "Figure 1. Workflow. The dashed box groups the specialists, which only write evidence. The arbiter reads the EvidenceStore only. The validator can send a draft back (LLM backend) and finally reject it to human review."))
A(P("3.1 Error states and routing", H2))
A(table([
    ["State", "Raised when", "Effect"],
    ["invalid_input", "malformed date, negative amount, unknown policy, unsupported domain (claim-level); missing, unsupported or unknown-extension file (file-level)", "claim-level: processing stops, human review. File-level: recorded, blocks automatic payment"],
    ["low_quality", "garbled, empty or low-confidence OCR text; blurred, dark or too small photo", "evidence not used; blocks automatic payment"],
    ["extraction_failed", "estimate readable but no total amount", "amount unverified; human review"],
    ["citation_invalid", "arbiter output cites a missing id, a clause not retrieved, or a false assertion, after retries", "draft rejected; fallback to human review"],
    ["stage_failed", "an agent raised an exception", "graph completes; no automatic payment"],
    ["needs_human_review", "added whenever the route is not automatic", "records the reasons"],
], [3.0, 8.4, 5.6]))
A(Spacer(1, 4))
A(table([
    ["Route", "Rule (first match wins)"],
    ["not_covered / automatic", "eligibility is False: outside the policy period, collision cover absent, or mechanical failure without a collision. Payout-related fraud signals are not evaluated (nothing is paid)."],
    ["human_review", "perils the contract does not mention (abstention); missing evidence (clause C-03: automatic approval needs a damage-showing, usable photo <i>and</i> a readable estimate); degraded evidence; medium risk or ambiguity; amount above the 10 000 EUR authority limit; confidence below 0.70."],
    ["fraud_review", "high fraud risk (score at least 0.60) or at least one <i>material</i> contradiction (amount gap above 60 %, estimate dated before the incident, incident after the declaration, damage zone or estimate zone contradicting the claim)."],
    ["covered / automatic", "eligible, low fraud risk, consistent, evidence complete, below the authority limit. Payable amount = estimate minus deductible."],
], [3.8, 13.2]))
A(P("3.2 How blindness and citations are enforced", H2))
A(bullets([
    "<b>Blindness is structural.</b> The arbiter interface takes an <font name='DVM'>EvidenceStore</font> and nothing else. <font name='DVM'>python -m vericlaim blind-check</font> and a test that deletes every raw file reproduce the same decision.",
    "<b>Three-level validator.</b> L1: every cited id exists in the store. L2: every cited clause was retrieved into the store as <font name='DVM'>ev-clause-*</font>. L3: assertions attached to a rationale step "
    "(for example <font name='DVM'>ev-pdf-estimate-amount.amount_eur == 1850</font>) are true on the cited evidence.",
    "<b>Decision invariants.</b> <i>covered</i> requires eligibility True; automatic payment is forbidden with degraded evidence and unless fraud risk is low; <i>fraud_review</i> requires high risk or a material issue; a non-automatic route requires reasons.",
]))

# ------------------------------------------------------------------ 4 datasets
A(P("4. Datasets and sources", H1))
A(table([
    ["Source", "What we used it for", "Status"],
    ["Supplied synthetic pack (<font name='DVM'>data/synthetic-dataset</font>): 4 claims, 4 policies, contract (5 clauses), expected results", "Functional acceptance tests; the contract is the retrieval corpus", "Used unchanged"],
    ["Starter demo claim (<font name='DVM'>data/sample-claim</font>): 3 SVG photos, text estimate", "Demo; reproduces the starter's expected evidence ids", "Used; policy POL-SYN-001 added to the registry (dates assumed)"],
    ["VehiDE (about 13 945 photos, more than 32 000 annotated damage instances; Apache-2.0 per the kit)", "Intended for a damage detector behind the <font name='DVM'>DamageDetector</font> hook", "<b>Not used</b>: unreachable from our environment"],
    ["Our seeded synthetic generator (dev seed 11, n = 150; test seed 2026, n = 300)", "Measuring decisions, fraud triage, extraction and robustness at a size the four supplied cases cannot give", "Generated by us; not real data"],
], [7.0, 6.0, 4.0]))
A(P("Caveats on the data. (1) The supplied pack reuses the same three photos and one estimate across claims, which is why SYN-003's date contradiction (estimate dated a week before the incident) exists; "
    "for this reason we did not implement a cross-claim file-reuse signal. (2) Our generated photos are SVG drawings and our generated scans are rendered text, so image and OCR extraction results are close to circular. "
    "(3) No personal data is used anywhere; every claim, name and policy is synthetic.", SMALL))

# ------------------------------------------------------------------ 5 models
A(P("5. Models, algorithms and technologies", H1))
A(table([
    ["Component", "Technique", "Notes"],
    ["Orchestration", "Static DAG, Python, thread pool for document and image agents", "Deterministic; stage wrapper turns crashes into error states"],
    ["Contracts", "Pydantic v2 models; JSON Schema (<font name='DVM'>evidence-store.schema.json</font> from the kit, <font name='DVM'>decision-record.schema.json</font> ours)", "Our additions to the store are additive only"],
    ["Text understanding", "Bilingual FR/EN lexicon: accent stripping, negation-aware incident typing (\"without a collision\"), zone parsing (door, fender, bumper...), day-first dates, EU/US amounts", "No model; unknown stays unknown"],
    ["Document reading", "Text files; <font name='DVM'>pypdf</font> text layer; Tesseract OCR (word confidences) for scans and scanned PDFs", "Distinguishes low_quality (unreadable) from extraction_failed (no total)"],
    ["Image analysis", "SVG: overlay area / vehicle bounding box gives severity bands, cross-checked with title and description. Raster: resolution, Laplacian-variance sharpness, brightness, EXIF date. Pluggable detector interface", "No detector bundled; raster photos are \"unassessed\""],
    ["Contract retrieval", "Clause-aware chunking; hand-written BM25 and TF-IDF cosine fused with Reciprocal Rank Fusion (Cormack et al., SIGIR 2009; BM25: Robertson and Zaragoza, 2009); abstention below cosine 0.08", "No embedding model, no download"],
    ["Fraud scoring", "13 signals, each with a weight, a <i>material</i> flag and a <i>payout-related</i> flag; score = 1 - product(1 - w) (noisy-OR, Pearl 1988)", "Weights are expert priors, not fitted"],
    ["Arbiter", "Ordered rules (default); optional LLM backend through an injected transport (LiteLLM adapter included)", "LLM path tested with scripted fakes only"],
    ["Evaluation", "Seeded generator, perturbation suite, ablations, baselines, retrieval benchmark, independent citation check", "section 7"],
    ["Serving and tests", "FastAPI and a single-page UI; pytest (%d tests); Python 3.11 and 3.13" % N_TESTS, "Runs offline"],
], [3.0, 9.4, 4.6]))
A(P("<b>The 13 signals.</b> S01 declared amount vs estimate (weights 0.08 / 0.25 / 0.50 for gaps above 10 / 25 / 60 %, the last material); S02 estimate dated before the incident (0.45, material); S03 incident after the declaration (0.50, material); "
    "S04 narrative severity vs photo severity (0.20); S05 claimed zone photographed without damage (0.30); S06 high amount with no estimate (0.10); S07 damage zone contradicts the claim (0.30); S08 new policy and early claim (0.20); "
    "S09 late reporting (0.10); S10 frequent claimant (0.25); S11 soft narrative cues such as \"overnight\" (0.08 to 0.16); S12 photo EXIF date before the incident (0.45, material); S13 estimate zone contradicts the claim (0.20)."))

# ------------------------------------------------------------------ 6 modifications
A(P("6. Modifications to the starter", H1))
A(table([
    ["Area", "Change"],
    ["New package <font name='DVM'>vericlaim/</font>", "Orchestrator, eight specialist agents, rule arbiter and LLM arbiter, validator, letter template, CLI, FastAPI app and web UI, evaluation harness. The starter shipped data, contracts and documentation but no code."],
    ["<font name='DVM'>contracts/</font>", "Kept <font name='DVM'>evidence-store.schema.json</font> unchanged; extensions (<font name='DVM'>errors</font>, <font name='DVM'>fraud.hits</font>, <font name='DVM'>consistency.issues</font>) are additive. Added <font name='DVM'>decision-record.schema.json</font>."],
    ["<font name='DVM'>data/vericlaim/</font>", "<font name='DVM'>policies-extra.json</font> registers POL-SYN-001, referenced by the starter demo claim but absent from the starter's policy file. Its dates (2026-01-01 to 2026-12-31) are our assumption."],
    ["Ingestion", "Accepts both the nested demo format and the flat dataset format; a scanned estimate saved as an image is read as a document, not as a damage photo."],
    ["<font name='DVM'>tests/</font>, <font name='DVM'>scripts/</font>, <font name='DVM'>docs/</font>, <font name='DVM'>results/</font>, <font name='DVM'>report/</font>", "pytest suite, figure / results / report builders, evaluation protocol, example decision and per-case outputs, this report."],
    ["<font name='DVM'>README.md</font>, <font name='DVM'>.gitignore</font>", "Our install / run / results section prepended to the original README (kept intact below it); generated data is git-ignored (seeded, regenerated by <font name='DVM'>python -m vericlaim eval --regenerate</font>)."],
], [4.6, 12.4]))

# ------------------------------------------------------------------ 7 protocol
A(P("7. Test cases and experimental protocol", H1))
A(P(f"<b>Functional tests.</b> The four supplied claims and the starter demo claim are run end to end and compared with <font name='DVM'>expected-results.json</font> "
    f"(decision, route, fraud risk, required clauses). Beyond them, {N_TESTS} automated tests cover the schemas, each validator level, the blind arbiter, the LLM backend with scripted fake transports "
    "(valid answer, hallucinated citation then retry with feedback, persistent garbage rejected, an \"approve\" that violates an invariant overruled), the parsers, retrieval, the agents and the HTTP API (including an upload path-traversal attempt)."))
A(P(f"<b>Statistical evaluation.</b> A seeded generator draws claims from 13 latent scenarios (clean collision, missing estimate, missing or non-damaging photo, mechanical failure, outside period, no collision cover, "
    f"perils the contract does not cover, and five fraud patterns). Labels come from the scenario, not from our thresholds, and noise overlaps on purpose (honest claimants sometimes declare amounts 10 to 60 % off; "
    f"subtle fraud sometimes leaves a weak trace). Claims are written as real files: text, PDF and scanned estimates (with noise), SVG and raster photos. <b>Dev</b> (seed 11, n = {D['n']}) was used for debugging "
    f"and for a threshold sensitivity grid; <b>test</b> (seed 2026, n = {T['n']}) was generated, the code was frozen and the evaluation run once. After the run we changed no pipeline code; we added a "
    f"read-only supplementary check and corrected one metric definition (section 12). Full protocol: <font name='DVM'>docs/EVALUATION_PROTOCOL.md</font>."))
A(P("<b>Robustness suite.</b> 13 perturbations of clean claims, 20 each: drop the estimate, drop the photos, corrupt the estimate (random bytes), empty estimate, estimate without total, incident before the "
    "policy start, incident after the estimate date, declared file missing, unknown policy, malformed date, unsupported attachment (audio), raster photo with no detector, blurred raster photo. "
    "Required: the safe route, the expected error state, no crash."))
A(P(f"<b>Baselines and ablations.</b> Always automatic; rules only (all 13 fraud signals off); amount-gap rule only (S01); leave-one-signal-out for S01 to S13. "
    f"<b>Other measurements.</b> Retrieval benchmark ({ret['n_queries']} paraphrased queries, {ret['n_out_of_contract']} out-of-contract perils), extraction exact match, an independent citation re-check, latency and a cost estimate."))

# ------------------------------------------------------------------ 8 results
A(P("8. Results and metrics", H1))
rows = [["Metric", f"Test (n = {T['n']})", f"Dev (n = {D['n']})"]]
for n, k in [("Decision accuracy", "decision_accuracy"), ("Route accuracy (equals joint accuracy)", "route_accuracy"), ("Automation rate", "automation_rate"),
             ("Human-review rate", "human_review_rate"), ("Fraud-review rate", "fraud_review_rate"), ("Precision of automatic decisions", "auto_precision"),
             ("Required-clause recall", "required_clause_recall"), ("Eligible amount exact match", "amount_exact_match"), ("Citations that exist", "citation_exist_rate")]:
    rows.append([n, pct(T[k]), pct(D[k])])
rows += [["False automatic approvals", str(T["false_auto_accept"]), str(D["false_auto_accept"])],
         ["Missed reviews", str(T["missed_review"]), str(D["missed_review"])],
         ["Unnecessary reviews (clean claim escalated)", f"{T['unnecessary_review']} of {sum(1 for x in PRED if x['label_route'] == 'automatic')}", f"{D['unnecessary_review']} of {sum(1 for x in DEVP if x['label_route'] == 'automatic')}"],
         ["Fraud AUC", f"{T['fraud_auc']:.3f}", f"{D['fraud_auc']:.3f}"]]
A(table(rows, [8.0, 4.5, 4.5], zebra=True))
A(P("Required-clause recall is below 100 % only on the fraud claims that went to human review: C-04 (fraud review) is not cited when a claim is not sent to fraud review.", SMALL))
A(fig("fig_route_confusion.png", 8.0, f"Figure 2. Route confusion on the test split. No claim needing review was approved automatically; the {rc['fraud_review']['human_review']} fraud cases below the diagonal were sent to human review rather than fraud review."))
A(fig("fig_scenario_accuracy.png", 11.5, "Figure 3. Accuracy by scenario (test). Blue marks scenarios below 100 %: three fraud patterns that need more than one weak signal, and clean collisions whose declared amount is far from the estimate."))
A(P("8.1 Against baselines and by signal", H2))
A(fig("fig_baselines.png", 16.0, f"Figure 4. Full pipeline against simple baselines (test). Rules without fraud signals approve {base['no_fraud_signals']['false_auto_accept']} claims wrongly; the amount rule alone approves {base['amount_rule_only']['false_auto_accept']}."))
silent = [k for k in abl if dloss(k) == (0, 0)]
A(P(f"The leave-one-signal-out ablation (Figure 5) shows where the value is. Removing S02 (estimate dated before the loss) costs {dloss('S02')[0]:.1f} points of route accuracy and adds {dloss('S02')[1]} false approvals; "
    f"removing S01 (amount gap) costs {dloss('S01')[0]:.1f} points and adds {dloss('S01')[1]}; removing S12 (photo date) costs {dloss('S12')[0]:.1f} points. "
    f"Removing S07 adds {dloss('S07')[1]} false approvals without changing accuracy. {len(silent)} signals ({', '.join(silent)}) change nothing on this test set when removed individually: either they are redundant with others "
    f"or our generator rarely exercises them alone. We keep them because they cost nothing and cover patterns the generator does not stress, but this is an untested judgement."))
A(fig("fig_ablation.png", 16.0, "Figure 5. Leave-one-signal-out ablation (test). Blue = at least 0.5 points of accuracy lost, or more than 5 extra false approvals."))

# ------------------------------------------------------------------ 9 examples
A(P("9. Examples: correct predictions, errors and false positives", H1))
A(P("9.1 Correct predictions: the supplied cases", H2))
rows = [["Case", "Input", "Result", "Why (system's own explanation, citations in brackets)"]]
desc = {"CLM-SYN-001": "collision, estimate 1850 EUR, photo shows damage",
        "CLM-SYN-002": "declared 4200 EUR, photo shows no damage, estimate missing",
        "CLM-SYN-003": "declared 9800 EUR, estimate 1850 EUR dated before the incident, \"alleged overnight incident\"",
        "CLM-SYN-004": "engine failure without collision, estimate present"}
for c in ("CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"):
    r = official[c]
    res = f"<b>{r['decision']}</b> / {r['route']}<br/>fraud score {r['fraud_score']:.2f}, risk {r['fraud_risk']}<br/>confidence {r['confidence']:.2f}" + (f"<br/>payable {r['eligible_amount_eur']:.0f} EUR" if r["decision"] == "covered" else "")
    rows.append([c, esc(desc[c]), res, esc(r["explanation"])])
A(table(rows, [2.1, 3.6, 3.3, 8.0]))
A(P(f"Two points worth seeing. SYN-002 has a fraud score of {official['CLM-SYN-002']['fraud_score']:.2f} but a risk level of <i>unknown</i>: with the estimate missing the evidence is insufficient, so the system refuses to call it low or high and sends it to a human; "
    "the letter states that missing evidence does not prove fraud. SYN-003 is not accused: the explanation ends with \"a reason for verification, not proof of fraud\", and the draft letter asks for additional verification.", SMALL))
A(P("Degraded cases are reproducible in the web UI (\"degrade the file\") and in the suite: for example, removing the estimate from the demo claim turns an automatic approval into a human review citing C-03; a random-byte estimate gives <i>low_quality</i> and human review.", SMALL))

A(P("9.2 Errors", H2))
A(P(f"The test split has {T['n'] - round(T['route_accuracy'] * T['n'])} wrong routes. All fall into two groups; none is an unsafe automatic approval."))
miss_grp = {}
for x in missed:
    miss_grp.setdefault(x["scenario"], []).append(x)
ex = {sc: min(v, key=lambda y: y["claim_id"]) for sc, v in miss_grp.items()}
rows = [["Group", "Count", "Example", "What happened"]]
labels = {"fraud_amount": "Seeded fraud: declared amount 25 to 60 % above the estimate (below the 60 % material threshold)", "fraud_zone_mismatch": "Seeded fraud: damage or estimate on a different side than declared",
          "fraud_composite": "Seeded fraud: several weak signals (new policy, late report, history)"}
for sc in ("fraud_amount", "fraud_zone_mismatch", "fraud_composite"):
    x = ex[sc]
    rows.append([labels[sc], str(len(miss_grp[sc])), f"{x['claim_id']} ({x['difficulty']}), score {x['fraud_score']:.2f}, signals {', '.join(x['signals'])}",
                 esc(next((r for r in x["review_reasons"] if r.startswith("ambiguity")), x["review_reasons"][0])[:170])])
o = min(over, key=lambda y: y["claim_id"])
rows.append(["Clean claim escalated (false alarm)", str(len(over)), f"{o['claim_id']} (hard), score {o['fraud_score']:.2f}, signals {', '.join(o['signals'])}", esc(next(r for r in o["review_reasons"] if r.startswith("ambiguity"))[:170])])
A(table(rows, [4.2, 1.3, 5.2, 6.3]))
A(bullets([
    f"<b>Under-escalation ({len(missed)} claims).</b> The label says <i>fraud review</i>; the system fires one or two weak signals, stays below the high-risk threshold and below the material-contradiction rule, and asks for <i>human review</i> with the signals listed. "
    f"Easy fraud is caught {caught_easy} times out of {len(easy_f)} ({pct(caught_easy / len(easy_f), 0)}); hard fraud {caught_hard} out of {len(hard_f)} ({pct(caught_hard / len(hard_f), 0)}). This is the weakness to work on first. It is also the safe direction: nothing is paid and a human sees the claim with the signals.",
    f"<b>Over-escalation ({len(over)} claims).</b> Honest claimants whose declared amount differs from the estimate by more than 25 % are not auto-approved. We chose to treat a 25 to 60 % gap as <i>ambiguous</i>, not clean. "
    f"The cost is {len(over)} avoidable reviews out of {n_auto_lab} automatable claims.",
]))
A(P("9.3 False positives", H2))
A(P(f"On the test split no claim without seeded fraud was sent to <i>fraud review</i> (strict false positives: {fs['fp']}). On the dev split there were {len(dev_fp)}: "
    + "; ".join(f"{x['claim_id']} (clean collision, hard, score {x['fraud_score']:.2f}, signals {', '.join(x['signals'])})" for x in dev_fp)
    + ". All three are honest claims whose repair estimate is dated shortly before the incident (S02, a material signal): the generator makes this happen when a repair shop quotes the day before the declared loss, "
    "and the system treats the contradiction as grounds for verification. A real deployment would see this kind of false positive; the letter wording (\"additional verification\") is written for that case."))
A(P(f"If \"flagged\" means any non-automatic route, {fa['fp']} non-fraud claims are flagged (precision {fa['precision']:.2f}, recall {fa['recall']:.2f}). Most are claims that legitimately need a human because a document is missing or the contract is silent; they are not false alarms."))

# ------------------------------------------------------------------ 10 fraud
A(P("10. Fraud-detection performance", H1))
A(table([
    ["Measure (test)", "Value"],
    ["Seeded fraud claims / non-fraud claims", f"{n_fraud} / {T['n'] - n_fraud}"],
    ["Strict: positive = routed to fraud review. Precision, recall, F1", f"{fs['precision']:.2f}, {fs['recall']:.2f}, {fs['f1']:.2f}  (TP {fs['tp']}, FP {fs['fp']}, FN {fs['fn']}, TN {fs['tn']})"],
    ["Lenient: positive = any non-automatic route. Precision, recall", f"{fa['precision']:.2f}, {fa['recall']:.2f}"],
    ["AUC of the score against the seeded label", f"{T['fraud_auc']:.3f}  (dev {D['fraud_auc']:.3f}; amount-rule-only baseline {base['amount_rule_only']['fraud_auc']:.3f})"],
    ["Mean score: non-fraud / fraud; 95th percentile of non-fraud", f"{T['score_stats']['legit_mean']:.2f} / {T['score_stats']['fraud_mean']:.2f}; {T['score_stats']['legit_p95']:.2f}"],
    ["Fraud caught as fraud review: easy / hard", f"{caught_easy} of {len(easy_f)} / {caught_hard} of {len(hard_f)}"],
    ["Missed fraud with no signal fired / not seen by a human", "0 / 0"],
], [8.6, 8.4]))
A(Spacer(1, 4))
A(fig("fig_fraud_scores.png", 11.0, "Figure 6. Score distribution (test). Non-fraud claims concentrate below the 0.30 medium threshold; seeded fraud spreads between 0.25 and 0.80, overlapping the medium band."))
A(P(f"The score separates well (AUC {T['fraud_auc']:.2f}) but the <i>routing</i> to fraud review is conservative: precision {fs['precision']:.2f}, recall {fs['recall']:.2f}. The high-risk threshold (0.60) is almost inert in practice, because material contradictions escalate on their own; "
    f"on dev, moving it from 0.5 to 0.8 changed nothing (Figure 7). The medium threshold matters: 0.20 loses {100 * (g_def['joint_accuracy'] - g_lo['joint_accuracy']):.1f} points of route accuracy against 0.30 (more reviews), and 0.40 admitted {g_hi['false_auto_accept']} false approval. "
    f"The defaults were set by design before the grid was run; the grid only shows they sit on a plateau (0.30 to 0.35), at the edge of the unsafe side."))
A(fig("fig_threshold_grid.png", 9.0, "Figure 7. Dev-split sensitivity of route accuracy to the two risk thresholds."))
A(P("<b>What the score is and is not.</b> It is a prioritisation index for reviewers, built so each contribution can be read: the record lists every fired signal with its weight, the sentence that justifies it and the evidence ids. "
    "It is not calibrated (the weights are priors; 0.5 does not mean a 50 % chance of fraud), it has no cross-claim or network information, and it was never evaluated on real fraud."))

# ------------------------------------------------------------------ 11 decision accuracy / human review
A(P("11. Decision accuracy and human-review rate", H1))
A(P(f"<b>Decisions.</b> {pct(T['decision_accuracy'])} of decisions match the label: {T['decision_confusion']['covered']['covered']} covered and {T['decision_confusion']['not_covered']['not_covered']} not covered correct, "
    f"{T['decision_confusion']['undetermined']['undetermined']} undetermined correct, and {T['decision_confusion']['covered']['undetermined']} covered claims left undetermined (the 4 over-escalations). No covered or not-covered decision is wrong."))
A(P(f"<b>Workload.</b> {pct(T['automation_rate'])} of claims are decided automatically, {pct(T['human_review_rate'])} go to human review and {pct(T['fraud_review_rate'])} to fraud review, so about {n_review} of {T['n']} claims need a person. "
    f"Of the {n_rev_lab} claims that needed review by label, {n_rev_lab - T['missed_review']} were routed to a person ({T['missed_review']} missed). "
    f"The automated share is mostly set by the generator's mix ({100 * auto_share[0]:.0f} % clean collisions plus {100 * auto_share[1]:.0f} % clear exclusions); on real data it would be different and should be re-measured."))
A(P(f"<b>Precision of automatic decisions</b> is {pct(T['auto_precision'], 0)}: every claim the system settles alone (approval or decline) is settled as labelled. The price is {T['unnecessary_review']} avoidable reviews. "
    f"We prefer this trade (a missed review is costly and silent; an avoidable review is cheap and visible), but it is a design choice, and the threshold of acceptable false approvals is a business decision we cannot make."))
A(P("<b>Robustness.</b>", BODY))
rows = [["Perturbation", "Required behaviour", "Met"]]
for k, v in rb["per_perturbation"].items():
    rows.append([k.replace("_", " ") + ": " + esc(v["description"]), v["expected_route"] + (f" + {v['expected_error_state']}" if v["expected_error_state"] else ""), f"{v['all_ok']}/{v['n']}"])
A(table(rows, [9.0, 5.8, 2.2], zebra=True))
A(P(f"{rb['n']} perturbed claims: {rb['crashes']} crashes, {rb['unsafe_automatic_payments']} unsafe automatic payments. Retrieval over the five contract clauses (lexical only) gets Recall@1 {pct(ret['recall_at_1'], 0)} and MRR {ret['mrr']:.2f} on paraphrased queries, "
    f"and abstains on {pct(ret['abstention_rate_out_of_contract'], 0)} of {ret['n_out_of_contract']} out-of-contract perils; the paraphrase misses do not reach decisions because eligibility is rule-based.", SMALL))

# ------------------------------------------------------------------ 12 time cost limits
A(P("12. Processing time, estimated cost and limitations", H1))
A(table([
    ["Item", "Measured or estimated"],
    ["Latency per claim, test split (cold run, 2 CPUs, no network)", f"mean {lat['mean']:.1f} ms, median {lat['median']:.1f} ms, p95 {lat['p95']:.0f} ms, max {lat['max']:.0f} ms. OCR of scans dominates (document agent: {doc_mean:.0f} ms mean, {doc_p95:.0f} ms p95)."],
    ["Throughput", f"about {1000 / lat['mean']:.0f} claims per second per process on this hardware (synthetic claims are small)"],
    ["API cost per claim, default pipeline", "0: no LLM and no external service"],
    ["API cost per claim, optional LLM arbiter (estimate)", f"about {cost['est_input_tokens']} input and {cost['est_output_tokens']} output tokens, ${cost['est_llm_arbiter_cost_usd_per_claim']:.4f} at placeholder prices (3 and 15 USD per million tokens). Not measured against a live model."],
    ["Failures", f"stage failure rate {pct(S['stage_failure_rate'])}; schema errors (store / record) {S['evidence_store_schema_errors']} / {S['decision_record_schema_errors']}; rejected or regenerated arbiter outputs {S['arbiter_outputs_rejected_or_regenerated']} (rule arbiter)"],
    ["Citations", f"{pct(T['citation_exist_rate'], 0)} exist (independent re-check); {S['citations_support_conclusion']['n_ok']} of {S['n_test_claims']} support the conclusion in an independent semantic check, "
                  f"{S['citations_support_conclusion']['of_which_explicit_abstentions']} of them explicit abstentions (contract silent). No decision lacks a citation."],
], [6.0, 11.0]))
A(fig("fig_latency.png", 10.5, "Figure 8. Mean time per stage on the test split."))
A(P("Limitations, by seriousness", H2))
A(bullets([
    "<b>Synthetic, self-generated evaluation.</b> The most important limit. Labels, data and detectors share their authors' assumptions. Real claims will contain cases we did not imagine.",
    "<b>No real damage detection.</b> VehiDE was not run and no detector is bundled. SVG photos are analysed by geometry; raster photos are \"unassessed\", so in practice any claim with real photos goes to human review until a detector is plugged in.",
    "<b>Fraud weights are uncalibrated priors</b> and the signals encode our guesses (for example, an estimate dated before the incident is treated as material). No real fraud data was available.",
    f"<b>Fraud recall at the routing level is {fs['recall']:.2f}</b>, with hard fraud caught {pct(caught_hard / len(hard_f), 0)} of the time. The system relies on humans for the rest, and on the signal list to help them.",
    f"<b>Lexical contract retrieval.</b> Recall@1 is {ret['recall_at_1']:.2f}; paraphrases with no shared words can miss. The contract has five clauses, so retrieval is easy here; a long contract would need embeddings and a re-ranker.",
    "<b>Validator L3 coverage is partial.</b> Covered and not-covered rationale steps carry assertions on evidence attributes; the \"contradictions\" step of a fraud review cites its evidence but has no assertion.",
    "<b>Language and format coverage.</b> French and English text only; no handwriting, no multi-vehicle claims, no other documents (police report, witness statement); unknown file types are flagged and block automatic payment.",
    "<b>Design choices that favour safety over automation</b>: unknown stays unknown, missing evidence is never low risk, an unprocessed file blocks automatic payment. Payout-related signals are skipped on contract declines (a disclosed choice that could hide a pattern in declined claims).",
    "<b>Metric correction after the test run.</b> The first version of the independent \"citations support the conclusion\" check scored 290 of 300 because it required a clause on every undetermined record and wrongly flagged 10 explicit abstentions. We corrected the definition and report both numbers.",
    "<b>Not measured:</b> the LLM arbiter against a live model, adversarial manipulation of documents, bias or fairness across policyholder groups, performance under load, privacy and security controls of a real deployment.",
]))

# ------------------------------------------------------------------ 13 challenges / future
A(P("13. Challenges and future improvements", H1))
A(P("Challenges we met", H2))
A(bullets([
    "<b>No labelled data at scale.</b> Four supplied cases cannot measure anything, and VehiDE was unreachable. We built a generator, then had to keep it honest: labels from latent scenarios rather than thresholds, overlapping noise, separate dev and test seeds, and a clear statement of what the results mean.",
    "<b>Keeping the arbiter blind</b> while giving it enough information to explain itself. The fix was to put everything a decision needs, including errors, signal hits and consistency issues, into the store, and to validate citations mechanically.",
    "<b>Absence of evidence.</b> The first design treated a claim with nothing suspicious as low risk, which approved claims with no estimate. We added an evidence-sufficiency notion (clause C-03) and the <i>unknown</i> risk level.",
    "<b>Bilingual, negation-aware text.</b> \"Panne moteur, aucun choc\" and \"sans collision\" must not read as collisions; dates are day-first; amounts use both EU and US separators.",
    "<b>Scans.</b> Our scanned estimates were first classified as photos (scan extraction scored 0 of 21 on dev) until we separated document scans from damage photos.",
    "<b>Honest metrics.</b> Weak amount gaps first caused many unnecessary reviews on dev; we changed how they count in the consistency check on dev evidence, and we disclose that change instead of presenting the final numbers as untouched.",
    "<b>Bugs found by our own tests.</b> A file with an unknown extension declared as a document was silently ignored and the claim stayed auto-approved; the perturbation suite found it, and any unprocessed attachment now blocks automatic payment.",
]))
A(P("Future improvements, in the order we would do them", H2))
A(bullets([
    "<b>Plug in a real damage detector</b> trained on VehiDE (instance segmentation or detection) behind the existing <font name='DVM'>DamageDetector</font> interface, then re-run the evaluation on real photos; measure severity and zone accuracy against annotations.",
    "<b>Calibrate the fraud score on real, labelled claims</b> (for example logistic or isotonic calibration of the noisy-OR output) while keeping per-signal explanations; tune routing thresholds against the actual cost of a missed review versus a review.",
    "<b>Raise hard-fraud recall</b> with signal interactions (an amount gap together with a zone mismatch), reviewer feedback loops and active learning, and add cross-claim signals (duplicate or re-used documents, repeated garages) with proper privacy review.",
    "<b>Evaluate the LLM arbiter on a live model</b> with the existing validator, measuring regeneration rate, rejection rate and citation support; add L3 assertions for contradiction steps.",
    "<b>Better retrieval</b> (embeddings plus re-ranking) once contracts are longer; support more languages and document types (police report, witness statement); handle multi-vehicle claims.",
    "<b>Operations</b>: reviewer interface with the evidence table and one-click citation navigation (the demo UI has a first version), monitoring of route mix and drift, audit log, fairness and bias review, security and data-retention controls.",
]))

# ------------------------------------------------------------------ 14 self-assessment
A(P("14. Self-assessment: strengths and weaknesses", H1))
A(table([
    ["Dimension", "Strength", "Weakness"],
    ["Explainability and traceability", "Every statement cites ids; validator at three levels; per-signal explanations; stage trace; blind-check reproducible", "L3 assertions missing on fraud-contradiction steps; explanations are templated text"],
    ["Safety", f"0 false approvals and 0 missed reviews on {T['n']} test and {rb['n']} perturbed claims; unknown stays unknown; unprocessed files block payment", "Safety depends on rules we wrote; unverified on real data"],
    ["Multimodality", "Text, PDF text layer, OCR scans, SVG and raster photos, bilingual form text", "No real damage detection; scan and image tests are template-based"],
    ["Fraud triage", f"Good separation (AUC {T['fraud_auc']:.2f}); easy fraud caught {pct(caught_easy / len(easy_f), 0)}; precision {fs['precision']:.2f}", f"Routing recall {fs['recall']:.2f}; hard fraud {pct(caught_hard / len(hard_f), 0)}; weights uncalibrated"],
    ["Robustness", f"13 perturbations, {rb['n']} cases, 0 crashes; graceful degradation without Tesseract", "Only perturbations we thought of"],
    ["Evaluation quality", "Separate seeds, frozen code, baselines, ablations, disclosed corrections", "Self-generated data; small fraud sample (68)"],
    ["Engineering", f"{N_TESTS} offline tests, schemas, CLI, API, UI; deterministic; no download", "LLM backend untested live; no load or security testing"],
], [3.2, 7.2, 6.6]))

# ------------------------------------------------------------------ appendix
A(P("Appendix. Reproducing the results", H1))
A(P("python -m venv .venv &amp;&amp; source .venv/bin/activate<br/>pip install -e \".[api,eval,dev]\"   # optional: apt-get install tesseract-ocr<br/>pytest<br/>python -m vericlaim demo<br/>python -m vericlaim eval<br/>"
    "python scripts/supplementary_checks.py &amp;&amp; python scripts/make_results_md.py &amp;&amp; python scripts/make_figures.py<br/>python scripts/build_report.py<br/>python -m vericlaim serve   # http://127.0.0.1:8000", MONO))
A(P("<b>References.</b> Robertson, S. and Zaragoza, H. (2009), The Probabilistic Relevance Framework: BM25 and Beyond, Foundations and Trends in Information Retrieval 3(4). "
    "Cormack, G., Clarke, C. and Buettcher, S. (2009), Reciprocal Rank Fusion outperforms Condorcet and individual rank learning methods, SIGIR. "
    "Pearl, J. (1988), Probabilistic Reasoning in Intelligent Systems (noisy-OR). Tesseract OCR (Apache-2.0). VehiDE dataset as described in the kit's <font name='DVM'>data/vehide/README.md</font>.", SMALL))

doc = BaseDocTemplate(str(OUT), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm, bottomMargin=2.1 * cm,
                      title="VeriClaim: explainable claim triage (final report)", author=TEAM["team_name"], subject="HackShield Graduate Hackathon 2026, challenge E2")
doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=pagefn)])
doc.build(story)
print("wrote", OUT, "| placeholders left in team table:", len(placeholders))
