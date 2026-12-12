"""Shared pytest fixtures for Factory Farm CLI tests."""

from __future__ import annotations

import os

import pytest

from factory.cli.repo_config import AGENT_SESSION_MARKERS

# Product repos call `gh repo create` unless skipped — never hit GitHub from unit tests.
os.environ.setdefault("FACTORY_SKIP_GITHUB", "1")


@pytest.fixture(autouse=True)
def isolate_factory_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """The test runner may itself be an agent. Tests opt into agent context explicitly."""
    for key in (*AGENT_SESSION_MARKERS, "FACTORY_PROJECT_DIR"):
        monkeypatch.delenv(key, raising=False)
