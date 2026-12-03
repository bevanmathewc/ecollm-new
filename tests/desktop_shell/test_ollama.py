"""OllamaSupervisor with fakes: never starts a real process or touches the network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from desktop.ollama import OllamaSupervisor


class FakeProcess:
    def __init__(self, exits: bool = False) -> None:
        self.pid = 4242
        self._exits = exits
        self.terminated = False

    def poll(self) -> int | None:
        return 1 if (self._exits or self.terminated) else None

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        self.terminated = True
        return 0

    def kill(self) -> None:
        self.terminated = True


def _supervisor(
    *,
    up_after: int | None,
    exe: Path | None = Path("ollama.exe"),
    endpoint: str | None = None,
    exits: bool = False,
) -> tuple[OllamaSupervisor, list[Any]]:
    calls = {"n": 0}
    spawned: list[Any] = []

    def probe(_endpoint: str) -> bool:
        calls["n"] += 1
        return up_after is not None and calls["n"] > up_after

    def spawn(args: list[str], **kwargs: Any) -> Any:
        spawned.append((args, kwargs))
        return FakeProcess(exits=exits)

    supervisor = OllamaSupervisor(
        endpoint, wait_seconds=3, probe=probe, locate=lambda: exe, spawn=spawn
    )
    return supervisor, spawned


def test_already_running_is_left_alone() -> None:
    supervisor, spawned = _supervisor(up_after=0)
    assert supervisor.ensure() == "already_running"
    assert spawned == []
    supervisor.stop()  # nothing to stop
    assert supervisor.process is None


def test_starts_hidden_serve_and_waits_until_it_answers() -> None:
    supervisor, spawned = _supervisor(up_after=2)
    assert supervisor.ensure() == "started"
    args, kwargs = spawned[0]
    assert args[-1] == "serve"
    assert kwargs["stdout"] is not None and kwargs["stdin"] is not None
    assert kwargs["env"]["OLLAMA_HOST"] == "127.0.0.1:11434"


def test_not_installed_starts_nothing() -> None:
    supervisor, spawned = _supervisor(up_after=None, exe=None)
    assert supervisor.ensure() == "not_installed"
    assert spawned == []


def test_remote_endpoint_is_never_started() -> None:
    supervisor, spawned = _supervisor(up_after=None, endpoint="http://192.0.2.5:11434")
    assert supervisor.ensure() == "remote"
    assert spawned == []


def test_process_that_exits_is_reported_and_cleared() -> None:
    supervisor, _ = _supervisor(up_after=None, exits=True)
    assert supervisor.ensure() == "failed_to_start"
    assert supervisor.process is None
