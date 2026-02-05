from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

@dataclass(frozen=True)
class OrchestratorPolicies:
    # thresholds
    min_confidence_to_approve: float = 0.75
    min_doc_quality_score: float = 0.70
    min_hts_confidence: float = 0.70

    # retries
    max_retries: Dict[str, int] = None

    def __post_init__(self):
        if self.max_retries is None:
            object.__setattr__(self, "max_retries", {"ingestion": 2, "hts": 2, "compliance": 1})


DEFAULT_POLICIES = OrchestratorPolicies()
