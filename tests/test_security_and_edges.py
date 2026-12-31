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

    assert gs.trigger_sabotage(sab_id, "blackout") is True

    # Ghost cannot repair even when standing directly on the sabotage point.
    gs.players[ghost_id].zone_id = "room6_storage"
    gs.players[ghost_id].x, gs.players[ghost_id].y = 195.0, 730.0
    assert gs.repair_sabotage(ghost_id) is False

    # Living player too far away cannot repair.
    gs.players[crew_id].zone_id = "room6_storage"
    gs.players[crew_id].x, gs.players[crew_id].y = 350.0, 350.0
    assert gs.repair_sabotage(crew_id) is False

    # Living player within REPORT_RANGE in same zone succeeds.
    gs.players[crew_id].x, gs.players[crew_id].y = 215.0, 730.0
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

    # Kill a crew player -> they become a hidden ghost and appear in removed_player_ids.
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    viewer_id = next(pid for pid in gs.players if pid != sab_id)
    victim_id = next(pid for pid in gs.players if pid not in (sab_id, viewer_id))
    snap2 = gs.get_snapshot_for_player(viewer_id)
    assert gs.kill_player(sab_id, victim_id) is not None
    kill_delta = gs.get_delta_for_player(viewer_id, snap2)
    assert victim_id in kill_delta["removed_player_ids"]


def test_role_assignment_randomizes_saboteur_across_runs() -> None:
    import random
    from server.map_loader import DEFAULT_ZONES_DIR

    wm = WorldMap(DEFAULT_ZONES_DIR)
    seen_sabs: set[int] = set()
    for seed in range(25):
        gs = GameState(world_map=wm)
        for pid in range(1, 6):
            gs.add_player(pid, f"P{pid}")
        gs.assign_roles(rng=random.Random(seed))
        sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
        seen_sabs.add(sab_id)

    assert len(seen_sabs) > 1, "Saboteur must not always be the same player"
    assert seen_sabs != {1}


def test_saboteur_count_setting_honored_and_validated() -> None:
    from server.map_loader import DEFAULT_ZONES_DIR
    from shared.constants import Faction

    wm = WorldMap(DEFAULT_ZONES_DIR)
    gs = GameState(world_map=wm)
    for pid in range(1, 7):
        gs.add_player(pid, f"P{pid}")

    # Invalid values ignored, out-of-range clamped to [1, 3].
    assert gs.set_saboteur_count(True) == 1  # type: ignore[arg-type]
    assert gs.set_saboteur_count(0) == 1
    assert gs.set_saboteur_count(99) == 3
    assert gs.set_saboteur_count(2) == 2

    gs.start_game()
    sabs = [pl for pl in gs.players.values() if pl.faction == Faction.SABOTEURS]
    assert len(sabs) == 2


def test_tmx_tasks_and_sabotages_visible_and_nonzero() -> None:
    import xml.etree.ElementTree as ET
    from server.map_loader import DEFAULT_ZONES_DIR

    total_tasks = 0
    for tmx in sorted(DEFAULT_ZONES_DIR.glob("*.tmx")):
        root = ET.parse(tmx).getroot()
        tasks_og = root.find("objectgroup[@name='tasks']")
        assert tasks_og is not None, f"{tmx.name} missing tasks layer"
        assert tasks_og.attrib.get("visible", "1") == "1", f"{tmx.name} tasks layer hidden"
        for obj in tasks_og.findall("object"):
            assert float(obj.attrib.get("width", "0")) > 0
            assert float(obj.attrib.get("height", "0")) > 0
            total_tasks += 1

        sabs_og = root.find("objectgroup[@name='sabotages']")
        if sabs_og is not None:
            assert sabs_og.attrib.get("visible", "1") == "1"
            for obj in sabs_og.findall("object"):
                assert float(obj.attrib.get("width", "0")) > 0
                assert float(obj.attrib.get("height", "0")) > 0

    assert total_tasks == 28


def test_only_host_can_start_game() -> None:
    from common.config import load_config
    from server.main_server import step_lobby
    from server.network_handler import Connection, Lobby

    class _DummyWS:
        pass

    lobby = Lobby("test_host_only", load_config())
    c1 = Connection(_DummyWS(), 1, "Host", "json")
    c2 = Connection(_DummyWS(), 2, "Guest", "json")
    lobby.clients = {1: c1, 2: c2}
    lobby.host = 1
    assert lobby.logic.add_player(1, "Host")
    assert lobby.logic.add_player(2, "Guest")

    # Non-host sends START_GAME -> ignored.
    c2.actions.append(p.make(p.START_GAME))
    step_lobby(lobby, 1.0 / 30.0, 1.0)
    assert str(lobby.logic.state.phase) == "lobby"

    # Host sends START_GAME -> starts match.
    c1.actions.append(p.make(p.START_GAME))
    step_lobby(lobby, 1.0 / 30.0, 1.1)
    assert str(lobby.logic.state.phase) == "playing"

