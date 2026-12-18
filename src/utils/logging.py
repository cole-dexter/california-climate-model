"""
Structured logging configuration for the climate model.
"""

import logging
import sys
from typing import Any, Dict
import structlog
from .config import config


def configure_logging() -> None:
    """Configure structured logging for the application."""
    if config.home_server_mode:
        # HTTP client info logs include request URLs, sometimes coordinates or webhook topics.
        for name in ("httpx", "httpcore", "urllib3"):
            logging.getLogger(name).setLevel(logging.WARNING)

    # Configure standard library logging
    logging.basicConfig(
        level=getattr(logging, config.log_level.upper()),
        format="%(message)s",
        stream=sys.stdout
    )

    # Configure structlog
    if config.log_format == "json":
        structlog.configure(
            processors=[
                structlog.stdlib.filter_by_level,
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                structlog.stdlib.PositionalArgumentsFormatter(),
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.StackInfoRenderer(),
                structlog.processors.format_exc_info,
                structlog.processors.UnicodeDecoder(),
                structlog.processors.JSONRenderer()
            ],
            context_class=dict,
            logger_factory=structlog.stdlib.LoggerFactory(),
            wrapper_class=structlog.stdlib.BoundLogger,
            cache_logger_on_first_use=True,
        )
    else:
        structlog.configure(
            processors=[
                structlog.stdlib.filter_by_level,
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                structlog.stdlib.PositionalArgumentsFormatter(),
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.StackInfoRenderer(),
                structlog.processors.format_exc_info,
                structlog.processors.UnicodeDecoder(),
                structlog.dev.ConsoleRenderer()
            ],
            context_class=dict,
            logger_factory=structlog.stdlib.LoggerFactory(),
            wrapper_class=structlog.stdlib.BoundLogger,
            cache_logger_on_first_use=True,
        )


def get_logger(name: str) -> structlog.BoundLogger:
    """Get a structured logger instance."""
    return structlog.get_logger(name)


class ClimateModelLogger:
    """Enhanced logger with climate model specific context."""

    def __init__(self, name: str):
        self.logger = get_logger(name)

    def log_simulation_start(self, simulation_id: str, parameters: Dict[str, Any]) -> None:
        """Log the start of a climate simulation."""
        self.logger.info(
            "Climate simulation started",
            simulation_id=simulation_id,
            parameters=parameters,
            event_type="simulation_start"
        )

    def log_simulation_complete(self, simulation_id: str, duration: float, results: Dict[str, Any]) -> None:
        """Log the completion of a climate simulation."""
        self.logger.info(
            "Climate simulation completed",
            simulation_id=simulation_id,
            duration_seconds=duration,
            results_summary=results,
            event_type="simulation_complete"
        )

    def log_fire_risk_assessment(self, location: Dict[str, float], risk_level: str, factors: Dict[str, Any]) -> None:
        """Log wildfire risk assessment results."""
        self.logger.info(
            "Fire risk assessment completed",
            latitude=location["lat"],
            longitude=location["lon"],
            risk_level=risk_level,
            risk_factors=factors,
            event_type="fire_risk_assessment"
        )

    def log_data_ingestion(self, source: str, records_processed: int, errors: int = 0) -> None:
        """Log data ingestion events."""
        self.logger.info(
            "Data ingestion completed",
            source=source,
            records_processed=records_processed,
            errors=errors,
            event_type="data_ingestion"
        )

    def log_error(self, error: Exception, context: Dict[str, Any] = None) -> None:
        """Log error events with context."""
        self.logger.error(
            "Error occurred",
            error_type=type(error).__name__,
            error_message=str(error),
            context=context or {},
            event_type="error"
        )
