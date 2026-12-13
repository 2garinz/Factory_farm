"""Orca CLI wrapper, deterministic DryRunOrcaClient, DAG export, and worker dispatch."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
from contextlib import closing
from collections import deque
from collections.abc import Iterable
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol

import yaml

from factory.cli.models import (
    DEFAULT_VENDOR_ROTATION,
    OrcaError,
    StateError,
    ValidationError,
    utc_now_iso,
)
from factory.cli.git_ops import ensure_task_worktree, task_worktree_identity, task_worktree_path
from factory.cli.specs_and_reviews import (
    assert_vendor_available,
    get_available_vendors,
    get_developer_rotation,
    pick_reviewer,
    probe_orca_vendors,
    render_worker_spec,
    resolve_role_agent,
    ROLE_MUST_DIFFER_FROM,
)
from factory.cli.state import (
    _default_card,
    append_event,
    atomic_write_json,
    atomic_write_text,
    load_pipeline_config,
    load_state,
    project_path,
    project_tmp,
    resolve_projects_dir,
    save_state,
)


DEFAULT_ORCA_WINDOWS_PATH = Path(
    r"C:\Users\2gari\AppData\Local\Programs\orca\resources\bin\orca.exe"
)


class OrcaClientProtocol(Protocol):
    """Protocol implemented by both live OrcaClient and offline DryRunOrcaClient."""

    def run_create(self, objective: str) -> dict[str, Any]: ...
    def task_create(
        self,
        title: str,
        spec_file: Path | str,
        parent: str | None = None,
        deps: list[str] | None = None,
        run_id: str | None = None,
        display_name: str | None = None,
    ) -> dict[str, Any]: ...
    def task_update(
        self,
        task_id: str,
        status: str | None = None,
        result: str | None = None,
        note: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]: ...
    def task_list(
        self,
        run_id: str | None = None,
        ready: bool = False,
        status: str | None = None,
    ) -> list[dict[str, Any]]: ...
    def worker_list(self, run_id: str | None = None) -> list[dict[str, Any]]: ...
    def worker_start(
        self,
        task_id: str | None = None,
        spec_file: Path | str | None = None,
        agent: str | None = None,
        worktree: str | None = None,
        name: str | None = None,
        task_title: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        run_id: str | None = None,
        retry_of: str | None = None,
    ) -> dict[str, Any]: ...
    def gate_create(
        self,
        task_id: str,
        question: str,
        options: list[str] | None = None,
    ) -> dict[str, Any]: ...
    def gate_resolve(self, gate_id: str, resolution: str) -> dict[str, Any]: ...
    def gate_list(
        self, task_id: str | None = None, run_id: str | None = None,
    ) -> list[dict[str, Any]]: ...
    def send_message(
        self,
        to: str | None = None,
        *,
        subject: str | None = None,
        body: str | None = None,
        body_file: Path | str | None = None,
        msg_type: str = "status",
        task_id: str | None = None,
        dispatch_id: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]: ...
    def ask_question(
        self,
        question: str,
        *,
        to: str | None = None,
        run_id: str | None = None,
        options: list[str] | None = None,
    ) -> dict[str, Any]: ...
    def reply_message(
        self,
        message_id: str,
        *,
        body: str | None = None,
        body_file: Path | str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]: ...
    def worker_read(
        self,
        dispatch_id: str,
        *,
        source: str = "auto",
        cursor: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]: ...


def _write_temp_body_file(body: str, project_dir: Path | None = None) -> Path:
    """Write a message body to a temporary UTF-8 file so no multiline CLI args or heredocs are used."""
    directory = project_tmp(project_dir) if project_dir else None
    fd, tmp_name = tempfile.mkstemp(dir=directory, prefix="orca-body-", suffix=".md")
    tmp_path = Path(tmp_name)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(body)
    return tmp_path


def resolve_orca_binary() -> str:
    """Resolve Orca CLI executable path via env var, PATH, or default installation path."""
    env_cmd = os.environ.get("ORCA_CLI_COMMAND", "").strip()
    if env_cmd:
        return env_cmd
    which_cmd = shutil.which("orca")
    if which_cmd:
        return which_cmd
    if DEFAULT_ORCA_WINDOWS_PATH.is_file():
        return str(DEFAULT_ORCA_WINDOWS_PATH)
    raise OrcaError(
        "Orca CLI binary not found. Set ORCA_CLI_COMMAND or install Orca on PATH."
    )


def _extract_record(payload: Any, wrapper_keys: tuple[str, ...]) -> dict[str, Any]:
    """Normalize single-record JSON responses from Orca CLI (including ok/result envelope)."""
    if isinstance(payload, dict):
        if payload.get("ok") is False:
            raise OrcaError(f"Orca returned error payload: {payload}")
        cur: dict[str, Any] = (
            payload["result"] if isinstance(payload.get("result"), dict) else payload
        )
        for key in wrapper_keys:
            inner = cur.get(key)
            if isinstance(inner, dict):
                return inner
        return cur
    raise OrcaError(f"Expected JSON object from Orca, got: {type(payload).__name__}")


def _extract_list(payload: Any, wrapper_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    """Normalize list JSON responses from Orca CLI (including ok/result envelope)."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        if payload.get("ok") is False:
            raise OrcaError(f"Orca returned error payload: {payload}")
        cur: Any = payload["result"] if "result" in payload else payload
        if isinstance(cur, list):
            return [item for item in cur if isinstance(item, dict)]
        if isinstance(cur, dict):
            for key in wrapper_keys:
                inner = cur.get(key)
                if isinstance(inner, list):
                    return [item for item in inner if isinstance(item, dict)]
    raise OrcaError(f"Expected JSON list from Orca, got: {type(payload).__name__}")


class OrcaClient:
    """Subprocess wrapper around `orca orchestration ... --environment local --json`."""

    def __init__(self, binary: str | None = None, *, project_dir: Path | None = None) -> None:
        self.binary = binary
        self.project_dir = project_dir.resolve() if project_dir else None

    def _get_binary(self) -> str:
        return self.binary or resolve_orca_binary()

    def _run(self, subcommand: str, args: list[str]) -> Any:
        cmd = [
            self._get_binary(),
            "orchestration",
            subcommand,
            *args,
            "--environment",
            "local",
            "--json",
        ]
        try:
            proc = subprocess.run(
                cmd,
                cwd=self.project_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except OSError as exc:
            raise OrcaError(f"Failed to execute Orca CLI '{cmd[0]}': {exc}") from exc

        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        if proc.returncode != 0:
            detail = stderr or stdout or f"exit code {proc.returncode}"
            raise OrcaError(f"Orca '{subcommand}' failed: {detail}")

        if not stdout:
            return {}
        try:
            return json.loads(stdout)
        except json.JSONDecodeError:
            # Handle tools emitting trailing JSON line after status text.
            for line in reversed(stdout.splitlines()):
                line = line.strip()
                if line.startswith(("{", "[")):
                    try:
                        return json.loads(line)
                    except json.JSONDecodeError:
                        continue
            raise OrcaError(f"Invalid JSON output from Orca '{subcommand}': {stdout[:300]}")

    def run_create(self, objective: str) -> dict[str, Any]:
        payload = self._run("run-create", ["--objective", objective])
        return _extract_record(payload, ("run", "data"))

    def run_show(self, run_id: str) -> dict[str, Any]:
        payload = self._run("run-show", ["--id", run_id, "--full"])
        return _extract_record(payload, ("run", "data"))

    def run_current(self) -> dict[str, Any]:
        payload = self._run("run-current", ["--full"])
        return _extract_record(payload, ("run", "data"))

    def task_create(
        self,
        title: str,
        spec_file: Path | str,
        parent: str | None = None,
        deps: list[str] | None = None,
        run_id: str | None = None,
        display_name: str | None = None,
    ) -> dict[str, Any]:
        args = ["--spec-file", str(Path(spec_file).resolve()), "--task-title", title]
        if display_name:
            args.extend(["--display-name", display_name])
        if parent:
            args.extend(["--parent", parent])
        if deps:
            args.extend(["--deps", json.dumps(deps)])
        if run_id:
            args.extend(["--run", run_id])
        payload = self._run("task-create", args)
        return _extract_record(payload, ("task", "data"))

    def task_update(
        self,
        task_id: str,
        status: str | None = None,
        result: str | None = None,
        note: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        args = ["--id", task_id]
        if status:
            args.extend(["--status", status])
        if result:
            args.extend(["--result", result])
        if note:
            args.extend(["--note", note])
        if run_id:
            args.extend(["--run", run_id])
        payload = self._run("task-update", args)
        return _extract_record(payload, ("task", "data"))

    def task_list(
        self,
        run_id: str | None = None,
        ready: bool = False,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        args: list[str] = []
        if run_id:
            args.extend(["--run", run_id])
        if ready:
            args.append("--ready")
        if status:
            args.extend(["--status", status])
        payload = self._run("task-list", args)
        return _extract_list(payload, ("tasks", "items", "data"))

    def worker_list(self, run_id: str | None = None) -> list[dict[str, Any]]:
        args: list[str] = []
        if run_id:
            args.extend(["--run", run_id])
        payload = self._run("worker-list", args)
        return _extract_list(payload, ("workers", "items", "data"))

    def worker_start(
        self,
        task_id: str | None = None,
        spec_file: Path | str | None = None,
        agent: str | None = None,
        worktree: str | None = None,
        name: str | None = None,
        task_title: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        run_id: str | None = None,
        retry_of: str | None = None,
    ) -> dict[str, Any]:
        args: list[str] = []
        if task_id:
            args.extend(["--task", task_id])
        elif spec_file:
            args.extend(["--spec-file", str(Path(spec_file).resolve())])
        else:
            raise OrcaError("worker_start requires either task_id or spec_file")
        resolved_agent = (
            agent.strip().lower()
            if isinstance(agent, str) and agent.strip()
            else resolve_role_agent("developer")
        )
        args.extend(["--agent", resolved_agent])
        if worktree:
            args.extend(["--worktree", worktree])
        if name:
            args.extend(["--name", name])
        if task_title:
            args.extend(["--task-title", task_title])
        if model:
            args.extend(["--model", model])
        if effort:
            args.extend(["--effort", effort])
        if run_id:
            args.extend(["--run", run_id])
        if retry_of:
            args.extend(["--retry-of", retry_of])
        payload = self._run("worker-start", args)
        return _extract_record(payload, ("dispatch", "worker", "data"))

    def gate_create(
        self,
        task_id: str,
        question: str,
        options: list[str] | None = None,
    ) -> dict[str, Any]:
        args = ["--task", task_id, "--question", question]
        if options is not None:
            args.extend(["--options", json.dumps(options)])
        payload = self._run("gate-create", args)
        return _extract_record(payload, ("gate", "data"))

    def gate_resolve(self, gate_id: str, resolution: str) -> dict[str, Any]:
        args = ["--id", gate_id, "--resolution", resolution]
        payload = self._run("gate-resolve", args)
        return _extract_record(payload, ("gate", "data"))

    def gate_list(
        self, task_id: str | None = None, run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        args = ["--full"]
        if task_id:
            args.extend(["--task", task_id])
        if run_id:
            args.extend(["--run", run_id])
        return _extract_list(self._run("gate-list", args), ("gates", "items", "data"))

    def send_message(
        self,
        to: str | None = None,
        *,
        subject: str | None = None,
        body: str | None = None,
        body_file: Path | str | None = None,
        msg_type: str = "status",
        task_id: str | None = None,
        dispatch_id: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        if body is not None and body_file is not None:
            raise OrcaError("Specify at most one of body or body_file.")
        if body is None and body_file is None:
            raise OrcaError("send_message requires either body or body_file.")

        args = ["--subject", subject or f"Message ({msg_type})"]
        if to:
            args.extend(["--to", to])
        if msg_type:
            args.extend(["--type", msg_type])
        if task_id:
            args.extend(["--task-id", task_id])
        if dispatch_id:
            args.extend(["--dispatch-id", dispatch_id])
        if run_id:
            args.extend(["--run", run_id])

        temp_file: Path | None = None
        try:
            if body_file is not None:
                bf_path = Path(body_file)
                if not bf_path.is_file():
                    raise OrcaError(f"Message body file not found: {bf_path}")
                args.extend(["--body-file", str(bf_path.resolve())])
            else:
                assert body is not None
                temp_file = _write_temp_body_file(body, self.project_dir)
                args.extend(["--body-file", str(temp_file)])
            payload = self._run("send", args)
            return _extract_record(payload, ("message", "data"))
        finally:
            if temp_file is not None and temp_file.exists():
                temp_file.unlink(missing_ok=True)

    def ask_question(
        self,
        question: str,
        *,
        to: str | None = None,
        run_id: str | None = None,
        options: list[str] | None = None,
    ) -> dict[str, Any]:
        args = ["--question", question]
        if to:
            args.extend(["--to", to])
        if run_id:
            args.extend(["--run", run_id])
        if options:
            args.extend(["--options", ",".join(options)])
        payload = self._run("ask", args)
        return _extract_record(payload, ("message", "question", "data"))

    def reply_message(
        self,
        message_id: str,
        *,
        body: str | None = None,
        body_file: Path | str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        if body is not None and body_file is not None:
            raise OrcaError("Specify at most one of body or body_file.")
        if body is None and body_file is None:
            raise OrcaError("reply_message requires either body or body_file.")

        args = ["--id", message_id]
        if run_id:
            args.extend(["--run", run_id])

        temp_file: Path | None = None
        try:
            if body_file is not None:
                bf_path = Path(body_file)
                if not bf_path.is_file():
                    raise OrcaError(f"Reply body file not found: {bf_path}")
                args.extend(["--body-file", str(bf_path.resolve())])
            else:
                assert body is not None
                temp_file = _write_temp_body_file(body, self.project_dir)
                args.extend(["--body-file", str(temp_file)])
            payload = self._run("reply", args)
            return _extract_record(payload, ("message", "reply", "data"))
        finally:
            if temp_file is not None and temp_file.exists():
                temp_file.unlink(missing_ok=True)

    def worker_read(
        self,
        dispatch_id: str,
        *,
        source: str = "auto",
        cursor: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        if source not in {"auto", "transcript", "terminal"}:
            raise ValidationError(
                f"Invalid worker-read source '{source}'. Expected auto, transcript, or terminal."
            )
        args = ["--dispatch", dispatch_id, "--source", source]
        if cursor:
            args.extend(["--cursor", cursor])
        if limit is not None:
            args.extend(["--limit", str(limit)])
        payload = self._run("worker-read", args)
        return _extract_record(payload, ("worker", "transcript", "data"))


class DryRunOrcaClient:
    """Deterministic offline Orca mock storing orchestration state in .sdd/orca-mock.json."""

    def __init__(self, project_dir: Path) -> None:
        self.project_dir = project_dir
        self.mock_path = project_dir / ".sdd" / "orca-mock.json"

    def _load(self) -> dict[str, Any]:
        if self.mock_path.is_file():
            data = json.loads(self.mock_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        return {
            "counters": {"run": 0, "task": 0, "worker": 0, "gate": 0, "message": 0},
            "runs": {},
            "tasks": {},
            "workers": {},
            "gates": {},
            "messages": [],
        }

    def _save(self, data: dict[str, Any]) -> None:
        atomic_write_json(self.mock_path, data)

    def _next_id(self, data: dict[str, Any], kind: str, prefix: str) -> str:
        counters = data.setdefault("counters", {})
        counters[kind] = int(counters.get(kind, 0)) + 1
        return f"{prefix}_{counters[kind]:03d}"

    def _refresh_readiness(self, tasks: dict[str, dict[str, Any]]) -> None:
        for task in tasks.values():
            if task["status"] == "pending":
                deps = task.get("deps") or []
                if all(tasks.get(d, {}).get("status") == "completed" for d in deps):
                    task["status"] = "ready"

    def run_create(self, objective: str) -> dict[str, Any]:
        data = self._load()
        run_id = self._next_id(data, "run", "run_dry")
        record = {
            "id": run_id,
            "objective": objective,
            "status": "active",
            "created_at": utc_now_iso(),
        }
        data["runs"][run_id] = record
        self._save(data)
        return record

    def task_create(
        self,
        title: str,
        spec_file: Path | str,
        parent: str | None = None,
        deps: list[str] | None = None,
        run_id: str | None = None,
        display_name: str | None = None,
    ) -> dict[str, Any]:
        data = self._load()
        task_id = self._next_id(data, "task", "orca_t")
        clean_deps = list(deps or [])
        status = "pending" if clean_deps else "ready"
        spec_path = Path(spec_file)
        spec_preview = (
            spec_path.read_text(encoding="utf-8")[:500]
            if spec_path.is_file()
            else str(spec_file)
        )
        record = {
            "id": task_id,
            "title": title,
            "displayName": display_name or title,
            "parent": parent,
            "deps": clean_deps,
            "runId": run_id,
            "specFile": str(spec_file),
            "specPreview": spec_preview,
            "status": status,
            "result": None,
            "notes": [],
            "created_at": utc_now_iso(),
        }
        data["tasks"][task_id] = record
        self._refresh_readiness(data["tasks"])
        self._save(data)
        return record

    def task_update(
        self,
        task_id: str,
        status: str | None = None,
        result: str | None = None,
        note: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        data = self._load()
        task = data["tasks"].get(task_id)
        if task is None:
            raise OrcaError(f"Dry-run Orca task '{task_id}' not found")
        if status is not None:
            task["status"] = status
        if result is not None:
            task["result"] = result
        if note is not None:
            task.setdefault("notes", []).append(note)
        self._refresh_readiness(data["tasks"])
        self._save(data)
        return task

    def task_list(
        self,
        run_id: str | None = None,
        ready: bool = False,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        data = self._load()
        self._refresh_readiness(data["tasks"])
        items = list(data["tasks"].values())
        if run_id is not None:
            items = [t for t in items if t.get("runId") == run_id]
        if ready:
            items = [t for t in items if t.get("status") == "ready"]
        if status is not None:
            items = [t for t in items if t.get("status") == status]
        return items

    def worker_list(self, run_id: str | None = None) -> list[dict[str, Any]]:
        data = self._load()
        items = list(data["workers"].values())
        if run_id is not None:
            items = [w for w in items if w.get("runId") == run_id]
        return items

    def worker_start(
        self,
        task_id: str | None = None,
        spec_file: Path | str | None = None,
        agent: str | None = None,
        worktree: str | None = None,
        name: str | None = None,
        task_title: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        run_id: str | None = None,
        retry_of: str | None = None,
    ) -> dict[str, Any]:
        data = self._load()
        disp_id = self._next_id(data, "worker", "disp_dry")
        resolved_agent = (
            agent.strip().lower()
            if isinstance(agent, str) and agent.strip()
            else resolve_role_agent("developer")
        )
        if task_id and task_id in data["tasks"]:
            data["tasks"][task_id]["status"] = "dispatched"
        record = {
            "id": disp_id,
            "dispatchId": disp_id,
            "taskId": task_id,
            "agent": resolved_agent,
            "worktree": worktree or "current",
            "name": name,
            "taskTitle": task_title,
            "model": model,
            "effort": effort,
            "runId": run_id,
            "retryOf": retry_of,
            "specFile": str(spec_file) if spec_file else None,
            "terminalState": "active",
            "started_at": utc_now_iso(),
        }
        data["workers"][disp_id] = record
        self._save(data)
        return record

    def gate_create(
        self,
        task_id: str,
        question: str,
        options: list[str] | None = None,
    ) -> dict[str, Any]:
        data = self._load()
        gate_id = self._next_id(data, "gate", "gate_dry")
        if task_id in data["tasks"]:
            data["tasks"][task_id]["status"] = "blocked"
        record = {
            "id": gate_id,
            "taskId": task_id,
            "question": question,
            "options": list(options or ["approve", "reject"]),
            "status": "pending",
            "resolution": None,
            "created_at": utc_now_iso(),
        }
        data["gates"][gate_id] = record
        self._save(data)
        return record

    def gate_resolve(self, gate_id: str, resolution: str) -> dict[str, Any]:
        data = self._load()
        gate = data["gates"].get(gate_id)
        if gate is None:
            raise OrcaError(f"Dry-run Orca gate '{gate_id}' not found")
        gate["status"] = "resolved"
        gate["resolution"] = resolution
        gate["resolved_at"] = utc_now_iso()
        task_id = gate.get("taskId")
        if task_id and task_id in data["tasks"] and data["tasks"][task_id]["status"] == "blocked":
            data["tasks"][task_id]["status"] = "ready"
            self._refresh_readiness(data["tasks"])
        self._save(data)
        return gate

    def gate_list(
        self, task_id: str | None = None, run_id: str | None = None,
    ) -> list[dict[str, Any]]:
        data = self._load()
        return [
            gate for gate in data["gates"].values()
            if (task_id is None or gate.get("taskId") == task_id)
            and (run_id is None or data["tasks"].get(gate.get("taskId"), {}).get("runId") == run_id)
        ]

    def _resolve_body_text(
        self, body: str | None, body_file: Path | str | None, *, label: str
    ) -> str:
        if body is not None and body_file is not None:
            raise OrcaError("Specify at most one of body or body_file.")
        if body is None and body_file is None:
            raise OrcaError(f"{label} requires either body or body_file.")
        if body_file is not None:
            bf_path = Path(body_file)
            if not bf_path.is_file():
                raise OrcaError(f"Body file not found: {bf_path}")
            return bf_path.read_text(encoding="utf-8")
        assert body is not None
        return body

    def send_message(
        self,
        to: str | None = None,
        *,
        subject: str | None = None,
        body: str | None = None,
        body_file: Path | str | None = None,
        msg_type: str = "status",
        task_id: str | None = None,
        dispatch_id: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        text = self._resolve_body_text(body, body_file, label="send_message")
        data = self._load()
        msg_id = self._next_id(data, "message", "msg_dry")
        record = {
            "id": msg_id,
            "kind": "send",
            "to": to,
            "subject": subject or f"Message ({msg_type})",
            "body": text,
            "type": msg_type,
            "taskId": task_id,
            "dispatchId": dispatch_id,
            "runId": run_id,
            "created_at": utc_now_iso(),
        }
        data.setdefault("messages", []).append(record)
        self._save(data)
        return record

    def ask_question(
        self,
        question: str,
        *,
        to: str | None = None,
        run_id: str | None = None,
        options: list[str] | None = None,
    ) -> dict[str, Any]:
        data = self._load()
        msg_id = self._next_id(data, "message", "msg_dry")
        record = {
            "id": msg_id,
            "kind": "ask",
            "to": to,
            "question": question,
            "options": list(options) if options else None,
            "runId": run_id,
            "status": "pending",
            "reply": None,
            "created_at": utc_now_iso(),
        }
        data.setdefault("messages", []).append(record)
        self._save(data)
        return record

    def reply_message(
        self,
        message_id: str,
        *,
        body: str | None = None,
        body_file: Path | str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        text = self._resolve_body_text(body, body_file, label="reply_message")
        data = self._load()
        messages = data.setdefault("messages", [])
        for existing in messages:
            if isinstance(existing, dict) and existing.get("id") == message_id:
                existing["status"] = "answered"
                existing["reply"] = text
        msg_id = self._next_id(data, "message", "msg_dry")
        record = {
            "id": msg_id,
            "kind": "reply",
            "replyTo": message_id,
            "body": text,
            "runId": run_id,
            "created_at": utc_now_iso(),
        }
        messages.append(record)
        self._save(data)
        return record

    def worker_read(
        self,
        dispatch_id: str,
        *,
        source: str = "auto",
        cursor: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        if source not in {"auto", "transcript", "terminal"}:
            raise ValidationError(
                f"Invalid worker-read source '{source}'. Expected auto, transcript, or terminal."
            )
        data = self._load()
        worker = data.get("workers", {}).get(dispatch_id)
        related_msgs = [
            m
            for m in data.get("messages", [])
            if isinstance(m, dict)
            and (m.get("dispatchId") == dispatch_id or m.get("to") == f"dispatch:{dispatch_id}")
        ]
        if limit is not None and limit >= 0:
            related_msgs = related_msgs[:limit]
        return {
            "dispatchId": dispatch_id,
            "source": source,
            "status": (worker or {}).get("terminalState", "unknown"),
            "agent": (worker or {}).get("agent"),
            "taskId": (worker or {}).get("taskId"),
            "output": (
                f"[dry-run {source}] dispatch={dispatch_id} "
                f"agent={(worker or {}).get('agent')} task={(worker or {}).get('taskId')}"
            ),
            "messages": related_msgs,
        }


def _topological_task_order(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort tasks in dependency topological order using Kahn's algorithm."""
    by_id: dict[str, dict[str, Any]] = {}
    order_index: dict[str, int] = {}
    for idx, task in enumerate(tasks):
        tid = task["id"]
        by_id[tid] = task
        order_index[tid] = idx

    in_degree: dict[str, int] = {t["id"]: 0 for t in tasks}
    dependents: dict[str, list[str]] = {t["id"]: [] for t in tasks}

    for task in tasks:
        tid = task["id"]
        for dep in task.get("deps") or []:
            if dep == tid:
                raise ValidationError(f"Task '{tid}' cannot depend on itself.")
            if dep not in by_id:
                raise ValidationError(f"Task '{tid}' depends on unknown task '{dep}'.")
            in_degree[tid] += 1
            dependents[dep].append(tid)

    queue: deque[str] = deque(
        sorted((tid for tid, deg in in_degree.items() if deg == 0), key=lambda x: order_index[x])
    )
    sorted_tasks: list[dict[str, Any]] = []
    while queue:
        cur = queue.popleft()
        sorted_tasks.append(by_id[cur])
        for nxt in sorted(dependents[cur], key=lambda x: order_index[x]):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if len(sorted_tasks) != len(tasks):
        raise ValidationError("Cannot export 04-tasks.yaml to Orca: dependency cycle detected.")
    return sorted_tasks


def _is_dry_run_id(run_id: str | None) -> bool:
    return bool(run_id and run_id.startswith("run_dry_"))


def _orca_run_for_mode(state: dict[str, Any], live: bool) -> str | None:
    run_id = state.get("orca_run_id")
    if not run_id or live != _is_dry_run_id(run_id):
        return run_id
    return None if live else (state.get("orca_dry_run") or {}).get("orca_run_id")


def check_local_run(
    project_dir: Path, *, live: bool = True, run_id: str | None = None,
) -> str | None:
    """Validate local ownership without changing the state or contacting Orca."""
    project_dir = project_dir.resolve()
    state = load_state(project_dir)
    if state.get("project") != project_dir.name:
        raise StateError(f"Project identity in state.json does not match '{project_dir.name}'.")
    saved = _orca_run_for_mode(state, live)
    if run_id is not None and not saved:
        raise StateError("An expected run ID requires a saved project run. Use factory run first.")
    if run_id is not None and saved and run_id != saved:
        raise StateError(f"Project '{project_dir.name}' is bound to '{saved}', requested '{run_id}'.")
    selected = saved if run_id is None else run_id
    if selected is not None:
        if not isinstance(selected, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", selected):
            raise StateError("Invalid Orca run identifier.")
        if live == _is_dry_run_id(selected):
            raise StateError(f"Run '{selected}' belongs to a different Orca execution mode.")
    if not live:
        return selected  # Each simulation has its own orca-mock.json and ID sequence.
    binding = state.get("orca_run_binding")
    if binding is not None and (
        not isinstance(binding, dict)
        or binding.get("project") != project_dir.name
        or binding.get("run_id") != saved
    ):
        raise StateError(f"Stored Orca run binding conflicts with state.json in '{project_dir}'.")
    if selected:
        _check_other_projects(project_dir, selected)
    return selected


def _check_other_projects(project_dir: Path, selected: str) -> None:
    roots = {project_dir.parent, resolve_projects_dir().resolve()}
    for entry in os.getenv("FACTORY_RUN_ROOTS", "").split(os.pathsep):
        if entry.strip():
            roots.add(Path(entry.strip()).expanduser().resolve())
    for root in roots:
        for sibling in root.glob("*/.sdd/state.json"):
            other_dir = sibling.parent.parent
            if other_dir.samefile(project_dir):
                continue
            if load_state(other_dir).get("orca_run_id") == selected:
                raise StateError(f"Orca run '{selected}' is already bound to '{other_dir}'.")


def _record_run_id(record: dict[str, Any]) -> str | None:
    return record.get("runId") or record.get("run_id") or record.get("id")


def check_orca_run(
    project_dir: Path, *, live: bool = True, run_id: str | None = None,
    client: OrcaClientProtocol | None = None,
) -> str | None:
    """Read-only check for resume, binding and live side effects."""
    selected, _ = _verified_run(project_dir, live=live, run_id=run_id, client=client)
    return selected


def _verified_run(
    project_dir: Path, *, live: bool, run_id: str | None, client: OrcaClientProtocol | None,
) -> tuple[str | None, str | None]:
    """Return the ID and key from the same verified Orca response."""
    project_dir = project_dir.resolve()
    selected = check_local_run(project_dir, live=live, run_id=run_id)
    if not live:
        return selected, None
    transport = client if client is not None else OrcaClient(project_dir=project_dir)
    active = os.environ.get("ORCA_RUN_ID")
    if os.environ.get("ORCA_TERMINAL_HANDLE") and isinstance(transport, OrcaClient):
        current = _record_run_id(transport.run_current())
        if current and active and current != active:
            raise StateError("Orca terminal and ORCA_RUN_ID identify different runs.")
        active = current or active
    if active and active != selected:
        raise StateError(
            f"Active Orca run '{active}' does not match project '{project_dir.name}' "
            f"(run={selected or 'unbound'}). Check the project and run before continuing."
        )
    if selected and isinstance(transport, OrcaClient):
        record = transport.run_show(selected)
        if _record_run_id(record) != selected:
            raise StateError(f"Orca did not confirm run '{selected}'.")
        objective = record.get("objective") or ""
        if not isinstance(objective, str) or objective.count("[Factory Farm project=") > 1:
            raise StateError(f"Orca run '{selected}' has an ambiguous objective.")
        marker = re.search(r"\[Factory Farm project=([^\]]+)\](?:\s+key=(\S*))?", objective)
        if not marker and "[Factory Farm project=" in objective:
            raise StateError(f"Orca run '{selected}' has an incomplete project marker.")
        if marker and marker[1] != project_dir.name:
            raise StateError(f"Orca run '{selected}' belongs to project '{marker[1]}'.")
        remote_key = marker[2] if marker else None
        if remote_key is not None and not re.fullmatch("[a-f0-9]+", remote_key):
            raise StateError(f"Orca run '{selected}' has an invalid binding key.")
        key = (load_state(project_dir).get("orca_run_binding") or {}).get("key")
        if key is not None and remote_key != key:
            raise StateError(f"Orca run '{selected}' does not match this project's binding key.")
        return selected, remote_key
    return selected, None


def ensure_orca_run(
    project_dir: Path, *, live: bool = False, run_id: str | None = None,
    client: OrcaClientProtocol | None = None,
) -> str:
    """Create or resume a single run, including before a plan exists."""
    project_dir = project_dir.resolve()
    load_state(project_dir)  # Reject missing projects before touching the projects directory.
    # Serialize concurrent starts of this product. Orca issues a unique ID per run.
    lock = project_path(project_dir, ".factory/tmp/run-binding.sqlite")
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(lock, timeout=15)) as db:
            db.execute("BEGIN IMMEDIATE")
            return _bind_run(project_dir, live=live, run_id=run_id, client=client)
    except (sqlite3.Error, OSError) as exc:
        raise StateError(f"Cannot bind Orca run for '{project_dir}': {exc}") from exc


def _bind_run(
    project_dir: Path, *, live: bool, run_id: str | None, client: OrcaClientProtocol | None,
) -> str:
    transport = client if client is not None else (OrcaClient(project_dir=project_dir) if live else DryRunOrcaClient(project_dir))
    selected, key = _verified_run(project_dir, live=live, run_id=run_id, client=transport)
    state = load_state(project_dir)
    execution, _ = _orca_working_state(state, live=live)
    binding = state.get("orca_run_binding")
    if selected and execution.get("orca_run_id"):
        if not live or (binding and (key is None or binding.get("key") == key)):
            return selected
    if selected is None:
        objective = f"{state.get('title') or project_dir.name} SDD Run"
        if live:
            key = uuid.uuid4().hex
            objective = f"[Factory Farm project={project_dir.name}] key={key} {objective}"
        selected = _record_run_id(transport.run_create(objective=objective))
        if not selected:
            raise OrcaError("Orca run-create did not return a run id.")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", selected) or live == _is_dry_run_id(selected):
            raise OrcaError("Orca returned an invalid run id or execution mode.")
        if live:
            _check_other_projects(project_dir, selected)
    elif not live and not execution.get("orca_run_id"):
        raise StateError("A simulation must be created in this project before it can be reused.")
    execution["orca_run_id"] = selected
    if live:
        binding = {"project": project_dir.name, "run_id": selected}
        if key is not None:
            binding["key"] = key
        state["orca_run_binding"] = binding
    save_state(project_dir, state)
    append_event(
        project_dir, action="orca_run_bound", role="coordinator",
        message=f"Bound {project_dir.name} to {'live' if live else 'dry-run'} run {selected}",
    )
    return selected


def _orca_working_state(
    state: dict[str, Any], *, live: bool
) -> tuple[dict[str, Any], bool]:
    """Keep live identities canonical and retain a separate simulation after promotion."""
    run_id = state.get("orca_run_id")
    if not run_id or live != _is_dry_run_id(run_id):
        return state, False
    if not live:
        shadow = state.setdefault("orca_dry_run", {})
        return shadow, True

    state["orca_dry_run"] = {
        "orca_run_id": run_id,
        "orca_task_map": state.get("orca_task_map", {}),
        "cards": state.get("cards", {}),
        "metrics": state.get("metrics", {}),
        "stage_vendors": state.pop("stage_vendors", {}),
        "degraded_vendors": state.pop("degraded_vendors", []),
    }
    if "orca_pending_task" in state:
        state["orca_dry_run"]["orca_pending_task"] = state.pop("orca_pending_task")
    state["orca_run_id"] = None
    state["orca_task_map"] = {}
    state["cards"] = deepcopy(state.get("cards", {}))
    dry_task_ids = set(state["orca_dry_run"]["orca_task_map"].values())
    for card in state["cards"].values():
        if card.get("orca_task_id") in dry_task_ids:
            card["orca_task_id"] = None
            card["orca_status"] = None
            for subtask in (card.get("subtasks") or {}).values():
                subtask["orca_task_id"] = None
        active = card.get("agent") or {}
        dispatch = active.get("dispatch") or ""
        if dispatch.startswith("disp_dry_"):
            card.update(
                agent=None, started_at=None, orca_status=None, retry_count=0,
                column="backlog" if card.get("deps") else "ready",
            )
            card["author_vendor"] = card.get("planned_author_vendor") or card.get("author_vendor")
        review = card.get("review_dispatch") or {}
        review_task_id = review.get("task_id") or ""
        if review_task_id.startswith("orca_t_"):
            card.update(review_dispatch=None, reviewer_vendor=None, review_round=0, verdict=None)
    state["metrics"] = {**state.get("metrics", {}), "workers_started": 0}
    for gate in (state.get("gates") or {}).values():
        gate_id = gate.get("orca_gate_id")
        if isinstance(gate_id, str) and gate_id.startswith("gate_dry_"):
            gate.update(
                status="pending", task_id=None, orca_gate_id=None,
                created_at=None, resolved_at=None,
            )
    return state, False


def _safe_task_name(task_id: str) -> str:
    return task_id.replace("/", "_").replace("\\", "_")


def _recover_created_task(
    client: OrcaClientProtocol, *, run_id: str | None, display_name: str, title: str,
) -> str | None:
    if run_id is None:
        return None
    matches = [
        task for task in client.task_list(run_id=run_id)
        if task.get("displayName") == display_name or task.get("title") == title
    ]
    if len(matches) > 1:
        raise StateError(f"Several Orca tasks match '{display_name}' in run '{run_id}'.")
    if matches:
        task_id = matches[0].get("id") or matches[0].get("taskId")
        if not task_id:
            raise OrcaError(f"Orca task-list did not return an ID for '{display_name}'.")
        return task_id
    return None


def _dispatch_pool(
    state: dict[str, Any], live: bool, client: OrcaClientProtocol | None, probe: bool | None,
) -> tuple[tuple[str, ...], dict[str, Any] | None, tuple[str, ...]]:
    """Use one verified account snapshot for the entire operation and all retries."""
    degraded = tuple(
        dict.fromkeys(
            v.strip().lower()
            for v in (state.get("degraded_vendors") or [])
            if isinstance(v, str) and v.strip()
        )
    )
    should_probe = (live and (client is None or isinstance(client, OrcaClient))) if probe is None else probe
    probe_result = probe_orca_vendors() if should_probe else None
    if probe_result is not None and not probe_result.get("probe_ok"):
        raise StateError(f"Cannot verify Orca accounts: {probe_result.get('error') or 'probe failed'}.")
    available = get_available_vendors(excluded=degraded, probe_result=probe_result)
    if not available:
        raise StateError("No available Orca vendors. Check account sign-in, quota and degraded_vendors.")
    return degraded, probe_result, available


def plan_to_orca(
    project_dir: Path,
    *,
    live: bool = False,
    run_id: str | None = None,
    client: OrcaClientProtocol | None = None,
    probe: bool | None = None,
) -> dict[str, Any]:
    """Create Orca Run and topological Task DAG (Epics -> Tasks -> Subtasks) from 04-tasks.yaml."""
    tasks_path = project_dir / ".sdd" / "04-tasks.yaml"
    if not tasks_path.is_file():
        raise ValidationError(f"Missing task plan file: {tasks_path}")

    plan = yaml.safe_load(tasks_path.read_text(encoding="utf-8"))
    if not isinstance(plan, dict) or not isinstance(plan.get("epics"), list):
        raise ValidationError("04-tasks.yaml must contain an 'epics' list")

    state = load_state(project_dir)
    execution, _ = _orca_working_state(state, live=live)
    degraded, probe_result, _ = _dispatch_pool(execution, live, client, probe)
    orca_client: OrcaClientProtocol = (
        client if client is not None else (OrcaClient(project_dir=project_dir) if live else DryRunOrcaClient(project_dir))
    )

    all_tasks: list[dict[str, Any]] = []
    task_to_epic: dict[str, str] = {}
    epics_list: list[dict[str, Any]] = []
    for epic in plan["epics"]:
        if not isinstance(epic, dict) or not epic.get("id"):
            continue
        epics_list.append(epic)
        for task in epic.get("tasks") or []:
            if isinstance(task, dict) and task.get("id"):
                all_tasks.append(task)
                task_to_epic[task["id"]] = epic["id"]

    topo_tasks = _topological_task_order(all_tasks)
    created_ids: list[str] = []
    run_id = ensure_orca_run(project_dir, live=live, run_id=run_id, client=orca_client)
    state = load_state(project_dir)
    execution, shadow = _orca_working_state(state, live=live)
    task_map: dict[str, str] = execution.setdefault("orca_task_map", {})
    cards: dict[str, dict[str, Any]] = execution.setdefault("cards", {})
    now = utc_now_iso()

    def render(role: str, item_id: str, vendor: str | None = None) -> Path:
        output_path = (
            project_dir.resolve() / ".sdd" / "specs" / "dry-run" / f"{_safe_task_name(item_id)}-{role}.md"
            if shadow else None
        )
        return render_worker_spec(
            project_dir,
            role=role,
            task_id=item_id,
            task_card=cards.get(item_id),
            vendor=vendor,
            output_path=output_path,
            probe=False,
            excluded=degraded,
            probe_result=probe_result,
        )

    def create(
        item_id: str, title: str, spec_path: Path, parent: str | None, deps: list[str] | None,
    ) -> None:
        orca_id = None
        if execution.get("orca_pending_task") == item_id:
            orca_id = _recover_created_task(
                orca_client, run_id=run_id, display_name=item_id, title=title,
            )
        if not orca_id:
            execution["orca_pending_task"] = item_id
            save_state(project_dir, state)
            res = orca_client.task_create(
                title=title, spec_file=spec_path, parent=parent, deps=deps,
                run_id=run_id, display_name=item_id,
            )
            orca_id = res.get("id") or res.get("taskId")
            if not orca_id:
                raise OrcaError(f"Orca task-create did not return an id for {item_id}: {res}")
            created_ids.append(item_id)
        task_map[item_id] = orca_id
        execution.pop("orca_pending_task", None)
        save_state(project_dir, state)

    # 1. Create Epics and initialize Epic cards.
    for epic in epics_list:
        eid = epic["id"]
        if eid not in task_map:
            create(eid, f"{eid}: {epic.get('title', eid)}", render("planner", eid), None, None)

        if eid not in cards:
            card = _default_card(eid, card_type="epic", title=epic.get("title", eid))
            card["column"] = "backlog"
            card["reqs"] = list(epic.get("reqs") or [])
            card["children"] = [
                t["id"] for t in (epic.get("tasks") or []) if isinstance(t, dict) and t.get("id")
            ]
            card["orca_status"] = "ready"
            card["updated_at"] = now
            cards[eid] = card
        cards[eid]["orca_task_id"] = task_map[eid]
        if not cards[eid].get("orca_status"):
            cards[eid]["orca_status"] = "ready"

    # Assign round-robin vendors from available pool, then create Tasks in topological order.
    rotation = get_developer_rotation(
        probe=False, excluded=degraded, probe_result=probe_result
    )
    if not rotation:
        raise ValidationError(
            "No available Orca vendors remain for task planning "
            f"(degraded={list(degraded)}). Check `orca account list` or edit factory/pipeline.yaml."
        )
    yaml_vendor_by_task: dict[str, str] = {}
    for idx, task in enumerate(all_tasks):
        tid = task["id"]
        existing_card = cards.get(tid) or {}
        preferred = (
            task.get("author_vendor")
            or existing_card.get("planned_author_vendor")
            or existing_card.get("author_vendor")
        )
        if isinstance(preferred, str) and preferred.strip():
            try:
                yaml_vendor_by_task[tid] = assert_vendor_available(
                    preferred,
                    probe=False,
                    excluded=degraded,
                    probe_result=probe_result,
                )
                continue
            except ValidationError:
                pass
        yaml_vendor_by_task[tid] = rotation[idx % len(rotation)]

    for task in topo_tasks:
        tid = task["id"]
        epic_id = task_to_epic[tid]
        parent_orca_id = task_map[epic_id]
        dep_ids = [str(d) for d in (task.get("deps") or [])]
        dep_orca_ids = [task_map[d] for d in dep_ids]
        assigned_vendor = yaml_vendor_by_task[tid]

        if tid not in task_map:
            create(
                tid, f"{tid}: {task.get('title', tid)}", render("developer", tid, assigned_vendor),
                parent_orca_id, dep_orca_ids or None,
            )

        subtasks_list = [
            s for s in (task.get("subtasks") or []) if isinstance(s, dict) and s.get("id")
        ]
        if tid not in cards:
            card = _default_card(tid, card_type="task", title=task.get("title", tid))
            card["parent"] = epic_id
            card["column"] = "backlog" if dep_ids else "ready"
            card["author_vendor"] = assigned_vendor
            card["reqs"] = list(task.get("reqs") or [])
            card["acs"] = list(task.get("acs") or [])
            card["size"] = task.get("size")
            card["deps"] = dep_ids
            card["owns"] = list(task.get("owns") or [])
            card["dod"] = list(task.get("dod") or [])
            card["orca_status"] = "pending" if dep_ids else "ready"
            card["children"] = [s["id"] for s in subtasks_list]
            card["subtasks"] = {
                s["id"]: {
                    "id": s["id"],
                    "title": s.get("title", s["id"]),
                    "status": "pending",
                    "orca_task_id": task_map.get(s["id"]),
                }
                for s in subtasks_list
            }
            card["updated_at"] = now
            cards[tid] = card
        cards[tid]["orca_task_id"] = task_map[tid]
        cards[tid]["planned_author_vendor"] = assigned_vendor
        if not cards[tid].get("orca_status"):
            cards[tid]["orca_status"] = "pending" if dep_ids else "ready"

    # 3. Create Subtasks under their parent Task.
    for task in topo_tasks:
        tid = task["id"]
        parent_task_orca_id = task_map[tid]
        assigned_vendor = cards[tid].get("author_vendor") or yaml_vendor_by_task[tid]
        for sub in task.get("subtasks") or []:
            if not isinstance(sub, dict) or not sub.get("id"):
                continue
            sid = sub["id"]
            if sid not in task_map:
                create(
                    sid, f"{sid}: {sub.get('title', sid)}", render("developer", sid, assigned_vendor),
                    parent_task_orca_id, None,
                )
            card_subtasks = cards[tid].setdefault("subtasks", {})
            subcard = card_subtasks.setdefault(
                sid, {"id": sid, "title": sub.get("title", sid), "status": "pending"}
            )
            subcard["orca_task_id"] = task_map[sid]

    save_state(project_dir, state)
    append_event(
        project_dir,
        action="plan_synced_to_orca",
        message=(
            f"Synced {len(epics_list)} epics and {len(topo_tasks)} tasks to Orca "
            f"(run={run_id}, created={len(created_ids)}, mode={'live' if live else 'dry-run'})"
        ),
        stage=state.get("current_stage"),
        role="coordinator",
        artifact="04-tasks.yaml",
    )
    return {
        "run_id": run_id,
        "created_count": len(created_ids),
        "created_ids": created_ids,
        "orca_task_map": dict(task_map),
    }


def _resolve_max_parallel_workers(max_parallel: int | None = None) -> int:
    """Resolve concurrency limit from override or factory/pipeline.yaml (default 4)."""
    if max_parallel is not None:
        if max_parallel < 1:
            raise StateError("max_parallel must be >= 1")
        return max_parallel
    cfg = load_pipeline_config()
    raw = cfg.get("max_parallel_workers")
    if raw is None and isinstance(cfg.get("concurrency"), dict):
        raw = cfg["concurrency"].get("max_parallel_workers")
    try:
        val = int(raw) if raw is not None else 4
    except (TypeError, ValueError):
        val = 4
    return max(1, val)


# Fallback USD charged per successful worker_start when Orca does not report cost.
# Override via pipeline.yaml: budget.default_worker_cost_usd or top-level default_worker_cost_usd.
DEFAULT_WORKER_COST_USD = 0.50


def _resolve_budget_thresholds() -> tuple[float, float]:
    """Return (budget_warn_usd, budget_limit_usd) from factory/pipeline.yaml."""
    cfg = load_pipeline_config()
    budget = cfg.get("budget") if isinstance(cfg.get("budget"), dict) else {}
    warn_raw = budget.get("budget_warn_usd", cfg.get("budget_warn_usd", 15.0))
    limit_raw = budget.get("budget_limit_usd", cfg.get("budget_limit_usd", 30.0))
    try:
        warn = float(warn_raw)
    except (TypeError, ValueError):
        warn = 15.0
    try:
        limit = float(limit_raw)
    except (TypeError, ValueError):
        limit = 30.0
    return warn, limit


def _resolve_default_worker_cost_usd() -> float:
    """Per-dispatch estimate when Orca receipt has no cost field (fail-closed accounting)."""
    cfg = load_pipeline_config()
    budget = cfg.get("budget") if isinstance(cfg.get("budget"), dict) else {}
    raw = budget.get("default_worker_cost_usd", cfg.get("default_worker_cost_usd"))
    if raw is None:
        return DEFAULT_WORKER_COST_USD
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_WORKER_COST_USD
    return max(0.0, val)


def _extract_dispatch_cost_usd(receipt: dict[str, Any]) -> float | None:
    """Prefer measured cost from an Orca worker-start receipt; None if absent/unparseable."""
    for key in (
        "costUsd",
        "estimatedCostUsd",
        "cost_usd",
        "estimated_cost_usd",
        "cost",
    ):
        if key not in receipt or receipt[key] is None:
            continue
        try:
            return float(receipt[key])
        except (TypeError, ValueError):
            continue
    return None


def _known_estimated_cost_usd(metrics: dict[str, Any]) -> float | None:
    """
    Return tracked cost when known.

    Distinguishes unknown vs zero: if cost_unknown is true and estimated_cost_usd
    was never set to a number, treat as unknown (None) and skip limit enforcement.
    A numeric estimated_cost_usd (including 0.0) is always treated as known.
    """
    if "estimated_cost_usd" not in metrics:
        if metrics.get("cost_unknown"):
            return None
        return 0.0
    raw = metrics.get("estimated_cost_usd")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _enforce_budget_before_dispatch(metrics: dict[str, Any]) -> None:
    """Refuse new dispatch when known estimated cost already meets/exceeds budget_limit_usd."""
    known = _known_estimated_cost_usd(metrics)
    if known is None:
        return
    _warn, limit = _resolve_budget_thresholds()
    if known >= limit:
        raise StateError(
            f"budget_limit_usd (${limit:.2f}) reached "
            f"(estimated_cost_usd=${known:.2f}). "
            "Refuse new dispatch until budget is raised or costs are reconciled."
        )


def _review_target_sha(project_dir: Path, card: dict[str, Any], task_id: str) -> str:
    branch = card.get("branch")
    sha = card.get("commit_sha")
    if branch:
        try:
            tip = subprocess.run(
                ["git", "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}"],
                cwd=project_dir, check=False, capture_output=True, encoding="utf-8",
            )
        except OSError as exc:
            raise StateError(f"Cannot read review branch '{branch}': {exc}") from exc
        if tip.returncode == 0 and tip.stdout.strip():
            sha = tip.stdout.strip()
        # Naming-only branches (dry-run without git) fall back to recorded commit_sha.
    if not isinstance(sha, str) or not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", sha):
        if branch:
            raise StateError(
                f"Cannot find review branch '{branch}' for '{task_id}' "
                f"and no full commit SHA is recorded."
            )
        raise StateError(f"Record a full commit SHA for '{task_id}' before starting review.")
    return sha.lower()


def _select_reviewer_vendor(
    author: str,
    *,
    task_id: str,
    agent: str | None,
    excluded: Iterable[str] = (),
    probe_result: dict[str, Any] | None = None,
) -> str:
    """Pick an available cross-vendor reviewer distinct from author."""
    norm_author = author.strip().lower()
    available = get_available_vendors(
        probe=False, excluded=excluded, probe_result=probe_result
    )
    cfg = load_pipeline_config()
    cfg_policy = cfg.get("review_policy") if isinstance(cfg.get("review_policy"), dict) else {}
    pool_lt = cfg_policy.get("allow_same_vendor_when_pool_lt", 2)
    try:
        threshold = int(pool_lt) if pool_lt is not None else 2
    except (TypeError, ValueError):
        threshold = 2
    same_vendor_ok = bool(available) and len(available) < threshold

    if agent:
        try:
            reviewer = assert_vendor_available(
                agent,
                what="reviewer vendor",
                probe=False,
                excluded=excluded,
                probe_result=probe_result,
            )
        except ValidationError as exc:
            raise StateError(str(exc)) from exc
        if reviewer == norm_author and not same_vendor_ok:
            raise StateError(
                f"Reviewer for '{task_id}' must be a supported vendor different from {author}."
            )
        return reviewer

    if norm_author in available:
        try:
            return pick_reviewer(
                norm_author,
                probe=False,
                excluded=excluded,
                probe_result=probe_result,
            )
        except ValidationError as exc:
            raise StateError(str(exc)) from exc

    distinct = [v for v in available if v != norm_author]
    if not distinct:
        if same_vendor_ok and norm_author in available:
            return norm_author
        if same_vendor_ok and available:
            return available[0]
        raise StateError(
            f"No available cross-vendor reviewer for '{task_id}' different from '{author}' "
            f"(available={list(available)}, excluded={sorted(set(excluded))})."
        )
    return distinct[0]


def _write_review_spec(
    project_dir: Path,
    *,
    task_id: str,
    card: dict[str, Any],
    round_no: int,
    author: str,
    reviewer: str,
    sha: str,
    spec_path: Path,
    excluded: Iterable[str] = (),
    probe_result: dict[str, Any] | None = None,
) -> Path:
    """Render and pin the immutable review spec for a specific commit and reviewer."""
    render_worker_spec(
        project_dir,
        role="reviewer",
        task_id=task_id,
        task_card=card,
        vendor=reviewer,
        output_path=spec_path,
        probe=False,
        excluded=excluded,
        probe_result=probe_result,
    )
    body = spec_path.read_text(encoding="utf-8").replace("**OWN FILES:**", "**DIFF SCOPE:**")
    branch_line = f"- **Branch:** {card['branch']}\n" if card.get("branch") else ""
    atomic_write_text(
        spec_path,
        body + (
            f"\n## Assigned review\n\n"
            f"- **Round:** {round_no}\n"
            f"- **Author vendor:** {author}\n"
            f"- **Reviewer vendor:** {reviewer}\n"
            f"{branch_line}"
            f"- **Commit:** {sha}\n"
            f"- **OWN FILES:** .sdd/reviews/{task_id}-r{round_no}.md\n"
            f"- Review this commit and record its full SHA in the report's **Commit** field.\n"
        ),
    )
    return spec_path


def _review_dispatch_target(
    project_dir: Path,
    task_id: str,
    card: dict[str, Any],
    *,
    agent: str | None,
    retry_of: str | None,
    run_id: str | None,
    parent: str | None,
    client: OrcaClientProtocol,
    state: dict[str, Any],
    shadow: bool,
    excluded: Iterable[str] = (),
    probe_result: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], Path]:
    """Create or reuse an Orca task whose immutable spec identifies the revision under review."""
    author = card.get("author_vendor")
    if not author:
        raise StateError(f"No author vendor is recorded for '{task_id}'.")
    reviewer = _select_reviewer_vendor(
        author,
        task_id=task_id,
        agent=agent,
        excluded=excluded,
        probe_result=probe_result,
    )
    sha = _review_target_sha(project_dir, card, task_id)
    previous = card.get("review_dispatch") or {}
    requested_round = int(card.get("review_round") or 0)
    if retry_of:
        if (
            previous.get("dispatch_id") != retry_of
            or previous.get("sha") != sha
            or previous.get("author_vendor") != author
        ):
            raise StateError(f"Review retry for '{task_id}' must match the previous dispatch and revision.")
        # A replacement needs its own immutable assignment and report path.
        round_no = previous["round"] + int(previous.get("reviewer_vendor") != reviewer)
    elif previous:
        prior_round = previous["round"]
        if (
            not previous.get("dispatch_id") and previous.get("sha") == sha
            and previous.get("author_vendor") == author
            and previous.get("reviewer_vendor") == reviewer
            and requested_round <= prior_round
        ):
            round_no = prior_round
        else:
            if (
                card.get("orca_status") == "dispatched" and card.get("column") == "review"
                and not card.get("verdict") and (card.get("agent") or {}).get("role") == "reviewer"
            ):
                raise StateError(f"A reviewer for '{task_id}' is already dispatched.")
            round_no = max(requested_round, prior_round + 1)
    else:
        round_no = max(1, requested_round + bool(card.get("verdict")))

    specs_dir = project_dir.resolve() / ".sdd" / "specs"
    if shadow:
        specs_dir /= "dry-run"
    title = f"{task_id}: Code review round {round_no}"
    display_id = f"{task_id}-review-r{round_no}"
    spec_path = specs_dir / f"{_safe_task_name(display_id)}.md"
    same_assignment = (
        previous.get("round") == round_no
        and previous.get("sha") == sha
        and previous.get("author_vendor") == author
        and previous.get("reviewer_vendor") == reviewer
    )
    if same_assignment and previous.get("task_id"):
        return previous, spec_path

    _write_review_spec(
        project_dir,
        task_id=task_id,
        card=card,
        round_no=round_no,
        author=author,
        reviewer=reviewer,
        sha=sha,
        spec_path=spec_path,
        excluded=excluded,
        probe_result=probe_result,
    )
    review = {
        "sha": sha, "round": round_no, "author_vendor": author, "reviewer_vendor": reviewer,
        "task_id": None, "dispatch_id": None,
    }
    if same_assignment:
        review["task_id"] = _recover_created_task(
            client, run_id=run_id, display_name=display_id, title=title,
        )
    card["review_dispatch"] = review
    card["commit_sha"] = sha
    card["verdict"] = None
    save_state(project_dir, state)
    if not review["task_id"]:
        receipt = client.task_create(
            title=title, spec_file=spec_path, parent=parent, run_id=run_id, display_name=display_id,
        )
        review["task_id"] = receipt.get("id") or receipt.get("taskId")
        if not review["task_id"]:
            raise OrcaError(f"Orca task-create did not return an ID for review '{display_id}'.")
    save_state(project_dir, state)
    return review, spec_path


def dispatch_task(
    project_dir: Path,
    task_id: str | None = None,
    *,
    agent: str | None = None,
    role: str = "developer",
    worktree: str | None = None,
    live: bool = False,
    run_id: str | None = None,
    max_parallel: int | None = None,
    retry_of: str | None = None,
    client: OrcaClientProtocol | None = None,
    probe: bool | None = None,
) -> dict[str, Any]:
    """Render worker spec, enforce concurrency limit, dispatch worker via Orca, and update state.

    Developers attach to the product worktree created by Factory. Reviewers use ``path:<product root>``.
    """
    role = role.strip().lower()
    if task_id is None and (
        role in {"developer", "reviewer", "coordinator"}
        or role not in load_pipeline_config().get("agents", {})
    ):
        raise StateError("Specify --task for a task worker or --role for a configured stage worker.")
    state = load_state(project_dir)
    if live and _is_dry_run_id(state.get("orca_run_id")):
        raise StateError("Run 'plan-to-orca --live' before dispatching a simulated plan to live Orca.")
    if live and not state.get("orca_run_id") and not run_id:
        raise StateError("Run 'factory run <project> --live' before live dispatch.")
    if live or run_id is not None:
        run_id = ensure_orca_run(project_dir, live=live, run_id=run_id, client=client)
        state = load_state(project_dir)
    else:
        run_id = check_local_run(project_dir, live=False)
    execution, shadow = _orca_working_state(state, live=live)
    cards = execution.setdefault("cards", {})
    card = cards.get(task_id) if task_id is not None else {}
    if card is None:
        raise StateError(
            f"Task card '{task_id}' not found in state.json. Run `plan-to-orca` or `card add` first."
        )

    degraded, probe_result, available = _dispatch_pool(execution, live, client, probe)
    # A CLI hint or a previously planned author cannot make an unavailable account eligible.
    if agent:
        agent = agent.strip().lower()
        if agent not in available:
            agent = None
    stage_vendors = execution.get("stage_vendors", {})

    orca_client: OrcaClientProtocol = (
        client if client is not None else (OrcaClient(project_dir=project_dir) if live else DryRunOrcaClient(project_dir))
    )
    limit = _resolve_max_parallel_workers(max_parallel)
    if live and run_id:
        active_dispatches = {
            worker.get("dispatchId") or worker.get("id")
            for worker in orca_client.worker_list(run_id=run_id)
            if str(worker.get("terminalState", "")).lower() in {"active", "running"}
        }
        active_count = len(active_dispatches - {retry_of, None})
        prior_dispatch_id = (card.get("agent") or {}).get("dispatch")
        if prior_dispatch_id and prior_dispatch_id not in active_dispatches:
            card["orca_status"] = None
    else:
        active_count = sum(
            1
            for cid, c in cards.items()
            if isinstance(c, dict)
            and not (retry_of and cid == task_id)
            and c.get("column") in {"in_progress", "review"}
            and c.get("orca_status") == "dispatched"
        )
    if active_count >= limit:
        raise StateError(
            f"max_parallel_workers limit ({limit}) reached ({active_count} active). "
            f"Settle an active worker before dispatching '{task_id}'."
        )

    metrics = execution.setdefault(
        "metrics",
        {"workers_started": 0, "estimated_cost_usd": 0.0, "cost_unknown": False},
    )
    _enforce_budget_before_dispatch(metrics)

    task_map = execution.get("orca_task_map", {})
    if role != "developer":
        product = project_dir.resolve()
        if worktree not in (None, "current") and (
            not worktree.startswith("path:") or Path(worktree[5:]).resolve() != product
        ):
            raise StateError(f"Use the existing workspace at '{product}' for {role}.")
        worktree = f"path:{product.as_posix()}"
    elif worktree is None:
        worktree = "new-child"
    title = f"{task_id}: {card.get('title', task_id)}" if task_id else f"{role}: {project_dir.name}"
    label = task_id or role
    review = None
    output_path: Path | None = None
    if role == "reviewer":
        review, spec_path = _review_dispatch_target(
            project_dir,
            task_id,
            card,
            agent=agent,
            retry_of=retry_of,
            run_id=run_id,
            parent=task_map.get(card.get("parent")),
            client=orca_client,
            state=state,
            shadow=shadow,
            excluded=degraded,
            probe_result=probe_result,
        )
        vendor = review["reviewer_vendor"]
        orca_task_id = review["task_id"]
        title = f"{task_id}: Code review round {review['round']}"
    else:
        explicit_agent = isinstance(agent, str) and bool(agent.strip())
        preferred = (
            agent.strip().lower()
            if explicit_agent
            else (card.get("author_vendor") if role == "developer" else None)
        )
        if isinstance(preferred, str):
            preferred = preferred.strip().lower()
        # Explicit --agent wins; otherwise prefer non-independent roles only.
        if preferred and preferred in available and (
            explicit_agent or role not in ROLE_MUST_DIFFER_FROM
        ):
            vendor = preferred
        else:
            try:
                vendor = resolve_role_agent(
                    role, excluded=degraded, probe_result=probe_result, stage_vendors=stage_vendors,
                )
            except ValidationError as exc:
                raise StateError(str(exc)) from exc
        # Mapped DAG tasks contain the developer spec. An unrelated role must start with its own.
        orca_task_id = (card.get("orca_task_id") or task_map.get(task_id)) if role == "developer" else None
        output_path = (
            project_dir.resolve() / ".sdd" / "specs" / "dry-run" / f"{_safe_task_name(task_id or 'stage')}-{role}.md"
            if shadow else None
        )
        if role == "developer":
            # Legacy new-child means Factory provisions the worktree once. Orca must
            # attach to it explicitly, even when retrying an older dispatch.
            branch, basename = task_worktree_identity(state.get("project") or project_dir.name, task_id)
            expected = task_worktree_path(project_dir, basename, card)
            if worktree != "new-child" and (
                not worktree.startswith("path:") or Path(worktree[5:]).resolve() != expected
            ):
                raise StateError(f"Developer dispatch requires the product worktree at '{expected}'.")
            if shadow:
                card["branch"] = branch
                card["worktree_path"] = expected.as_posix()
            else:
                wt_info = ensure_task_worktree(project_dir, task_id, allow_record_only=not live)
                card["branch"] = wt_info["branch"]
                card["worktree_path"] = wt_info["worktree_path"]
            worktree = f"path:{card['worktree_path'] or expected.as_posix()}"
        spec_path = render_worker_spec(
            project_dir,
            role=role,
            task_id=task_id,
            task_card=card,
            vendor=vendor,
            output_path=output_path,
            probe=False,
            excluded=degraded,
            probe_result=probe_result,
        )

    tried_vendors: list[str] = []
    attempt_errors: list[str] = []
    receipt: dict[str, Any]
    while True:
        tried_vendors.append(vendor)
        try:
            receipt = orca_client.worker_start(
                task_id=orca_task_id,
                spec_file=spec_path if not orca_task_id else None,
                agent=vendor,
                worktree=worktree,
                name=None,
                task_title=title,
                run_id=run_id,
                retry_of=retry_of,
            )
            break
        except OrcaError as exc:
            attempt_errors.append(f"{vendor}: {exc}")
            degraded_state = execution.setdefault("degraded_vendors", [])
            if vendor not in degraded_state:
                degraded_state.append(vendor)
            degraded = tuple(dict.fromkeys([*degraded, vendor]))
            excluded_now = tuple(dict.fromkeys([*degraded, *tried_vendors]))

            next_vendor: str | None = None
            if role == "reviewer":
                assert review is not None
                author_vendor = str(review["author_vendor"]).strip().lower()
                remaining = get_available_vendors(
                    probe=False, excluded=excluded_now, probe_result=probe_result
                )
                distinct_candidates = [v for v in remaining if v != author_vendor]
                if distinct_candidates:
                    if author_vendor in remaining and len(remaining) >= 2:
                        try:
                            next_vendor = pick_reviewer(
                                author_vendor,
                                probe=False,
                                excluded=excluded_now,
                                probe_result=probe_result,
                            )
                        except ValidationError:
                            next_vendor = distinct_candidates[0]
                    else:
                        next_vendor = distinct_candidates[0]
            elif role == "developer":
                rot = get_developer_rotation(
                    probe=False, excluded=excluded_now, probe_result=probe_result
                )
                next_vendor = rot[0] if rot else None
            else:
                try:
                    next_vendor = resolve_role_agent(
                        role,
                        probe=False,
                        excluded=excluded_now,
                        stage_vendors=stage_vendors,
                        probe_result=probe_result,
                    )
                except ValidationError:
                    next_vendor = None

            save_state(project_dir, state)
            if not next_vendor:
                append_event(
                    project_dir,
                    action="vendor_fallback",
                    message=(
                        f"Vendor '{vendor}' failed to start for {label} ({role}): {exc}. "
                        f"No fallback vendors remaining (attempted: {', '.join(tried_vendors)})."
                    ),
                    stage=state.get("current_stage"),
                    card_id=task_id,
                    role=role,
                    vendor=vendor,
                )
                raise OrcaError(
                    f"All attempted vendors failed for '{label}' ({role}): "
                    + "; ".join(attempt_errors)
                ) from exc

            append_event(
                project_dir,
                action="vendor_fallback",
                message=(
                    f"Vendor '{vendor}' failed to start for {label} ({role}): {exc}. "
                    f"Falling back to '{next_vendor}'."
                ),
                stage=state.get("current_stage"),
                card_id=task_id,
                role=role,
                vendor=next_vendor,
            )
            vendor = next_vendor
            if role == "reviewer":
                assert review is not None
                review["reviewer_vendor"] = vendor
                card["reviewer_vendor"] = vendor
                card["review_dispatch"] = review
                _write_review_spec(
                    project_dir,
                    task_id=task_id,
                    card=card,
                    round_no=review["round"],
                    author=review["author_vendor"],
                    reviewer=vendor,
                    sha=review["sha"],
                    spec_path=spec_path,
                    excluded=excluded_now,
                    probe_result=probe_result,
                )
            else:
                if role == "developer":
                    if card.get("author_vendor") != vendor:
                        card.update(reviewer_vendor=None, verdict=None)
                    card["author_vendor"] = vendor
                spec_path = render_worker_spec(
                    project_dir,
                    role=role,
                    task_id=task_id,
                    task_card=card,
                    vendor=vendor,
                    output_path=output_path,
                    probe=False,
                    excluded=excluded_now,
                    probe_result=probe_result,
                )
            save_state(project_dir, state)

    dispatch_id = receipt.get("dispatchId") or receipt.get("id")
    if not dispatch_id:
        raise OrcaError(f"Orca worker-start did not return a dispatch ID for '{task_id}'.")
    now = utc_now_iso()
    card["column"] = "review" if role == "reviewer" else "in_progress"
    if role == "developer":
        if card.get("author_vendor") != vendor:
            card.update(reviewer_vendor=None, verdict=None)
        card["author_vendor"] = vendor
    if review is not None:
        review["dispatch_id"] = dispatch_id
        card["reviewer_vendor"] = vendor
        card["review_round"] = review["round"]
        card["verdict"] = None
    if task_id is None:
        execution.setdefault("stage_vendors", {})[role] = vendor
    card["agent"] = {"role": role, "vendor": vendor, "dispatch": dispatch_id}
    if not card.get("started_at"):
        card["started_at"] = now
    card["updated_at"] = now
    card["orca_status"] = "dispatched"
    if retry_of:
        card["retry_count"] = int(card.get("retry_count") or 0) + 1

    metrics["workers_started"] = int(metrics.get("workers_started", 0)) + 1
    prior_cost = _known_estimated_cost_usd(metrics)
    measured = _extract_dispatch_cost_usd(receipt)
    if measured is not None:
        add_cost = measured
        metrics["cost_unknown"] = False
    else:
        # Fail-closed: charge a small default so missing Orca cost still accumulates.
        add_cost = _resolve_default_worker_cost_usd()
        # Sticky: stay unknown until at least one measured Orca cost is observed.
        if metrics.get("cost_unknown") is not False:
            metrics["cost_unknown"] = True
    new_cost = (0.0 if prior_cost is None else prior_cost) + add_cost
    metrics["estimated_cost_usd"] = new_cost

    warn_usd, limit_usd = _resolve_budget_thresholds()
    budget_warning: str | None = None
    if new_cost >= warn_usd:
        budget_warning = (
            f"budget_warn_usd (${warn_usd:.2f}) reached "
            f"(estimated_cost_usd=${new_cost:.2f}, limit=${limit_usd:.2f})"
        )

    save_state(project_dir, state)
    action = "worker_retried" if retry_of else "worker_dispatched"
    event_msg = (
        f"Retried {role} ({vendor}) for {label} (dispatch={dispatch_id}, retry_of={retry_of})"
        if retry_of
        else f"Dispatched {role} ({vendor}) for {label} (dispatch={dispatch_id})"
    )
    if budget_warning:
        event_msg = f"{event_msg}; WARNING: {budget_warning}"
    append_event(
        project_dir,
        action=action,
        message=event_msg,
        stage=state.get("current_stage"),
        card_id=task_id,
        role=role,
        vendor=vendor,
        artifact=spec_path.resolve().relative_to(project_dir.resolve() / ".sdd").as_posix(),
    )
    result: dict[str, Any] = {
        "task_id": task_id,
        "orca_task_id": orca_task_id,
        "dispatch_id": dispatch_id,
        "vendor": vendor,
        "spec_file": str(spec_path),
        "retry_of": retry_of,
        "retry_count": int(card.get("retry_count") or 0),
        "estimated_cost_usd": new_cost,
        "dispatch_cost_usd": add_cost,
    }
    if budget_warning:
        result["budget_warning"] = budget_warning
    return result


def require_live_run(project_dir: Path, client: OrcaClientProtocol) -> str:
    selected = check_orca_run(project_dir, client=client)
    if not selected:
        raise StateError("No live run bound. Run 'factory run <project> --live' first.")
    return selected


def _message_artifact(
    project_dir: Path, kind: str, body: str | None, body_file: Path | str | None = None,
) -> str:
    """Keep a product-local handoff, reusing existing SDD documents when possible."""
    root = project_dir.resolve() / ".sdd"
    if body_file is not None:
        source = Path(body_file).resolve()
        if source.is_relative_to(root):
            return source.relative_to(root).as_posix()
        body = source.read_text(encoding="utf-8")
    relative = f"messages/{kind}-{uuid.uuid4().hex}.md"
    atomic_write_text(project_path(project_dir, f".sdd/{relative}"), body or "")
    return relative


def orca_send(
    project_dir: Path,
    *,
    to: str,
    body: str | None = None,
    body_file: Path | str | None = None,
    subject: str | None = None,
    msg_type: str = "status",
    task_id: str | None = None,
    dispatch_id: str | None = None,
    card_id: str | None = None,
    live: bool = False,
    client: OrcaClientProtocol | None = None,
) -> dict[str, Any]:
    """Send an Orca message via OrcaClient or DryRunOrcaClient and log to events.jsonl."""
    state = load_state(project_dir)
    orca_client: OrcaClientProtocol = (
        client if client is not None else (OrcaClient(project_dir=project_dir) if live else DryRunOrcaClient(project_dir))
    )
    receipt = orca_client.send_message(
        to=to,
        subject=subject,
        body=body,
        body_file=body_file,
        msg_type=msg_type,
        task_id=task_id,
        dispatch_id=dispatch_id,
        run_id=require_live_run(project_dir, orca_client) if live else _orca_run_for_mode(state, False),
    )
    append_event(
        project_dir,
        action="orca_sent",
        artifact=_message_artifact(project_dir, "send", body, body_file),
        message=f"Sent Orca {msg_type} message to '{to}' (subject={subject or '-'})",
        stage=state.get("current_stage"),
        card_id=card_id or task_id,
        role="coordinator",
    )
    return receipt


def orca_ask(
    project_dir: Path,
    *,
    question: str,
    to: str | None = None,
    options: list[str] | None = None,
    card_id: str | None = None,
    live: bool = False,
    client: OrcaClientProtocol | None = None,
) -> dict[str, Any]:
    """Ask a question via OrcaClient or DryRunOrcaClient and log to events.jsonl."""
    state = load_state(project_dir)
    orca_client: OrcaClientProtocol = (
        client if client is not None else (OrcaClient(project_dir=project_dir) if live else DryRunOrcaClient(project_dir))
    )
    receipt = orca_client.ask_question(
        question,
        to=to,
        run_id=require_live_run(project_dir, orca_client) if live else _orca_run_for_mode(state, False),
        options=options,
    )
    append_event(
        project_dir,
        action="orca_asked",
        artifact=_message_artifact(project_dir, "ask", question),
        message=f"Asked Orca question: {question[:120]}",
        stage=state.get("current_stage"),
        card_id=card_id,
        role="coordinator",
    )
    return receipt


def orca_reply(
    project_dir: Path,
    *,
    message_id: str,
    body: str | None = None,
    body_file: Path | str | None = None,
    card_id: str | None = None,
    live: bool = False,
    client: OrcaClientProtocol | None = None,
) -> dict[str, Any]:
    """Reply to an Orca message via OrcaClient or DryRunOrcaClient and log to events.jsonl."""
    state = load_state(project_dir)
    orca_client: OrcaClientProtocol = (
        client if client is not None else (OrcaClient(project_dir=project_dir) if live else DryRunOrcaClient(project_dir))
    )
    receipt = orca_client.reply_message(
        message_id,
        body=body,
        body_file=body_file,
        run_id=require_live_run(project_dir, orca_client) if live else _orca_run_for_mode(state, False),
    )
    append_event(
        project_dir,
        action="orca_replied",
        artifact=_message_artifact(project_dir, "reply", body, body_file),
        message=f"Replied to Orca message '{message_id}'",
        stage=state.get("current_stage"),
        card_id=card_id,
        role="coordinator",
    )
    return receipt


def orca_worker_read(
    project_dir: Path,
    *,
    dispatch_id: str,
    source: str = "auto",
    cursor: str | None = None,
    limit: int | None = None,
    card_id: str | None = None,
    live: bool = False,
    client: OrcaClientProtocol | None = None,
) -> dict[str, Any]:
    """Read worker transcript/output via OrcaClient or DryRunOrcaClient and log to events.jsonl."""
    state = load_state(project_dir)
    orca_client: OrcaClientProtocol = (
        client if client is not None else (OrcaClient(project_dir=project_dir) if live else DryRunOrcaClient(project_dir))
    )
    if live:
        require_live_run(project_dir, orca_client)
    receipt = orca_client.worker_read(
        dispatch_id,
        source=source,
        cursor=cursor,
        limit=limit,
    )
    append_event(
        project_dir,
        action="orca_worker_read",
        message=f"Read Orca worker output for '{dispatch_id}' (source={source})",
        stage=state.get("current_stage"),
        card_id=card_id,
        role="coordinator",
    )
    return receipt
