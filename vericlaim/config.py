"""Central configuration: paths, thresholds and business rules.

Every threshold that influences a routing decision lives here so that it is visible,
documented and can be tuned (on the *dev* split only - see docs/EVALUATION_PROTOCOL.md).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
CONTRACT_SCHEMA_PATH = REPO_ROOT / "contracts" / "evidence-store.schema.json"
DECISION_SCHEMA_PATH = REPO_ROOT / "contracts" / "decision-record.schema.json"
DEFAULT_CONTRACT_PATH = DATA_DIR / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md"
DEFAULT_POLICY_FILES = (
    DATA_DIR / "synthetic-dataset" / "policies.json",
    DATA_DIR / "vericlaim" / "policies-extra.json",
)

SUPPORTED_IMAGE_EXT = {".svg", ".png", ".jpg", ".jpeg"}
SUPPORTED_DOC_EXT = {".pdf", ".txt"}
UNSUPPORTED_BUT_KNOWN_EXT = {".wav", ".mp3", ".m4a", ".mp4"}  # audio/video: out of scope of this prototype


@dataclass(frozen=True)
class Settings:
    # --- amount consistency (declared amount vs repair estimate), relative to the estimate
    amount_tol_weak: float = 0.10
    amount_tol_moderate: float = 0.25
    amount_tol_strong: float = 0.60

    # --- fraud score thresholds (score is a prioritisation index, NOT a probability of fraud)
    fraud_medium: float = 0.30   # >= : risk "medium" -> human review
    fraud_high: float = 0.60     # >= : risk "high"   -> fraud review

    # --- business rules
    auto_approve_limit_eur: float = 10_000.0   # authority limit for automatic settlement
    min_confidence_auto: float = 0.70          # below -> human review
    high_amount_no_estimate_eur: float = 3_000.0
    new_policy_days: int = 30
    late_report_days: int = 30
    frequent_claimant_threshold: int = 3

    # --- image quality gates (raster images only)
    min_image_side_px: int = 480
    min_sharpness: float = 40.0       # variance of the Laplacian
    min_brightness: float = 35.0      # mean grey level, 0-255

    # --- clause retrieval
    min_clause_similarity: float = 0.08

    # --- severity bands: damage-overlay area / vehicle bounding-box area
    severity_minor_max: float = 0.02
    severity_moderate_max: float = 0.12

    # --- LLM arbiter (optional)
    llm_max_attempts: int = 3


DEFAULT_SETTINGS = Settings()
