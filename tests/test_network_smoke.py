"""End-to-end WebSocket smoke test between server/main_server.py and ClientNetwork.

Run against a live server on 127.0.0.1:8765:
    .\\venv\\Scripts\\python.exe -m tests.test_network_smoke

Or run via pytest (spins up an ephemeral in-process server on port 0):
    .\\venv\\Scripts\\python.exe -m pytest tests/test_network_smoke.py -v
"""

from __future__ import annotations

import asyncio
import threading
import time

from client.client_network import ClientNetwork
from common.config import load_config
from server.logic_interface import apply_movement
from server.main_server import tick_loop
from server.network_handler import NetworkServer
from shared import protocol as p


def _poll_until(
    clients: list[ClientNetwork],
    predicate,
    timeout: float = 5.0,
) -> dict[str, list[dict]]:
    """Poll all clients until ``predicate(collected)`` is True or timeout."""
    collected: dict[str, list[dict]] = {c.name: [] for c in clients}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for client in clients:
            collected[client.name].extend(client.poll())
        if predicate(collected):
            return collected
        time.sleep(0.02)
    raise TimeoutError(f"Timed out after {timeout}s; collected={collected}")


def run_smoke_test(
    host: str = "127.0.0.1",
    port: int = 8765,
    verbose: bool = True,
) -> None:
    """Connect Alice and Bob via ClientNetwork and verify full protocol flow."""
    lobby_name = f"smoke_{int(time.time() * 1000) % 100000}"
    alice = ClientNetwork(
        host, port, "Alice", lobby=lobby_name, apply_move=apply_movement
    )
    bob = ClientNetwork(
        host, port, "Bob", lobby=lobby_name, apply_move=apply_movement
    )

    def log_step(msg: str) -> None:
        if verbose:
            print(f"[PASS] {msg}")

    try:
        # 1 & 2. Connect Alice first (guaranteed lobby host), then Bob.
        alice.start()
        _poll_until([alice], lambda _: alice.player_id is not None)
        bob.start()
        _poll_until([bob], lambda _: bob.player_id is not None)
        assert alice.player_id is not None and bob.player_id is not None
        assert alice.player_id != bob.player_id
        log_step(
            f"1-2. Handshake complete: Alice={alice.player_id}, Bob={bob.player_id}"
        )

        # Wait for initial STATE_UPDATE so Predictor.pos is initialized.
        init_msgs = _poll_until(
            [alice, bob],
            lambda msgs: (
                any(m["type"] == p.STATE_UPDATE for m in msgs["Alice"])
                and any(m["type"] == p.STATE_UPDATE for m in msgs["Bob"])
            ),
        )
        first_state = next(
            m for m in init_msgs["Alice"] if m["type"] == p.STATE_UPDATE
        )
        alice_start_x = next(
            pl["x"] for pl in first_state["players"] if pl["id"] == alice.player_id
        )

        # 3. Host (Alice) sends START_GAME -> both receive GAME_STARTED.
        alice.send(p.make(p.START_GAME))
        _poll_until(
            [alice, bob],
            lambda msgs: (
                any(m["type"] == p.GAME_STARTED for m in msgs["Alice"])
                and any(m["type"] == p.GAME_STARTED for m in msgs["Bob"])
            ),
        )
        log_step("3. START_GAME -> both clients received GAME_STARTED")

        # 4. Alice sends MOVE commands -> both receive updated STATE_UPDATE.
        for _ in range(10):
            alice.move(1.0 / 30.0, 1.0, 0.0)
            time.sleep(1.0 / 30.0)

        def _alice_moved(msgs: dict[str, list[dict]]) -> bool:
            for name in ("Alice", "Bob"):
                states = [m for m in msgs[name] if m["type"] == p.STATE_UPDATE]
                if not states:
                    return False
                latest = states[-1]
                alice_entry = next(
                    (pl for pl in latest["players"] if pl["id"] == alice.player_id),
                    None,
                )
                if alice_entry is None or alice_entry["x"] <= alice_start_x:
                    return False
            return True

        _poll_until([alice, bob], _alice_moved)
        log_step("4. MOVE -> Alice & Bob received updated STATE_UPDATE positions")

        # 5. Alice sends CHAT_MSG -> Bob receives it.
        alice.send(p.make(p.CHAT_MSG, text="Hello Campus Fest!"))
        _poll_until(
            [alice, bob],
            lambda msgs: any(
                m["type"] == p.CHAT_MSG
                and m.get("sender") == alice.player_id
                and m.get("text") == "Hello Campus Fest!"
                for m in msgs["Bob"]
            ),
        )
        log_step("5. CHAT_MSG -> Bob received Alice's chat message")

    finally:
        # 6. Clean disconnect.
        alice.stop()
        bob.stop()
        log_step("6. Disconnected Alice & Bob cleanly")


def test_end_to_end_websocket_smoke() -> None:
    """Spin up an ephemeral NetworkServer + tick_loop and run the smoke test."""
    cfg = load_config()
    cfg["port"] = 0

    ready = threading.Event()
    port_holder: dict[str, int] = {}
    stop_holder: dict[str, object] = {}

    async def _serve() -> None:
        server = NetworkServer(cfg)
        await server.start()
        port_holder["port"] = server.port
        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()
        stop_holder["loop"] = loop
        stop_holder["stop_event"] = stop_event
        ready.set()

        tick_task = asyncio.create_task(tick_loop(server, cfg["tick_rate"]))
        try:
            await stop_event.wait()
        finally:
            tick_task.cancel()
            await asyncio.gather(tick_task, return_exceptions=True)
            await server.stop()

    thread = threading.Thread(target=lambda: asyncio.run(_serve()), daemon=True)
    thread.start()
    assert ready.wait(timeout=5.0), "Server failed to start"

    try:
        run_smoke_test("127.0.0.1", port_holder["port"], verbose=False)
    finally:
        loop = stop_holder["loop"]
        stop_event = stop_holder["stop_event"]
        loop.call_soon_threadsafe(stop_event.set)
        thread.join(timeout=5.0)


if __name__ == "__main__":
    run_smoke_test("127.0.0.1", 8765, verbose=True)
