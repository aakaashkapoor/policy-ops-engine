"""Fuzzy matching utility for typo correction in user input.

This module provides fuzzy string matching to correct common typos in 
user requests. Vocabulary is extracted dynamically from policy.json,
so no code changes are needed when adding new systems or resources.

Example:
    "Grat me accass to Sluck" → "Grant me access to Slack"
"""

import logging
import re
from typing import Any

from rapidfuzz import fuzz, process

logger = logging.getLogger(__name__)

# Common action words that users might misspell
# These are universal across all policies
_ACTION_VOCABULARY = frozenset({
    "grant", "access", "revoke", "remove", "request", "need",
    "join", "add", "delete", "create", "provision", "disable",
    "terminate", "read", "write", "admin", "channel",
})


class _FuzzyMatcher:
    """Fuzzy matcher for correcting typos in user input.
    
    Extracts vocabulary from policy.json and uses fuzzy matching to
    correct misspelled system names and common action words.
    
    Usage:
        policy = load_policy("policy.json")
        matcher = _FuzzyMatcher(policy)
        corrected = matcher.correct_text("Grat me accass to Sluck")
        # Returns: "Grant me access to Slack"
    """
    
    def __init__(
        self,
        policy: dict[str, Any],
        threshold: int = 80,
        min_word_length: int = 3,
    ):
        """Initialize the fuzzy matcher.
        
        Args:
            policy: Policy configuration dict (from policy.json).
            threshold: Minimum similarity score (0-100) for a match.
                Higher = stricter matching. Default 80 works well.
            min_word_length: Minimum word length to attempt correction.
                Short words like "to", "me" are skipped.
        """
        self._threshold = threshold
        self._min_word_length = min_word_length
        
        # Build vocabulary from policy
        self._system_vocabulary = self._extract_systems(policy)
        self._action_vocabulary = _ACTION_VOCABULARY
        self._full_vocabulary = self._system_vocabulary | self._action_vocabulary
        
        logger.info(
            f"_FuzzyMatcher initialized with {len(self._system_vocabulary)} systems "
            f"and {len(self._action_vocabulary)} actions"
        )
    
    @property
    def vocabulary(self) -> set[str]:
        """All known vocabulary words."""
        return self._full_vocabulary.copy()
    
    @property
    def system_vocabulary(self) -> set[str]:
        """System names from policy."""
        return self._system_vocabulary.copy()
    
    def _extract_systems(self, policy: dict[str, Any]) -> set[str]:
        """Extract system names from policy configuration.
        
        Sources:
        - roles.*.allowed_systems
        - sensitive_actions keys
        - system_specific_rules keys
        """
        systems: set[str] = set()
        
        # From roles.*.allowed_systems
        roles = policy.get("roles", {})
        for role_config in roles.values():
            allowed_systems = role_config.get("allowed_systems", [])
            for sys in allowed_systems:
                if sys != "*":
                    systems.add(sys.lower())
        
        # From sensitive_actions keys
        sensitive_actions = policy.get("sensitive_actions", {})
        for sys in sensitive_actions.keys():
            systems.add(sys.lower())
        
        # From system_specific_rules keys
        system_rules = policy.get("system_specific_rules", {})
        for sys in system_rules.keys():
            systems.add(sys.lower())
        
        return systems
    
    def correct_word(self, word: str) -> tuple[str, bool]:
        """Attempt to correct a single word.
        
        Args:
            word: The word to correct.
            
        Returns:
            Tuple of (corrected_word, was_corrected).
        """
        word_lower = word.lower()
        
        # Skip short words
        if len(word_lower) < self._min_word_length:
            return word, False
        
        # Already in vocabulary - no correction needed
        if word_lower in self._full_vocabulary:
            return word, False
        
        #Find best match
        match = process.extractOne(
            word_lower,
            self._full_vocabulary,
            scorer=fuzz.ratio,
        )
        
        if match and match[1] >= self._threshold:
            corrected = match[0]
            # Preserve original capitalization style
            if word[0].isupper():
                corrected = corrected.capitalize()
            elif word.isupper():
                corrected = corrected.upper()
            
            logger.debug(f"Fuzzy corrected '{word}' → '{corrected}' (score: {match[1]})")
            return corrected, True
        
        return word, False
    
    def correct_text(self, text: str) -> tuple[str, list[tuple[str, str]]]:
        """Correct typos in a text string.
        
        Args:
            text: The input text to correct.
            
        Returns:
            Tuple of (corrected_text, list of (original, corrected) pairs).
        """
        corrections: list[tuple[str, str]] = []
        
        # Split into words while preserving structure
        words = re.findall(r'\b\w+\b|\W+', text)
        result_words = []
        
        for word in words:
            # Skip non-word tokens (whitespace, punctuation)
            if not word.strip() or not word[0].isalnum():
                result_words.append(word)
                continue
            
            corrected, was_corrected = self.correct_word(word)
            result_words.append(corrected)
            
            if was_corrected:
                corrections.append((word, corrected))
        
        corrected_text = "".join(result_words)
        
        if corrections:
            logger.info(f"Applied {len(corrections)} corrections: {corrections}")
        
        return corrected_text, corrections
