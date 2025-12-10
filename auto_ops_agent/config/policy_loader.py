"""Policy configuration loader."""

import json
from pathlib import Path

from auto_ops_agent.models.policy_models import PolicyConfig


def load_policy(path: Path | str) -> PolicyConfig:
    """Load and validate policy configuration from a JSON file.
    
    Args:
        path: Path to the policy.json file.
        
    Returns:
        Validated PolicyConfig object.
        
    Raises:
        FileNotFoundError: If the policy file doesn't exist.
        json.JSONDecodeError: If the file isn't valid JSON.
        pydantic.ValidationError: If the JSON doesn't match the schema.
    """
    path = Path(path)
    
    with open(path, "r") as f:
        data = json.load(f)
    
    return PolicyConfig.model_validate(data)
