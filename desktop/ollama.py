"""Start a local Ollama for the desktop app when one isn't already running.

Only a loopback endpoint is ever auto-started. An Ollama the user was already
running is left alone; one this module started is stopped again on exit.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_CREATE_NO_WINDOW = 0x08000000


def responding(endpoint: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"{endpoint}/api/version", timeout=timeout) as reply:  # noqa: S310
            return bool(reply.status == 200)
    except (OSError, ValueError):
        return False


def find_executable() -> Path | None:
    found = shutil.which("ollama")
    if found:
        return Path(found)
    local = os.environ.get("LOCALAPPDATA")
    candidates = [Path(local) / "Programs" / "Ollama" / "ollama.exe"] if local else []
    candidates.append(
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Ollama" / "ollama.exe"
    )
    return next((path for path in candidates if path.is_file()), None)


class OllamaSupervisor:
    """Ensure Ollama is up; remember whether we started it."""

    def __init__(
        self,
        endpoint: str | None = None,
        *,
        wait_seconds: float = 20.0,
        probe: Callable[[str], bool] = responding,
        locate: Callable[[], Path | None] = find_executable,
        spawn: Callable[..., subprocess.Popen[bytes]] = subprocess.Popen,
    ) -> None:
        self.endpoint = (endpoint or DEFAULT_ENDPOINT).rstrip("/")
        self._wait = wait_seconds
        self._probe = probe
        self._locate = locate
        self._spawn = spawn
        self.process: subprocess.Popen[bytes] | None = None
        self.status = "not_checked"

    def ensure(self) -> str:
        """Return already_running, started, not_installed, remote, or failed_to_start."""
        if self._probe(self.endpoint):
            self.status = "already_running"
            return self.status
        parsed = urlsplit(self.endpoint)
        if parsed.hostname not in _LOOPBACK:
            self.status = "remote"  # never start anything for a non-local endpoint
            return self.status
        executable = self._locate()
        if executable is None:
            self.status = "not_installed"
            return self.status
        environment = dict(os.environ)
        if parsed.port:
            environment["OLLAMA_HOST"] = f"127.0.0.1:{parsed.port}"
        flags = _CREATE_NO_WINDOW if os.name == "nt" else 0
        self.process = self._spawn(
            [str(executable), "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=environment,
            creationflags=flags,
        )
        deadline = time.monotonic() + self._wait
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                break  # exited (e.g. port taken by something else)
            if self._probe(self.endpoint):
                self.status = "started"
                return self.status
            time.sleep(0.5)
        self.stop()
        self.status = "failed_to_start"
        return self.status

    def stop(self) -> None:
        """Stop only the Ollama this supervisor started (and its model runners)."""
        process, self.process = self.process, None
        if process is None or process.poll() is not None:
            return
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
                check=False,
            )
        else:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
