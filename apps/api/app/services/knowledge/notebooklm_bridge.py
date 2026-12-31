from __future__ import annotations

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import Any

from app.schemas.knowledge import NotebookLmStatus

logger = logging.getLogger(__name__)


class NotebookLmUnavailableError(RuntimeError):
    """Raised when `nlm` CLI is missing, unauthenticated, or fails to execute."""


def _state_file(kb_dir: Path) -> Path:
    return kb_dir / "notebooklm_state.json"


def load_nlm_state(kb_dir: Path) -> dict[str, Any]:
    path = _state_file(kb_dir)
    if not path.exists():
        return {"notebook_id": None, "synced_sources": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"notebook_id": None, "synced_sources": {}}


def save_nlm_state(kb_dir: Path, state: dict[str, Any]) -> None:
    kb_dir.mkdir(parents=True, exist_ok=True)
    _state_file(kb_dir).write_text(json.dumps(state, indent=2), encoding="utf-8")


async def _run_nlm(args: list[str], timeout: float = 45.0) -> tuple[int, str, str]:
    nlm_bin = shutil.which("nlm")
    if not nlm_bin:
        raise NotebookLmUnavailableError(
            "NotebookLM CLI (`nlm`) not installed. Install with "
            "`uv tool install notebooklm-mcp-cli` and authenticate via `nlm login`."
        )
    proc = await asyncio.create_subprocess_exec(
        nlm_bin,
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError as exc:
        proc.kill()
        raise NotebookLmUnavailableError(
            f"NotebookLM CLI timed out on `nlm {' '.join(args[:2])}`"
        ) from exc

    return (
        proc.returncode or 0,
        out_b.decode("utf-8", errors="replace").strip(),
        err_b.decode("utf-8", errors="replace").strip(),
    )


async def get_notebooklm_status(kb_dir: Path) -> NotebookLmStatus:
    state = load_nlm_state(kb_dir)
    synced = state.get("synced_sources") or {}
    nlm_bin = shutil.which("nlm")
    if not nlm_bin:
        return NotebookLmStatus(
            cli_installed=False,
            cli_path="",
            authenticated=False,
            notebook_id=state.get("notebook_id"),
            synced_source_count=len(synced),
            note="Install `uv tool install notebooklm-mcp-cli` then run `nlm login` to enable direct NotebookLM Bridge.",
        )

    try:
        code, stdout, stderr = await _run_nlm(["login", "--check"], timeout=8.0)
        authenticated = code == 0
        note = (
            "NotebookLM session authenticated and ready."
            if authenticated
            else f"Session not authenticated — run `nlm login` in terminal. ({stderr or stdout})"
        )
    except NotebookLmUnavailableError as exc:
        authenticated = False
        note = str(exc)

    return NotebookLmStatus(
        cli_installed=True,
        cli_path=nlm_bin,
        authenticated=authenticated,
        notebook_id=state.get("notebook_id"),
        synced_source_count=len(synced),
        note=note,
    )


def _extract_id_from_cli_json(stdout: str, keys: tuple[str, ...]) -> str | None:
    try:
        data = json.loads(stdout)
        if isinstance(data, dict):
            for k in keys:
                if data.get(k):
                    return str(data[k])
            nested = data.get("data") or data.get("notebook") or data.get("source")
            if isinstance(nested, dict):
                for k in keys:
                    if nested.get(k):
                        return str(nested[k])
    except ValueError:
        pass
    return None


async def ensure_notebook_and_source(
    kb_dir: Path,
    project_title: str,
    citekey: str,
    source_file: Path,
) -> tuple[str, str]:
    """Ensure a project NotebookLM notebook exists and upload this single paper once."""
    state = load_nlm_state(kb_dir)
    notebook_id: str | None = state.get("notebook_id")
    synced: dict[str, str] = state.get("synced_sources") or {}

    if not notebook_id:
        code, out, err = await _run_nlm(
            ["notebook", "create", f"Research: {project_title[:70]}", "--json"],
            timeout=30.0,
        )
        if code != 0:
            raise NotebookLmUnavailableError(f"Failed to create NotebookLM notebook: {err or out}")
        notebook_id = _extract_id_from_cli_json(out, ("notebook_id", "id"))
        if not notebook_id:
            raise NotebookLmUnavailableError(
                f"Could not parse notebook_id from nlm output: {out[:200]}"
            )
        state["notebook_id"] = notebook_id
        save_nlm_state(kb_dir, state)

    source_id = synced.get(citekey)
    if not source_id:
        code, out, err = await _run_nlm(
            ["source", "add", notebook_id, "--file", str(source_file), "--json"],
            timeout=60.0,
        )
        if code != 0:
            raise NotebookLmUnavailableError(
                f"Failed to upload source [{citekey}] to NotebookLM: {err or out}"
            )
        source_id = _extract_id_from_cli_json(out, ("source_id", "id"))
        if not source_id:
            raise NotebookLmUnavailableError(
                f"Could not parse source_id for [{citekey}]: {out[:200]}"
            )
        synced[citekey] = source_id
        state["synced_sources"] = synced
        save_nlm_state(kb_dir, state)

    return notebook_id, source_id


async def query_notebooklm_isolated(
    notebook_id: str,
    source_id: str | None,
    prompt: str,
) -> str:
    """Query NotebookLM locked to a single source_id (or whole notebook if source_id is None)."""
    args = ["notebook", "query", notebook_id, prompt, "--json"]
    if source_id:
        args.extend(["--source-ids", source_id])
    code, out, err = await _run_nlm(args, timeout=90.0)
    if code != 0:
        raise NotebookLmUnavailableError(f"NotebookLM query failed: {err or out}")

    try:
        parsed = json.loads(out)
        if isinstance(parsed, dict):
            for key in ("answer", "response", "text", "content"):
                if parsed.get(key):
                    return str(parsed[key])
    except ValueError:
        pass
    return out
