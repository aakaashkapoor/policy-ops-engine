"""Audit log models for recording decisions."""

from datetime import datetime

from pydantic import BaseModel

from auto_ops_agent.models.decision_models import DecisionStatus


class AuditLogEntry(BaseModel):
    """An entry in the audit log recording a processed request.
    
    Attributes:
        timestamp: When the decision was made.
        request_id: The original request ID.
        requester_email: Who made the request.
        department: The requester's department.
        status: The final decision status.
        action: What action was requested (e.g., "read", "join_channel").
        system: Which system was involved (e.g., "AWS", "Slack").
        reason: Human-readable reason for the decision.
        parser_type: Which parser was used (regex, llm, etc.).
    """

    timestamp: datetime
    request_id: str
    requester_email: str
    department: str
    status: DecisionStatus
    action: str
    system: str
    reason: str
    parser_type: str
