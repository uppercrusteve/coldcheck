"""coldcheck: deterministic pre-send copy hygiene checks for cold-email drafts."""

__version__ = "0.1.0"

from .config import ConfigError, RuleConfig
from .engine import (
    ADVISORY_TEXT,
    DEDUCTIONS,
    GRADE_BANDS,
    Draft,
    DraftError,
    Finding,
    Report,
    check_draft,
    lint_text,
    validate_draft,
)

__all__ = [
    "ADVISORY_TEXT",
    "ConfigError",
    "DEDUCTIONS",
    "Draft",
    "DraftError",
    "Finding",
    "GRADE_BANDS",
    "Report",
    "RuleConfig",
    "check_draft",
    "lint_text",
    "validate_draft",
    "__version__",
]
