"""Orca CLI wrapper, deterministic DryRunOrcaClient, DAG export, and worker dispatch."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections import deque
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
from factory.cli.specs_and_reviews import render_worker_spec
from factory.cli.state import (
    _default_card,
    append_event,
    atomic_write_json,
    load_pipeline_config,
    load_state,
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
        agent: str = "claude",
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


def _write_temp_body_file(body: str) -> Path:
    """Write a message body to a temporary UTF-8 file so no multiline CLI args or heredocs are used."""
    fd, tmp_name = tempfile.mkstemp(prefix="orca-body-", suffix=".md")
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

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary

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

    def task_create(
        self,
        title: str,
        spec_file: Path | str,
        parent: str | None = None,
        deps: list[str] | None = None,
        run_id: str | None = None,
        display_name: str | None = None,
    ) -> dict[str, Any]:
        args = ["--spec-file", str(spec_file), "--task-title", title]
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
        agent: str = "claude",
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
            args.extend(["--spec-file", str(spec_file)])
        else:
            raise OrcaError("worker_start requires either task_id or spec_file")
        args.extend(["--agent", agent])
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
                args.extend(["--body-file", str(bf_path)])
            else:
                assert body is not None
                temp_file = _write_temp_body_file(body)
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
                args.extend(["--body-file", str(bf_path)])
            else:
                assert body is not None
                temp_file = _write_temp_body_file(body)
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
        agent: str = "claude",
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
        if task_id and task_id in data["tasks"]:
            data["tasks"][task_id]["status"] = "dispatched"
        record = {
            "id": disp_id,
            "dispatchId": disp_id,
            "taskId": task_id,
            "agent": agent,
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


def plan_to_orca(
    project_dir: Path,
    *,
    live: bool = False,
    client: OrcaClientProtocol | None = None,
) -> dict[str, Any]:
    """Create Orca Run and topological Task DAG (Epics -> Tasks -> Subtasks) from 04-tasks.yaml."""
    tasks_path = project_dir / ".sdd" / "04-tasks.yaml"
    if not tasks_path.is_file():
        raise ValidationError(f"Missing task plan file: {tasks_path}")

    plan = yaml.safe_load(tasks_path.read_text(encoding="utf-8"))
    if not isinstance(plan, dict) or not isinstance(plan.get("epics"), list):
        raise ValidationError("04-tasks.yaml must contain an 'epics' list")

    state = load_state(project_dir)
    orca_client: OrcaClientProtocol = (
        client if client is not None else (OrcaClient() if live else DryRunOrcaClient(project_dir))
    )

    if not state.get("orca_run_id"):
        run_obj = orca_client.run_create(
            objective=f"{state.get('title') or state['project']} SDD Run"
        )
        run_id = run_obj.get("id") or run_obj.get("runId")
        if not run_id:
            raise OrcaError(f"Orca run-create did not return a run id: {run_obj}")
        state["orca_run_id"] = run_id

    run_id = state["orca_run_id"]
    task_map: dict[str, str] = state.setdefault("orca_task_map", {})
    cards: dict[str, dict[str, Any]] = state.setdefault("cards", {})
    now = utc_now_iso()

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

    # 1. Create Epics and initialize Epic cards.
    for epic in epics_list:
        eid = epic["id"]
        if eid not in task_map:
            spec_path = render_worker_spec(project_dir, role="planner", task_id=eid)
            res = orca_client.task_create(
                title=f"{eid}: {epic.get('title', eid)}",
                spec_file=spec_path,
                parent=None,
                deps=None,
                run_id=run_id,
                display_name=eid,
            )
            orca_id = res.get("id") or res.get("taskId")
            if not orca_id:
                raise OrcaError(f"Orca task-create did not return an id for {eid}: {res}")
            task_map[eid] = orca_id
            created_ids.append(eid)

        if eid not in cards:
            card = _default_card(eid, card_type="epic", title=epic.get("title", eid))
            card["column"] = "backlog"
            card["reqs"] = list(epic.get("reqs") or [])
            card["children"] = [
                t["id"] for t in (epic.get("tasks") or []) if isinstance(t, dict) and t.get("id")
            ]
            card["orca_task_id"] = task_map[eid]
            card["orca_status"] = "ready"
            card["updated_at"] = now
            cards[eid] = card

    # Assign round-robin vendors in YAML task order, then create Tasks in topological order.
    yaml_vendor_by_task: dict[str, str] = {}
    for idx, task in enumerate(all_tasks):
        tid = task["id"]
        existing_card = cards.get(tid) or {}
        yaml_vendor_by_task[tid] = (
            task.get("author_vendor")
            or existing_card.get("author_vendor")
            or DEFAULT_VENDOR_ROTATION[idx % len(DEFAULT_VENDOR_ROTATION)]
        )

    for task in topo_tasks:
        tid = task["id"]
        epic_id = task_to_epic[tid]
        parent_orca_id = task_map[epic_id]
        dep_ids = [str(d) for d in (task.get("deps") or [])]
        dep_orca_ids = [task_map[d] for d in dep_ids]
        assigned_vendor = yaml_vendor_by_task[tid]

        if tid not in task_map:
            spec_path = render_worker_spec(
                project_dir, role="developer", task_id=tid, vendor=assigned_vendor
            )
            res = orca_client.task_create(
                title=f"{tid}: {task.get('title', tid)}",
                spec_file=spec_path,
                parent=parent_orca_id,
                deps=dep_orca_ids or None,
                run_id=run_id,
                display_name=tid,
            )
            orca_id = res.get("id") or res.get("taskId")
            if not orca_id:
                raise OrcaError(f"Orca task-create did not return an id for {tid}: {res}")
            task_map[tid] = orca_id
            created_ids.append(tid)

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
            card["orca_task_id"] = task_map[tid]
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
                spec_path = render_worker_spec(
                    project_dir, role="developer", task_id=sid, vendor=assigned_vendor
                )
                res = orca_client.task_create(
                    title=f"{sid}: {sub.get('title', sid)}",
                    spec_file=spec_path,
                    parent=parent_task_orca_id,
                    deps=None,
                    run_id=run_id,
                    display_name=sid,
                )
                orca_id = res.get("id") or res.get("taskId")
                if not orca_id:
                    raise OrcaError(f"Orca task-create did not return an id for {sid}: {res}")
                task_map[sid] = orca_id
                created_ids.append(sid)
            if sid in cards[tid]["subtasks"]:
                cards[tid]["subtasks"][sid]["orca_task_id"] = task_map[sid]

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


def dispatch_task(
    project_dir: Path,
    task_id: str,
    *,
    agent: str | None = None,
    role: str = "developer",
    worktree: str | None = "new-child",
    live: bool = False,
    max_parallel: int | None = None,
    retry_of: str | None = None,
    client: OrcaClientProtocol | None = None,
) -> dict[str, Any]:
    """Render worker spec, enforce concurrency limit, dispatch worker via Orca, and update state."""
    state = load_state(project_dir)
    cards = state.setdefault("cards", {})
    card = cards.get(task_id)
    if card is None:
        raise StateError(
            f"Task card '{task_id}' not found in state.json. Run `plan-to-orca` or `card add` first."
        )

    limit = _resolve_max_parallel_workers(max_parallel)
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

    vendor = agent or card.get("author_vendor") or "claude"
    if role == "reviewer" and not agent and card.get("reviewer_vendor"):
        vendor = card["reviewer_vendor"]

    spec_path = render_worker_spec(project_dir, role=role, task_id=task_id, vendor=vendor)
    orca_client: OrcaClientProtocol = (
        client if client is not None else (OrcaClient() if live else DryRunOrcaClient(project_dir))
    )
    orca_task_id = card.get("orca_task_id") or state.get("orca_task_map", {}).get(task_id)

    receipt = orca_client.worker_start(
        task_id=orca_task_id,
        spec_file=spec_path if not orca_task_id else None,
        agent=vendor,
        worktree=worktree,
        name=f"task-{task_id}",
        task_title=f"{task_id}: {card.get('title', task_id)}",
        run_id=state.get("orca_run_id"),
        retry_of=retry_of,
    )

    dispatch_id = receipt.get("dispatchId") or receipt.get("id")
    now = utc_now_iso()
    card["column"] = "review" if role == "reviewer" else "in_progress"
    if role == "developer" and not card.get("author_vendor"):
        card["author_vendor"] = vendor
    if role == "reviewer":
        card["reviewer_vendor"] = vendor
    card["agent"] = {"role": role, "vendor": vendor, "dispatch": dispatch_id}
    if not card.get("started_at"):
        card["started_at"] = now
    card["updated_at"] = now
    card["orca_status"] = "dispatched"
    if retry_of:
        card["retry_count"] = int(card.get("retry_count") or 0) + 1

    metrics = state.setdefault("metrics", {"estimated_cost_usd": 0.0, "workers_started": 0})
    metrics["workers_started"] = int(metrics.get("workers_started", 0)) + 1

    save_state(project_dir, state)
    action = "worker_retried" if retry_of else "worker_dispatched"
    event_msg = (
        f"Retried {role} ({vendor}) for {task_id} (dispatch={dispatch_id}, retry_of={retry_of})"
        if retry_of
        else f"Dispatched {role} ({vendor}) for {task_id} (dispatch={dispatch_id})"
    )
    append_event(
        project_dir,
        action=action,
        message=event_msg,
        stage=state.get("current_stage"),
        card_id=task_id,
        role=role,
        vendor=vendor,
        artifact=str(spec_path.relative_to(project_dir / ".sdd")).replace("\\", "/"),
    )
    return {
        "task_id": task_id,
        "dispatch_id": dispatch_id,
        "vendor": vendor,
        "spec_file": str(spec_path),
        "retry_of": retry_of,
        "retry_count": int(card.get("retry_count") or 0),
    }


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
        client if client is not None else (OrcaClient() if live else DryRunOrcaClient(project_dir))
    )
    receipt = orca_client.send_message(
        to=to,
        subject=subject,
        body=body,
        body_file=body_file,
        msg_type=msg_type,
        task_id=task_id,
        dispatch_id=dispatch_id,
        run_id=state.get("orca_run_id"),
    )
    append_event(
        project_dir,
        action="orca_sent",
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
        client if client is not None else (OrcaClient() if live else DryRunOrcaClient(project_dir))
    )
    receipt = orca_client.ask_question(
        question,
        to=to,
        run_id=state.get("orca_run_id"),
        options=options,
    )
    append_event(
        project_dir,
        action="orca_asked",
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
        client if client is not None else (OrcaClient() if live else DryRunOrcaClient(project_dir))
    )
    receipt = orca_client.reply_message(
        message_id,
        body=body,
        body_file=body_file,
        run_id=state.get("orca_run_id"),
    )
    append_event(
        project_dir,
        action="orca_replied",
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
        client if client is not None else (OrcaClient() if live else DryRunOrcaClient(project_dir))
    )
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
