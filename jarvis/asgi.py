"""ASGI entrypoint for Cloud Run / uvicorn deployments."""

import os

import uvicorn

from .cloud_logging import configure_cloud_logging
from .server import create_app

configure_cloud_logging()
app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning", ws="websockets-sansio")
