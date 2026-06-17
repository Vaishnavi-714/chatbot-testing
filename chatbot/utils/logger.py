"""Structured logging setup using structlog."""

from __future__ import annotations

import logging
import sys

import structlog


_NOISY_LOGGERS = (
    # The Application Insights SDK logs full HTTP request/response detail
    # (method, headers, body-sent flag, status, etc.) at INFO for every
    # single telemetry POST it makes — several times a second under any
    # load. Setting root to INFO (below) pulls all of that into the Azure
    # Log Stream too, burying actual app/crawler log lines under it. This
    # noise doesn't exist locally (no Application Insights connection
    # string there), which is why "I can see crawl logs locally but not on
    # Azure" was really a signal-to-noise problem, not logs actually being
    # absent — the crawl subprocess's stdout/stderr already flows into the
    # same stream via fd inheritance through Gunicorn's --capture-output.
    "azure.core.pipeline.policies.http_logging_policy",
    "azure.monitor.opentelemetry.exporter",
    "azure.identity",
    "urllib3.connectionpool",
)


def setup_logging(level: str = "INFO", environment: str = "development") -> None:
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, level.upper(), logging.INFO),
    )

    for _name in _NOISY_LOGGERS:
        logging.getLogger(_name).setLevel(logging.WARNING)

    processors = [
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    if environment == "production":
        processors.append(structlog.processors.JSONRenderer())
    else:
        processors.append(structlog.dev.ConsoleRenderer())

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str):
    return structlog.get_logger(name)
