"""Main intent parser API that orchestrates regex and LLM parsing.

This is the primary entry point for intent parsing. Use IntentParser
instead of importing the internal _RegexIntentParser or _LLMIntentParser.
"""

from typing import Any, Protocol

from auto_ops_agent.models.input_models import RawRequest
from auto_ops_agent.models.intent_models import ParsedIntent
from auto_ops_agent.models.policy_models import PolicyConfig
from auto_ops_agent.utils._llm_client import LLMClient
from auto_ops_agent.utils._fuzzy_matcher import _FuzzyMatcher
from auto_ops_agent.parsing._llm_parser import _LLMIntentParser
from auto_ops_agent.parsing._regex_parser import _RegexIntentParser


class IntentParserProtocol(Protocol):
    """Protocol defining the interface for intent parsers.
    
    All parsers (regex, LLM, etc.) must implement this interface.
    The parser takes a RawRequest and produces a ParsedIntent.
    
    SAFETY NOTE: Parsers ONLY extract structured data from text.
    They do NOT make policy decisions. The PolicyEngine is the
    sole authority for allow/deny decisions.
    """

    def parse(self, raw: RawRequest) -> ParsedIntent:
        """Parse a raw request into a structured intent.
        
        Args:
            raw: The raw request to parse.
            
        Returns:
            A ParsedIntent with structured fields extracted from the text.
            
        Note:
            If parsing fails or is ambiguous, the parser should still return
            a ParsedIntent with system="UNKNOWN" rather than raising an
            exception. The policy engine will handle unclear intents by
            requesting clarification.
        """
        ...


class IntentParser:
    """Main intent parser API with regex-first, LLM-fallback strategy.

    This is the primary entry point for intent parsing in auto_ops_agent.
    Import this class from auto_ops_agent.parsing, not the internal parsers.

    Architecture:
        1. Try _RegexIntentParser first (fast, deterministic)
        2. If regex is insufficient, fall back to _LLMIntentParser
        3. Validate LLM output; if invalid, return unclear intent

    The PolicyEngine receives the final ParsedIntent and uses the
    clarification_needed flag to decide if it should request more info.

    SAFETY GUARANTEES:
        - LLM is never trusted blindly
        - Invalid/suspicious LLM output triggers clarification
        - The policy engine (not the parser) makes all allow/deny decisions
    """

    def __init__(
        self,
        llm_client: LLMClient | None = None,
        policy: PolicyConfig | dict[str, Any] | None = None,
    ):
        """Initialize the intent parser.

        Args:
            llm_client: LLM client for fallback parsing. If None, LLM
                       fallback is disabled and unclear regex results
                       will go straight to clarification.
            policy: Policy configuration (PolicyConfig or raw dict).
                   Used for pattern generation and LLM prompt creation.
        """
        # Convert dict to PolicyConfig if needed
        if policy is None:
            raise ValueError("Policy configuration is required")
        
        if isinstance(policy, dict):
            self._policy = PolicyConfig(**policy)
        else:
            self._policy = policy

        # Check if LLM fallback is enabled in policy
        enable_llm_fallback = True
        if self._policy.parsing:
            enable_llm_fallback = self._policy.parsing.enable_llm_fallback

        # Initialize fuzzy matcher for typo correction
        # Uses policy dict for vocabulary extraction
        fuzzy_matcher = _FuzzyMatcher(policy if isinstance(policy, dict) else policy.model_dump())

        # Initialize regex parser with policy and fuzzy matcher
        self._regex_parser = _RegexIntentParser(self._policy, fuzzy_matcher=fuzzy_matcher)

        # Only initialize LLM parser if both llm_client is provided AND config allows it
        self._llm_parser = None
        if llm_client and enable_llm_fallback:
            # Pass policy systems to LLM parser for prompt generation
            known_systems = set(self._policy.systems.keys())
            self._llm_parser = _LLMIntentParser(llm_client, known_systems)

    def parse(self, raw: RawRequest) -> ParsedIntent:
        """Parse a raw request using regex-first, LLM-fallback strategy.
        
        Args:
            raw: The raw request to parse.
            
        Returns:
            ParsedIntent from regex, LLM, or fallback path.
        """
        # Step 1: Try regex parser first
        regex_intent = self._regex_parser.parse(raw)

        # Step 2: Check if regex result is sufficient
        if self._is_sufficient(regex_intent):
            return regex_intent

        # Step 3: If no LLM client, return unclear intent
        if self._llm_parser is None:
            return self._make_unclear_intent(raw, regex_intent)

        # Step 4: Try LLM parser
        llm_intent = self._llm_parser.parse(raw)

        # Step 5: If LLM explicitly says clarification is needed, trust that
        # This is a VALID result - the LLM is telling us the request is unclear
        if llm_intent.clarification_needed:
            return llm_intent

        # Step 6: Validate LLM output for other cases
        if not self._is_valid_llm_intent(llm_intent):
            return self._make_unclear_intent(raw, regex_intent)

        return llm_intent

    def _is_sufficient(self, intent: ParsedIntent) -> bool:
        """Check if regex parsing is sufficient for this intent.
        
        The regex parser sets needs_llm_fallback=True when it couldn't
        extract enough info (unknown intent/system or missing critical fields).
        
        Returns:
            True if the regex intent has enough info for policy evaluation.
        """
        return not intent.needs_llm_fallback

    def _is_valid_llm_intent(self, intent: ParsedIntent) -> bool:
        """Validate LLM output to detect hallucinations and overreach.
        
        Checks:
        1. If LLM claims admin access, verify "admin" appears in raw text
        2. If LLM specifies a resource, verify it appears in raw text
        3. If the intent is still essentially UNKNOWN, it's not valid
        4. If the LLM itself flagged clarification_needed, respect that
        
        Returns:
            True if the LLM output looks trustworthy.
        """
        raw_lower = intent.raw_text.lower()

        # 1. Admin access claim must be grounded in the text
        if intent.action in ("admin", "superadmin"):
            admin_keywords = ("admin", "superadmin", "super admin", "administrator")
            if not any(k in raw_lower for k in admin_keywords):
                return False

        # 2. Resource names should appear in the original text
        if intent.resource:
            resource_lower = intent.resource.lower()
            # Allow some flexibility - check if main words are present
            resource_words = [w for w in resource_lower.split() if len(w) > 2]
            if resource_words and not any(w in raw_lower for w in resource_words):
                return False

        # 3. Target user email should appear in the text
        if intent.target_user:
            if intent.target_user.lower() not in raw_lower:
                return False

        # 4. If still essentially UNKNOWN, not valid enough
        if intent.system == "UNKNOWN" and intent.action == "access":
            return False

        # 5. Respect LLM's own uncertainty signal
        if intent.clarification_needed:
            return False

        return True

    def _make_unclear_intent(self, raw: RawRequest, regex_intent: ParsedIntent) -> ParsedIntent:
        """Create an unclear intent that will trigger CLARIFICATION_NEEDED.
        
        We preserve whatever the regex parser did find, but mark the
        intent as needing clarification.
        """
        return ParsedIntent(
            request_id=raw.id,
            requester_email=raw.user_email,
            department=raw.department,
            raw_text=raw.raw_text,
            # Preserve regex findings (may help with clarification questions)
            system=regex_intent.system,
            action=regex_intent.action,
            resource=regex_intent.resource,
            target_user=regex_intent.target_user,
            item=regex_intent.item,
            estimated_cost=regex_intent.estimated_cost,
            fuzzy_corrections=regex_intent.fuzzy_corrections,
            # Mark as unclear
            parser_source="fallback",
            clarification_needed=True,
            needs_llm_fallback=True,
        )
