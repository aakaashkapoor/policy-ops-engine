"""Internal: LLM-based intent parser with safety validation.

NOTE: This is an internal implementation. Use IntentParser from the main module.
"""

import json
import re
from typing import Any

from auto_ops_agent.models.input_models import RawRequest
from auto_ops_agent.models.intent_models import ParsedIntent
from auto_ops_agent.utils._llm_client import LLMClient, LLMClientError


# Default systems when no policy is provided
DEFAULT_KNOWN_SYSTEMS = {"Slack", "Jira", "GitHub", "AWS", "Okta", "NetSuite", "Excel", "Hardware"}


def generate_intent_parsing_prompt(known_systems: set[str] | None = None) -> str:
    """Generate the LLM prompt dynamically based on known systems from policy.
    
    Args:
        known_systems: Set of system names from policy.json. If None, uses defaults.
        
    Returns:
        The prompt template string.
    """
    systems = known_systems if known_systems else DEFAULT_KNOWN_SYSTEMS
    systems_str = ", ".join(sorted(systems)) + ", UNKNOWN"
    
    return f'''You are an intent parser for an IT operations system. Parse the access/ops request into structured JSON.

KNOWN SYSTEMS (use these exact names, correct any typos):
- Okta: SSO, identity management, authentication, login
- Slack: messaging, channels (names start with #)
- AWS: cloud infrastructure, databases, S3, EC2, production servers
- GitHub: code repositories, version control, repos
- Jira: issue tracking, project management, tickets
- Hardware: laptops, monitors, keyboards, equipment purchases
- If none match, use: UNKNOWN

ACTIONS (extract from context):
- For system access: "access", "read", "write", "admin"
- For Slack: "join_channel"
- For Hardware: "request"
- For revocations: "revoke_access"

RULES:
1. CORRECT TYPOS: If text looks like a misspelling of a known system, use the correct name
2. INFER CONTEXT: "production database" → AWS, "SSO" or "identity" → Okta, "#channel" → Slack
3. FOR REVOCATIONS: Set system="GLOBAL", action="revoke_access", extract target_user email EXACTLY as written
4. FOR HARDWARE: Extract the item name and estimated_cost if mentioned
5. Extract resources/emails EXACTLY as they appear in text

WHEN TO SET clarification_needed=true:
- The system CANNOT be determined (e.g., "I need access please" - access to WHAT?)
- Required information is missing:
  * Slack requests REQUIRE a channel name (#something)
  * Revocations REQUIRE a target_user email address
- Request is too vague to act on (e.g., "help me", "can you do something")
- NEVER guess or infer missing required fields - ask for clarification instead

EXAMPLES:
- "I need access please" → system=UNKNOWN, clarification_needed=true (no system specified)
- "Add me to Slack" → system=Slack, action=join_channel, clarification_needed=true (no channel)
- "Revoke access for compromised account" → clarification_needed=true (no target email)
- "I need Okta access" → system=Okta, action=access, clarification_needed=false
- "Add me to #engineering" → system=Slack, action=join_channel, resource=#engineering, clarification_needed=false
- "Revoke access for jane@co.com" → system=GLOBAL, action=revoke_access, target_user=jane@co.com, clarification_needed=false

REQUEST:
User: {{user_email}}
Department: {{department}}  
Text: "{{raw_text}}"

Return ONLY valid JSON:
{{{{
  "system": "Okta",
  "action": "access",
  "resource": null,
  "target_user": null,
  "item": null,
  "estimated_cost": null,
  "justification": null,
  "clarification_needed": false
}}}}'''


class _LLMIntentParser:
    """Internal: LLM-backed intent parser for complex/ambiguous requests.

    NOTE: This is an internal implementation class. Do not import directly.
    Use IntentParser from auto_ops_agent.parsing instead.

    This parser uses an LLM to understand complex natural language
    requests that the regex parser cannot handle. The LLM prompt
    is generated dynamically from policy.json.

    CRITICAL SAFETY CONSTRAINTS:
        1. The LLM is ONLY used for intent parsing (extracting structure).
        2. The LLM output MUST be validated against known systems.
        3. The LLM NEVER makes policy decisions.
        4. Invalid LLM output results in clarification_needed=True.
        5. Prompt injection attempts are handled by the policy engine
           (e.g., "grant admin" -> action="admin" -> DENIED by policy).

    The policy engine is the SOLE authority for allow/deny decisions.
    """

    def __init__(self, llm_client: LLMClient, known_systems: set[str] | None = None):
        """Initialize the LLM parser.
        
        Args:
            llm_client: Client for making LLM API calls.
            known_systems: Systems from policy.json. If None, uses defaults.
        """
        self._client = llm_client
        self._known_systems = known_systems or DEFAULT_KNOWN_SYSTEMS
        self._prompt_template = generate_intent_parsing_prompt(known_systems)

    def parse(self, raw: RawRequest) -> ParsedIntent:
        """Parse a raw request using LLM assistance.
        
        Args:
            raw: The raw request to parse.
            
        Returns:
            ParsedIntent with extracted fields.
        """
        import logging
        logger = logging.getLogger(__name__)
        
        try:
            # Build prompt from dynamic template
            prompt = self._prompt_template.format(
                user_email=raw.user_email,
                department=raw.department,
                raw_text=raw.raw_text,
            )

            # Call LLM
            response = self._client.complete(prompt)
            logger.debug(f"LLM response for {raw.id}: {response[:500]}...")

            # Parse JSON response
            data = self._parse_json_response(response)
            if data is None:
                logger.warning(f"Failed to parse JSON from LLM for {raw.id}. Response: {response[:200]}")
                return self._make_fallback_intent(raw, "Failed to parse LLM JSON response")

            logger.debug(f"Parsed LLM data for {raw.id}: {data}")
            
            # Build ParsedIntent from LLM output
            intent = self._build_intent_from_llm(raw, data)
            return intent

        except LLMClientError as e:
            logger.error(f"LLM client error for {raw.id}: {e}")
            return self._make_fallback_intent(raw, f"LLM client error: {e}")
        except Exception as e:
            logger.error(f"Unexpected error parsing {raw.id}: {e}")
            return self._make_fallback_intent(raw, f"Unexpected error: {e}")

    def _parse_json_response(self, response: str) -> dict[str, Any] | None:
        """Parse JSON from LLM response, handling common issues."""
        response = response.strip()
        
        # Try direct parse first
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            pass

        # Try to find JSON object in response
        json_match = re.search(r"\{.*\}", response, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group())
            except json.JSONDecodeError:
                pass

        return None

    def _build_intent_from_llm(self, raw: RawRequest, data: dict[str, Any]) -> ParsedIntent:
        """Build ParsedIntent from LLM output with validation."""
        # Extract system and validate against known systems
        system = str(data.get("system", "UNKNOWN"))
        if system not in self._known_systems and system != "UNKNOWN" and system != "GLOBAL":
            system = "UNKNOWN"
        
        # Extract action
        action = str(data.get("action", "access"))

        resource = data.get("resource")
        target_user = data.get("target_user")
        item = data.get("item")
        estimated_cost = data.get("estimated_cost")
        justification = data.get("justification")
        clarification_needed = data.get("clarification_needed", False)

        if estimated_cost is not None:
            try:
                estimated_cost = float(estimated_cost)
            except (ValueError, TypeError):
                estimated_cost = None

        return ParsedIntent(
            request_id=raw.id,
            requester_email=raw.user_email,
            department=raw.department,
            raw_text=raw.raw_text,
            system=system,
            action=action,
            resource=resource,
            target_user=target_user,
            item=item,
            estimated_cost=estimated_cost,
            justification=justification,
            parser_source="llm",
            clarification_needed=clarification_needed,
            needs_llm_fallback=False,
        )

    def _make_fallback_intent(self, raw: RawRequest, reason: str) -> ParsedIntent:
        """Create a fallback intent when LLM parsing fails."""
        return ParsedIntent(
            request_id=raw.id,
            requester_email=raw.user_email,
            department=raw.department,
            raw_text=raw.raw_text,
            system="UNKNOWN",
            action="access",
            parser_source="llm_fallback",
            clarification_needed=True,
            needs_llm_fallback=True,
            justification=reason,
        )
