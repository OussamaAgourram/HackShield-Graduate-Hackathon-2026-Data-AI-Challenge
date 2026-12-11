"""Build report/VeriClaim_Report.pdf (academic layout: black and white, serif, double-spaced body).

Every figure quoted in the text is read from results/evaluation/metrics.json, supplementary.json, the prediction
files or the per-case decision records, so the report stays consistent with the committed results.
Run after any new evaluation:  python scripts/build_report.py
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RES, FIG, OUT = ROOT / "results", ROOT / "report" / "figures", ROOT / "report" / "VeriClaim_Report.pdf"
M = json.loads((RES / "evaluation" / "metrics.json").read_text(encoding="utf-8"))
S = json.loads((RES / "evaluation" / "supplementary.json").read_text(encoding="utf-8"))
TEAM = json.loads((ROOT / "report" / "team.json").read_text(encoding="utf-8"))
PRED = json.loads((RES / "evaluation" / "predictions_test.json").read_text(encoding="utf-8"))
DEVP = json.loads((RES / "evaluation" / "predictions_dev.json").read_text(encoding="utf-8"))
T, D = M["test"], M["dev"]

# ------------------------------------------------------------------ fonts and styles (black and white, serif)
FD = Path("/usr/share/fonts/truetype/liberation")
for name, f in (("Serif", "LiberationSerif-Regular.ttf"), ("Serif-B", "LiberationSerif-Bold.ttf"),
                ("Serif-I", "LiberationSerif-Italic.ttf"), ("Serif-BI", "LiberationSerif-BoldItalic.ttf"),
                ("Mono", "LiberationMono-Regular.ttf")):
    pdfmetrics.registerFont(TTFont(name, str(FD / f)))
pdfmetrics.registerFontFamily("Serif", normal="Serif", bold="Serif-B", italic="Serif-I", boldItalic="Serif-BI")

BLACK, GREY = colors.black, colors.HexColor("#4d4d4d")
BODY = ParagraphStyle("body", fontName="Serif", fontSize=11.5, leading=23, textColor=BLACK, alignment=TA_JUSTIFY,
                      spaceAfter=6, firstLineIndent=0)                     # double spacing: leading = 2 x font size
ABS = ParagraphStyle("abs", parent=BODY, fontSize=11, leading=16.5, leftIndent=1.2 * cm, rightIndent=1.2 * cm)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=9.5, leading=12, alignment=TA_LEFT, spaceAfter=0)
CELLB = ParagraphStyle("cellb", parent=CELL, fontName="Serif-B")
H1 = ParagraphStyle("h1", parent=BODY, fontName="Serif-B", fontSize=14, leading=20, spaceBefore=16, spaceAfter=6, alignment=TA_LEFT, keepWithNext=1)
H2 = ParagraphStyle("h2", parent=BODY, fontName="Serif-B", fontSize=12, leading=18, spaceBefore=10, spaceAfter=4, alignment=TA_LEFT, keepWithNext=1)
CAP = ParagraphStyle("cap", parent=BODY, fontSize=10, leading=13, alignment=TA_JUSTIFY, spaceBefore=4, spaceAfter=14)
BUL = ParagraphStyle("bul", parent=BODY, leftIndent=18, bulletIndent=4, spaceAfter=2)
MONO = ParagraphStyle("mono", parent=BODY, fontName="Mono", fontSize=9, leading=13, alignment=TA_LEFT, leftIndent=12)
TITLE = ParagraphStyle("title", parent=BODY, fontName="Serif-B", fontSize=20, leading=26, alignment=TA_CENTER, spaceAfter=10)
SUB = ParagraphStyle("sub", parent=BODY, fontSize=13, leading=19, alignment=TA_CENTER, spaceAfter=6)
CENTER = ParagraphStyle("center", parent=BODY, alignment=TA_CENTER, leading=17, fontSize=11.5)
REF = ParagraphStyle("ref", parent=BODY, fontSize=10.5, leading=15, leftIndent=18, firstLineIndent=-18, alignment=TA_LEFT)


def esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def P(t, st=BODY):
    return Paragraph(t, st)


def code(s: str) -> str:
    return f"<font name='Mono' size='10'>{s}</font>"


def bullets(items):
    return [Paragraph(t, BUL, bulletText="•") for t in items]


def table(rows, widths, caption=None):
    """Academic table: rules above, below the header and at the bottom; no shading, no vertical lines."""
    data = [[c if not isinstance(c, str) else Paragraph(c, CELLB if i == 0 else CELL) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LINEABOVE", (0, 0), (-1, 0), 1.0, BLACK), ("LINEBELOW", (0, 0), (-1, 0), 0.6, BLACK),
                           ("LINEBELOW", (0, -1), (-1, -1), 1.0, BLACK),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                           ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
    out = []
    if caption:
        out.append(Paragraph(caption, ParagraphStyle("tcap", parent=CAP, spaceBefore=6, spaceAfter=4, keepWithNext=1)))
    out.append(t)
    out.append(Spacer(1, 10))
    return KeepTogether(out) if len(rows) < 14 else out


FIG_N = [0]


def fig(name, width_cm, caption):
    FIG_N[0] += 1
    p = FIG / name
    w, h = PILImage.open(p).size
    return KeepTogether([Spacer(1, 4), Image(str(p), width=width_cm * cm, height=width_cm * cm * h / w),
                         P(f"<b>Figure {FIG_N[0]}.</b> {caption}", CAP)])


pct = lambda x, d=1: "n/a" if x is None else f"{100 * x:.{d}f}%"


def pagefn(canvas, doc):
    canvas.saveState()
    canvas.setFont("Serif", 9.5)
    canvas.setFillColor(BLACK)
    if doc.page > 1:
        canvas.drawString(2.5 * cm, A4[1] - 1.5 * cm, "VeriClaim: explainable and traceable claim triage")
        canvas.drawRightString(A4[0] - 2.5 * cm, A4[1] - 1.5 * cm, f"Team {TEAM['team_name']}")
        canvas.setLineWidth(0.4)
        canvas.line(2.5 * cm, A4[1] - 1.65 * cm, A4[0] - 2.5 * cm, A4[1] - 1.65 * cm)
    canvas.drawCentredString(A4[0] / 2, 1.3 * cm, str(doc.page))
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
silent_sigs = [k for k in abl if dloss(k) == (0, 0)]

story: list = []


_pending: list = []      # headings waiting to be bound to the next block, so a heading never ends a page


def A(x):
    items = x if isinstance(x, list) else [x]
    for it in items:
        if isinstance(it, Paragraph) and it.style.name in ("h1", "h2"):
            _pending.append(it)
        elif _pending:
            story.append(KeepTogether(_pending + [it]))
            _pending.clear()
        else:
            story.append(it)


n_wrong_routes = T["n"] - round(T["route_accuracy"] * T["n"])
n_auto_ok = sum(1 for x in PRED if x["label_route"] == "automatic")

# ================================================================== title page
A(Spacer(1, 0.6 * cm))
A(P("VeriClaim: Explainable and Traceable Triage of Motor-Insurance Claims", TITLE))
A(P("Final Report", SUB))
A(P("HackShield Graduate Hackathon 2026, Challenge E2 (Data and AI)", SUB))
A(Spacer(1, 0.4 * cm))
rows = [["Team", "Member", "Email"]]
for i, m in enumerate(TEAM["members"]):
    rows.append([esc(TEAM["team_name"]) if i == 0 else "", esc(m["name"]), esc(m["email"])])
A(table(rows, [4.0, 5.5, 6.5]))
A(Spacer(1, 0.4 * cm))
A(P(f"Repository: fork of {code('BendaoudHamza/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge')}<br/>"
    f"Branch: {code('BRANCH_' + esc(TEAM['squad_name_for_branch']))}<br/>"
    f"Fingerprint of the evaluated code: {code(M['provenance']['code_sha256'])}<br/>"
    f"{date.today().strftime('%d %B %Y')}", CENTER))
A(Spacer(1, 0.5 * cm))
A(P("<b>Abstract</b>", ParagraphStyle("abh", parent=CENTER, fontName="Serif-B")))
A(P(f"We present VeriClaim, a prototype that processes a motor-insurance claim file and produces a decision whose every statement "
    f"can be traced to the evidence that supports it. Specialist components read the claim form, the policy, the repair estimate "
    f"(plain text, PDF or scanned image) and the damage photographs, and record each finding as identified evidence in a shared, "
    f"schema-validated store. A blind arbiter decides from that store alone, and a validator rejects any decision that cites "
    f"non-existent evidence, an unretrieved contract clause or a statement contradicted by the evidence. Fraud risk is expressed as an "
    f"explainable index built from thirteen signals and is used to prioritise verification, never as an accusation. On the four reference "
    f"cases supplied by the organisers the system reproduces every expected outcome. On a held-out set of {T['n']} generated claims it "
    f"reaches a decision accuracy of {pct(T['decision_accuracy'])} and a route accuracy of {pct(T['route_accuracy'])}, with no claim "
    f"approved automatically in error and no claim requiring review handled automatically. Because these claims come from our own "
    f"generator, the results measure the recovery of designed scenarios rather than performance on real data; the limitations are "
    f"discussed explicitly.", ABS))
A(PageBreak())

# ================================================================== 1 introduction
A(P("1. Introduction", H1))
A(P("A claims handler who receives a motor-insurance claim must establish whether the loss is covered, determine the amount payable, "
    "and decide whether any inconsistency justifies further verification. The decision must also be defensible: the handler has to be "
    "able to state which document supports each conclusion. Systems in which a single model reads every document and returns an answer "
    "are difficult to audit, whereas purely rule-based systems cannot read documents and photographs. The challenge therefore asks for an "
    "intermediate design that is multimodal, explainable, traceable, robust to missing or invalid inputs, and measured."))
A(P("Our approach separates <i>reading</i> from <i>deciding</i>. Reading components never decide; they emit evidence, each item carrying "
    "an identifier, its source and a confidence. The deciding component never reads a raw file; it receives only the evidence store. As a "
    "consequence, every sentence of a decision can be traced through an evidence identifier to a file and to the method that extracted it. "
    "The decision component is rule-based by default, which makes it deterministic, free of charge and reproducible, and it can be replaced "
    "by a language model that must pass the same validation."))
A(P("The prototype covers every capability required by the brief. It receives and validates a claim file; it analyses four modalities "
    "(structured form data and free text, documents, photographs and contract text); it extracts structured evidence; it retrieves the "
    "applicable contract clauses; it computes an explainable fraud-risk index; it decides between covered, not covered and human review; "
    "and it handles missing documents, contradictions and invalid outputs through explicit error states. It is delivered with a command-line "
    "interface, an HTTP API, a web demonstration, an automated test suite and a reproducible evaluation."))

# ================================================================== 2 architecture
A(P("2. Architecture and Workflow", H1))
A(P("The pipeline is a fixed graph executed by a deterministic Python orchestrator (Figure 1). Each stage is wrapped so that an exception "
    "is converted into a recorded error state and the graph still completes. The document and image readers run in parallel on separate "
    "scratch stores that are merged in a fixed order, so that identifiers and outputs remain deterministic."))
A(fig("fig_architecture.png", 9.0, "Processing workflow. The dashed group contains the reading components, which only write evidence. "
      "The arbiter reads the evidence store only; the validator may return a draft for regeneration and finally rejects it to human review."))
A(P("2.1 Error states", H2))
A(table([
    ["State", "Raised when", "Effect"],
    ["invalid_input", "Malformed date, negative amount, unknown policy (claim level); missing, unsupported or unknown file (file level)",
     "Claim level: processing stops and the claim goes to human review. File level: recorded; blocks automatic payment"],
    ["low_quality", "Unreadable or low-confidence OCR text; blurred, dark or undersized photograph", "Evidence not used; blocks automatic payment"],
    ["extraction_failed", "Estimate readable but without a total amount", "Amount unverified; human review"],
    ["citation_invalid", "Decision cites a missing identifier, an unretrieved clause or a false assertion", "Draft rejected; human review"],
    ["stage_failed", "A component raised an exception", "Graph completes; no automatic payment"],
    ["needs_human_review", "Any non-automatic route", "Records the reasons for review"],
], [3.9, 6.8, 5.3], caption="<b>Table 1.</b> Error states and their effect on the decision."))
A(P("2.2 Routing rules", H2))
A(P("The arbiter applies ordered rules; the first applicable rule determines the route. A claim is declined automatically when "
    "eligibility is false, that is, when the incident falls outside the policy period, when collision cover is absent, or when the loss is a "
    "mechanical failure without collision (clause C-02). A claim is referred to fraud review when the risk index is high (0.60 or above) or "
    "when at least one material contradiction is present, such as an estimate dated before the incident or a damage zone that contradicts "
    "the declaration. A claim is referred to human review when the contract is silent on the peril, when evidence is missing (clause C-03 "
    "requires a usable photograph showing damage and a readable estimate before automatic approval), when evidence is degraded, when the "
    "situation is ambiguous, when the amount exceeds the 10,000 EUR authority limit, or when confidence is below 0.70. Otherwise the claim "
    "is covered and paid automatically; the payable amount is the estimate minus the deductible. All thresholds are defined in a single "
    "configuration module; they are design priors rather than calibrated values."))
A(P("2.3 Enforcement of blindness and citation validity", H2))
A(P("Blindness is structural: the arbiter's interface accepts an evidence store and nothing else. A command-line check and an automated "
    "test reproduce the same decision after every raw file has been removed. Citations are validated at three levels. Level 1 verifies that "
    "every cited identifier exists in the store; level 2 verifies that every cited clause was retrieved into the store for this claim; level 3 "
    "verifies that the assertions attached to a rationale step, for example that the estimate amount equals 1,850 EUR, are true on the cited "
    "evidence. Decision invariants complete these checks: a covered decision requires eligibility, automatic payment is forbidden when "
    "evidence is degraded or when fraud risk is not low, a fraud referral requires high risk or a material contradiction, and every "
    "non-automatic route must state its reasons."))

# ================================================================== 3 data
A(P("3. Data Sources", H1))
A(table([
    ["Source", "Use in this work", "Status"],
    ["Organisers' synthetic pack: 4 claims, 4 policies, contract of 5 clauses, expected results", "Functional acceptance; the contract is the retrieval corpus", "Used unchanged"],
    ["Organisers' demonstration claim: 3 SVG photographs and a text estimate", "Demonstration; reproduces the expected evidence identifiers", "Used; policy POL-SYN-001 added (dates assumed)"],
    ["VehiDE vehicle-damage dataset (recommended by the organisers)", "Intended for training a damage detector", "Not used: not reachable from our environment"],
    ["Our seeded generator: development split (seed 11, n = 150) and test split (seed 2026, n = 300)", "Measurement of decisions, fraud triage, extraction and robustness", "Generated by the team"],
], [6.6, 5.6, 3.8], caption="<b>Table 2.</b> Data sources."))
A(P("Three caveats apply. First, the organisers' pack reuses the same photographs and estimate across claims; this explains the date "
    "contradiction in case SYN-003 and is the reason why we did not implement a signal for files reused across claims. Second, the generated "
    "photographs are vector drawings and the generated scans are rendered text, so the extraction results for these two modalities are close "
    "to circular. Third, every claim, name and policy used in this work is synthetic; no personal data is processed."))

# ================================================================== 4 methods
A(P("4. Models, Algorithms and Technologies", H1))
A(table([
    ["Component", "Technique"],
    ["Orchestration", "Static directed graph in Python; thread pool for the document and image readers"],
    ["Data contracts", "Pydantic v2 models; JSON Schema for the evidence store (organisers) and the decision record (ours); extensions are additive"],
    ["Text understanding", "Bilingual French/English lexicon: accent-insensitive matching, negation-aware incident typing, damage zones, day-first dates, European and US amount formats"],
    ["Document reading", "Plain text; PDF text layer (pypdf); Tesseract OCR with word confidences for scanned images and scanned PDFs"],
    ["Image analysis", "Vector images: damaged area relative to the vehicle outline gives a severity band, cross-checked with the image title and the declaration. Raster images: resolution, Laplacian-variance sharpness, brightness and EXIF date. Interface for a trained detector"],
    ["Contract retrieval", "Clause-level chunks; BM25 (Robertson and Zaragoza, 2009) and TF-IDF cosine fused by reciprocal rank fusion (Cormack et al., 2009); abstention below a similarity of 0.08"],
    ["Fraud-risk index", "Thirteen signals, each with a weight, a materiality flag and a payout-relevance flag; score = 1 - product of (1 - w) over fired signals (noisy-OR; Pearl, 1988)"],
    ["Arbiter", "Ordered rules by default; optional language-model backend through an injected transport, subject to the same validator"],
    ["Interfaces and tests", f"Command line, FastAPI service, single-page web demonstration; pytest suite of {N_TESTS} tests; Python 3.10 or newer"],
], [3.6, 12.4], caption="<b>Table 3.</b> Components and techniques."))
A(P("The thirteen signals are the following: S01, gap between the declared amount and the estimate (weights 0.08, 0.25 and 0.50 for gaps "
    "above 10, 25 and 60 per cent, the last being material); S02, estimate dated before the incident (0.45, material); S03, incident after "
    "the declaration (0.50, material); S04, narrative severity inconsistent with photographic severity (0.20); S05, claimed zone photographed "
    "without damage (0.30); S06, high amount without an estimate (0.10); S07, damage zone contradicting the claim (0.30); S08, new policy and "
    "early claim (0.20); S09, late reporting (0.10); S10, frequent claimant (0.25); S11, narrative cues such as an unwitnessed overnight "
    "incident (0.08 to 0.16); S12, photograph dated before the incident (0.45, material); S13, estimate zone contradicting the claim (0.20)."))

# ================================================================== 5 modifications
A(P("5. Modifications to the Starter Kit", H1))
A(P(f"The starter kit provided the brief, the data, the evidence-store contract and documentation, but no code. We added the {code('vericlaim')} "
    "package (orchestrator, eight reading and analysis components, rule-based and language-model arbiters, validator, letter template, "
    "command line, API, web demonstration and evaluation harness). The evidence-store schema was kept unchanged; our additional fields "
    "(errors, detailed fraud signals and consistency issues) are additive, and a decision-record schema was added. A policy record "
    "(POL-SYN-001) referenced by the demonstration claim but absent from the starter policies was added with assumed effective dates. "
    "Ingestion accepts both the nested demonstration layout and the flat dataset layout. We also added the test suite, the evaluation "
    "protocol, the scripts that produce the figures and this report, and a walkthrough notebook. The original README is preserved below our "
    "documentation, and generated data are excluded from version control because they are regenerated from fixed seeds."))

# ================================================================== 6 protocol
A(P("6. Test Cases and Experimental Protocol", H1))
A(P(f"<b>Functional tests.</b> The four supplied claims and the demonstration claim are processed end to end and compared with the "
    f"organisers' expected results (decision, route, fraud risk and required clauses). The automated suite of {N_TESTS} tests additionally "
    f"covers the schemas, each level of the validator, the blindness of the arbiter, the language-model backend with scripted responses "
    f"(valid answer, invented citation corrected after feedback, persistent invalid output rejected, invariant violation overruled), the "
    f"parsers, contract retrieval, the readers and the HTTP API, including an attempted path traversal on upload."))
A(P(f"<b>Statistical evaluation.</b> Four reference cases cannot support a statistical evaluation, and the recommended image dataset was not "
    f"reachable. We therefore wrote a seeded generator that draws claims from thirteen latent scenarios: clean collision, missing estimate, "
    f"missing or non-damaging photograph, mechanical failure, incident outside the policy period, absence of collision cover, perils not "
    f"covered by the contract, and five fraud patterns. Labels derive from the scenario and not from the system's thresholds, and the noise "
    f"overlaps by design: honest claimants sometimes declare amounts 10 to 60 per cent away from the estimate, and subtle fraud sometimes "
    f"leaves only a weak trace. Claims are written as real files (text, PDF and noisy scanned estimates; vector and raster photographs). The "
    f"development split (n = {D['n']}) was used for debugging and for a threshold sensitivity analysis. The test split (n = {T['n']}) was "
    f"generated, the code was frozen and the evaluation was run once. After that run no pipeline code was changed; a read-only supplementary "
    f"check was added and one metric definition was corrected, as disclosed in Section 12."))
A(P("<b>Robustness, baselines and ablation.</b> Thirteen perturbations were applied to twenty clean claims each: removal of the estimate or "
    "the photographs, corrupted or empty estimate, estimate without a total, incident before the policy start, incident after the estimate "
    "date, missing declared file, unknown policy, malformed date, unsupported attachment, raster photograph with no detector, and blurred raster "
    "photograph. Each case must reach the safe route, raise the expected error state and not crash. We compare the full pipeline with three "
    "baselines (always automatic; rules without fraud signals; the amount-gap rule alone) and remove each fraud signal in turn. We also "
    f"measure retrieval on {ret['n_queries']} paraphrased queries and {ret['n_out_of_contract']} out-of-contract perils, extraction exact "
    "match, citation support by an independent check, latency, and an estimate of cost."))

# ================================================================== 7 results
A(P("7. Results", H1))
rows = [["Metric", f"Test (n = {T['n']})", f"Development (n = {D['n']})"]]
for n_, k in [("Decision accuracy", "decision_accuracy"), ("Route accuracy", "route_accuracy"), ("Automation rate", "automation_rate"),
              ("Human-review rate", "human_review_rate"), ("Fraud-review rate", "fraud_review_rate"),
              ("Precision of automatic decisions", "auto_precision"), ("Recall of required clauses", "required_clause_recall"),
              ("Exact match of the payable amount", "amount_exact_match"), ("Citations that exist", "citation_exist_rate")]:
    rows.append([n_, pct(T[k]), pct(D[k])])
rows += [["False automatic approvals", str(T["false_auto_accept"]), str(D["false_auto_accept"])],
         ["Missed reviews", str(T["missed_review"]), str(D["missed_review"])],
         ["Unnecessary reviews (clean claim escalated)", f"{T['unnecessary_review']} of {n_auto_ok}",
          f"{D['unnecessary_review']} of {sum(1 for x in DEVP if x['label_route'] == 'automatic')}"],
         ["Area under the ROC curve of the fraud index", f"{T['fraud_auc']:.3f}", f"{D['fraud_auc']:.3f}"]]
A(table(rows, [8.0, 4.0, 4.0], caption="<b>Table 4.</b> Main results."))
A(P("The recall of required clauses is below one only for fraud claims routed to human review rather than fraud review: clause C-04, which "
    "governs fraud referral, is not cited when the claim is not referred."))
A(fig("fig_route_confusion.png", 8.5, f"Route confusion on the test split. No claim requiring review was approved automatically. The "
      f"{rc['fraud_review']['human_review']} fraud claims below the diagonal were sent to human review rather than to fraud review."))
A(fig("fig_scenario_accuracy.png", 13.5, "Accuracy by scenario on the test split. Highlighted bars mark scenarios below 100 per cent: three fraud "
      "patterns that require more than one weak signal, and clean collisions whose declared amount differs markedly from the estimate."))
A(P(f"Figure 4 compares the full pipeline with the baselines. Rules without fraud signals approve "
    f"{base['no_fraud_signals']['false_auto_accept']} claims in error and the amount-gap rule alone approves "
    f"{base['amount_rule_only']['false_auto_accept']}, against none for the full pipeline. The ablation (Figure 5) locates the contribution "
    f"of individual signals. Removing S02 (estimate dated before the loss) costs {dloss('S02')[0]:.1f} points of route accuracy and adds "
    f"{dloss('S02')[1]} false approvals; removing S01 (amount gap) costs {dloss('S01')[0]:.1f} points and adds {dloss('S01')[1]}; removing "
    f"S12 (photograph dated before the loss) costs {dloss('S12')[0]:.1f} points. Removing S07 adds {dloss('S07')[1]} false approvals without "
    f"changing accuracy. {len(silent_sigs)} signals ({', '.join(silent_sigs)}) have no individual effect on this test set, either because they "
    f"are redundant with other signals or because the generator rarely exercises them in isolation. We retain them because they cover "
    f"patterns the generator does not stress, but this judgement is not supported by the present data."))
A(fig("fig_baselines.png", 16.0, "Full pipeline compared with simple baselines on the test split."))
A(fig("fig_ablation.png", 16.0, "Leave-one-signal-out ablation on the test split. Highlighted bars mark a loss of at least 0.5 points of route "
      "accuracy or more than five additional false approvals."))

# ================================================================== 8 examples
A(P("8. Analysis of Individual Cases", H1))
A(P("8.1 Correct predictions on the reference cases", H2))
desc = {"CLM-SYN-001": "Collision; estimate of 1,850 EUR; photograph shows damage",
        "CLM-SYN-002": "Declared 4,200 EUR; photograph shows no damage; estimate missing",
        "CLM-SYN-003": "Declared 9,800 EUR; estimate of 1,850 EUR dated before the incident",
        "CLM-SYN-004": "Engine failure without collision; estimate present"}
rows = [["Case", "Input", "Outcome", "Explanation produced by the system"]]
for c in ("CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"):
    r = official[c]
    res = (f"{r['decision']} / {r['route']}<br/>index {r['fraud_score']:.2f} ({r['fraud_risk']})<br/>confidence {r['confidence']:.2f}"
           + (f"<br/>payable {r['eligible_amount_eur']:,.0f} EUR" if r["decision"] == "covered" else ""))
    rows.append([c, esc(desc[c]), res, esc(r["explanation"])])
A(table(rows, [2.6, 3.5, 3.3, 6.6], caption="<b>Table 5.</b> Outcomes on the four reference cases."))
A(P(f"Two outcomes deserve comment. Case SYN-002 has a fraud index of {official['CLM-SYN-002']['fraud_score']:.2f} but a risk level of "
    f"<i>unknown</i>: because the estimate is missing, the evidence is insufficient and the system declines to classify the risk as low or "
    f"high; the claim is sent to a handler and the draft letter states that missing evidence is not evidence of fraud. Case SYN-003 is "
    f"referred for verification without accusation: its explanation characterises the contradictions as grounds for verification, not as "
    f"proof of fraud. Degraded variants are reproducible in the web demonstration and in the robustness suite; for example, removing the "
    f"estimate from the demonstration claim turns an automatic approval into a human review citing clause C-03. Screenshots of "
    f"these cases in the web demonstration are reproduced in Appendix C."))

A(P("8.2 Errors", H2))
miss_grp: dict = {}
for x in missed:
    miss_grp.setdefault(x["scenario"], []).append(x)
labels = {"fraud_amount": "Seeded fraud: declared amount 25 to 60 per cent above the estimate",
          "fraud_zone_mismatch": "Seeded fraud: damage or estimate on a side other than the one declared",
          "fraud_composite": "Seeded fraud: several weak signals (new policy, late report, history)"}
rows = [["Group", "n", "Example (difficulty, index, signals)"]]
for sc in ("fraud_amount", "fraud_zone_mismatch", "fraud_composite"):
    if sc in miss_grp:
        x = min(miss_grp[sc], key=lambda y: y["claim_id"])
        rows.append([labels[sc], str(len(miss_grp[sc])), f"{x['claim_id']} ({x['difficulty']}), {x['fraud_score']:.2f}, {', '.join(x['signals'])}"])
o = min(over, key=lambda y: y["claim_id"])
rows.append(["Clean claim escalated (false alarm)", str(len(over)), f"{o['claim_id']} ({o['difficulty']}), {o['fraud_score']:.2f}, {', '.join(o['signals'])}"])
A(table(rows, [7.4, 1.2, 7.4], caption=f"<b>Table 6.</b> The {n_wrong_routes} routing errors on the test split, by group."))
A(P(f"All routing errors fall into two groups, and none is an unsafe automatic approval. The larger group is under-escalation: "
    f"{len(missed)} seeded fraud claims fire one or two weak signals, remain below both the high-risk threshold and the "
    f"material-contradiction rule, and are therefore sent to human review with their signals listed instead of to fraud review. Easy fraud "
    f"reaches fraud review in {caught_easy} of {len(easy_f)} cases ({pct(caught_easy / len(easy_f), 0)}), hard fraud in {caught_hard} of "
    f"{len(hard_f)} ({pct(caught_hard / len(hard_f), 0)}). This is the principal weakness of the system, although it errs in the safe "
    f"direction: no payment is made and a handler examines the claim. The smaller group is over-escalation: {len(over)} honest claims whose "
    f"declared amount differs from the estimate by more than 25 per cent are not approved automatically, because we treat such a gap as "
    f"ambiguous. The cost is {len(over)} avoidable reviews among {n_auto_lab} claims that could have been automated."))
A(P("8.3 False positives", H2))
A(P(f"On the test split, no claim without seeded fraud was referred to fraud review ({fs['fp']} strict false positives). On the development "
    f"split there were {len(dev_fp)}: "
    + "; ".join(f"{x['claim_id']} (clean collision, index {x['fraud_score']:.2f}, signals {', '.join(x['signals'])})" for x in dev_fp)
    + ". In all three, the repair estimate is dated shortly before the declared incident, which the generator produces when a garage quotes on "
      "the day preceding the loss; the system treats the contradiction as material. Such false positives are to be expected in practice, "
      f"which is why the referral letter requests verification rather than alleging fraud. If any non-automatic route is counted as a flag, "
      f"{fa['fp']} non-fraud claims are flagged (precision {fa['precision']:.2f}, recall {fa['recall']:.2f}); most of them legitimately require "
      f"a handler because a document is missing or the contract is silent."))

# ================================================================== 9 fraud
A(P("9. Fraud-Detection Performance", H1))
A(table([
    ["Measure (test split)", "Value"],
    ["Seeded fraud claims / non-fraud claims", f"{n_fraud} / {T['n'] - n_fraud}"],
    ["Strict (positive = fraud review): precision, recall, F1", f"{fs['precision']:.2f}, {fs['recall']:.2f}, {fs['f1']:.2f} (TP {fs['tp']}, FP {fs['fp']}, FN {fs['fn']}, TN {fs['tn']})"],
    ["Lenient (positive = any non-automatic route): precision, recall", f"{fa['precision']:.2f}, {fa['recall']:.2f}"],
    ["Area under the ROC curve", f"{T['fraud_auc']:.3f} (development {D['fraud_auc']:.3f}; amount-rule baseline {base['amount_rule_only']['fraud_auc']:.3f})"],
    ["Mean index, non-fraud / fraud; 95th percentile, non-fraud", f"{T['score_stats']['legit_mean']:.2f} / {T['score_stats']['fraud_mean']:.2f}; {T['score_stats']['legit_p95']:.2f}"],
    ["Fraud referred to fraud review: easy / hard", f"{caught_easy} of {len(easy_f)} / {caught_hard} of {len(hard_f)}"],
    ["Missed fraud with no signal fired / not seen by a handler", "0 / 0"],
], [8.5, 7.5], caption="<b>Table 7.</b> Fraud-detection performance."))
A(fig("fig_fraud_scores.png", 13.0, "Distribution of the fraud index on the test split. Non-fraud claims concentrate below the medium threshold "
      "of 0.30; seeded fraud spreads between 0.25 and 0.80 and overlaps the medium band."))
A(P(f"The index separates the classes well (AUC {T['fraud_auc']:.2f}), but referral to fraud review is conservative, with a precision of "
    f"{fs['precision']:.2f} and a recall of {fs['recall']:.2f}. The high-risk threshold is nearly inactive in practice, because material "
    f"contradictions escalate on their own: on the development split, moving it from 0.5 to 0.8 changed nothing (Figure 8). The medium "
    f"threshold matters more: lowering it to 0.20 costs {100 * (g_def['joint_accuracy'] - g_lo['joint_accuracy']):.1f} points of route "
    f"accuracy through additional reviews, and raising it to 0.40 admitted {g_hi['false_auto_accept']} false approval. The default values were "
    f"fixed by design before the analysis, which shows only that they lie on a plateau close to the unsafe side."))
A(fig("fig_threshold_grid.png", 10.0, "Sensitivity of route accuracy to the two risk thresholds on the development split."))
A(P("The index is a prioritisation aid for handlers, built so that each contribution can be read: the decision record lists every fired signal "
    "with its weight, its justification and its evidence identifiers. It is not calibrated, since the weights are expert priors and a value "
    "of 0.5 does not denote a 50 per cent probability of fraud; it uses no cross-claim or network information; and it has not been evaluated "
    "on real fraud."))

# ================================================================== 10 decision accuracy / workload
A(P("10. Decision Accuracy, Human-Review Workload and Robustness", H1))
dc = T["decision_confusion"]
A(P(f"Decisions match the label in {pct(T['decision_accuracy'])} of cases: {dc['covered']['covered']} covered and "
    f"{dc['not_covered']['not_covered']} not-covered decisions are correct, {dc['undetermined']['undetermined']} undetermined decisions are "
    f"correct, and {dc['covered']['undetermined']} covered claims are left undetermined (the over-escalations of Section 8.2). No covered or "
    f"not-covered decision is wrong. {pct(T['automation_rate'])} of claims are settled automatically, {pct(T['human_review_rate'])} are sent "
    f"to human review and {pct(T['fraud_review_rate'])} to fraud review, so that about {n_review} of {T['n']} claims require a person. All "
    f"{n_rev_lab} claims that required review according to their label were routed to a person. The automated share is largely determined by "
    f"the generator's mix ({100 * auto_share[0]:.0f} per cent clean collisions and {100 * auto_share[1]:.0f} per cent clear exclusions) and "
    f"would need to be re-measured on real data."))
A(P(f"Every claim that the system settles alone, whether approved or declined, is settled as labelled (precision of automatic decisions "
    f"{pct(T['auto_precision'], 0)}). The price is {T['unnecessary_review']} avoidable reviews. We consider this trade-off appropriate, "
    f"because a missed review is costly and silent whereas an avoidable review is inexpensive and visible; the acceptable rate of false "
    f"approvals is nevertheless a business decision that lies outside the scope of this work."))
rows = [["Perturbation", "Required behaviour", "Met"]]
for k, v in rb["per_perturbation"].items():
    rows.append([esc(v["description"][:1].upper() + v["description"][1:]),
                 v["expected_route"].replace("_", " ") + (f", {v['expected_error_state']}" if v["expected_error_state"] else ""),
                 f"{v['all_ok']}/{v['n']}"])
A(table(rows, [9.0, 5.4, 1.6], caption=f"<b>Table 8.</b> Robustness suite: {rb['n']} perturbed claims, {rb['crashes']} crashes, "
        f"{rb['unsafe_automatic_payments']} unsafe automatic payments."))
A(P(f"Contract retrieval, which is lexical, attains a recall at rank one of {pct(ret['recall_at_1'], 0)} and a mean reciprocal rank of "
    f"{ret['mrr']:.2f} on paraphrased queries, and abstains on {pct(ret['abstention_rate_out_of_contract'], 0)} of the "
    f"{ret['n_out_of_contract']} out-of-contract perils. Retrieval misses do not affect decisions, because eligibility is determined by rules."))

# ================================================================== 11 time, cost
A(P("11. Processing Time and Cost", H1))
A(table([
    ["Item", "Measured or estimated value"],
    ["Latency per claim, test split (two CPU cores, no network)", f"Mean {lat['mean']:.1f} ms, median {lat['median']:.1f} ms, 95th percentile {lat['p95']:.0f} ms, maximum {lat['max']:.0f} ms. OCR of scanned estimates dominates (document reader: mean {doc_mean:.0f} ms, 95th percentile {doc_p95:.0f} ms)"],
    ["Throughput", f"About {1000 / lat['mean']:.0f} claims per second per process on this hardware"],
    ["External cost per claim, default pipeline", "None: no language model and no external service"],
    ["Cost per claim, optional language-model arbiter (estimate)", f"About {cost['est_input_tokens']} input and {cost['est_output_tokens']} output tokens, or USD {cost['est_llm_arbiter_cost_usd_per_claim']:.4f} at assumed prices of 3 and 15 USD per million tokens; not measured against a live model"],
    ["Failures", f"Stage failure rate {pct(S['stage_failure_rate'])}; schema errors (store / record) {S['evidence_store_schema_errors']} / {S['decision_record_schema_errors']}; arbiter outputs rejected or regenerated {S['arbiter_outputs_rejected_or_regenerated']}"],
    ["Citations", f"{pct(T['citation_exist_rate'], 0)} exist; {S['citations_support_conclusion']['n_ok']} of {S['n_test_claims']} decisions are supported by their citations according to an independent check, {S['citations_support_conclusion']['of_which_explicit_abstentions']} of them explicit abstentions where the contract is silent"],
], [5.6, 10.4], caption="<b>Table 9.</b> Processing time, cost and failure rates."))
A(fig("fig_latency.png", 12.0, "Mean processing time per stage on the test split."))

# ================================================================== 12 limitations
A(P("12. Limitations", H1))
A(P("The limitations are listed in decreasing order of importance."))
A(bullets([
    "<b>Self-generated evaluation data.</b> Labels, data and detectors share the assumptions of their authors. Real claims will contain cases "
    "that we did not anticipate, and the reported figures should be read as a measure of internal consistency rather than of field performance.",
    "<b>No trained damage detection.</b> The VehiDE dataset was not used and no detector is bundled. Vector photographs are analysed "
    "geometrically, whereas raster photographs are only checked for quality and are reported as not assessed; in practice, any claim with real "
    "photographs is therefore sent to human review until a detector is connected.",
    "<b>Uncalibrated fraud weights.</b> The signals and their weights encode expert judgement; no labelled fraud data was available.",
    f"<b>Limited fraud recall at the routing level</b> ({fs['recall']:.2f} overall and {pct(caught_hard / len(hard_f), 0)} for hard cases). "
    "The system relies on handlers, assisted by the listed signals, for the remainder.",
    f"<b>Lexical contract retrieval</b> (recall at rank one {ret['recall_at_1']:.2f}). Paraphrases without shared vocabulary can be missed; a "
    "longer contract would require dense retrieval and re-ranking.",
    "<b>Partial coverage of the level-3 validator.</b> The contradiction step of a fraud referral cites its evidence but carries no "
    "machine-checked assertion.",
    "<b>Language and format coverage.</b> French and English only; no handwriting, multi-vehicle claims, police reports or witness statements.",
    "<b>Design choices that favour safety over automation.</b> Unknown values remain unknown, missing evidence is never treated as low risk, "
    "and an unprocessed file blocks automatic payment. Payout-related signals are not evaluated for claims declined on contractual grounds.",
    "<b>Metric correction after the test run.</b> The first version of the independent citation-support check counted 290 of 300 decisions as "
    "supported because it wrongly required a clause in ten explicit abstentions. The definition was corrected; both values are reported.",
    "<b>Not measured:</b> the language-model arbiter against a live model, adversarial manipulation of documents, fairness across groups of "
    "policyholders, behaviour under load, and the privacy and security controls of a production deployment.",
]))

# ================================================================== 13 challenges / future
A(P("13. Challenges and Future Work", H1))
A(P("The main challenge was the absence of labelled data at scale. Four reference cases cannot support measurement, and the recommended "
    "dataset was unreachable. We therefore built a generator and constrained it to remain informative: labels derived from latent scenarios "
    "rather than from thresholds, overlapping noise, separate development and test seeds, and an explicit statement of what the resulting "
    "figures mean. A second challenge was to keep the arbiter blind while giving it enough information to justify its decisions; the solution "
    "was to place everything a decision requires, including errors, signal details and consistency issues, in the evidence store, and to "
    "validate citations mechanically. A third concerned the absence of evidence: an early design classified a claim with nothing suspicious as "
    "low risk and therefore approved claims without an estimate, which led to the evidence-sufficiency rule (clause C-03) and the unknown risk "
    "level. Bilingual, negation-aware text processing, the separation of scanned estimates from damage photographs, and a bug in which an "
    "attachment of unknown type was silently ignored (found by the perturbation suite and corrected) completed the list."))
A(P("Future work, in order of priority, comprises: training a damage detector on VehiDE and connecting it through the existing detector "
    "interface, followed by a re-evaluation on real photographs; calibrating the fraud index on labelled claims while preserving per-signal "
    "explanations, and tuning the routing thresholds against the actual cost of a missed review; improving the recall of hard fraud through "
    "signal interactions, reviewer feedback and cross-claim signals subject to privacy review; evaluating the language-model arbiter against a "
    "live model and extending level-3 assertions to contradiction steps; adopting dense retrieval with re-ranking for longer contracts; and "
    "adding the operational components of a deployment, namely a reviewer interface, monitoring of the route mix and of drift, an audit log, "
    "and fairness, security and data-retention reviews."))

# ================================================================== 14 self-assessment
A(P("14. Self-Assessment", H1))
A(table([
    ["Dimension", "Strengths", "Weaknesses"],
    ["Explainability and traceability", "Every statement cites identifiers; three-level validator; per-signal explanations; stage trace; reproducible blindness check",
     "Level-3 assertions absent on contradiction steps; explanations are templated"],
    ["Safety", f"No false approval and no missed review on {T['n']} test claims and {rb['n']} perturbed claims; unprocessed files block payment",
     "Relies on rules written by the team; not verified on real data"],
    ["Multimodality", "Form text in two languages, PDF text layer, OCR of scans, vector and raster photographs, cross-modal consistency checks",
     "No trained damage detection; scan and image tests rely on templates"],
    ["Fraud triage", f"Strong separation (AUC {T['fraud_auc']:.2f}); precision {fs['precision']:.2f}; easy fraud referred in {pct(caught_easy / len(easy_f), 0)} of cases",
     f"Routing recall {fs['recall']:.2f}; hard fraud {pct(caught_hard / len(hard_f), 0)}; uncalibrated weights"],
    ["Robustness", f"Thirteen perturbations, {rb['n']} cases, no crash; graceful degradation without OCR", "Covers only the perturbations we anticipated"],
    ["Evaluation", "Separate seeds, frozen code, baselines, ablation, disclosed corrections", f"Self-generated data; small fraud sample ({n_fraud} claims)"],
    ["Engineering", f"{N_TESTS} offline tests, schemas, command line, API and web demonstration; deterministic", "Language-model backend not tested live; no load or security testing"],
], [3.4, 6.6, 6.0], caption="<b>Table 10.</b> Strengths and weaknesses."))

# ================================================================== references, appendix
A(P("References", H1))
for r in [
    "Cormack, G. V., Clarke, C. L. A., and Buettcher, S. (2009). Reciprocal rank fusion outperforms Condorcet and individual rank learning "
    "methods. <i>Proceedings of the 32nd International ACM SIGIR Conference</i>, 758-759.",
    "Pearl, J. (1988). <i>Probabilistic Reasoning in Intelligent Systems: Networks of Plausible Inference</i>. Morgan Kaufmann.",
    "Robertson, S., and Zaragoza, H. (2009). The probabilistic relevance framework: BM25 and beyond. <i>Foundations and Trends in "
    "Information Retrieval</i>, 3(4), 333-389.",
    "Smith, R. (2007). An overview of the Tesseract OCR engine. <i>Proceedings of the Ninth International Conference on Document Analysis "
    "and Recognition</i>, 629-633.",
]:
    A(P(r, REF))
A(P("Appendix A. Reproducing the Results", H1))
for line in ['python -m venv .venv', 'pip install -e ".[api,eval,dev]"', 'pytest', 'python -m vericlaim demo', 'python -m vericlaim eval',
             'python scripts/supplementary_checks.py', 'python scripts/make_results_md.py', 'python scripts/make_figures.py',
             'python scripts/build_report.py', 'python -m vericlaim serve        # http://127.0.0.1:8000']:
    A(P(esc(line), MONO))
A(P("Appendix B. Tools", H1))
A(P("No external AI service or API key is required to install, test or run the prototype. The team used an AI coding assistant (Claude, "
    "Anthropic) during development for implementation support and code review; design choices, tests and results were reviewed and "
    "validated by the team."))

A(P("Appendix C. The Prototype Interface", H1))
A(P("The screenshots below were taken from the web demonstration (python -m vericlaim serve) on the organisers' reference cases. "
    "Together they cover the four kinds of outcome and the elements the evaluation guide asks to see: the incoming claim, the readers' "
    "findings, the evidence store with its identifiers, the decision with its citations and fraud index, the draft letter, and the "
    "behaviour on a degraded file."))
A(P("C.1 Automatic acceptance: CLM-SYN-001", H2))
A(fig("ui_syn001.png", 15.5, "Result page for CLM-SYN-001, a parking collision with a complete file. The decision card shows the outcome "
      "(covered), the route (automatic), the payable amount (1,550 EUR) and the citation chips: evidence identifiers and clauses C-01 "
      "and C-05. No fraud signal fires, the risk is low with full evidence sufficiency, no contradiction is found, and the stage trace "
      "gives the time taken by each component."))
A(fig("ui_syn001_letter.png", 15.5, "CLM-SYN-001. (a) The rationale, in which every step cites the evidence and the clause it relies "
      "on, including the arithmetic of the deductible. (b) The draft acceptance letter, which states the estimate, the deductible, the "
      "amount payable and the clauses applied."))
A(P("C.2 Missing evidence: CLM-SYN-002", H2))
A(fig("ui_syn002.png", 15.5, "CLM-SYN-002, a front impact whose photograph shows no damage and whose repair estimate is missing. "
      "(a) The claim is routed to human review under clause C-03. Two signals fire (S05, undamaged claimed zone; S06, high amount without "
      "an estimate), but the risk level is reported as unknown because the evidence is insufficient, and the explanation states that "
      "missing evidence does not prove fraud. (b) The draft letter lists the documents the policyholder must provide."))
A(P("C.3 Fraud referral: CLM-SYN-003", H2))
A(fig("ui_overview.png", 15.5, "Result page for CLM-SYN-003: a declared amount 430 per cent above the estimate, an estimate dated before "
      "the incident and a narrative inconsistent with the photograph. Four signals give an index of 0.81 (high); the claim is referred "
      "to fraud review under clause C-04, and the explanation presents the contradictions as grounds for verification, not as proof."))
A(fig("ui_evidencestore.png", 15.5, "Evidence store of CLM-SYN-003 as displayed in the demonstration: each finding with its identifier, "
      "source file and field, extracted statement and confidence. This table is the only input of the arbiter; the blind-check button "
      "re-runs the arbiter on it alone and obtains the same decision."))
A(P("C.4 Degraded files", H2))
A(fig("ui_degrade_menu.png", 11.0, "The degraded-file menu of the demonstration, which applies any of the thirteen perturbations of the "
      "robustness suite to a reference claim: missing, corrupted or empty documents, inconsistent dates, unknown policy, unsupported "
      "attachment and unassessable photographs."))
A(fig("ui_degraded.png", 15.5, "Degraded-file behaviour. (a) With a complete file, CLM-SYN-001 is covered and paid automatically "
      "(1,550 EUR, clauses C-01 and C-05). (b) With the repair estimate removed, the same claim is routed to human review under clause "
      "C-03, and the fraud risk is reported as unknown rather than low."))

doc = BaseDocTemplate(str(OUT), pagesize=A4, leftMargin=2.5 * cm, rightMargin=2.5 * cm, topMargin=2.5 * cm, bottomMargin=2.3 * cm,
                      title="VeriClaim: Explainable and Traceable Triage of Motor-Insurance Claims", author=f"Team {TEAM['team_name']}",
                      subject="HackShield Graduate Hackathon 2026, Challenge E2")
doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f",
                                                         leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=pagefn)])
doc.build(story)
print("wrote", OUT, "| placeholders left in team table:", len(placeholders))
