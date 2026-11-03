import json
import logging

logger = logging.getLogger(__name__)

def clean_data(data):
    """
    Cleans JSON-like data by removing extra leading or trailing brackets if they are causing issues with parsing.
    Tries to parse data as JSON and removes extra closing or opening brackets if needed.
    """
    try:
        # Attempt to load as JSON to validate structure
        parsed_data = json.loads(data)
        return parsed_data
    except json.JSONDecodeError as e:
        # Log the decoding error and try to clean up data
        logger.error("JSON decoding error: %s", e)
        
        # Try stripping one extra bracket/brace from start, end, or both
        for candidate in [data[1:], data[:-1], data[1:-1]]:
            try:
                parsed_data = json.loads(candidate)
                return parsed_data
            except json.JSONDecodeError:
                continue

        logger.error("Data still malformed after cleanup")
        return None  # Return None if data is still malformed
