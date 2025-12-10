"""Custom exception types for auto-ops-agent."""


class AutoOpsError(Exception):
    """Base exception for all auto-ops-agent errors."""

    pass


class IntentParsingError(AutoOpsError):
    """Raised when intent parsing fails catastrophically.
    
    Note: Most parsing ambiguity should NOT raise this.
    Instead, return a ParsedIntent with intent_type=OTHER.
    This exception is for truly unrecoverable parsing failures.
    """

    pass
