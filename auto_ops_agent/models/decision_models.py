"""Decision models representing the output of the policy engine."""

from enum import Enum
from typing import Any

from pydantic import BaseModel


class DecisionStatus(str, Enum):
    """The final decision status for a request."""

    APPROVED = "APPROVED"
    DENIED = "DENIED"
    REQUIRES_APPROVAL = "REQUIRES_APPROVAL"
    CLARIFICATION_NEEDED = "CLARIFICATION_NEEDED"


class PolicyDecision(BaseModel):
    """The result of evaluating a request against policy.
    
    This is the output of the PolicyEngine and serves as input to the Executor.
    
    Attributes:
        request_id: Original request ID.
        raw_text: Original request text (for debugging).
        status: The decision (APPROVED, DENIED, etc.).
        service: The target service/system for the action.
        action: The specific action to take (e.g., "SLACK_ADD_TO_CHANNEL").
        payload: Service-specific payload for executing the action.
        reason: Human-readable explanation of the decision.
        requires_manual_approval: If True, a human must approve before execution.
        questions: For CLARIFICATION_NEEDED, list of questions to ask.
    """

    request_id: str
    raw_text: str | None = None  # Original query for debugging
    status: DecisionStatus
    service: str | None = None
    action: str | None = None
    payload: dict[str, Any] | None = None
    reason: str
    requires_manual_approval: bool = False
    questions: list[str] | None = None
