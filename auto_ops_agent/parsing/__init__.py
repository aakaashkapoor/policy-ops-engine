"""Intent parsing utilities.

Public API:
    IntentParser: Main parser implementation (use this!)
    IntentParserProtocol: Protocol for custom parser implementations
    LLMClient, LLMClientError, GeminiLLMClient, OllamaLLMClient: LLM client utilities

Internal modules (do not import directly):
    _regex_parser: Internal regex-based parser
    _llm_parser: Internal LLM-based parser
"""

from auto_ops_agent.parsing.composite_parser import IntentParser, IntentParserProtocol
from auto_ops_agent.utils import LLMClient, LLMClientError, GeminiLLMClient, OllamaLLMClient, StubLLMClient, IntentParsingError

__all__ = [
    # Main API
    "IntentParser",
    "IntentParserProtocol",
    "IntentParsingError",
    # LLM Clients
    "LLMClient",
    "LLMClientError",
    "GeminiLLMClient",
    "OllamaLLMClient",
    "StubLLMClient",
]
