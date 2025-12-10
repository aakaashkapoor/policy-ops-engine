"""Policy-driven regex parser.

This parser reads patterns from policy.json to detect:
- System: using policy.systems[].keywords
- Action: using policy.systems[].actions[].patterns

No hardcoded patterns - adding new systems/actions requires only policy.json changes.
"""

import logging
import re
from typing import TYPE_CHECKING

from auto_ops_agent.models.input_models import RawRequest
from auto_ops_agent.models.intent_models import ParsedIntent
from auto_ops_agent.models.policy_models import PolicyConfig

if TYPE_CHECKING:
    from auto_ops_agent.utils._fuzzy_matcher import _FuzzyMatcher

logger = logging.getLogger(__name__)


class _RegexIntentParser:
    """Policy-driven regex parser.
    
    Reads patterns from policy.json to detect systems and actions.
    No hardcoded patterns - fully configurable via policy.
    
    Flow:
        1. Detect system using keywords from policy
        2. Detect action using patterns from policy
        3. Extract additional data (emails, channels, items)
        4. Return ParsedIntent with (system, action) strings
    """

    # Universal patterns (not system-specific)
    EMAIL_PATTERN = re.compile(r"[\w.-]+@[\w.-]+\.\w+")
    COST_PATTERN = re.compile(r"\$([\d,]+(?:\.\d{2})?)")

    def __init__(
        self,
        policy: PolicyConfig,
        fuzzy_matcher: "_FuzzyMatcher | None" = None,
        hardware_keywords: set[str] | None = None,
    ):
        """Initialize parser with policy configuration.
        
        Args:
            policy: The PolicyConfig loaded from policy.json.
            fuzzy_matcher: Optional _FuzzyMatcher for typo correction.
            hardware_keywords: Optional hardware keywords (loaded from hardware_prices.json).
        """
        self._policy = policy
        self._fuzzy_matcher = fuzzy_matcher
        
        # Build system keyword -> system name mapping
        self._system_keywords = policy.get_system_keywords()
        logger.info(f"Loaded {len(self._system_keywords)} system keywords")
        
        # Build action patterns per system
        # Sort patterns by length (descending) so longer/more specific patterns match first
        self._action_patterns: dict[str, list[tuple[re.Pattern, str]]] = {}
        for system_name, system_config in policy.systems.items():
            patterns = []
            for action_name, action_config in system_config.actions.items():
                for pattern_str in action_config.patterns:
                    try:
                        compiled = re.compile(pattern_str, re.IGNORECASE)
                        patterns.append((compiled, action_name, len(pattern_str)))
                    except re.error as e:
                        logger.warning(f"Invalid pattern '{pattern_str}' for {system_name}.{action_name}: {e}")
            # Sort by pattern length descending (longer patterns first)
            patterns.sort(key=lambda x: -x[2])
            # Remove the length from the tuple
            self._action_patterns[system_name] = [(p, a) for p, a, _ in patterns]
        
        # Global action patterns (e.g., revoke_access)
        self._global_action_patterns: list[tuple[re.Pattern, str]] = []
        for action_name, action_config in policy.global_actions.items():
            for pattern_str in action_config.patterns:
                try:
                    compiled = re.compile(pattern_str, re.IGNORECASE)
                    self._global_action_patterns.append((compiled, action_name))
                except re.error as e:
                    logger.warning(f"Invalid global pattern '{pattern_str}': {e}")
        
        # Hardware keywords for item extraction
        if hardware_keywords is None:
            from auto_ops_agent.utils.hardware_pricing import get_hardware_keywords
            hardware_keywords = get_hardware_keywords()
        self._hardware_keywords = hardware_keywords
        
        # Build detection patterns per system (for priority detection like #channel)
        self._detection_patterns: list[tuple[re.Pattern, str]] = []
        for system_name, system_config in policy.systems.items():
            for pattern_str in system_config.detection_patterns:
                try:
                    compiled = re.compile(pattern_str, re.IGNORECASE)
                    self._detection_patterns.append((compiled, system_name))
                except re.error as e:
                    logger.warning(f"Invalid detection pattern '{pattern_str}' for {system_name}: {e}")
        
        # Build resource extraction patterns per system (from policy.systems[].resource_pattern)
        self._resource_patterns: dict[str, re.Pattern] = {}
        for system_name, system_config in policy.systems.items():
            if system_config.resource_pattern:
                try:
                    compiled = re.compile(system_config.resource_pattern, re.IGNORECASE)
                    self._resource_patterns[system_name] = compiled
                except re.error as e:
                    logger.warning(f"Invalid resource pattern '{system_config.resource_pattern}' for {system_name}: {e}")
        
        if fuzzy_matcher:
            logger.info("Fuzzy matching enabled for typo correction")

    def parse(self, raw: RawRequest) -> ParsedIntent:
        """Parse a raw request using policy-driven patterns.
        
        Args:
            raw: The raw request to parse.
            
        Returns:
            ParsedIntent with system and action strings matching policy.json.
        """
        text = raw.raw_text
        corrections: list[tuple[str, str]] = []
        
        # Apply fuzzy matching if enabled
        if self._fuzzy_matcher:
            text, corrections = self._fuzzy_matcher.correct_text(text)
            if corrections:
                logger.info(f"Fuzzy corrections: {corrections}")
        
        text_lower = text.lower()
        
        # Step 1: Check for global actions first (e.g., revoke_access)
        global_action = self._detect_global_action(text_lower)
        if global_action:
            target_user = self._extract_email(text)
            return ParsedIntent(
                request_id=raw.id,
                requester_email=raw.user_email,
                department=raw.department,
                raw_text=raw.raw_text,
                system="GLOBAL",
                action=global_action,
                target_user=target_user,
                parser_source="regex",
                clarification_needed=not target_user,
                needs_llm_fallback=not target_user,
                fuzzy_corrections=corrections,
            )
        
        # Step 2: Detect system from keywords
        system = self._detect_system(text_lower)
        
        # Step 3: Detect action from patterns
        action = self._detect_action(text_lower, system)
        
        # Step 4: Extract additional data based on system/action
        resource = self._extract_resource(text, system)
        target_user = self._extract_email(text) if action in ("create_user", "delete_user") else None
        item = self._extract_hardware_item(text) if system == "Hardware" else None
        estimated_cost = self._extract_cost(text) if system == "Hardware" else None
        
        # Determine if we need LLM fallback
        needs_fallback = self._needs_llm_fallback(system, action, resource, target_user, item)
        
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
            parser_source="regex",
            clarification_needed=False,
            needs_llm_fallback=needs_fallback,
            fuzzy_corrections=corrections,
        )

    def _detect_global_action(self, text_lower: str) -> str | None:
        """Check for global actions like revoke_access."""
        for pattern, action_name in self._global_action_patterns:
            if pattern.search(text_lower):
                return action_name
        return None

    def _detect_system(self, text_lower: str) -> str:
        """Detect system from text using policy patterns and keywords.
        
        Detection order:
        1. Check detection_patterns from policy (e.g., #channel -> Slack)
        2. Check keywords from policy
        3. Return UNKNOWN if no match
        """
        # Check detection patterns first (priority detection)
        for pattern, system_name in self._detection_patterns:
            if pattern.search(text_lower):
                return system_name
        
        # Check keywords
        for keyword, system_name in self._system_keywords.items():
            if keyword in text_lower:
                return system_name
        
        return "UNKNOWN"

    def _detect_action(self, text_lower: str, system: str) -> str:
        """Detect action from text using policy patterns."""
        if system == "UNKNOWN":
            return "access"
        
        patterns = self._action_patterns.get(system, [])
        
        # Check patterns in order (more specific patterns should come first in policy)
        for pattern, action_name in patterns:
            if pattern.search(text_lower):
                return action_name
        
        # Default to first action (typically "access" or "read")
        system_config = self._policy.systems.get(system)
        if system_config and system_config.actions:
            return list(system_config.actions.keys())[0]
        
        return "access"

    def _extract_resource(self, text: str, system: str) -> str | None:
        """Extract resource identifier using policy-driven patterns.
        
        Uses resource_pattern from policy.systems[system] if defined.
        """
        pattern = self._resource_patterns.get(system)
        if pattern:
            match = pattern.search(text)
            if match:
                # Return full match prefixed appropriately (e.g., #channel-name)
                captured = match.group(1) if match.lastindex else match.group(0)
                # Preserve the original format from the text
                return f"#{captured}" if f"#{captured}" in text else captured
        return None

    def _extract_email(self, text: str) -> str | None:
        """Extract email address from text."""
        match = self.EMAIL_PATTERN.search(text)
        return match.group(0) if match else None

    def _extract_hardware_item(self, text: str) -> str | None:
        """Extract hardware item from text."""
        text_lower = text.lower()
        for keyword in self._hardware_keywords:
            if keyword.lower() in text_lower:
                # Try to extract full item name with modifiers
                pattern = rf"({keyword}(?:\s+(?:pro|air|max|m\d+))*)"
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    return match.group(1).title()
        return None

    def _extract_cost(self, text: str) -> float | None:
        """Extract cost from text."""
        match = self.COST_PATTERN.search(text)
        if match:
            try:
                return float(match.group(1).replace(",", ""))
            except ValueError:
                pass
        return None

    def _needs_llm_fallback(
        self,
        system: str,
        action: str,
        resource: str | None,
        target_user: str | None,
        item: str | None,
    ) -> bool:
        """Determine if LLM fallback is needed based on policy required_fields."""
        if system == "UNKNOWN":
            return True
        
        # Check required_fields from policy
        system_config = self._policy.systems.get(system)
        if system_config:
            action_config = system_config.actions.get(action)
            if action_config and action_config.required_fields:
                for field in action_config.required_fields:
                    if field == "resource" and not resource:
                        return True
                    if field == "target_user" and not target_user:
                        return True
                    if field == "item" and not item:
                        return True
        
        return False
