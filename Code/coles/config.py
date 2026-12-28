"""Coles settings: which location's prices to record.

`Config/coles.json` (git-ignored, per device) is used when it exists, otherwise
the tracked template. A file that can't be understood is an error rather than
ignored, because falling back would record prices for the wrong location.
"""

import json
import os
import re

COLES_CONFIG_PATH = os.path.join("Config", "coles.json")
COLES_CONFIG_TEMPLATE_PATH = os.path.join("Config", "coles.example.json")


def load_coles_postcode(
    config_path: str = COLES_CONFIG_PATH,
    template_path: str = COLES_CONFIG_TEMPLATE_PATH,
) -> str:
    """Return the configured postcode, or "" for the site's default location."""
    path = config_path if os.path.exists(config_path) else template_path
    try:
        with open(path, encoding="utf-8") as config_file:
            postcode = json.load(config_file)["postcode"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(
            f"Could not read a postcode setting from {path}: "
            f"{type(exc).__name__}: {exc}"
        ) from exc
    if not isinstance(postcode, str) or not re.fullmatch(r"(\d{4})?", postcode):
        raise ValueError(
            f'The postcode in {path} must be "" or four digits in quotes, '
            f"not {postcode!r}"
        )
    return postcode
