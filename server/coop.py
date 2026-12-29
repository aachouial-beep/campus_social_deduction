"""Temporary local-only stub for CoopCoordinator to smoke-test main_server.py."""

from __future__ import annotations


class CoopCoordinator:
    """Minimal stub matching the interface expected by network_handler & main_server."""

    def __init__(self, logic, timeout: float = 15.0) -> None:
        self.logic = logic
        self.timeout = timeout

    def join(self, pid: int, task_id: str, now: float) -> list:
        """Handle a player joining a co-op task (no-op stub)."""
        return []

    def cancel(self, pid: int) -> list:
        """Cancel any pending co-op task for ``pid`` (no-op stub)."""
        return []

    def update(self, now: float) -> list:
        """Advance co-op task timers (no-op stub)."""
        return []
