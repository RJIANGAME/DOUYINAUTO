from __future__ import annotations

import logging
import re

PLACEHOLDER_PATTERN = re.compile(r"\[([a-zA-Z0-9_]+)\]")


def render_template(
    template: str,
    values: dict[str, str],
    *,
    logger: logging.Logger | None = None,
) -> str:
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key in values:
            return values[key]
        if logger is not None:
            logger.warning("Unknown template placeholder left unchanged: [%s]", key)
        return match.group(0)

    return PLACEHOLDER_PATTERN.sub(_replace, template)
