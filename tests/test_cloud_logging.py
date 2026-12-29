"""Tests for structured JSON Cloud Logging compatibility and /api/health metadata."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from jarvis.cloud_logging import CloudJsonFormatter, configure_cloud_logging, is_cloud_logging_enabled
from jarvis.config import JarvisConfig
from jarvis.server import create_app


def test_cloud_json_formatter_outputs_cloud_logging_fields() -> None:
    fmt = CloudJsonFormatter(service="jarvis", revision="jarvis-00056-test")
    record = logging.LogRecord(
        name="jarvis.server",
        level=logging.WARNING,
        pathname="server.py",
        lineno=42,
        msg="API warning %s",
        args=("/api/music/generate",),
        exc_info=None,
    )
    record.event = "api_warning"
    record.status = 400
    record.latency_ms = 12.4

    parsed = json.loads(fmt.format(record))
    assert parsed["severity"] == "WARNING"
    assert parsed["message"] == "API warning /api/music/generate"
    assert parsed["logger"] == "jarvis.server"
    assert parsed["serviceContext"] == {"service": "jarvis", "version": "jarvis-00056-test"}
    assert parsed["event"] == "api_warning"
    assert parsed["status"] == 400
    assert parsed["latency_ms"] == 12.4
    assert parsed["timestamp"].endswith("+00:00")


def test_is_cloud_logging_enabled_and_health_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("JARVIS_JSON_LOGS", raising=False)
    monkeypatch.delenv("K_SERVICE", raising=False)
    assert is_cloud_logging_enabled() is False

    monkeypatch.setenv("K_SERVICE", "jarvis")
    monkeypatch.setenv("K_REVISION", "jarvis-test-rev")
    assert is_cloud_logging_enabled() is True
    assert configure_cloud_logging() is True

    monkeypatch.setenv("JARVIS_JSON_LOGS", "0")
    assert is_cloud_logging_enabled() is False

    monkeypatch.setenv("JARVIS_JSON_LOGS", "1")
    cfg = JarvisConfig(workspace_dir=tmp_path, data_dir=tmp_path / "data", env_file_path=tmp_path / ".env")
    app = create_app(cfg)
    with TestClient(app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True
        assert body["revision"] == "jarvis-test-rev"
        assert body["cloud_logging"] is True
