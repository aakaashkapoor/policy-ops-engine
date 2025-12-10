"""Audit logger for recording all decisions."""

import json
from datetime import datetime, timezone
from pathlib import Path

from auto_ops_agent.models.decision_models import PolicyDecision
from auto_ops_agent.models.intent_models import ParsedIntent
from auto_ops_agent.models.log_models import AuditLogEntry


class AuditLogger:
    """Logs all policy decisions to a JSONL file for audit purposes.
    
    Each processed request results in one line in the audit log,
    containing the decision, reason, and metadata about the request.
    
    Attributes:
        path: Path to the audit log file (JSONL format).
    """

    def __init__(self, path: Path | None = None):
        """Initialize the audit logger.
        
        Args:
            path: Path to the audit log file. If None, logging is disabled.
        """
        self._path = Path(path) if path else None

    def log(
        self,
        intent: ParsedIntent,
        decision: PolicyDecision,
        parser_type: str,
    ) -> None:
        """Log a decision to the audit trail.
        
        Args:
            intent: The parsed intent that was evaluated.
            decision: The policy decision that was made.
            parser_type: Which parser was used ("regex", "llm", etc.).
        """
        if self._path is None:
            return  # Logging disabled

        entry = AuditLogEntry(
            timestamp=datetime.now(timezone.utc),
            request_id=intent.request_id,
            requester_email=intent.requester_email,
            department=intent.department,
            status=decision.status,
            action=intent.action,
            system=intent.system,
            reason=decision.reason,
            parser_type=parser_type,
        )

        self._write_entry(entry)

    def _write_entry(self, entry: AuditLogEntry) -> None:
        """Write an entry to the log file.
        
        Args:
            entry: The audit log entry to write.
        """
        # Convert to JSON, handling datetime and enum serialization
        entry_dict = entry.model_dump()
        entry_dict["timestamp"] = entry.timestamp.isoformat()
        entry_dict["status"] = entry.status.value

        line = json.dumps(entry_dict)

        # Append to file
        with open(self._path, "a") as f:
            f.write(line + "\n")
