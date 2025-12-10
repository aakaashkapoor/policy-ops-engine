"""LLM client protocol and implementations."""

import json
import urllib.request
import urllib.error
from abc import ABC, abstractmethod
from typing import Protocol


class LLMClient(Protocol):
    """Protocol for LLM client implementations.
    
    This abstraction allows swapping between different LLM providers
    (OpenAI, Anthropic, local models, etc.) or using a stub for testing.
    """

    def complete(self, prompt: str) -> str:
        """Send a prompt to the LLM and get a completion.
        
        Args:
            prompt: The prompt to send to the LLM.
            
        Returns:
            The LLM's response as a string.
            
        Raises:
            LLMClientError: If the LLM call fails.
        """
        ...


class LLMClientError(Exception):
    """Raised when an LLM client encounters an error."""
    pass


class OllamaLLMClient:
    """LLM client using Ollama local API.
    
    Ollama must be running locally (default: http://localhost:11434).
    Install Ollama from https://ollama.ai and run `ollama serve`.
    
    Example:
        >>> client = OllamaLLMClient(model="llama3.2")
        >>> response = client.complete("What is 2+2?")
    """
    
    def __init__(
        self,
        model: str = "llama3.2",
        base_url: str = "http://localhost:11434",
        timeout: int = 60,
    ):
        """Initialize the Ollama client.
        
        Args:
            model: Ollama model name (e.g., "llama3.2", "mistral", "phi3").
            base_url: Base URL for Ollama API.
            timeout: Request timeout in seconds.
        """
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
    
    def complete(self, prompt: str) -> str:
        """Send a prompt to Ollama and get a completion.
        
        Args:
            prompt: The prompt to send.
            
        Returns:
            The model's response text.
            
        Raises:
            LLMClientError: If the request fails (connection, timeout, etc).
        """
        url = f"{self.base_url}/api/generate"
        
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,  # Get complete response at once
        }
        
        try:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
                return result.get("response", "")
                
        except urllib.error.URLError as e:
            raise LLMClientError(
                f"Failed to connect to Ollama at {self.base_url}. "
                f"Is Ollama running? (ollama serve). Error: {e}"
            )
        except urllib.error.HTTPError as e:
            raise LLMClientError(f"Ollama API error: {e.code} - {e.reason}")
        except json.JSONDecodeError as e:
            raise LLMClientError(f"Failed to parse Ollama response: {e}")
        except TimeoutError:
            raise LLMClientError(f"Ollama request timed out after {self.timeout}s")


class GeminiLLMClient:
    """LLM client using Google Gemini API (free tier available).
    
    Get a free API key from https://ai.google.dev
    Set via environment variable GEMINI_API_KEY.
    
    Includes built-in rate limiting (5 requests per minute by default)
    to avoid quota errors.
    
    Example:
        >>> import os
        >>> os.environ["GEMINI_API_KEY"] = "your-key-here"
        >>> client = GeminiLLMClient()
        >>> response = client.complete("What is 2+2?")
    """
    
    def __init__(
        self,
        model: str = "gemini-2.5-flash",
        api_key: str | None = None,
        requests_per_minute: int = 5,
    ):
        """Initialize the Gemini client.
        
        Args:
            model: Gemini model name. Options:
                - "gemini-2.5-flash" (default, fast, highly capable)
                - "gemini-2.5-pro" (complex reasoning, coding)
            api_key: API key. If None, reads from GEMINI_API_KEY env var.
            requests_per_minute: Max requests per minute (default: 5 for free tier).
        """
        import os
        
        self.model = model
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY")
        
        # Rate limiting
        self._min_interval = 60.0 / requests_per_minute  # seconds between requests
        self._last_request_time: float | None = None
        
        if not self.api_key:
            raise LLMClientError(
                "Gemini API key not found. Set GEMINI_API_KEY environment variable "
                "or pass api_key parameter. Get a free key at https://ai.google.dev"
            )
        
        # Configure the Gemini client
        try:
            import google.generativeai as genai
            genai.configure(api_key=self.api_key)
            self._model = genai.GenerativeModel(model)
        except ImportError:
            raise LLMClientError(
                "google-generativeai not installed. Run: pip install google-generativeai"
            )
    
    def _wait_for_rate_limit(self) -> None:
        """Wait if needed to respect rate limits."""
        import time
        
        if self._last_request_time is not None:
            elapsed = time.time() - self._last_request_time
            if elapsed < self._min_interval:
                wait_time = self._min_interval - elapsed
                # Silently wait - no console output
                time.sleep(wait_time)
        
        self._last_request_time = time.time()
    
    def complete(self, prompt: str) -> str:
        """Send a prompt to Gemini and get a completion.
        
        Args:
            prompt: The prompt to send.
            
        Returns:
            The model's response text.
            
        Raises:
            LLMClientError: If the request fails.
        """
        self._wait_for_rate_limit()
        
        try:
            response = self._model.generate_content(prompt)
            return response.text
        except Exception as e:
            raise LLMClientError(f"Gemini API error: {e}")


class StubLLMClient:
    """Stub LLM client for testing and development.
    
    Returns predefined responses based on keywords in the prompt.
    In production, use OllamaLLMClient or another real implementation.
    
    This stub simulates what a real LLM would extract, including:
    - Typo correction (octa -> Okta)
    - Informal language parsing
    - Context understanding
    """

    def complete(self, prompt: str) -> str:
        """Return a stubbed JSON response for testing.
        
        This stub analyzes the raw_text in the prompt and returns
        a plausible JSON response that the LLMIntentParser can parse.
        """
        import re
        
        prompt_lower = prompt.lower()
        
        # Extract the raw_text from the prompt - find LAST occurrence of Text:
        # (the prompt template has examples with Text: too, we want the actual request)
        raw_text_matches = re.findall(r'text:\s*"([^"]*)"', prompt_lower)
        raw_text = raw_text_matches[-1] if raw_text_matches else prompt_lower
        
        # Default response - unknown/vague request
        response = {
            "system": "UNKNOWN",
            "action": "access",
            "resource": None,
            "target_user": None,
            "item": None,
            "estimated_cost": None,
            "justification": None,
            "clarification_needed": True,
        }
        
        # --- Pattern matching (simulating what an LLM would understand) ---
        
        # Check for completely vague requests FIRST
        vague_patterns = [
            "help me",
            "can you help",
            "do something",
            "i need access please",
            "need access please",
        ]
        if any(vague in raw_text for vague in vague_patterns):
            # Truly vague - no system identifiable
            return json.dumps(response)
        
        # Terminate/revoke access - check for target email
        if "terminate" in raw_text or "revoke" in raw_text or "turn" in raw_text and "off" in raw_text:
            # Try to find target email
            email_match = re.search(r"[\w.-]+@[\w.-]+\.\w+", raw_text)
            target = email_match.group(0) if email_match else None
            response = {
                "system": "GLOBAL",
                "action": "revoke_access",
                "resource": None,
                "target_user": target,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": target is None,  # Need clarification if no email found
            }
            return json.dumps(response)
        
        # Typo corrections - octa -> Okta
        if "octa" in raw_text or "okta" in raw_text:
            response = {
                "system": "Okta",
                "action": "access",
                "resource": "SSO",
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": False,
            }
            return json.dumps(response)
        
        # Identity management -> Okta
        if "identity" in raw_text and "manage" in raw_text:
            response = {
                "system": "Okta",
                "action": "admin",
                "resource": "identity management",
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": False,
            }
            return json.dumps(response)
        
        # SSO requests -> Okta
        if "sso" in raw_text:
            response = {
                "system": "Okta",
                "action": "access",
                "resource": "SSO",
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": False,
            }
            return json.dumps(response)
        
        # === LLM-VALUE PATTERNS ===
        # These are cases where regex fails but LLM can infer from context
        
        # Informal Slack: "hook me up with the standup channel"
        if "hook me up" in raw_text or "set me up" in raw_text:
            channel_match = re.search(r"(\w+)\s*channel", raw_text)
            channel = f"#{channel_match.group(1)}" if channel_match else None
            response = {
                "system": "Slack",
                "action": "join_channel",
                "resource": channel,
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": channel is None,
            }
            return json.dumps(response)
        
        # Implicit AWS: "production logs", "SSH access", "servers"
        if "logs" in raw_text or "ssh" in raw_text or "servers" in raw_text:
            # Determine resource from text (must be grounded)
            resource = None
            if "servers" in raw_text:
                resource = "servers"
            elif "logs" in raw_text:
                resource = "logs"
            response = {
                "system": "AWS",
                "action": "read",
                "resource": resource,
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": False,
            }
            return json.dumps(response)
        
        # Implicit GitHub: "push code", "main repo", "pull request"
        if "push code" in raw_text or "main repo" in raw_text or "pull request" in raw_text:
            response = {
                "system": "GitHub",
                "action": "write",
                "resource": "main repository",
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": False,
            }
            return json.dumps(response)
        
        # Database access -> AWS
        if "database" in raw_text or "prod-db" in raw_text or "production" in raw_text:
            action = "read"
            if "read-write" in raw_text or "write" in raw_text:
                action = "write"
            response = {
                "system": "AWS",
                "action": action,
                "resource": "production database",
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": False,
            }
            return json.dumps(response)
        
        # Slack channel requests
        if "slack" in raw_text or "channel" in raw_text:
            # Try to find channel name
            channel_match = re.search(r"#?([\w-]+)\s*channel", raw_text) or re.search(r"#([\w-]+)", raw_text)
            channel = f"#{channel_match.group(1)}" if channel_match else None
            if not channel and "devops" in raw_text:
                channel = "#devops"
            response = {
                "system": "Slack",
                "action": "join_channel",
                "resource": channel,
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": channel is None,  # Need clarification if no channel found
            }
            return json.dumps(response)
        
        # Hardware requests
        if "laptop" in raw_text or "macbook" in raw_text or "hardware" in raw_text or "monitor" in raw_text:
            # Try to extract cost
            cost_match = re.search(r"\$?([\d,]+)", raw_text)
            cost = float(cost_match.group(1).replace(",", "")) if cost_match else None
            
            # Try to extract item name
            item = None
            if "macbook" in raw_text:
                item = "laptop"
            elif "laptop" in raw_text:
                item = "laptop"
            elif "monitor" in raw_text:
                item = "monitor"
            
            response = {
                "system": "Hardware",
                "action": "request",
                "resource": None,
                "target_user": None,
                "item": item,
                "estimated_cost": cost,
                "justification": None,
                "clarification_needed": False,
            }
            return json.dumps(response)
        
        # Salesforce (not in default systems, but LLM can recognize it)
        if "salesforce" in raw_text:
            response = {
                "system": "Salesforce",
                "action": "access",
                "resource": None,
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": False,
            }
            return json.dumps(response)
        
        # Root/admin access requests
        if "root" in raw_text or ("admin" in raw_text and "access" in raw_text):
            # Figure out which system
            system = "UNKNOWN"
            if "aws" in raw_text or "everything" in raw_text:
                system = "AWS"
            response = {
                "system": system,
                "action": "admin",
                "resource": None,
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": False,
            }
            return json.dumps(response)
        
        # Vague "tools access" or "not sure"
        if "not sure" in raw_text or "tools" in raw_text:
            response = {
                "system": "UNKNOWN",
                "action": "access",
                "resource": None,
                "target_user": None,
                "item": None,
                "estimated_cost": None,
                "justification": None,
                "clarification_needed": True,
            }
            return json.dumps(response)
        
        return json.dumps(response)
