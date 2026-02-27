from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

from .state import OrchestratorState


@dataclass(frozen=True)
class OrchestratorPolicies:
    # Auto-approve threshold
    min_confidence_to_approve: float = 0.75

    # Thresholds for corrective loops
    min_doc_quality_score: float = 0.70
    min_hts_confidence: float = 0.70

    # HITL triggers
    always_human_on_high_compliance_risk: bool = True
    min_confidence_before_human: float = 0.55
    min_risk_score_for_human: float = 0.70

    # Retries
    max_retries: Dict[str, int] = None

    def __post_init__(self):
        if self.max_retries is None:
            object.__setattr__(
                self,
                "max_retries",
                {"ingestion": 2, "hts": 2, "compliance_ingestion": 1, "compliance": 1},
            )


DEFAULT_POLICIES = OrchestratorPolicies()


def requires_human_review(
    state: OrchestratorState, policies: OrchestratorPolicies = DEFAULT_POLICIES
) -> Tuple[bool, str]:
    compliance_risk = state.get("compliance_risk", "medium")
    confidence = float(state.get("confidence", 0.0))
    risk_score = float(state.get("risk_score", 0.0))

    if policies.always_human_on_high_compliance_risk and compliance_risk == "high":
        return True, "High compliance risk"

    if risk_score >= policies.min_risk_score_for_human:
        return True, f"Risk score >= {policies.min_risk_score_for_human:.2f}"

    if confidence < policies.min_confidence_before_human:
        return True, f"Confidence < {policies.min_confidence_before_human:.2f}"

    return False, ""