"""Unit tests for ghost chat mute and strict USE_ABILITY payload validation."""

from __future__ import annotations

from server.game_state import GameState
from server.logic_interface import GameStateLogic
from server.map_loader import SpawnPoint, WorldMap, ZoneData
from shared import protocol as p
from shared.constants import Role


def _setup_logic(n: int = 4) -> tuple[GameState, GameStateLogic]:
    wm = WorldMap(zones_dir=None)
    wm.zones["entrance_hall"] = ZoneData(
        zone_id="entrance_hall",
        width=400.0,
        height=400.0,
        tile_width=24,
        tile_height=24,
        spawns={"spawn_main": SpawnPoint(name="spawn_main", x=100.0, y=100.0)},
    )
    gs = GameState(world_map=wm)
    for pid in range(1, n + 1):
        gs.add_player(pid, f"P{pid}")
    gs.start_game()
    return gs, GameStateLogic(gs)


def test_ghost_chat_is_muted_from_living_players() -> None:
    gs, logic = _setup_logic(5)
    # Turn players 2 and 3 into ghosts; players 1, 4, 5 stay alive.
    gs.players[2].is_alive = False
    gs.players[2].is_ghost = True
    gs.players[3].is_alive = False
    gs.players[3].is_ghost = True

    out = logic.handle_action(2, p.make(p.CHAT_MSG, text="spooky message"))
    recipients = {target for target, _ in out}
    assert recipients == {2, 3}
    assert None not in recipients
    assert 1 not in recipients
    assert 4 not in recipients
    assert 5 not in recipients

    # Living player chat still broadcasts to everyone (target=None).
    living_out = logic.handle_action(1, p.make(p.CHAT_MSG, text="hello living"))
    assert living_out == [(None, p.make(p.CHAT_MSG, sender=1, text="hello living"))]


def test_use_ability_rejects_malformed_payloads_safely() -> None:
    gs, logic = _setup_logic(7)
    photo_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.PHOTOGRAPHER)
    gossip_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.GOSSIP)
    gs.players[3].is_alive = False
    gs.players[3].is_ghost = True

    # Invalid flash vectors (non-numeric, bool, NaN, inf)
    for bad_dx, bad_dy in [
        ("bad", 0.0),
        (True, 0.0),
        (0.0, False),
        (float("nan"), 1.0),
        (float("inf"), 0.0),
        (None, 0.0),
    ]:
        assert logic.handle_action(photo_id, p.make(p.USE_ABILITY, ability="flash", dx=bad_dx, dy=bad_dy)) == []

    # Invalid fake_alert kinds
    for bad_kind in (123, [], None, "   "):
        assert logic.handle_action(gossip_id, p.make(p.USE_ABILITY, ability="fake_alert", kind=bad_kind)) == []

    # Invalid ghost_teleport zone_ids
    for bad_zone in (123, [], None, "   ", "nonexistent_zone"):
        assert logic.handle_action(3, p.make(p.USE_ABILITY, ability="ghost_teleport", zone_id=bad_zone)) == []

    # Missing / non-string ability name
    assert logic.handle_action(1, {"type": p.USE_ABILITY}) == []
    assert logic.handle_action(1, {"type": p.USE_ABILITY, "ability": 42}) == []


def test_sabotage_repair_enforces_proximity_and_blocks_ghosts() -> None:
    gs, _ = _setup_logic(5)
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    crew_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.STANDARD_ORGANIZER)
    ghost_id = next(pid for pid in gs.players if pid not in (sab_id, crew_id))
    gs.players[ghost_id].is_alive = False
    gs.players[ghost_id].is_ghost = True

    assert gs.trigger_sabotage(sab_id, "blackout", zone_id="entrance_hall", x=100.0, y=100.0) is True

    # Ghost cannot repair even when standing directly on the sabotage point.
    gs.players[ghost_id].zone_id = "entrance_hall"
    gs.players[ghost_id].x, gs.players[ghost_id].y = 100.0, 100.0
    assert gs.repair_sabotage(ghost_id) is False

    # Living player too far away cannot repair.
    gs.players[crew_id].zone_id = "entrance_hall"
    gs.players[crew_id].x, gs.players[crew_id].y = 350.0, 350.0
    assert gs.repair_sabotage(crew_id) is False

    # Living player within REPORT_RANGE in same zone succeeds.
    gs.players[crew_id].x, gs.players[crew_id].y = 120.0, 100.0
    assert gs.repair_sabotage(crew_id) is True
    assert gs.active_sabotage is None


def test_delta_encoding_returns_only_changed_entities() -> None:
    gs, _ = _setup_logic(4)

    # First call with no previous snapshot returns full state.
    first_delta = gs.get_delta_for_player(2, None)
    assert first_delta["full"] is True
    assert len(first_delta["players"]) == 4

    snap1 = gs.get_snapshot_for_player(2)

    # No changes -> delta omits players, phase, zone_id, etc.
    empty_delta = gs.get_delta_for_player(2, snap1)
    assert empty_delta["full"] is False
    assert "players" not in empty_delta
    assert "removed_player_ids" not in empty_delta

    # Move only player 3 -> only player 3 appears in delta["players"].
    gs.players[3].x += 12.0
    move_delta = gs.get_delta_for_player(2, snap1)
    assert [pl["id"] for pl in move_delta["players"]] == [3]

    # Kill player 4 -> player 4 becomes a hidden ghost and appears in removed_player_ids.
    snap2 = gs.get_snapshot_for_player(2)
    assert gs.kill_player(1, 4) is not None
    kill_delta = gs.get_delta_for_player(2, snap2)
    assert 4 in kill_delta["removed_player_ids"]

