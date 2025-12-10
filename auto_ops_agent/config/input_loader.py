"""Input loading utilities."""

import json
from pathlib import Path

from auto_ops_agent.models.input_models import RawRequest


def load_input(path: Path | str) -> list[RawRequest]:
    """Load and validate input requests from a JSON file.
    
    Args:
        path: Path to the input.json file.
        
    Returns:
        List of validated RawRequest objects.
        
    Raises:
        FileNotFoundError: If the input file doesn't exist.
        json.JSONDecodeError: If the file isn't valid JSON.
        pydantic.ValidationError: If the JSON doesn't match the schema.
    """
    path = Path(path)
    
    with open(path, "r") as f:
        data = json.load(f)
    
    # Validate each request
    return [RawRequest.model_validate(item) for item in data]
