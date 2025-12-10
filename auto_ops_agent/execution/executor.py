"""Executor converts policy decisions into final output format."""

from typing import Any

from auto_ops_agent.models.decision_models import PolicyDecision


class Executor:
    """Converts PolicyDecision objects into the final output format.
    
    The Executor is responsible for:
        1. Transforming internal PolicyDecision objects to output JSON.
        2. Ensuring consistent output schema.
        3. Adding any execution-specific metadata.
    
    Note: The Executor does NOT make policy decisions. It only formats
    the decisions made by the PolicyEngine.
    """

    def execute(self, decision: PolicyDecision) -> dict[str, Any]:
        """Convert a policy decision to output format.
        
        Args:
            decision: The PolicyDecision to convert.
            
        Returns:
            A dictionary suitable for JSON serialization.
        """
        return decision_to_output(decision)

    def execute_batch(self, decisions: list[PolicyDecision]) -> list[dict[str, Any]]:
        """Convert multiple policy decisions to output format.
        
        Args:
            decisions: List of PolicyDecisions to convert.
            
        Returns:
            List of dictionaries suitable for JSON serialization.
        """
        return build_output(decisions)


def decision_to_output(decision: PolicyDecision) -> dict[str, Any]:
    """Convert a single PolicyDecision to output dictionary.
    
    Args:
        decision: The PolicyDecision to convert.
        
    Returns:
        A dictionary with the output schema:
            - request_id: str
            - status: str
            - service: str | None
            - action: str | None
            - payload: dict | None
            - reason: str
            - requires_manual_approval: bool
            - questions: list[str] | None (for CLARIFICATION_NEEDED)
    """
    return decision.model_dump(exclude_none=True)


def build_output(decisions: list[PolicyDecision]) -> list[dict[str, Any]]:
    """Convert multiple PolicyDecisions to output format.
    
    Args:
        decisions: List of PolicyDecisions to convert.
        
    Returns:
        List of output dictionaries.
    """
    return [decision_to_output(d) for d in decisions]
