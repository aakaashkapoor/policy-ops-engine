"""Policy-aware utilities for parsing.

This module extracts known systems and actions from policy.json to enable
dynamic LLM prompt generation. When HR adds new systems to policy.json,
the LLM automatically learns about them.
"""

from typing import Any


class PolicySystemExtractor:
    """Extract known systems from policy.json configuration.

    This class reads a policy configuration and extracts all system names
    that should be recognized by the parser. This enables dynamic system
    recognition without hardcoding - just add systems to policy.json.

    Usage:
        policy = load_policy("policy.json")
        extractor = PolicySystemExtractor(policy)
        known_systems = extractor.known_systems  # {"Slack", "Jira", "AWS", ...}
    """
    
    def __init__(self, policy: dict[str, Any]):
        """Initialize with a policy configuration.
        
        Args:
            policy: The policy configuration dictionary.
        """
        self._policy = policy
        self._known_systems = self._extract_systems(policy)
    
    @property
    def known_systems(self) -> set[str]:
        """All systems mentioned in the policy."""
        return self._known_systems.copy()
    
    def _extract_systems(self, policy: dict[str, Any]) -> set[str]:
        """Extract all unique system names from policy configuration.
        
        Extracts from:
        - roles.*.allowed_systems (e.g., ["Slack", "Jira"])
        - sensitive_actions keys (e.g., "AWS", "Okta")
        - system_specific_rules keys (e.g., "Slack")
        
        Args:
            policy: The policy configuration.
            
        Returns:
            Set of unique system names.
        """
        systems: set[str] = set()
        
        # From roles.*.allowed_systems
        roles = policy.get("roles", {})
        for role_config in roles.values():
            allowed_systems = role_config.get("allowed_systems", [])
            for sys in allowed_systems:
                if sys != "*":  # Skip wildcard
                    systems.add(sys)
        
        # From sensitive_actions keys
        sensitive_actions = policy.get("sensitive_actions", {})
        systems.update(sensitive_actions.keys())
        
        # From system_specific_rules keys
        system_rules = policy.get("system_specific_rules", {})
        systems.update(system_rules.keys())
        
        return systems
    
    def get_llm_prompt_systems(self) -> str:
        """Get a formatted string of known systems for LLM prompts.
        
        Returns:
            Comma-separated list of known systems.
        """
        if not self._known_systems:
            return "UNKNOWN"
        return ", ".join(sorted(self._known_systems))
