"""Policy models for the new dynamic policy schema.

The policy is now fully data-driven:
- Systems define their own keywords and action patterns
- Parser reads patterns from policy, no hardcoding
- Adding new systems requires only policy.json changes
"""

from pydantic import BaseModel


class ActionConfig(BaseModel):
    """Configuration for a single action on a system.
    
    Attributes:
        default: The default decision (AUTO_APPROVE, REQUIRES_APPROVAL, DENY, BUDGET_CHECK).
        eval_mode: Optional evaluation mode for special handling (RESOURCE_CHECK, BUDGET_CHECK).
        reason: Optional reason message for the decision.
        patterns: Regex patterns to detect this action from user text.
        required_fields: Fields that must be present for this action (e.g., ["resource"]).
        clarification_prompts: Per-action clarification messages keyed by missing field.
    """
    
    default: str  # AUTO_APPROVE, REQUIRES_APPROVAL, DENY, BUDGET_CHECK
    eval_mode: str | None = None  # RESOURCE_CHECK, BUDGET_CHECK, or None for default
    reason: str | None = None
    patterns: list[str] = []
    required_fields: list[str] = []
    clarification_prompts: dict[str, str] = {}


class ResourceRules(BaseModel):
    """Resource-level access rules for any system.
    
    Used for systems with named resources (e.g., Slack channels, GitHub repos).
    """
    
    auto_approve: list[str] = []
    restricted: list[str] = []


class SystemConfig(BaseModel):
    """Configuration for a single system in the policy.
    
    Attributes:
        description: Human-readable description of the system.
        keywords: Keywords to detect this system from user text.
        detection_patterns: Optional regex patterns for priority system detection.
                           These are checked BEFORE keywords. Useful for syntax like #channel.
        resource_pattern: Optional regex pattern to extract resource names from text.
        actions: Mapping of action name to ActionConfig.
        resource_rules: Optional resource-level access rules (restricted, auto_approve).
    """
    
    description: str | None = None
    keywords: list[str] = []
    detection_patterns: list[str] = []
    resource_pattern: str | None = None  # e.g., "#([\w-]+)" for Slack channels
    actions: dict[str, ActionConfig] = {}
    resource_rules: ResourceRules | None = None


class RolePolicy(BaseModel):
    """Policy configuration for a specific role/department.
    
    Attributes:
        allowed_systems: List of system names this role can access.
                        Use ["*"] to allow all systems.
        max_hardware_budget: Maximum hardware budget for this role (optional).
        can_revoke_access: Whether this role can revoke access for others.
    """

    allowed_systems: list[str]
    max_hardware_budget: float | None = None
    can_revoke_access: bool = False


class GlobalActionConfig(BaseModel):
    """Configuration for global actions like revoke_access."""
    
    description: str | None = None
    requires_permission: str | None = None
    patterns: list[str] = []
    required_fields: list[str] = []
    clarification_prompts: dict[str, str] = {}


class ParsingConfig(BaseModel):
    """Parsing configuration options."""
    
    enable_llm_fallback: bool = True


class ClarificationPrompts(BaseModel):
    """Global clarification prompt templates.
    
    These are used when no system/action-specific prompt is available.
    Supports {available_systems} placeholder interpolation.
    """
    
    unknown_system: str = "Which system do you need access to? (e.g., Slack, Jira, AWS, GitHub)"
    unknown_role: str = "What is your role/department?"
    unknown_action: str = "What would you like to do? (e.g., get access, join a channel, request hardware)"
    generic: str = "Could you please provide more details about your request?"


class PolicyConfig(BaseModel):
    """Root policy configuration loaded from policy.json.
    
    This is the complete policy that drives:
    - Parser pattern generation (systems.*.keywords, systems.*.actions.*.patterns)
    - Policy engine decisions (systems.*.actions.*.default)
    - Role-based access control (roles)
    """

    systems: dict[str, SystemConfig] = {}
    roles: dict[str, RolePolicy] = {}
    global_actions: dict[str, GlobalActionConfig] = {}
    parsing: ParsingConfig | None = None
    clarification_prompts: ClarificationPrompts | None = None

    def get_system_keywords(self) -> dict[str, str]:
        """Get a mapping of keyword -> system name for parser use."""
        result = {}
        for system_name, config in self.systems.items():
            for keyword in config.keywords:
                result[keyword.lower()] = system_name
        return result

    def get_action_patterns(self, system_name: str) -> dict[str, list[str]]:
        """Get a mapping of action_name -> patterns for a system."""
        system = self.systems.get(system_name)
        if not system:
            return {}
        return {
            action_name: action.patterns
            for action_name, action in system.actions.items()
        }

    def get_action_decision(self, system_name: str, action_name: str) -> tuple[str, str | None]:
        """Get the decision and reason for an action.
        
        Returns:
            Tuple of (default_decision, reason)
        """
        system = self.systems.get(system_name)
        if not system:
            return ("DENY", f"Unknown system: {system_name}")
        
        action = system.actions.get(action_name)
        if not action:
            # Default to first action if not found, or DENY
            return ("DENY", f"Unknown action: {action_name}")
        
        return (action.default, action.reason)
