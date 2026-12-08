"""Gateway logger and event helper."""

import logging

LOGGER_NAME = "gateway"

logger = logging.getLogger(LOGGER_NAME)


def log_event(event_name: str, *, level: int = logging.INFO, **fields: object) -> None:
    """Log a named event with extra fields."""
    logger.log(level, event_name, extra={"event": event_name, "fields": fields})
