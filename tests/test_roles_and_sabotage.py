"""Unit tests for the 6 balanced roles, abilities, sabotage, and anti-wallhack."""

from __future__ import annotations

from server.game_state import GameState
from server.map_loader import SpawnPoint, WorldMap, ZoneData
from shared.constants import (
    CRITICAL_SABOTAGE_DURATION,
    GamePhase,
    PHOTOGRAPHER_FLASH_COOLDOWN,
    Role,
)


def _build_simple_world() -> WorldMap:
    wm = WorldMap(zones_dir=None)
    wm.zones["entrance_hall"] = ZoneData(
        zone_id="entrance_hall",
        width=600.0,
        height=600.0,
        tile_width=24,
        tile_height=24,
        spawns={"spawn_main": SpawnPoint(name="spawn_main", x=100.0, y=100.0)},
    )
    return wm


def _start_with_players(n: int) -> GameState:
    gs = GameState(world_map=_build_simple_world())
    for pid in range(1, n + 1):
        gs.add_player(pid, f"P{pid}")
    gs.start_game()
    return gs


# ---------------------------------------------------------------------------
# 1. Role Assignment Tests
# ---------------------------------------------------------------------------


def test_assign_roles_excludes_inspecteur_under_6_and_includes_at_6() -> None:
    gs5 = _start_with_players(5)
    roles5 = {pl.role for pl in gs5.players.values()}
    assert Role.DEANS_INSPECTOR not in roles5
    assert "inspecteur" not in {str(r) for r in roles5}

    gs6 = _start_with_players(6)
    roles6 = {pl.role for pl in gs6.players.values()}
    assert Role.DEANS_INSPECTOR in roles6
    assert "inspecteur" in {str(r) for r in roles6}

    gs7 = _start_with_players(7)
    roles7 = {pl.role for pl in gs7.players.values()}
    assert {
        Role.SABOTEUR,
        Role.GOSSIP,
        Role.DEANS_INSPECTOR,
        Role.CLUB_PRESIDENT,
        Role.PHOTOGRAPHER,
        Role.STANDARD_ORGANIZER,
    }.issubset(roles7)


# ---------------------------------------------------------------------------
# 2. Club President Vote Weight & Inspector Neutral Win Tests
# ---------------------------------------------------------------------------


def test_president_club_vote_weight_is_two() -> None:
    gs = _start_with_players(5)
    pres_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.CLUB_PRESIDENT
    )
    other_ids = [pid for pid in gs.players if pid != pres_id]
    target_a, target_b, voter_c, voter_d = other_ids

    assert gs.call_emergency_meeting(pres_id) is True

    # President votes for target_a (weight 2) vs two voters for target_b (1 + 1 = 2) -> tie!
    gs.cast_vote(pres_id, target_a)
    gs.cast_vote(voter_c, target_b)
    gs.cast_vote(voter_d, target_b)
    gs.cast_vote(target_a, "skip")
    gs.cast_vote(target_b, "skip")

    res_tie = gs.resolve_votes()
    assert res_tie["votes"][target_a] == 2
    assert res_tie["votes"][target_b] == 2
    assert res_tie["ejected_id"] is None

    # Second meeting: President votes for target_a (weight 2) vs 1 vote each elsewhere -> target_a ejected!
    assert gs.call_emergency_meeting(voter_c) is True
    gs.cast_vote(pres_id, target_a)
    gs.cast_vote(voter_c, target_b)
    gs.cast_vote(voter_d, voter_c)
    gs.cast_vote(target_a, "skip")
    gs.cast_vote(target_b, voter_d)

    res_win = gs.resolve_votes()
    assert res_win["ejected_id"] == target_a
    assert gs.players[target_a].is_alive is False


def test_inspecteur_wins_on_normal_ejection_but_not_first_free_emergency() -> None:
    # Case A: Ejected during the very first free emergency meeting -> blocked.
    gs1 = _start_with_players(6)
    insp_id = next(
        pid for pid, pl in gs1.players.items() if pl.role == Role.DEANS_INSPECTOR
    )
    assert gs1.call_emergency_meeting(1) is True
    for pid in gs1.players:
        gs1.cast_vote(pid, insp_id if pid != insp_id else "skip")
    res1 = gs1.resolve_votes()
    assert res1["ejected_id"] == insp_id
    assert gs1.players[insp_id].is_alive is False
    assert gs1.phase == GamePhase.PLAYING
    assert gs1.winner is None

    # Case B: Ejected in a subsequent meeting (or body report) -> immediate neutral win!
    gs2 = _start_with_players(6)
    insp_id2 = next(
        pid for pid, pl in gs2.players.items() if pl.role == Role.DEANS_INSPECTOR
    )
    # First emergency meeting skips.
    assert gs2.call_emergency_meeting(1) is True
    for pid in gs2.players:
        gs2.cast_vote(pid, "skip")
    gs2.resolve_votes()
    assert gs2.phase == GamePhase.PLAYING

    # Second meeting ejects inspecteur -> inspecteur wins immediately.
    assert gs2.call_emergency_meeting(2) is True
    for pid in gs2.players:
        gs2.cast_vote(pid, insp_id2 if pid != insp_id2 else "skip")
    res2 = gs2.resolve_votes()
    assert res2["ejected_id"] == insp_id2
    assert res2["winner"] == "inspecteur"
    assert gs2.phase == GamePhase.GAME_OVER
    assert gs2.winner == "inspecteur"


# ---------------------------------------------------------------------------
# 3. Photographer Flash & Gossip Fake Alert Tests
# ---------------------------------------------------------------------------


def test_photographe_30s_cooldown_and_colporteur_2_alert_limit() -> None:
    gs = _start_with_players(7)
    photo_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.PHOTOGRAPHER
    )
    gossip_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.GOSSIP
    )

    # Place another player directly in front of Photographer (+X).
    target_id = next(pid for pid in gs.players if pid not in (photo_id, gossip_id))
    gs.players[photo_id].x, gs.players[photo_id].y = 100.0, 100.0
    gs.players[target_id].x, gs.players[target_id].y = 150.0, 100.0

    revealed = gs.use_flash(photo_id, dir_x=1.0, dir_y=0.0)
    assert revealed is not None
    assert any(entry["id"] == target_id for entry in revealed)
    assert gs.players[target_id].flashed_timer == 2.0

    # Blocked during 30s cooldown.
    assert gs.use_flash(photo_id, dir_x=1.0, dir_y=0.0) is None
    gs.update(PHOTOGRAPHER_FLASH_COOLDOWN - 1.0)
    assert gs.use_flash(photo_id, dir_x=1.0, dir_y=0.0) is None
    gs.update(1.0)
    assert gs.use_flash(photo_id, dir_x=1.0, dir_y=0.0) is not None

    # Colporteur has max 2 fake alerts per match.
    a1 = gs.use_fake_alert(gossip_id, "blackout")
    a2 = gs.use_fake_alert(gossip_id, "fire_alarm")
    a3 = gs.use_fake_alert(gossip_id, "stolen_permit")
    assert a1 is not None and a1["remaining"] == 1
    assert a2 is not None and a2["remaining"] == 0
    assert a3 is None


# ---------------------------------------------------------------------------
# 4. Timed Sabotage System Tests
# ---------------------------------------------------------------------------


def test_sabotage_45s_countdown_and_repair() -> None:
    gs = _start_with_players(6)
    sab_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR
    )
    crew_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.STANDARD_ORGANIZER
    )

    # Crew cannot trigger sabotage.
    assert gs.trigger_sabotage(crew_id, "blackout") is False

    # Saboteur triggers S1 (blackout, 60s); repair stops it and starts 30s cooldown.
    assert gs.trigger_sabotage(sab_id, "blackout") is True
    assert gs.active_sabotage is not None
    assert gs.active_sabotage.timer == 60.0
    assert gs.tick_sabotage(10.0) is False
    assert gs.active_sabotage.timer == 50.0
    # Only 1 sabotage can be active at a time.
    assert gs.trigger_sabotage(sab_id, "toxic_gas") is False
    # Move crew player to Storage (195, 730) repair point and verify repair stops S1 + starts 30s cooldown.
    gs.players[crew_id].zone_id = "room6_storage"
    gs.players[crew_id].x, gs.players[crew_id].y = 195.0, 730.0
    assert gs.repair_sabotage(crew_id) is True
    assert gs.active_sabotage is None
    assert gs.phase == GamePhase.PLAYING

    # Blocked during 30s post-repair cooldown.
    assert gs.trigger_sabotage(sab_id, "toxic_gas") is False
    gs.tick_sabotage(30.0)

    # Unrepaired S2 (toxic_gas, 45s) reaching 0s causes saboteurs victory.
    assert gs.trigger_sabotage(sab_id, "toxic_gas") is True
    assert gs.active_sabotage.timer == CRITICAL_SABOTAGE_DURATION
    assert gs.tick_sabotage(CRITICAL_SABOTAGE_DURATION) is True
    assert gs.phase == GamePhase.GAME_OVER
    assert gs.winner == "saboteurs"
    assert gs.end_reason == "Sabotage timer expired"


def test_all_28_tasks_and_4_sabotages_map_to_minigames_and_s3_rules() -> None:
    import pygame
    pygame.font.init()
    from client.minigames import (
        MiniGame,
        SABOTAGE_MINIGAME_MAP,
        TASK_MINIGAME_MAP,
        create_sabotage_minigame,
        create_task_minigame,
    )
    from server.game_state import SABOTAGE_TIMERS

    # Exact sabotage timers
    assert SABOTAGE_TIMERS["blackout"] == 60.0
    assert SABOTAGE_TIMERS["toxic_gas"] == 45.0
    assert SABOTAGE_TIMERS["comms_down"] == 60.0
    assert SABOTAGE_TIMERS["fire_print_room"] == 60.0

    # All 28 tasks map to valid MiniGame subclasses
    for i in range(1, 29):
        tid = f"T{i}"
        assert tid in TASK_MINIGAME_MAP, f"Missing minigame mapping for {tid}"
        assert issubclass(TASK_MINIGAME_MAP[tid], MiniGame)
        mg = create_task_minigame(tid)
        assert isinstance(mg, MiniGame)

    # All 4 sabotages map to valid MiniGame repair subclasses
    for sid in ("S1", "S2", "S3", "S4"):
        assert sid in SABOTAGE_MINIGAME_MAP
        smg = create_sabotage_minigame(sid)
        assert isinstance(smg, MiniGame)

    # S3 (comms_down) blocks emergency meeting but still allows body reporting.
    gs = _start_with_players(6)
    sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
    victim_id, reporter_id = [pid for pid in gs.players if pid != sab_id][:2]
    assert gs.trigger_sabotage(sab_id, "comms_down") is True
    assert gs.call_emergency_meeting(reporter_id) is False
    assert gs.kill_player(sab_id, victim_id) is not None
    assert gs.report_body(reporter_id) is True
    assert gs.phase == GamePhase.MEETING


def test_fixed_sabotage_repair_points_zero_randomness_and_proximity() -> None:
    expected = {
        "blackout": [{"zone": "room6_storage", "x": 195.0, "y": 730.0, "label": "Disjoncteurs"}],
        "toxic_gas": [
            {"zone": "cafeteria", "x": 1100.0, "y": 200.0, "label": "Ventilation Cafétéria"},
            {"zone": "room1_gym", "x": 200.0, "y": 500.0, "label": "Ventilation Gymnase"},
        ],
        "comms_down": [{"zone": "room2_office", "x": 1200.0, "y": 250.0, "label": "Routeur Comms"}],
        "fire_print_room": [{"zone": "room6_storage", "x": 195.0, "y": 790.0, "label": "Extincteur"}],
    }

    for kind, exp_pts in expected.items():
        for _ in range(3):
            gs = _start_with_players(6)
            sab_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR)
            crew_id = next(pid for pid, pl in gs.players.items() if pl.role == Role.STANDARD_ORGANIZER)
            assert gs.trigger_sabotage(sab_id, kind) is True

            snap = gs.get_snapshot_for_player(crew_id)
            assert snap["active_sabotage"]["repair_points"] == exp_pts

            # Wrong location -> None
            gs.players[crew_id].zone_id = "entrance_hall"
            gs.players[crew_id].x, gs.players[crew_id].y = 10.0, 10.0
            assert gs.find_repair_point_for_player(crew_id) is None

            # Exact fixed coordinates -> matches immediately
            target = exp_pts[0]
            gs.players[crew_id].zone_id = str(target["zone"])
            gs.players[crew_id].x = float(target["x"])
            gs.players[crew_id].y = float(target["y"])
            assert gs.find_repair_point_for_player(crew_id) == target

            # S4 step 2 switches to Print Room once player has extinguisher
            if kind == "fire_print_room":
                gs.players[crew_id].has_extinguisher = True
                snap2 = gs.get_snapshot_for_player(crew_id)
                assert snap2["active_sabotage"]["repair_points"] == [
                    {"zone": "room3_print", "x": 489.0, "y": 178.0, "label": "Éteindre le feu"}
                ]


def test_s1_s2_s3_completion_and_s4_two_stage_flow() -> None:
    from server.map_loader import DEFAULT_ZONES_DIR
    from shared.task_catalog import SABOTAGE_CATALOG, S4_EXTINGUISHER_POINT, SABOTAGE_REPAIR_POINTS

    # Verify every sabotage repair point zone exists in assets/maps/zones/ and is in-bounds.
    wm = WorldMap(DEFAULT_ZONES_DIR)
    for kind, pts in SABOTAGE_REPAIR_POINTS.items():
        for pt in pts:
            zone = wm.get_zone(str(pt["zone"]))
            assert 0.0 <= float(pt["x"]) <= zone.width, f"{kind} x out of bounds in {zone.zone_id}"
            assert 0.0 <= float(pt["y"]) <= zone.height, f"{kind} y out of bounds in {zone.zone_id}"
    st_zone = wm.get_zone(str(S4_EXTINGUISHER_POINT["zone"]))
    assert 0.0 <= float(S4_EXTINGUISHER_POINT["x"]) <= st_zone.width
    assert 0.0 <= float(S4_EXTINGUISHER_POINT["y"]) <= st_zone.height
    assert set(SABOTAGE_CATALOG.keys()) == {"blackout", "toxic_gas", "comms_down", "fire_print_room"}

    # S1 (Lights Out)
    gs1 = _start_with_players(6)
    sab1 = next(pid for pid, pl in gs1.players.items() if pl.role == Role.SABOTEUR)
    crew1 = next(pid for pid, pl in gs1.players.items() if pl.role == Role.STANDARD_ORGANIZER)
    assert gs1.trigger_sabotage(sab1, "blackout") is True
    gs1.players[crew1].zone_id = "room6_storage"
    gs1.players[crew1].x, gs1.players[crew1].y = 195.0, 730.0
    assert gs1.repair_sabotage(crew1) is True
    assert gs1.active_sabotage is None
    assert gs1.sabotage_cooldown == 30.0

    # S3 (Comms Out) clears active_sabotage and restores Comms/UI + emergency meeting
    gs3 = _start_with_players(6)
    sab3 = next(pid for pid, pl in gs3.players.items() if pl.role == Role.SABOTEUR)
    crew3 = next(pid for pid, pl in gs3.players.items() if pl.role == Role.STANDARD_ORGANIZER)
    assert gs3.trigger_sabotage(sab3, "comms_down") is True
    assert gs3.get_snapshot_for_player(crew3)["task_progress"].get("hidden") is True
    assert gs3.call_emergency_meeting(crew3) is False
    gs3.players[crew3].zone_id = "room2_office"
    gs3.players[crew3].x, gs3.players[crew3].y = 1200.0, 250.0
    assert gs3.repair_sabotage(crew3) is True
    assert gs3.active_sabotage is None
    assert gs3.sabotage_cooldown == 30.0
    assert gs3.get_snapshot_for_player(crew3)["task_progress"].get("hidden") is not True
    assert gs3.call_emergency_meeting(crew3) is True

    # S2 (Toxic Gas) requires BOTH Cafeteria and Gym valves
    gs2 = _start_with_players(6)
    sab2 = next(pid for pid, pl in gs2.players.items() if pl.role == Role.SABOTEUR)
    crew2a, crew2b = [pid for pid, pl in gs2.players.items() if pl.role != Role.SABOTEUR][:2]
    assert gs2.trigger_sabotage(sab2, "toxic_gas") is True
    gs2.players[crew2a].zone_id = "cafeteria"
    gs2.players[crew2a].x, gs2.players[crew2a].y = 1100.0, 200.0
    assert gs2.repair_sabotage(crew2a) is True
    assert gs2.active_sabotage is not None  # Still active until Gym valve too!
    assert gs2.get_snapshot_for_player(crew2a)["active_sabotage"]["repaired_zones"] == ["cafeteria"]
    gs2.players[crew2b].zone_id = "room1_gym"
    gs2.players[crew2b].x, gs2.players[crew2b].y = 200.0, 500.0
    assert gs2.repair_sabotage(crew2b) is True
    assert gs2.active_sabotage is None
    assert gs2.sabotage_cooldown == 30.0

    # S4 (Fire) strict 2-stage flow
    gs4 = _start_with_players(6)
    sab4 = next(pid for pid, pl in gs4.players.items() if pl.role == Role.SABOTEUR)
    crew4 = next(pid for pid, pl in gs4.players.items() if pl.role == Role.STANDARD_ORGANIZER)
    assert gs4.trigger_sabotage(sab4, "fire_print_room") is True

    # Attempting to extinguish at Print Room WITHOUT extinguisher fails
    gs4.players[crew4].zone_id = "room3_print"
    gs4.players[crew4].x, gs4.players[crew4].y = 489.0, 178.0
    assert gs4.repair_sabotage(crew4) is False
    assert gs4.active_sabotage is not None

    # Stage 1: pick up extinguisher at Storage -> does NOT end S4 yet
    gs4.players[crew4].zone_id = "room6_storage"
    gs4.players[crew4].x, gs4.players[crew4].y = 195.0, 790.0
    assert gs4.repair_sabotage(crew4, step="pickup") is True
    assert gs4.players[crew4].has_extinguisher is True
    assert gs4.active_sabotage is not None

    # Stage 2: extinguish at Print Room -> clears S4 completely & resets has_extinguisher
    gs4.players[crew4].zone_id = "room3_print"
    gs4.players[crew4].x, gs4.players[crew4].y = 489.0, 178.0
    assert gs4.repair_sabotage(crew4, step="extinguish") is True
    assert gs4.active_sabotage is None
    assert gs4.sabotage_cooldown == 30.0
    assert all(not pl.has_extinguisher for pl in gs4.players.values())


def test_renderer_has_no_directional_sabotage_arrow() -> None:
    from pathlib import Path
    src = Path("client/renderer.py").read_text(encoding="utf-8")
    assert "math.cos(ang + 2.4)" not in src
    assert "math.cos(ang - 2.4)" not in src


# ---------------------------------------------------------------------------
# 5. Anti-Wallhack Filtering Tests
# ---------------------------------------------------------------------------


def test_anti_wallhack_hides_ghosts_and_impostor_roles() -> None:
    gs = _start_with_players(7)
    sab_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.SABOTEUR
    )
    gossip_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.GOSSIP
    )
    crew_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.STANDARD_ORGANIZER
    )
    insp_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.DEANS_INSPECTOR
    )

    # Kill another crew player so there is a ghost.
    victim_id = next(
        pid for pid, pl in gs.players.items() if pl.role == Role.CLUB_PRESIDENT
    )
    assert gs.kill_player(sab_id, victim_id) is not None

    # Living crew & neutral do not see the ghost, and do not see impostor roles.
    for viewer_id in (crew_id, insp_id):
        snap = gs.get_state_for_player(viewer_id)
        ids = {entry["id"] for entry in snap["players"]}
        assert victim_id not in ids
        sab_entry = next(e for e in snap["players"] if e["id"] == sab_id)
        gossip_entry = next(e for e in snap["players"] if e["id"] == gossip_id)
        assert sab_entry["role"] is None
        assert gossip_entry["role"] is None

    # Saboteur sees other Saboteur faction roles (colporteur).
    snap_sab = gs.get_state_for_player(sab_id)
    gossip_from_sab = next(e for e in snap_sab["players"] if e["id"] == gossip_id)
    assert gossip_from_sab["role"] == "colporteur"
