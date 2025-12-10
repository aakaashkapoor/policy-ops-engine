"""Intent models representing parsed understanding of a request.

With the policy-driven architecture:
- `system` is a string matching policy.json system names (e.g., "AWS", "Okta")
- `action` is a string matching policy.json action names (e.g., "read", "admin")
"""

from pydantic import BaseModel, Field


class ParsedIntent(BaseModel):
    """Structured representation of what the user is requesting.
    
    This is the output of intent parsing - a normalized view of the
    raw request text that the policy engine can reason about.
    
    With the policy-driven architecture:
    - system: String matching a key in policy.systems (e.g., "AWS", "Okta")
    - action: String matching a key in policy.systems[system].actions (e.g., "read", "create_user")
    
    The parser reads patterns from policy.json to determine these values.
    """

    # Core fields from the request
    request_id: str
    requester_email: str
    department: str
    raw_text: str

    # Policy-driven fields (strings matching policy.json keys)
    system: str = "UNKNOWN"  # Matches policy.systems key
    action: str = "access"   # Matches policy.systems[system].actions key
    
    # Additional extracted data
    resource: str | None = None       # Specific resource (channel name, database, etc.)
    target_user: str | None = None    # For user management (create/delete) and revoke
    item: str | None = None           # For hardware requests
    estimated_cost: float | None = None
    justification: str | None = None

    # Parsing metadata
    parser_source: str = Field(default="unknown", description="Which parser: 'regex', 'llm', or 'fallback'")
    clarification_needed: bool = Field(default=False, description="If True, PolicyEngine returns CLARIFICATION_NEEDED")
    needs_llm_fallback: bool = Field(default=False, description="True if regex couldn't extract enough info")
    fuzzy_corrections: list[tuple[str, str]] = Field(default_factory=list, description="List of (original, corrected) fuzzy matches applied")
