"""ASGI entrypoint for Cloud Run / uvicorn deployments."""

import os

import uvicorn

from .server import create_app

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="warning", ws="websockets-sansio")
