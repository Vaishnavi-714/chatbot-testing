"""CORS configuration helper."""

import logging

from fastapi.middleware.cors import CORSMiddleware

log = logging.getLogger(__name__)


def add_cors_middleware(app, origins: list):
    wildcard = origins == ["*"]
    allow_credentials = not wildcard

    log.info(
        "CORS: allow_origins=%s  allow_credentials=%s",
        origins,
        allow_credentials,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )
