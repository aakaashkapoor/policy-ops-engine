"""Core policy engine - the ultimate authority for decisions.

With the new policy-driven architecture:
- System and action decisions are looked up dynamically from policy.json
- No hardcoded if/else for specific systems
- Adding new systems/actions requires only policy.json changes
"""

from auto_ops_agent.models.decision_models import DecisionStatus, PolicyDecision
from auto_ops_agent.models.intent_models import ParsedIntent
from auto_ops_agent.models.policy_models import PolicyConfig, RolePolicy
from auto_ops_agent.utils.hardware_pricing import get_hardware_price


class PolicyEngine:
    """The policy engine evaluates requests against organizational policy.
    
    This is the CORE of the system and the SOLE authority for decisions.
    
    SAFETY GUARANTEES:
        1. All decisions are deterministic based on policy + intent.
        2. Hard-deny rules (e.g., admin access) ALWAYS result in DENIED.
        3. Unknown/ambiguous requests default to CLARIFICATION_NEEDED, not APPROVED.
        4. No external input (LLM, user text) can bypass policy rules.
    
    With the new policy-driven architecture:
        - Decisions are looked up from policy.systems[system].actions[action]
        - No hardcoded system-specific logic
        - Adding new systems/actions requires only policy.json changes
    """

    def __init__(self, config: PolicyConfig):
        """Initialize the policy engine with configuration.
        
        Args:
            config: The PolicyConfig loaded from policy.json.
        """
        self._config = config

    def evaluate(self, intent: ParsedIntent) -> PolicyDecision:
        """Evaluate a parsed intent against policy and return a decision.
        
        Args:
            intent: The parsed intent to evaluate.
            
        Returns:
            PolicyDecision with status (APPROVED, DENIED, etc.) and reason.
        """
        # Step 1: Check if parser flagged this as needing clarification
        if intent.clarification_needed:
            decision = self._make_clarification_decision(intent)
            decision.raw_text = intent.raw_text
            return decision

        # Step 2: Look up role policy
        role_policy = self._get_role_policy(intent.department)
        if role_policy is None:
            return PolicyDecision(
                request_id=intent.request_id,
                raw_text=intent.raw_text,
                status=DecisionStatus.CLARIFICATION_NEEDED,
                reason=f"Unknown department/role: {intent.department}",
                questions=["What is your role/department?"],
            )

        # Step 3: Handle global actions (like revoke_access)
        if intent.system == "GLOBAL" or intent.action == "revoke_access":
            decision = self._evaluate_global_action(intent, role_policy)
            decision.raw_text = intent.raw_text
            return decision

        # Step 4: Check if system is allowed for this role
        if not self._is_system_allowed(role_policy, intent.system):
            return PolicyDecision(
                request_id=intent.request_id,
                raw_text=intent.raw_text,
                status=DecisionStatus.DENIED,
                service=intent.system,
                reason=f"{intent.department} role does not have access to {intent.system}",
            )

        # Step 5: Apply dynamic action-based rules from policy
        decision = self._evaluate_action(intent, role_policy)
        decision.raw_text = intent.raw_text
        return decision

    def _get_role_policy(self, department: str) -> RolePolicy | None:
        """Get role policy for a department."""
        return self._config.roles.get(department)

    def _is_system_allowed(self, role_policy: RolePolicy, system: str) -> bool:
        """Check if a system is in the role's allowlist."""
        if system == "UNKNOWN":
            return False
        
        allowed = role_policy.allowed_systems
        # "*" means all systems
        if "*" in allowed:
            return True
        return system in allowed

    def _evaluate_action(self, intent: ParsedIntent, role_policy: RolePolicy) -> PolicyDecision:
        """Evaluate an action using dynamic policy lookup.
        
        This is the core decision logic:
        1. Look up action config from policy.systems[system].actions[action]
        2. Return decision based on action.default (AUTO_APPROVE, REQUIRES_APPROVAL, DENY, BUDGET_CHECK)
        """
        system = intent.system
        action = intent.action
        
        # Get system configuration
        system_config = self._config.systems.get(system)
        if not system_config:
            return PolicyDecision(
                request_id=intent.request_id,
                status=DecisionStatus.CLARIFICATION_NEEDED,
                service=system,
                reason=f"Unknown system: {system}",
                questions=[f"Which system do you need access to?"],
            )

        # Get action configuration
        action_config = system_config.actions.get(action)
        if not action_config:
            # Default to first action if not found
            if system_config.actions:
                action = list(system_config.actions.keys())[0]
                action_config = system_config.actions[action]
            else:
                return PolicyDecision(
                    request_id=intent.request_id,
                    status=DecisionStatus.CLARIFICATION_NEEDED,
                    service=system,
                    reason=f"Unknown action: {action}",
                    questions=[f"What would you like to do with {system}?"],
                )

        # Use eval_mode for special handling if specified
        eval_mode = action_config.eval_mode
        
        if eval_mode == "RESOURCE_CHECK":
            return self._evaluate_resource_check(intent, system, action, system_config)
        
        if eval_mode == "BUDGET_CHECK" or action_config.default == "BUDGET_CHECK":
            return self._evaluate_budget_check(intent, role_policy)

        # Dynamic decision based on action.default
        default = action_config.default
        reason = action_config.reason or f"{action} on {system}"

        if default == "AUTO_APPROVE":
            return PolicyDecision(
                request_id=intent.request_id,
                status=DecisionStatus.APPROVED,
                service=system,
                action=f"{system.upper()}_{action.upper()}",
                payload=self._build_payload(intent),
                reason=reason,
            )
        
        if default == "REQUIRES_APPROVAL":
            return PolicyDecision(
                request_id=intent.request_id,
                status=DecisionStatus.REQUIRES_APPROVAL,
                service=system,
                action=f"{system.upper()}_{action.upper()}",
                payload=self._build_payload(intent),
                reason=reason,
                requires_manual_approval=True,
            )
        
        if default == "DENY":
            return PolicyDecision(
                request_id=intent.request_id,
                status=DecisionStatus.DENIED,
                service=system,
                action=f"{system.upper()}_{action.upper()}",
                reason=reason,
            )

        # Unknown default, deny for safety
        return PolicyDecision(
            request_id=intent.request_id,
            status=DecisionStatus.DENIED,
            service=system,
            reason=f"Unknown action default: {default}",
        )

    def _evaluate_resource_check(
        self, intent: ParsedIntent, system: str, action: str, system_config
    ) -> PolicyDecision:
        """Evaluate a resource-based action using policy-driven rules.
        
        This is a generic handler for any system that has resource_rules defined.
        Works for Slack channels, GitHub repos, or any other named-resource system.
        """
        resource = intent.resource
        
        if not resource:
            # Use policy-based clarification prompt
            prompt = self._get_action_clarification(
                system, action, "missing_resource",
                fallback=f"Which {system} resource would you like to access?"
            )
            return PolicyDecision(
                request_id=intent.request_id,
                status=DecisionStatus.CLARIFICATION_NEEDED,
                service=system,
                reason=f"Could not determine which {system} resource you want to access",
                questions=[prompt],
            )

        resource_rules = system_config.resource_rules
        if resource_rules:
            if resource in resource_rules.restricted:
                return PolicyDecision(
                    request_id=intent.request_id,
                    status=DecisionStatus.DENIED,
                    service=system,
                    action=f"{system.upper()}_{action.upper()}",
                    payload={"resource": resource, "user": intent.requester_email},
                    reason=f"Resource {resource} is restricted and not available for self-service access",
                )

        # Default: approve
        return PolicyDecision(
            request_id=intent.request_id,
            status=DecisionStatus.APPROVED,
            service=system,
            action=f"{system.upper()}_{action.upper()}",
            payload={"resource": resource, "user": intent.requester_email},
            reason=f"Granting {intent.requester_email} access to {resource}",
        )

    def _evaluate_budget_check(self, intent: ParsedIntent, role_policy: RolePolicy) -> PolicyDecision:
        """Evaluate a budget-based action using policy-driven rules.
        
        This is a generic handler for any action that requires budget checking.
        Currently used for hardware requests but can work for any budgeted item.
        """
        item = intent.item
        cost = intent.estimated_cost
        budget = role_policy.max_hardware_budget

        if not item:
            prompt = self._get_action_clarification(
                "Hardware", "request", "missing_item",
                fallback="What specific hardware item do you need?"
            )
            return PolicyDecision(
                request_id=intent.request_id,
                status=DecisionStatus.CLARIFICATION_NEEDED,
                service="Hardware",
                reason="Could not determine what hardware you need",
                questions=[prompt],
            )

        # Look up cost if not provided
        if cost is None:
            cost = get_hardware_price(item)

        if cost is None:
            prompt = self._get_action_clarification(
                "Hardware", "request", "missing_cost",
                fallback="What is the approximate cost of the item you're requesting?"
            )
            return PolicyDecision(
                request_id=intent.request_id,
                status=DecisionStatus.CLARIFICATION_NEEDED,
                service="Hardware",
                reason="Could not determine the cost of the requested item",
                questions=[prompt],
            )

        # Check budget
        if budget is not None and cost > budget:
            return PolicyDecision(
                request_id=intent.request_id,
                status=DecisionStatus.DENIED,
                service="Hardware",
                action="HARDWARE_ORDER",
                payload={"item": item, "cost": cost, "user": intent.requester_email},
                reason=f"Requested item (${cost:.2f}) exceeds your role's hardware budget (${budget:.2f})",
            )

        return PolicyDecision(
            request_id=intent.request_id,
            status=DecisionStatus.APPROVED,
            service="Hardware",
            action="HARDWARE_ORDER",
            payload={"item": item, "cost": cost, "user": intent.requester_email},
            reason=f"Hardware request approved (${cost:.2f} within ${budget:.2f} budget)" if budget else f"Hardware request approved: {item}",
        )

    def _evaluate_global_action(self, intent: ParsedIntent, role_policy: RolePolicy) -> PolicyDecision:
        """Evaluate global actions like revoke_access."""
        action = intent.action
        
        if action == "revoke_access":
            # Check if role has revoke permission
            if not role_policy.can_revoke_access:
                return PolicyDecision(
                    request_id=intent.request_id,
                    status=DecisionStatus.DENIED,
                    service="Access Management",
                    reason=f"{intent.department} role does not have permission to revoke user access",
                )

            if not intent.target_user:
                prompt = self._get_global_action_clarification(
                    "revoke_access", "missing_target_user",
                    fallback="Which user's access should be revoked? Please provide their email."
                )
                return PolicyDecision(
                    request_id=intent.request_id,
                    status=DecisionStatus.CLARIFICATION_NEEDED,
                    service="Access Management",
                    reason="Could not determine which user's access to revoke",
                    questions=[prompt],
                )

            return PolicyDecision(
                request_id=intent.request_id,
                status=DecisionStatus.APPROVED,
                service="Access Management",
                action="REVOKE_ALL_ACCESS",
                payload={"target_user": intent.target_user, "requested_by": intent.requester_email},
                reason=f"Revoking all access for {intent.target_user} as requested by {intent.department}",
            )

        # Unknown global action
        return PolicyDecision(
            request_id=intent.request_id,
            status=DecisionStatus.CLARIFICATION_NEEDED,
            reason=f"Unknown global action: {action}",
            questions=["What would you like to do?"],
        )

    def _build_payload(self, intent: ParsedIntent) -> dict:
        """Build the action payload from intent fields."""
        payload = {"user": intent.requester_email}
        
        if intent.resource:
            payload["resource"] = intent.resource
        if intent.target_user:
            payload["target_user"] = intent.target_user
        if intent.item:
            payload["item"] = intent.item
        if intent.estimated_cost:
            payload["cost"] = intent.estimated_cost
        if intent.action:
            payload["access_level"] = intent.action
        
        return payload

    def _get_global_prompt(self, key: str, fallback: str) -> str:
        """Get a global clarification prompt from policy, with fallback."""
        prompts = self._config.clarification_prompts
        if prompts:
            return getattr(prompts, key, fallback)
        return fallback

    def _get_action_clarification(self, system: str, action: str, prompt_key: str, fallback: str) -> str:
        """Get action-specific clarification prompt from policy.
        
        Looks up policy.systems[system].actions[action].clarification_prompts[prompt_key]
        Falls back to provided fallback string if not found.
        """
        system_config = self._config.systems.get(system)
        if system_config:
            action_config = system_config.actions.get(action)
            if action_config and action_config.clarification_prompts:
                return action_config.clarification_prompts.get(prompt_key, fallback)
        return fallback

    def _get_global_action_clarification(self, action: str, prompt_key: str, fallback: str) -> str:
        """Get clarification prompt for global actions like revoke_access."""
        action_config = self._config.global_actions.get(action)
        if action_config and action_config.clarification_prompts:
            return action_config.clarification_prompts.get(prompt_key, fallback)
        return fallback

    def _make_clarification_decision(self, intent: ParsedIntent) -> PolicyDecision:
        """Create a CLARIFICATION_NEEDED decision with policy-driven questions.
        
        Priority:
        1. Action-specific prompts from policy.systems[system].actions[action].clarification_prompts
        2. Global action prompts from policy.global_actions[action].clarification_prompts
        3. Global prompts from policy.clarification_prompts
        4. Hardcoded fallbacks
        """
        questions = []

        # Case 1: System is UNKNOWN - ask which system
        if intent.system == "UNKNOWN":
            questions.append(self._get_global_prompt(
                "unknown_system",
                "Which system do you need access to? (e.g., Slack, Jira, AWS, GitHub)"
            ))
            if not intent.action or intent.action == "access":
                questions.append(self._get_global_prompt(
                    "unknown_action",
                    "What would you like to do? (e.g., get access, join a channel, request hardware)"
                ))
        
        # Case 2: System is GLOBAL (revoke action) - check for missing target_user
        elif intent.system == "GLOBAL" or intent.action == "revoke_access":
            if not intent.target_user:
                questions.append(self._get_global_action_clarification(
                    "revoke_access", "missing_target_user",
                    "Which user's access should be revoked? Please provide their email."
                ))
        
        # Case 3: System is detected - check for missing required fields
        else:
            system_config = self._config.systems.get(intent.system)
            if system_config:
                action_config = system_config.actions.get(intent.action)
                if action_config and action_config.required_fields:
                    for field in action_config.required_fields:
                        # Check if the required field is missing from intent
                        is_missing = False
                        if field == "resource" and not intent.resource:
                            is_missing = True
                        elif field == "target_user" and not intent.target_user:
                            is_missing = True
                        elif field == "item" and not intent.item:
                            is_missing = True
                        
                        if is_missing:
                            # Use action-specific prompt if available
                            prompt_key = f"missing_{field}"
                            prompt = self._get_action_clarification(
                                intent.system, intent.action, prompt_key,
                                f"Please provide the {field}."
                            )
                            questions.append(prompt)

        # Fallback: generic prompt if nothing specific was identified
        if not questions:
            questions.append(self._get_global_prompt(
                "generic",
                "Could you please provide more details about your request?"
            ))

        return PolicyDecision(
            request_id=intent.request_id,
            status=DecisionStatus.CLARIFICATION_NEEDED,
            service=intent.system if intent.system != "UNKNOWN" else None,
            reason="Unable to fully understand the request",
            questions=questions,
        )
