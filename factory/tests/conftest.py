"""Shared pytest fixtures for Factory Farm CLI tests."""

from __future__ import annotations

import os

# Product repos call `gh repo create` unless skipped — never hit GitHub from unit tests.
os.environ.setdefault("FACTORY_SKIP_GITHUB", "1")
