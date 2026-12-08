"""Tests for Factory Farm single-command launcher hub."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from factory.cli.launcher import FactoryLauncherHTTPServer, list_projects
from factory.cli.models import PACKAGE_ROOT
from factory.cli.state import init_project


def test_list_projects_reads_state(tmp_path: Path) -> None:
    projects = tmp_path / "projects"
    proj = init_project("demo-app", projects_dir=projects, create_remote=False, title="Demo App")
    assert proj.is_dir()
    items = list_projects(projects)
    assert len(items) == 1
    assert items[0]["slug"] == "demo-app"
    assert items[0]["title"] == "Demo App"
    assert items[0]["board_url"] == "/p/demo-app/"
    assert items[0]["has_sdd"] is True


def test_launcher_hub_and_create_and_board(tmp_path: Path) -> None:
    projects = tmp_path / "projects"
    projects.mkdir()
    init_project("existing", projects_dir=projects, create_remote=False, title="Existing")

    stop = threading.Event()
    server = FactoryLauncherHTTPServer(
        ("127.0.0.1", 0),
        projects,
        PACKAGE_ROOT / "board",
        stop,
        no_remote_default=True,
    )
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
    thread.start()
    host, port = server.server_address
    base = f"http://{host}:{port}"

    try:
        import urllib.error
        import urllib.request

        with urllib.request.urlopen(f"{base}/api/projects", timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        assert any(p["slug"] == "existing" for p in payload["projects"])

        with urllib.request.urlopen(f"{base}/hub.html", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        assert "FACTORY FARM" in html

        req = urllib.request.Request(
            f"{base}/api/projects",
            data=json.dumps(
                {"slug": "New_Thing", "title": "New Thing", "no_remote": True}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            created = json.loads(resp.read().decode("utf-8"))
        assert created["ok"] is True
        assert created["slug"] == "new-thing"
        assert created["board_url"] == "/p/new-thing/"
        assert (projects / "new-thing" / ".sdd" / "state.json").is_file()

        with urllib.request.urlopen(f"{base}/p/new-thing/api/board", timeout=5) as resp:
            board = json.loads(resp.read().decode("utf-8"))
        assert board.get("project") in {"new-thing", None} or "cards" in board

        bad = urllib.request.Request(
            f"{base}/api/projects",
            data=json.dumps({"slug": "!!!", "no_remote": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(bad, timeout=5)
        assert excinfo.value.code == 400
    finally:
        stop.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
