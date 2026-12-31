"""Unit tests for authoritative GameState and logic_interface wiring."""

from __future__ import annotations

import pytest

from server.game_state import BodyState, GameState
from server.logic_interface import GameLogic, GameStateLogic, create_logic
from server.map_loader import (
    DEFAULT_ZONES_DIR,
    Portal,
    Rect,
    SpawnPoint,
    WorldMap,
    ZoneData,
)
from shared import protocol as p
from shared.constants import GamePhase, PLAYER_HITBOX_SIZE, PLAYER_SPEED, Role


def _build_two_zone_map() -> WorldMap:
    """Create a deterministic two-zone WorldMap for collision & portal tests."""
    wm = WorldMap(zones_dir=None)
    wm.zones["entrance_hall"] = ZoneData(
        zone_id="entrance_hall",
        width=400.0,
        height=400.0,
        tile_width=24,
        tile_height=24,
        collision_rects=[Rect(x=150.0, y=50.0, width=20.0, height=200.0)],
        spawns={"spawn_main": SpawnPoint(name="spawn_main", x=100.0, y=150.0)},
        portals=[
            Portal(
                rect=Rect(x=80.0, y=320.0, width=40.0, height=40.0),
                target_zone="library",
                target_spawn="from_entrance_hall",
                name="to_library",
            )
        ],
    )
    wm.zones["library"] = ZoneData(
        zone_id="library",
        width=400.0,
        height=400.0,
        tile_width=24,
        tile_height=24,
        collision_rects=[Rect(x=200.0, y=0.0, width=20.0, height=300.0)],
        spawns={"from_entrance_hall": SpawnPoint(name="from_entrance_hall", x=60.0, y=60.0)},
        portals=[
            Portal(
                rect=Rect(x=10.0, y=10.0, width=30.0, height=30.0),
                target_zone="entrance_hall",
                target_spawn="spawn_main",
                name="to_entrance_hall",
            )
        ],
    )
    return wm


# ---------------------------------------------------------------------------
# 1. Player Spawning & Lobby Tests
# ---------------------------------------------------------------------------


def test_add_player_spawns_in_valid_zone() -> None:
    gs = GameState(world_map=WorldMap(DEFAULT_ZONES_DIR))
    assert gs.phase == GamePhase.LOBBY
    assert gs.add_player(1, "Alice") is True

    pl = gs.players[1]
    assert pl.zone_id == "entrance_hall"
    assert pl.zone_id in gs.zones
    spawn = gs.zones["entrance_hall"].spawns["spawn_main"]
    assert (pl.x, pl.y) == (spawn.x, spawn.y)
    assert pl.is_alive is True
    assert pl.is_ghost is False

    # Duplicate ID rejected; joining after game start rejected.
    assert gs.add_player(1, "AliceDup") is False
    assert gs.add_player(2, "Bob") is True
    assert gs.start_game() is True
    assert gs.phase == GamePhase.PLAYING
    assert gs.add_player(3, "Charlie") is False


# ---------------------------------------------------------------------------
# 2. Collision & Portal Transition Tests
# ---------------------------------------------------------------------------


def test_move_player_collides_with_wall_and_transitions_portal() -> None:
    wm = _build_two_zone_map()
    gs = GameState(world_map=wm)
    gs.add_player(1, "Alice")

    # Move right toward the wall at x=150.0.
    half_w = PLAYER_HITBOX_SIZE[0] * 0.5
    for _ in range(10):
        gs.move_player(1, 1.0, 0.0, 0.1)

    pl = gs.players[1]
    assert pl.zone_id == "entrance_hall"
    assert pl.x == pytest.approx(150.0 - half_w)

    # Move down into the portal at y=[320, 360], x=[80, 120] (first step back left to x=100).
    gs.move_player(1, -1.0, 0.0, (pl.x - 100.0) / PLAYER_SPEED)
    for _ in range(15):
        gs.move_player(1, 0.0, 1.0, 0.1)
        if pl.zone_id == "library":
            break

    assert pl.zone_id == "library"
    assert (pl.x, pl.y) == (60.0, 60.0)


# ---------------------------------------------------------------------------
# 3. Kill, Persistent BodyState & Ghost Wall-Passing Tests
# ---------------------------------------------------------------------------


def test_kill_creates_persistent_body_and_ghost_passes_walls() -> None:
    wm = _build_two_zone_map()
    gs = GameState(world_map=wm)
    gs.add_player(1, "Saboteur")
    gs.add_player(2, "Victim")
    gs.add_player(3, "Witness")
    gs.add_player(4, "Witness2")
    gs.start_game()

    # One player is randomly assigned Role.SABOTEUR in start_game().
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    victim_id = next(pid for pid in gs.players if pid != sab_id)
    witness_id = next(pid for pid in gs.players if pid not in (sab_id, victim_id))
    assert gs.players[sab_id].role == Role.SABOTEUR
    assert gs.players[victim_id].role == Role.STANDARD_ORGANIZER

    body = gs.kill_player(sab_id, victim_id)
    assert isinstance(body, BodyState)
    assert body.player_id == victim_id
    assert body.zone_id == "entrance_hall"
    assert len(gs.bodies) == 1

    victim = gs.players[victim_id]
    assert victim.is_alive is False
    assert victim.is_ghost is True

    # Witness sees body in entrance_hall, does NOT see ghost, does NOT see Saboteur role.
    snap_witness = gs.get_snapshot_for_player(witness_id)
    assert len(snap_witness["bodies"]) == 1
    assert snap_witness["bodies"][0]["player_id"] == victim_id
    visible_ids = {entry["id"] for entry in snap_witness["players"]}
    assert victim_id not in visible_ids
    assert sab_id in visible_ids
    sab_entry = next(e for e in snap_witness["players"] if e["id"] == sab_id)
    assert sab_entry["role"] is None

    # Witness moves into library -> body is hidden from library snapshot, but persists in entrance_hall.
    for _ in range(15):
        gs.move_player(witness_id, 0.0, 1.0, 0.1)
        if gs.players[witness_id].zone_id == "library":
            break
    assert gs.players[witness_id].zone_id == "library"
    assert gs.get_snapshot_for_player(witness_id)["bodies"] == []
    assert len(gs.bodies) == 1

    # Witness returns to entrance_hall via portal at (10..40, 10..40) -> body is still there.
    gs.move_player(witness_id, -1.0, -1.0, 0.3)
    assert gs.players[witness_id].zone_id == "entrance_hall"
    snap_return = gs.get_snapshot_for_player(witness_id)
    assert len(snap_return["bodies"]) == 1
    assert snap_return["bodies"][0]["player_id"] == victim_id

    # Victim (ghost) can pass straight through the exterior wall at x=[150, 170].
    for _ in range(10):
        gs.move_player(victim_id, 1.0, 0.0, 0.1)
    assert victim.x > 170.0


# ---------------------------------------------------------------------------
# 4. logic_interface Integration Tests
# ---------------------------------------------------------------------------


def test_create_logic_wires_to_game_state() -> None:
    logic = create_logic()
    assert isinstance(logic, GameLogic)
    assert isinstance(logic, GameStateLogic)

    assert logic.add_player(1, "Host") is True
    assert logic.add_player(2, "Guest") is True
    assert logic.add_player(3, "CrewA") is True
    assert logic.add_player(4, "CrewB") is True
    assert logic.can_cooperate(1, "task_a") is True

    events = logic.start_game(1)
    assert events == [(None, p.make(p.GAME_STARTED))]

    chat_out = logic.handle_action(1, p.make(p.CHAT_MSG, text="  hello campus  "))
    assert chat_out == [(None, p.make(p.CHAT_MSG, sender=1, text="hello campus"))]

    sab_id = next(pid for pid, pl in logic.state.players.items() if pl.role == Role.SABOTEUR)
    kill_out = logic.handle_action(sab_id, p.make(p.KILL_ATTEMPT))
    assert len(kill_out) == 1
    assert kill_out[0][1]["name"] == "PLAYER_KILLED"
    killed_pid = kill_out[0][1]["target"]
    assert logic.can_cooperate(killed_pid, "task_a") is False

    state = logic.get_state_for_player(1)
    assert state["phase"] == GamePhase.PLAYING
    assert state["you"] == 1
