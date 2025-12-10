"""Hardware pricing service - abstracts hardware price lookups.

NOTE: This is a coding challenge implementation using a local JSON file.
In a real production scenario, this would be replaced with an actual API call
to a procurement system, vendor catalog API, or asset management system.

Example production integrations:
- Apple Business Manager API
- Dell Premier API  
- Internal procurement system REST API
- ServiceNow Asset Management API
"""

import json
from pathlib import Path
from typing import Optional


class HardwarePricingService:
    """Service for looking up hardware prices.
    
    Currently loads prices from a local JSON file. In production, this class
    would be extended or replaced to make actual API calls.
    
    Usage:
        service = HardwarePricingService()
        price = service.get_price("Macbook Pro M3 Max")  # Returns 3500.0
        price = service.get_price("Unknown Item")  # Returns None
    """
    
    def __init__(self, catalog_path: Optional[Path] = None):
        """Initialize the pricing service.
        
        Args:
            catalog_path: Optional path to the JSON catalog file.
                         Defaults to data/hardware_prices.json relative to project root.
        """
        if catalog_path is None:
            # Default to the data folder in the project
            catalog_path = Path(__file__).parent.parent.parent / "data" / "config" / "hardware_prices.json"
        
        self._catalog_path = catalog_path
        self._catalog: dict = {}
        self._load_catalog()
    
    def _load_catalog(self) -> None:
        """Load the hardware catalog from JSON file."""
        try:
            with open(self._catalog_path, "r", encoding="utf-8") as f:
                self._catalog = json.load(f)
        except FileNotFoundError:
            # Log warning in production, for now just use empty catalog
            self._catalog = {"items": {}, "fallback_prices": {}}
        except json.JSONDecodeError:
            self._catalog = {"items": {}, "fallback_prices": {}}
    
    def get_price(self, item_name: str) -> Optional[float]:
        """Get the price for a hardware item.
        
        Performs fuzzy matching to find the best price for the requested item.
        Searches for exact matches first, then partial matches.
        
        Args:
            item_name: The name/description of the hardware item.
            
        Returns:
            The price as a float, or None if no matching item is found.
            
        Note:
            In production, this method would make an API call to get current
            pricing from a vendor or procurement system.
        """
        if not item_name:
            return None
            
        normalized = item_name.lower().strip()
        items = self._catalog.get("items", {})
        
        # Try exact match first
        if normalized in items:
            return items[normalized].get("price")
        
        # Try to find best partial match (longest matching key)
        best_match: Optional[str] = None
        best_match_len = 0
        
        for key in items:
            if key in normalized and len(key) > best_match_len:
                best_match = key
                best_match_len = len(key)
        
        if best_match:
            return items[best_match].get("price")
        
        # No match found
        return None
    
    def get_item_info(self, item_name: str) -> Optional[dict]:
        """Get full item information including price, category, and description.
        
        Args:
            item_name: The name/description of the hardware item.
            
        Returns:
            Dictionary with item details, or None if not found.
        """
        if not item_name:
            return None
            
        normalized = item_name.lower().strip()
        items = self._catalog.get("items", {})
        
        # Try exact match first
        if normalized in items:
            return items[normalized]
        
        # Try to find best partial match
        best_match: Optional[str] = None
        best_match_len = 0
        
        for key in items:
            if key in normalized and len(key) > best_match_len:
                best_match = key
                best_match_len = len(key)
        
        if best_match:
            return items[best_match]
        
        return None
    
    def get_fallback_price(self, category: str) -> Optional[float]:
        """Get a fallback price for a hardware category.
        
        Useful when an exact item can't be identified but the category is known.
        
        Args:
            category: The hardware category (e.g., "laptop", "display", "peripheral")
            
        Returns:
            The fallback price for the category, or None if category unknown.
        """
        fallback_prices = self._catalog.get("fallback_prices", {})
        return fallback_prices.get(category.lower())

    def get_keywords(self) -> set[str]:
        """Get all hardware keywords for pattern matching.
        
        Returns item names and categories that can be used to identify
        hardware requests in user input.
        
        Returns:
            Set of lowercase keywords (e.g., {"macbook", "laptop", "monitor", ...})
        """
        keywords: set[str] = set()
        
        # Add item name keywords (first word of each item name)
        items = self._catalog.get("items", {})
        for item_name in items:
            # Add the first word as a keyword (e.g., "macbook" from "macbook pro m3")
            first_word = item_name.split()[0] if item_name else ""
            if first_word:
                keywords.add(first_word)
            # Also add the full name for fuzzy matching
            keywords.add(item_name)
        
        # Add category names
        fallback_prices = self._catalog.get("fallback_prices", {})
        for category in fallback_prices:
            keywords.add(category)
        
        return keywords


# Singleton instance for convenience
_default_service: Optional[HardwarePricingService] = None


def get_hardware_price(item_name: str) -> Optional[float]:
    """Convenience function to get hardware price using the default service.
    
    Args:
        item_name: The name/description of the hardware item.
        
    Returns:
        The price as a float, or None if not found.
    """
    global _default_service
    if _default_service is None:
        _default_service = HardwarePricingService()
    return _default_service.get_price(item_name)


def get_hardware_keywords() -> set[str]:
    """Convenience function to get all hardware keywords.
    
    Returns:
        Set of keywords that identify hardware items (e.g., {"macbook", "laptop", ...})
    """
    global _default_service
    if _default_service is None:
        _default_service = HardwarePricingService()
    return _default_service.get_keywords()
